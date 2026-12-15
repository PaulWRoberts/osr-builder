"""The hosted startup migration to the 2026 stored shapes (aose.characters.shape_migration).

Old shape: ``ascending_ac`` / ``separate_race_class`` bools, ``strict_mode`` on
every ruleset, retired core source ids, no ``race_method``. Every place that
stores a ``CharacterSpec`` or ``RuleSet`` is rewritten in one transaction;
Strict Mode moves to the ``campaigns.strict_mode`` column.
"""
import copy
import json
import re
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from aose.campaigns.repository import SCHEMA
from aose.characters.database import _CHARACTERS_DDL, Database
from aose.characters.drafts import load_draft, save_draft
from aose.characters.shape_migration import migrate_stored_shapes
from aose.data.games import Games
from aose.data.loader import GameData
from aose.models import CharacterSpec, ClassEntry, Retainer, RuleSet
from aose.models.upgrade import LEGACY_SUPPLEMENT_IDS
from tests.conftest import create_campaign_as
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = game_dir("ose")
OLD_EXPORT = Path(__file__).resolve().parent / "fixtures" / "old_export.json"

ASSIGNED_ID, UNASSIGNED_ID = "a" * 32, "b" * 32
OLD_KEYS = ("ascending_ac", "separate_race_class", "ose_classic_fantasy", "ose_advanced_fantasy")

