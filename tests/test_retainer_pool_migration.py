"""The hosted retainer-offers table moves to copper and the book's shares
(two games, Phase 4a Task 6). ``campaign_retainers`` shipped with
``CHECK(share IN ('half','full','none'))``, first in its CREATE TABLE and,
on databases older than pay, through ALTER TABLE ADD COLUMN; SQLite cannot
change a CHECK in place, so ``Database.__init__`` rebuilds the table once,
keeping every row and constraint, and adds ``wage_cp`` (``wage_gp`` × 100).
An older build started against the rebuilt table still reads and writes it:
it writes ``wage_gp`` only, which the pool then reads."""
import random
import sqlite3

import pytest

from aose.campaigns.repository import ensure_schema
from aose.campaigns.retainer_pool import RetainerPoolService
from aose.campaigns.service import CampaignService
from aose.characters.database import Database
from aose.models import CharacterSpec, ClassEntry, RuleSet

# The table as it first shipped (2026-12-10), before pay.
PRE_PAY_DDL = """CREATE TABLE campaign_retainers (
        id TEXT PRIMARY KEY,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        character_id TEXT UNIQUE REFERENCES characters(id) ON DELETE CASCADE,
        spec TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'offered' CHECK(status IN ('offered','hired')),
        hired_by TEXT NOT NULL DEFAULT '', hired_character_id TEXT,
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0),
        created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL)"""
# Pay's ALTERs (2026-12-11), as an older database gained them.
PAY_ALTERS = (
    "ALTER TABLE campaign_retainers ADD COLUMN wage_gp INTEGER NOT NULL DEFAULT 0 CHECK(wage_gp >= 0)",
    "ALTER TABLE campaign_retainers ADD COLUMN share TEXT NOT NULL DEFAULT 'half' "
    "CHECK(share IN ('half','full','none'))",
)
# The table as a database made after pay created it.
PAY_DDL = """CREATE TABLE campaign_retainers (
        id TEXT PRIMARY KEY,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        character_id TEXT UNIQUE REFERENCES characters(id) ON DELETE CASCADE,
        spec TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'offered' CHECK(status IN ('offered','hired')),
        hired_by TEXT NOT NULL DEFAULT '', hired_character_id TEXT,
        wage_gp INTEGER NOT NULL DEFAULT 0 CHECK(wage_gp >= 0),
        share TEXT NOT NULL DEFAULT 'half' CHECK(share IN ('half','full','none')),
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0),
        created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL)"""
INDEX = "CREATE INDEX campaign_retainers_campaign ON campaign_retainers(campaign_id,status)"


def _npc(name):
    return CharacterSpec(name=name, race_id="human", alignment="law",
                         abilities={"STR": 13, "INT": 9, "WIS": 9, "DEX": 10, "CON": 11, "CHA": 8},
                         classes=[ClassEntry(class_id="fighter", hp_rolls=[6])],
                         ruleset=RuleSet(training=False))


# Real-looking offers: two on offer (each the referee's character), one hired
# (its snapshot kept, its character gone).
ROWS = (
    {"id": "off-sten", "campaign_id": "camp", "character_id": "npc-sten", "spec": "",
     "note": "wants a mule", "status": "offered", "hired_by": "", "hired_character_id": None,
     "wage_gp": 2, "share": "full", "revision": 3, "created_at": 1765400000, "updated_at": 1765400100},
    {"id": "off-wat", "campaign_id": "camp", "character_id": "npc-wat", "spec": "",
     "note": "", "status": "offered", "hired_by": "", "hired_character_id": None,
     "wage_gp": 0, "share": "none", "revision": 1, "created_at": 1765400200, "updated_at": 1765400200},
    {"id": "off-ida", "campaign_id": "camp", "character_id": None, "spec": _npc("Ida").model_dump_json(),
     "note": "torchbearer", "status": "hired", "hired_by": "Ada", "hired_character_id": "char-alice",
     "wage_gp": 1, "share": "half", "revision": 2, "created_at": 1765300000, "updated_at": 1765300500},
)
COLUMNS = tuple(ROWS[0])