# The campaigns table before the strict_mode column.
_OLD_CAMPAIGNS_DDL = """CREATE TABLE campaigns (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, referee_uid TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('active','archived')),
    revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0),
    ruleset TEXT NOT NULL DEFAULT '{}',
    rules_revision INTEGER NOT NULL DEFAULT 1 CHECK(rules_revision > 0))"""


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def make_spec(name="Ada", **kwargs):
    # Every book on: what an old (opt-out) ruleset converts to, so a spec
    # survives the round trip through the old shape unchanged.
    kwargs.setdefault("ruleset", RuleSet(content_sources=list(LEGACY_SUPPLEMENT_IDS)))
    return CharacterSpec(
        name=name, race_id="human", alignment="neutral",
        abilities={"STR": 18, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        classes=[ClassEntry(class_id="fighter", hp_rolls=[8])], **kwargs)


def old_ruleset(rules: dict, strict=True) -> dict:
    """A current RuleSet dict written back in the pre-2026 shape."""
    rules = dict(rules)
    rules["ascending_ac"] = rules.pop("ac_system", "descending_thac0") == "ascending"
    rules["separate_race_class"] = rules.pop("demihumans", "race_and_class") == "race_and_class"
    rules["strict_mode"] = strict
    rules.pop("core_content", None)
    rules.pop("content_sources", None)
    rules["disabled_content"] = ["ose_advanced_fantasy:magic_items"]
    return rules


def old_spec(spec: dict, strict=True) -> dict:
    spec = copy.deepcopy(spec)
    spec.pop("race_method", None)
    spec["ruleset"] = old_ruleset(spec["ruleset"], strict)
    for retainer in spec.get("retainers", []):
        retainer["spec"] = old_spec(retainer["spec"], strict)
    return spec


def _json(value):
    return json.dumps(value, separators=(",", ":"))


def seed_old_shape_db(tmp_path) -> Path:
    """Raw INSERTs of old-shape JSON in every column that stores a spec or ruleset."""
    path = tmp_path / "aose.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute(_CHARACTERS_DDL.format(name="characters"))
    conn.execute(_OLD_CAMPAIGNS_DDL)
    for statement in SCHEMA:
        conn.execute(statement)  # IF NOT EXISTS: campaigns keeps the old shape
    hench = Retainer(id="r1", spec=make_spec("Hench"), loyalty=7)
    assigned = old_spec(make_spec("Ada", retainers=[hench]).model_dump(mode="json"))
    assigned_after = copy.deepcopy(assigned)
    assigned_after["classes"][0]["xp"] = 100
    unassigned = old_spec(make_spec("Bram").model_dump(mode="json"))
    conn.execute("INSERT INTO characters(id,owner_uid,spec,revision) VALUES (?,?,?,2)",
                 (ASSIGNED_ID, "alice", _json(assigned_after)))
    conn.execute("INSERT INTO characters(id,owner_uid,spec,revision) VALUES (?,?,?,1)",
                 (UNASSIGNED_ID, "alice", _json(unassigned)))
    strict_rules = old_ruleset(RuleSet(demihumans="demihuman_classes").model_dump(mode="json"), strict=True)
    loose_rules = old_ruleset(RuleSet().model_dump(mode="json"), strict=False)
    conn.execute("INSERT INTO campaigns(id,name,referee_uid,status,ruleset,rules_revision) "
                 "VALUES ('camp','Strict','ref','active',?,1)", (_json(strict_rules),))
    conn.execute("INSERT INTO campaigns(id,name,referee_uid,status,ruleset,rules_revision) "
                 "VALUES ('loose','Loose','ref','active',?,1)", (_json(loose_rules),))
    overrides = {"separate_race_class": True, "strict_mode": True,
                 "disabled_content": ["ose_classic_fantasy:classes"]}
    conn.execute("INSERT INTO assignments(id,campaign_id,character_id,rules_overrides) VALUES ('asg','camp',?,?)",
                 (ASSIGNED_ID, json.dumps(overrides, sort_keys=True)))
    recipient = {"assignment_id": "asg", "character_id": ASSIGNED_ID, "owner_uid": "alice", "name": "Ada",
                 "revision": 1, "before_spec": assigned, "after_spec": assigned_after,
                 "allocation": {"assignment_id": "asg", "xp": 100, "coins": {}, "grants": []}, "details": {}}
    payload = {"session_label": "", "reason": "", "actor": "Ref", "recipients": [recipient], "stash": None,
               "package": None}
    conn.execute("INSERT INTO operations(id,campaign_id,actor_uid,kind,created_at,payload) "
                 "VALUES ('op1','camp','ref','award',1,?)", (_json(payload),))
    conn.execute("INSERT INTO operation_recipients VALUES ('op1',?,'alice','Ada',?,?,2,'{}')",
                 (ASSIGNED_ID, _json(assigned), _json(assigned_after)))
    conn.execute("INSERT INTO award_previews(id,campaign_id,actor_uid,campaign_revision,expires_at,payload) "
                 "VALUES ('prev1','camp','ref',1,?,?)", (int(time.time()) + 3600, _json(payload)))
    conn.commit()
    conn.close()
    return path


def _stored_texts(conn, *, previews=True):
    """Every stored spec/ruleset text, labelled by where it lives."""
    queries = {
        "characters.spec": "SELECT spec FROM characters",
        "campaigns.ruleset": "SELECT ruleset FROM campaigns",
        "assignments.rules_overrides": "SELECT rules_overrides FROM assignments",
        "operation_recipients.before_spec": "SELECT before_spec FROM operation_recipients",
        "operation_recipients.after_spec": "SELECT after_spec FROM operation_recipients",
        "operations.payload": "SELECT payload FROM operations",
    }
    if previews:
        queries["award_previews.payload"] = "SELECT payload FROM award_previews"
    return [(label, text) for label, query in queries.items() for (text,) in conn.execute(query)]


def test_migration_rewrites_old_shapes(tmp_path):
    db = seed_old_shape_db(tmp_path)
    Database(db)  # runs the migration
    with sqlite3.connect(db) as c:
        for (spec,) in c.execute("SELECT spec FROM characters"):
            assert "separate_race_class" not in spec and "ascending_ac" not in spec
            assert '"race_method"' in spec
            CharacterSpec.model_validate_json(spec)
        (rules,) = c.execute("SELECT ruleset FROM campaigns WHERE id='camp'").fetchone()
        assert json.loads(rules)["demihumans"] == "demihuman_classes"
        # Old opt-out content (nothing disabled) is every book, opted in.
        assert json.loads(rules)["content_sources"] == list(LEGACY_SUPPLEMENT_IDS)
        (rev,) = c.execute("SELECT rules_revision FROM campaigns WHERE id='camp'").fetchone()
        assert rev == 1
        (overrides,) = c.execute("SELECT rules_overrides FROM assignments").fetchone()
        # Renamed with its value translated; the emptied content list now
        # equals the policy and is no longer an exception.
        assert json.loads(overrides) == {"demihumans": "race_and_class"}
        for label, text in _stored_texts(c):
            assert not any(key in text for key in OLD_KEYS), label
        spec = json.loads(c.execute("SELECT spec FROM characters WHERE id=?", (ASSIGNED_ID,)).fetchone()[0])
        assert spec["race_method"] == "race_and_class"
        assert spec["retainers"][0]["spec"]["race_method"] == "race_and_class"
        assert spec["ruleset"]["demihumans"] == "race_and_class"
        assert spec["ruleset"]["ac_system"] == "descending_thac0"


def test_migration_idempotent(tmp_path):
    db = seed_old_shape_db(tmp_path)
    Database(db)
    with sqlite3.connect(db) as c:
        assert migrate_stored_shapes(c, None) == 0
        assert migrate_stored_shapes(c, tmp_path) == 0


def test_migration_alter_is_idempotent(tmp_path):
    db = seed_old_shape_db(tmp_path)
    Database(db)
    Database(db)  # the column already exists: no second ALTER, no error
    with sqlite3.connect(db) as c:
        columns = [row[1] for row in c.execute("PRAGMA table_info(campaigns)")]
    assert columns.count("strict_mode") == 1


def test_fresh_database_gets_the_strict_column(tmp_path):
    from aose.campaigns.service import CampaignService
    database = Database(tmp_path / "fresh.sqlite3")
    CampaignService(database)  # creates the campaign tables from the current DDL
    Database(tmp_path / "fresh.sqlite3")
    with sqlite3.connect(tmp_path / "fresh.sqlite3") as c:
        assert "strict_mode" in [row[1] for row in c.execute("PRAGMA table_info(campaigns)")]


def test_campaign_strict_moves_to_column(tmp_path):
    db = seed_old_shape_db(tmp_path)
    Database(db)
    with sqlite3.connect(db) as c:
        strict = dict(c.execute("SELECT id, strict_mode FROM campaigns"))
        assert strict == {"camp": 1, "loose": 0}
        for label, text in _stored_texts(c):
            assert "strict_mode" not in text, label


def test_strict_column_is_the_only_truth_after_first_migration(tmp_path):
    """The copy from a stored policy's old ``strict_mode`` runs only when the
    column is first added; afterwards a leftover key never overrides it."""
    db = seed_old_shape_db(tmp_path)
    Database(db)
    with sqlite3.connect(db) as c:
        (rules,) = c.execute("SELECT ruleset FROM campaigns WHERE id='loose'").fetchone()
        c.execute("UPDATE campaigns SET strict_mode=1, ruleset=? WHERE id='loose'",
                  (_json(json.loads(rules) | {"strict_mode": False}),))
        c.execute("UPDATE campaigns SET strict_mode=0, ruleset=? WHERE id='camp'",
                  (_json(json.loads(c.execute("SELECT ruleset FROM campaigns WHERE id='camp'").fetchone()[0])
                         | {"strict_mode": True}),))
    Database(db)  # restart
    with sqlite3.connect(db) as c:
        assert dict(c.execute("SELECT id, strict_mode FROM campaigns")) == {"camp": 0, "loose": 1}
        for (text,) in c.execute("SELECT ruleset FROM campaigns"):
            assert "strict_mode" not in text


def test_migration_upgrades_hosted_drafts(tmp_path):
    db = seed_old_shape_db(tmp_path)
    drafts = tmp_path / "users" / "alice" / "drafts"
    save_draft("solo", {"ruleset": old_ruleset(RuleSet().model_dump(), strict=True)
                        | {"separate_race_class": False}, "race_id": "dwarf"}, drafts)
    save_draft("bound", {"campaign_id": "camp", "campaign_rules_revision": 1,
                         "ruleset": old_ruleset(RuleSet(demihumans="demihuman_classes").model_dump())}, drafts)
    (drafts / "broken.json").write_text("{not json", encoding="utf-8")
    Database(db)
    solo = load_draft("solo", drafts)
    assert solo["ruleset"]["demihumans"] == "demihuman_classes"
    assert solo["race_method"] == "demihuman_class"
    for name in ("solo", "bound"):
        text = (drafts / f"{name}.json").read_text(encoding="utf-8")
        assert "strict_mode" not in text
        assert not any(key in text for key in OLD_KEYS)
    assert (drafts / "broken.json").read_text(encoding="utf-8") == "{not json"
    with sqlite3.connect(db) as c:
        assert migrate_stored_shapes(c, tmp_path) == 0


def test_campaign_draft_from_before_migration_still_loads(tmp_path):
    """Both sides go through the converter, so the draft still matches the
    policy, and rules_revision is untouched: no 409."""
    from aose.campaigns.service import CampaignService
    from aose.characters.database import HostedCharacters
    from aose.web.wizard import _load
    from starlette.requests import Request
    path = tmp_path / "aose.sqlite3"
    database = Database(path)
    service = CampaignService(database)
    campaign = create_campaign_as(service, "player", "Campaign", "Player",
                                  ruleset=RuleSet(ac_system="ascending", demihumans="demihuman_classes"))
    policy = service.creation_rules(campaign["id"], "player")
    drafts = tmp_path / "users" / "player" / "drafts"
    save_draft("bound", {"campaign_id": campaign["id"], "campaign_rules_revision": policy["rules_revision"],
                         "ruleset": old_ruleset(policy["ruleset"].model_dump(), strict=True)}, drafts)
    # Age the stored policy to the pre-2026 shape (and drop the new column).
    with sqlite3.connect(path) as c:
        c.execute("UPDATE campaigns SET ruleset=?",
                  (_json(old_ruleset(policy["ruleset"].model_dump(mode="json"), strict=True)),))
        c.execute("ALTER TABLE campaigns DROP COLUMN strict_mode")
    database = Database(path)
    request = Request({"type": "http", "method": "GET", "path": "/", "headers": [],
                       "session": {"uid": "player"},
                       "state": {"characters_dir": HostedCharacters(database, "player"), "drafts_dir": drafts},
                       "app": SimpleNamespace(state=SimpleNamespace(
                           auth_config=object(), database=database,
                           games=Games.from_packs({"ose": GameData.load(game_dir("ose"))})))})
    assert _load(request, "bound")["campaign_name"] == "Campaign"
    with sqlite3.connect(path) as c:
        assert c.execute("SELECT strict_mode, rules_revision FROM campaigns").fetchone() == (1, 1)


def test_receipt_reversal_after_migration(tmp_path, data):
    """Review Focus 1: an award recorded before deploy reverses after its
    receipt and the live character are migrated; a pending preview confirms."""
    from aose.campaigns.awards import AwardsService
    from aose.campaigns.service import CampaignService
    path = tmp_path / "aose.sqlite3"
    database = Database(path)
    CampaignService(database)
    with database.transaction() as conn:
        conn.execute("INSERT INTO campaigns(id,name,referee_uid,status,revision,ruleset) "
                     "VALUES ('camp','Delvers','ref','active',1,?)", (RuleSet().model_dump_json(),))
        for uid, name in (("ref", "Ref"), ("alice", "Ada"), ("bob", "Bram")):
            conn.execute("INSERT INTO members(id,campaign_id,uid,display_name) VALUES (?,?,?,?)",
                         ("member-" + uid, "camp", uid, name))
        for uid, name in (("alice", "Ada"), ("bob", "Bram")):
            spec = make_spec(name, retainers=[Retainer(id="r-" + uid, spec=make_spec("Hench"), loyalty=7)])
            conn.execute("INSERT INTO characters(id,owner_uid,spec,revision) VALUES (?,?,?,1)",
                         ("char-" + uid, uid, spec.model_dump_json()))
            conn.execute("INSERT INTO assignments(id,campaign_id,character_id,peer_shared) VALUES (?,?,?,1)",
                         ("pc-" + uid, "camp", "char-" + uid))
    service = AwardsService(database, data)
    alloc = {"xp": 100, "coins": {"gp": 5}, "grants": []}
    award = service.confirm("camp", "ref", service.preview("camp", "ref", [{"assignment_id": "pc-alice", **alloc}])["id"])
    pending = service.preview("camp", "ref", [{"assignment_id": "pc-bob", **alloc}])
    original = CharacterSpec.model_validate_json(
        sqlite3.connect(path).execute("SELECT before_spec FROM operation_recipients").fetchone()[0])

    # Age everything to the pre-2026 shape, as it is in the hosted DB today.
    with sqlite3.connect(path) as c:
        def age_payload(text):
            payload = json.loads(text)
            for r in payload["recipients"]:
                r["before_spec"], r["after_spec"] = old_spec(r["before_spec"]), old_spec(r["after_spec"])
            return _json(payload)
        for rowid, spec in c.execute("SELECT rowid, spec FROM characters").fetchall():
            c.execute("UPDATE characters SET spec=? WHERE rowid=?", (_json(old_spec(json.loads(spec))), rowid))
        for rowid, before, after in c.execute(
                "SELECT rowid, before_spec, after_spec FROM operation_recipients").fetchall():
            c.execute("UPDATE operation_recipients SET before_spec=?, after_spec=? WHERE rowid=?",
                      (_json(old_spec(json.loads(before))), _json(old_spec(json.loads(after))), rowid))
        for table in ("operations", "award_previews"):
            for rowid, payload in c.execute(f"SELECT rowid, payload FROM {table}").fetchall():
                c.execute(f"UPDATE {table} SET payload=? WHERE rowid=?", (age_payload(payload), rowid))
        for rowid, rules in c.execute("SELECT rowid, ruleset FROM campaigns").fetchall():
            c.execute("UPDATE campaigns SET ruleset=? WHERE rowid=?", (_json(old_ruleset(json.loads(rules))), rowid))
        c.execute("ALTER TABLE campaigns DROP COLUMN strict_mode")

    database = Database(path)  # the deploy: migrate on startup
    service = AwardsService(database, data)
    service.reverse("camp", "ref", award["id"], "reversal-1")
    with database.connect() as conn:
        restored = CharacterSpec.model_validate_json(
            conn.execute("SELECT spec FROM characters WHERE id='char-alice'").fetchone()[0])
    assert restored == original
    assert restored.classes[0].xp == 0
    service.confirm("camp", "ref", pending["id"])
    with database.connect() as conn:
        bram = CharacterSpec.model_validate_json(
            conn.execute("SELECT spec FROM characters WHERE id='char-bob'").fetchone()[0])
    assert bram.classes[0].xp == pending["recipients"][0]["details"]["xp"][0]["after"] > 0


def test_import_old_export(tmp_path):
    from aose.web.app import create_app
    from aose.characters.storage import load_character
    app = create_app(data_dir=DATA_DIR, characters_dir=tmp_path / "characters", seed_from_examples=False)
    client = TestClient(app)
    old = json.loads(OLD_EXPORT.read_text(encoding="utf-8"))
    assert "separate_race_class" in old["ruleset"]
    r = client.post("/import", files={"file": ("c.json", json.dumps(old))}, follow_redirects=False)
    assert r.status_code == 303
    cid = re.fullmatch(r"/character/([0-9a-f]{32})", r.headers["location"]).group(1)
    spec = load_character(cid, tmp_path / "characters")
    assert spec.race_method == "race_and_class"
    assert spec.ruleset.ac_system == "descending_thac0"
    assert spec.ruleset.content_sources == list(LEGACY_SUPPLEMENT_IDS)
    assert "strict_mode" not in spec.ruleset.model_dump()


def test_import_rejects_non_object(tmp_path):
    from aose.web.app import create_app
    client = TestClient(create_app(data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
                                   seed_from_examples=False))
    r = client.post("/import", files={"file": ("c.json", "[1, 2]")}, follow_redirects=False)
    assert r.status_code == 400


def test_import_rejects_malformed_object(tmp_path):
    """An object the converter can't walk (TypeError) is a 400, not a 500."""
    from aose.web.app import create_app
    client = TestClient(create_app(data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
                                   seed_from_examples=False), raise_server_exceptions=False)
    bad = {"name": "X", "ruleset": {"disabled_content": 5}}
    r = client.post("/import", files={"file": ("c.json", json.dumps(bad))}, follow_redirects=False)
    assert r.status_code == 400


# ── Normal human: retired class → monster NPC (RB p97) ──────────────────────

def _legacy_normal_human_pc() -> dict:
    """A current-shape PC whose retainer is the retired normal_human class."""
    pc = make_spec("Ada", retainers=[Retainer(id="r1", spec=make_spec("Boy"), loyalty=7)])
    pc = pc.model_dump(mode="json")
    pc["retainers"][0]["spec"]["classes"] = [
        {"class_id": "normal_human", "level": 1, "xp": 40, "hp_rolls": [3],
         "spellbook": [], "slots": [], "powers_used": 0}]
    pc["retainers"][0]["spec"]["pending_level_up"] = {"normal_human": 2}
    return pc


def test_migration_turns_normal_human_retainers_into_monsters(tmp_path):
    path = tmp_path / "aose.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute(_CHARACTERS_DDL.format(name="characters"))
    for statement in SCHEMA:
        conn.execute(statement)
    legacy = _legacy_normal_human_pc()
    conn.execute("INSERT INTO characters(id,owner_uid,spec,revision) VALUES (?,?,?,1)",
                 (ASSIGNED_ID, "alice", _json(legacy)))
    conn.execute("INSERT INTO operations(id,campaign_id,actor_uid,kind,created_at,payload) "
                 "VALUES ('op1','camp','ref','award',1,'{}')")
    conn.execute("INSERT INTO operation_recipients VALUES ('op1',?,'alice','Ada',?,?,2,'{}')",
                 (ASSIGNED_ID, _json(legacy), _json(legacy)))
    conn.commit()
    conn.close()

    Database(path)
    with sqlite3.connect(path) as c:
        texts = [t for (t,) in c.execute("SELECT spec FROM characters")]
        texts += [t for row in c.execute("SELECT before_spec, after_spec FROM operation_recipients")
                  for t in row]
        for text in texts:
            npc = CharacterSpec.model_validate_json(text).retainers[0].spec
            assert npc.classes == [] and npc.pending_level_up == {}
            assert (npc.monster.monster_id, npc.monster.hp_roll, npc.monster.xp) == ("normal_human", 3, 40)
        assert migrate_stored_shapes(c, None) == 0      # idempotent


def test_override_rebase_sees_rules_left_out_of_ordinary_dumps():  # 1c review C1 sweep
    """Re-basing an upgraded override on the campaign policy compares against a
    full dump: ``d6_thief_skills`` is left out of an ordinary dump while off,
    so an override equal to the policy's "off" must still be dropped."""
    from aose.characters.shape_migration import _assignments
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE campaigns(id TEXT, ruleset TEXT)")
    conn.execute("CREATE TABLE assignments(campaign_id TEXT, rules_overrides TEXT)")
    conn.execute("INSERT INTO campaigns VALUES('c', ?)", (RuleSet().model_dump_json(),))
    conn.execute("INSERT INTO assignments VALUES('c', ?)",
                 (json.dumps({"ascending_ac": True, "d6_thief_skills": False}),))
    assert _assignments(conn) == 1
    stored = json.loads(conn.execute("SELECT rules_overrides FROM assignments").fetchone()[0])
    assert stored == {"ac_system": "ascending"}