def make_old_db(tmp_path, shape):
    """A hosted database whose ``campaign_retainers`` has an older shape,
    holding ROWS: the whole schema as today, then that one table as it was."""
    path = tmp_path / "hosted.sqlite3"
    database = Database(path)
    CampaignService(database)
    conn = sqlite3.connect(path, isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN")
        conn.execute("DROP TABLE campaign_retainers")
        if shape == "created_with_pay_columns":
            conn.execute(PAY_DDL)
        else:
            conn.execute(PRE_PAY_DDL)
            for alter in PAY_ALTERS:
                conn.execute(alter)
        conn.execute(INDEX)
        conn.execute("INSERT INTO campaigns(id,name,referee_uid,status,revision,ruleset) "
                     "VALUES ('camp','Delvers','ref','active',1,?)", (RuleSet().model_dump_json(),))
        conn.execute("INSERT INTO members(id,campaign_id,uid,display_name) VALUES ('m-ref','camp','ref','Ref')")
        for cid, name in (("npc-sten", "Sten"), ("npc-wat", "Wat")):
            conn.execute("INSERT INTO characters(id,owner_uid,spec,revision) VALUES (?,?,?,1)",
                         (cid, "ref", _npc(name).model_dump_json()))
        for row in ROWS:
            conn.execute(f"INSERT INTO campaign_retainers({','.join(COLUMNS)}) "
                         f"VALUES ({','.join('?' * len(COLUMNS))})", tuple(row.values()))
        conn.execute("COMMIT")
    finally:
        conn.close()
    return path


def _connect(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def table_info(path):
    with _connect(path) as conn:
        return {tuple(r) for r in conn.execute("PRAGMA table_info(campaign_retainers)")}


def table_sql(path):
    with _connect(path) as conn:
        return conn.execute("SELECT sql FROM sqlite_master WHERE type='table' "
                            "AND name='campaign_retainers'").fetchone()[0]


def fetch_offers(path):
    with _connect(path) as conn:
        return {r["id"]: dict(r) for r in conn.execute("SELECT * FROM campaign_retainers")}


def insert_offer(path, *, share):
    with _connect(path) as conn:
        conn.execute("INSERT INTO campaign_retainers(id, campaign_id, spec, status, wage_cp, share, "
                     "created_at, updated_at) VALUES ('new', 'camp', '{}', 'hired', 20, ?, 1, 1)",
                     (share,))


def fk_check(path):
    with _connect(path) as conn:
        return conn.execute("PRAGMA foreign_key_check").fetchall()


def indexes(path):
    with _connect(path) as conn:
        return {r[1] for r in conn.execute("PRAGMA index_list(campaign_retainers)")}


def _names(info):
    return {(c[1], c[2], c[3], c[4], c[5]) for c in info}


@pytest.mark.parametrize("shape", ["created_with_pay_columns", "altered_after_pay"])
def test_offer_table_rebuild_is_idempotent(tmp_path, shape):    # Review Focus 3
    db = make_old_db(tmp_path, shape)
    before = table_info(db)
    Database(db)
    Database(db)
    after = table_info(db)
    # Every column kept as it was (but its position), and wage_cp added.
    assert {c[0] for c in _names(after) - _names(before)} == {"wage_cp"}
    assert _names(before) <= _names(after)
    sql = table_sql(db)
    assert "share IN ('half','full','none')" not in sql
    assert "share IN ('none','quarter','third','half','two_thirds','full')" in sql
    assert "CHECK(wage_cp >= 0)" in sql
    assert "REFERENCES characters(id) ON DELETE CASCADE" in sql
    assert "REFERENCES campaigns(id) ON DELETE CASCADE" in sql
    stored = fetch_offers(db)
    assert set(stored) == {r["id"] for r in ROWS}
    for row in ROWS:                                   # every row, every value
        got = stored[row["id"]]
        assert {k: got[k] for k in COLUMNS} == row
        assert got["wage_cp"] == row["wage_gp"] * 100
    row = stored["off-sten"]
    assert (row["wage_cp"], row["wage_gp"], row["share"]) == (200, 2, "full")
    insert_offer(db, share="third")                    # no CHECK failure
    with pytest.raises(sqlite3.IntegrityError):
        insert_offer(db, share="most")
    assert fk_check(db) == [] and "campaign_retainers_campaign" in indexes(db)


def test_the_rebuilt_table_keeps_its_cascades(tmp_path):
    db = make_old_db(tmp_path, "altered_after_pay")
    database = Database(db)
    with database.transaction() as conn:            # deleting the sheet withdraws the offer
        conn.execute("DELETE FROM characters WHERE id='npc-wat'")
    assert set(fetch_offers(db)) == {"off-sten", "off-ida"}
    with database.transaction() as conn:
        conn.execute("DELETE FROM campaigns WHERE id='camp'")
    assert fetch_offers(db) == {}


def test_a_fresh_database_gets_the_new_table_and_no_rebuild(tmp_path):
    path = tmp_path / "fresh.sqlite3"
    database = Database(path)
    ensure_schema(database)
    sql = table_sql(path)
    assert "wage_cp" in sql and "'two_thirds'" in sql
    Database(path)
    assert table_sql(path) == sql


def test_a_pre_pay_table_gains_the_new_columns_without_a_rebuild(tmp_path):
    """A table older than pay gains its columns already in the new shape."""
    path = make_old_db(tmp_path, "altered_after_pay")
    with _connect(path) as conn:                     # a table from before pay, empty
        conn.execute("DROP TABLE campaign_retainers")
        conn.execute(PRE_PAY_DDL)
    Database(path)
    columns = {c[1] for c in table_info(path)}
    assert {"wage_gp", "wage_cp", "share"} <= columns
    insert_offer(path, share="two_thirds")


def test_the_pool_reads_an_older_builds_gp_write(tmp_path):
    """An older build (before copper) started against the rebuilt table
    writes only ``wage_gp``: on insert (``wage_cp`` takes its default 0) and
    on edit (``wage_cp`` keeps the old value). The pool reads ``wage_gp``
    whenever the two disagree."""
    from aose.data.loader import GameData
    from aose.paths import game_dir
    db = make_old_db(tmp_path, "created_with_pay_columns")
    database = Database(db)
    service = RetainerPoolService(database, GameData.load(game_dir("ose")))
    with _connect(db) as conn:
        conn.execute("UPDATE campaign_retainers SET wage_gp=5 WHERE id='off-sten'")    # an old edit
        conn.execute("INSERT INTO characters(id,owner_uid,spec,revision) VALUES ('npc-bo','ref',?,1)",
                     (_npc("Bo").model_dump_json(),))
        conn.execute("INSERT INTO campaign_retainers(id, campaign_id, character_id, wage_gp, share, "
                     "created_at, updated_at) VALUES ('off-bo','camp','npc-bo',3,'half',2,2)")  # an old insert
    view = {o["id"]: o for o in service.view("camp", "ref")["offered"]}
    assert view["off-sten"]["terms_text"] == "5gp a day · full share"
    assert view["off-bo"]["terms_text"] == "3gp a day · half share"
    assert view["off-wat"]["terms_text"] == "no fee · no share"
    service.generate("camp", "ref", class_id="fighter", race_id="human", alignment="law",
                     wage_gp="4", share="half", rng=random.Random(1))
    [new] = [r for r in fetch_offers(db).values() if r["id"] not in {"off-sten", "off-wat", "off-ida", "off-bo"}]
    assert (new["wage_cp"], new["wage_gp"]) == (400, 4)          # both written, so an old build reads it


# ── A database as main's PR #23 (hireable characters) left it ──────────────
# Main changed no campaign_retainers column: its hire keeps the row's
# character_id (the referee's record is locked by ``employment`` in the spec
# JSON) and its new campaigns.players_hire_own is an ALTER. The two-games
# side adds campaigns.game, assignments.grant_roll_modifier, seeded_games and
# the offers rebuild. Every row and column must survive, twice over.

def _main_spec(spec: CharacterSpec, **keys) -> str:
    """A spec as main's build stored it: every hireable key written out."""
    import json
    raw = spec.model_dump(mode="json")
    raw.update({"for_hire": False, "employment": None, "hire_campaign_id": None})
    raw.update(keys)
    return json.dumps(raw)


def make_main_db(tmp_path):
    from aose.engine import retainers as engine
    from aose.data.games import Games
    from aose.paths import DATA_ROOT
    data = Games.load(DATA_ROOT).get("ose")
    path = tmp_path / "hosted.sqlite3"
    database = Database(path)
    CampaignService(database)
    ada = CharacterSpec(name="Ada", race_id="human", alignment="law",
                        abilities={"STR": 13, "INT": 9, "WIS": 9, "DEX": 10, "CON": 11, "CHA": 13},
                        classes=[ClassEntry(class_id="fighter", level=3, hp_rolls=[6, 6, 6])])
    wat = _npc("Wat")
    retainer = engine.check_out(wat, ada, "char-alice", data, character_id="npc-wat",
                                offer_id="off-wat")
    ada_raw = __import__("json").loads(_main_spec(ada))
    retainer_raw = retainer.model_dump(mode="json")
    retainer_raw.update({"wage_gp": 2, "share": "full"})
    retainer_raw.pop("wage_cp", None)
    ada_raw["retainers"] = [retainer_raw]
    specs = {
        "npc-sten": ("ref", _main_spec(_npc("Sten"), for_hire=True)),
        "npc-wat": ("ref", _main_spec(wat, for_hire=True,
                                      employment=wat.employment.model_dump(mode="json"))),
        "char-alice": ("alice", __import__("json").dumps(ada_raw)),
    }
    rows = (
        dict(ROWS[0]),
        {**ROWS[1], "status": "hired", "hired_by": "Ada", "hired_character_id": "char-alice",
         "spec": wat.model_dump_json(), "wage_gp": 2, "share": "full"},
        dict(ROWS[2]),
    )
    conn = sqlite3.connect(path, isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN")
        conn.execute("ALTER TABLE campaigns DROP COLUMN game")
        conn.execute("ALTER TABLE assignments DROP COLUMN grant_roll_modifier")
        conn.execute("DROP TABLE seeded_games")
        conn.execute("DROP TABLE campaign_retainers")
        conn.execute(PAY_DDL)
        conn.execute(INDEX)
        conn.execute("INSERT INTO campaigns(id,name,referee_uid,status,revision,ruleset,"
                     "players_hire_own) VALUES ('camp','Delvers','ref','active',4,?,1)",
                     (RuleSet().model_dump_json(),))
        for uid, name in (("ref", "Ref"), ("alice", "Alice")):
            conn.execute("INSERT INTO members(id,campaign_id,uid,display_name) VALUES (?,?,?,?)",
                         ("m-" + uid, "camp", uid, name))
            conn.execute("INSERT INTO hosted_users(uid) VALUES (?)", (uid,))
        for cid, (owner, spec) in specs.items():
            conn.execute("INSERT INTO characters(id,owner_uid,spec,revision) VALUES (?,?,?,2)",
                         (cid, owner, spec))
        conn.execute("INSERT INTO assignments(id,campaign_id,character_id) "
                     "VALUES ('pc-alice','camp','char-alice')")
        for row in rows:
            conn.execute(f"INSERT INTO campaign_retainers({','.join(COLUMNS)}) "
                         f"VALUES ({','.join('?' * len(COLUMNS))})", tuple(row.values()))
        conn.execute("COMMIT")
    finally:
        conn.close()
    return path, rows, specs, retainer.id, data


def test_a_main_shaped_database_keeps_every_row_and_column(tmp_path):
    path, rows, specs, retainer_id, data = make_main_db(tmp_path)
    with _connect(path) as conn:
        before = {t: [dict(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1")]
                  for t in ("campaigns", "members", "assignments", "characters")}
    for _ in range(2):
        Database(path)
    offers = fetch_offers(path)
    assert set(offers) == {row["id"] for row in rows}
    for row in rows:
        stored = offers[row["id"]]
        assert {k: stored[k] for k in COLUMNS} == row
        assert stored["wage_cp"] == row["wage_gp"] * 100
    with _connect(path) as conn:
        after = {t: [dict(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1")]
                 for t in ("campaigns", "members", "assignments", "characters")}
        seeded = {tuple(r) for r in conn.execute("SELECT uid, game FROM seeded_games")}
    # every old column keeps its value; only the two-games columns are new
    assert [{k: r[k] for k in old} for r, old in zip(after["campaigns"], before["campaigns"])] \
        == before["campaigns"]
    assert after["campaigns"][0]["players_hire_own"] == 1 and after["campaigns"][0]["game"] == "ose"
    assert [{k: r[k] for k in old} for r, old in zip(after["assignments"], before["assignments"])] \
        == before["assignments"]
    assert after["assignments"][0]["grant_roll_modifier"] == 0
    assert after["members"] == before["members"]
    assert after["characters"] == before["characters"]      # main's spec JSON needs no migration
    assert seeded == {("ref", "ose"), ("alice", "ose")}
    assert fk_check(path) == []
    # and it still works: Ada dismisses Wat, who goes back on offer
    from aose.characters import hiring
    from aose.characters.database import HostedCharacters
    from aose.characters.storage import load_character, save_character
    from aose.data.games import Games
    database = Database(path)
    alice = HostedCharacters(database, "alice", Games.from_packs({"ose": data}))
    ada = load_character("char-alice", alice)
    assert ada.retainers[0].character_id == "npc-wat" and ada.retainers[0].wage_cp == 200
    assert hiring.dismiss("char-alice", ada, retainer_id, alice, data,
                          database=database) == hiring.REFEREE
    save_character("char-alice", ada, alice)
    back = fetch_offers(path)["off-wat"]
    assert (back["status"], back["character_id"], back["wage_cp"], back["share"]) == \
        ("offered", "npc-wat", 200, "full")
    with _connect(path) as conn:
        wat = CharacterSpec.model_validate_json(
            conn.execute("SELECT spec FROM characters WHERE id='npc-wat'").fetchone()[0])
    assert wat.employment is None and wat.for_hire
