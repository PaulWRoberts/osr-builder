"""Campaign schema shared by lifecycle and atomic award services."""
from contextlib import contextmanager
from pathlib import Path
import logging
import sqlite3

log = logging.getLogger(__name__)

# An offer's share of treasure: every share a game may offer (OSE's half,
# full or none; Dolmenwood's quarter to full, DPB p135). An older table
# held OSE's three only; ``migrate_retainer_offers`` rebuilds it.
_SHARE_CHECK = "CHECK(share IN ('none','quarter','third','half','two_thirds','full'))"
_OLD_SHARE_CHECK = "share IN ('half','full','none')"

# Retainers the referee offers for hire (added 2026-12-10,
# aose/campaigns/retainer_pool.py). While on offer the NPC is the referee's
# own character (character_id; deleting it withdraws the offer). Once hired,
# character_id is cleared, the character deleted and ``spec`` keeps its
# CharacterSpec JSON for the Hired list. hired_character_id is a plain id:
# the hire lives on in that character. Pay: the fee in copper a day
# (``wage_cp``, two games Phase 4a) and, written beside it for an older
# build, in whole gp (``wage_gp`` = wage_cp // 100).
_RETAINERS_DDL = """CREATE TABLE IF NOT EXISTS {name} (
        id TEXT PRIMARY KEY,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        character_id TEXT UNIQUE REFERENCES characters(id) ON DELETE CASCADE,
        spec TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'offered' CHECK(status IN ('offered','hired')),
        hired_by TEXT NOT NULL DEFAULT '', hired_character_id TEXT,
        wage_gp INTEGER NOT NULL DEFAULT 0 CHECK(wage_gp >= 0),
        wage_cp INTEGER NOT NULL DEFAULT 0 CHECK(wage_cp >= 0),
        share TEXT NOT NULL DEFAULT 'half' """ + _SHARE_CHECK + """,
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0),
        created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL)"""
_RETAINERS_INDEX = """CREATE INDEX IF NOT EXISTS campaign_retainers_campaign
        ON campaign_retainers(campaign_id,status)"""

# Each statement runs separately so initialization never commits an enclosing
# character transaction (sqlite3.executescript would do so).
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS campaigns (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, referee_uid TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('active','archived')),
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0),
        ruleset TEXT NOT NULL DEFAULT '{}',
        rules_revision INTEGER NOT NULL DEFAULT 1 CHECK(rules_revision > 0),
        strict_mode INTEGER NOT NULL DEFAULT 0 CHECK(strict_mode IN (0,1)),
        no_magic_shop INTEGER NOT NULL DEFAULT 0 CHECK(no_magic_shop IN (0,1)),
        magic_item_xp INTEGER NOT NULL DEFAULT 0 CHECK(magic_item_xp IN (0,1)),
        game TEXT NOT NULL DEFAULT 'ose',
        players_hire_own INTEGER NOT NULL DEFAULT 0 CHECK(players_hire_own IN (0,1)),
        xp_division TEXT NOT NULL DEFAULT 'book',
        monster_xp_timing TEXT NOT NULL DEFAULT 'town')""",
    # campaigns.strict_mode (added 2026-12-07): Strict Mode is campaign-wide.
    # An older DB gains the column in aose/characters/shape_migration.py.
    # campaigns.no_magic_shop (added 2026-12-07), magic_item_xp (added
    # 2026-12-10, the optional XP for magic items rule) and game (added
    # 2026-12-10, the game the campaign plays; every earlier campaign is
    # OSE's): see add_campaign_columns.
    """CREATE TABLE IF NOT EXISTS members (
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        uid TEXT NOT NULL, display_name TEXT NOT NULL, id TEXT NOT NULL UNIQUE,
        PRIMARY KEY(campaign_id,uid))""",
    """CREATE TABLE IF NOT EXISTS assignments (
        id TEXT PRIMARY KEY,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        character_id TEXT NOT NULL UNIQUE REFERENCES characters(id) ON DELETE CASCADE,
        peer_shared INTEGER NOT NULL DEFAULT 0 CHECK(peer_shared IN (0,1)),
        rules_overrides TEXT NOT NULL DEFAULT '{}',
        grandfathered_items TEXT NOT NULL DEFAULT '[]',
        grant_roll_modifier INTEGER NOT NULL DEFAULT 0
            CHECK(grant_roll_modifier BETWEEN -2 AND 2))""",
    """CREATE TABLE IF NOT EXISTS invitations (
        id TEXT PRIMARY KEY,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        token_hash TEXT NOT NULL UNIQUE, expires_at INTEGER NOT NULL,
        revoked INTEGER NOT NULL DEFAULT 0 CHECK(revoked IN (0,1)))""",
    """CREATE TABLE IF NOT EXISTS join_requests (
        id TEXT PRIMARY KEY,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        uid TEXT NOT NULL, display_name TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('pending','approved','declined','cancelled')))""",
    """CREATE UNIQUE INDEX IF NOT EXISTS campaign_pending_join
        ON join_requests(campaign_id,uid) WHERE status='pending'""",
    """CREATE TABLE IF NOT EXISTS nominations (
        id TEXT PRIMARY KEY,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        nominee_uid TEXT NOT NULL, expires_at INTEGER NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('pending','accepted','declined','cancelled')))""",
    """CREATE UNIQUE INDEX IF NOT EXISTS campaign_pending_nomination
        ON nominations(campaign_id) WHERE status='pending'""",
    """CREATE TABLE IF NOT EXISTS award_previews (
        id TEXT PRIMARY KEY,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        actor_uid TEXT NOT NULL, campaign_revision INTEGER NOT NULL,
        expires_at INTEGER NOT NULL, payload TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS operations (
        id TEXT PRIMARY KEY,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        actor_uid TEXT NOT NULL, kind TEXT NOT NULL, created_at INTEGER NOT NULL,
        session_label TEXT NOT NULL DEFAULT '', reason TEXT NOT NULL DEFAULT '',
        payload TEXT NOT NULL, reverses_id TEXT UNIQUE REFERENCES operations(id))""",
    """CREATE TABLE IF NOT EXISTS operation_recipients (
        operation_id TEXT NOT NULL REFERENCES operations(id) ON DELETE CASCADE,
        character_id TEXT NOT NULL, owner_uid TEXT NOT NULL, name TEXT NOT NULL,
        before_spec TEXT NOT NULL, after_spec TEXT NOT NULL,
        post_revision INTEGER NOT NULL, details TEXT NOT NULL,
        PRIMARY KEY(operation_id,character_id))""",
    """CREATE INDEX IF NOT EXISTS campaign_receipt_owner
        ON operation_recipients(owner_uid,operation_id)""",
    # One shared stash per campaign (aose/campaigns/party_stash.py) and its
    # append-only party ledger.  Added 2026-12-05: ensure_schema checks the
    # newest table, so an existing hosted DB gains these at startup.  The
    # 2026-12-06 additions (operation_stash, treasure_packages) follow below.
    """CREATE TABLE IF NOT EXISTS party_stashes (
        campaign_id TEXT PRIMARY KEY REFERENCES campaigns(id) ON DELETE CASCADE,
        contents TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0))""",
    """CREATE TABLE IF NOT EXISTS party_stash_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        created_at INTEGER NOT NULL, actor TEXT NOT NULL, summary TEXT NOT NULL)""",
    """CREATE INDEX IF NOT EXISTS party_stash_log_campaign
        ON party_stash_log(campaign_id,id)""",
    # Added 2026-12-06: the stash's before/after receipt for an award, and the
    # referee's reusable treasure packages.
    """CREATE TABLE IF NOT EXISTS operation_stash (
        operation_id TEXT PRIMARY KEY REFERENCES operations(id) ON DELETE CASCADE,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        before_contents TEXT NOT NULL, after_contents TEXT NOT NULL,
        post_revision INTEGER NOT NULL, details TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS treasure_packages (
        id TEXT PRIMARY KEY,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        name TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
        xp INTEGER NOT NULL DEFAULT 0, coins TEXT NOT NULL DEFAULT '{}',
        lines TEXT NOT NULL DEFAULT '[]',
        keep INTEGER NOT NULL DEFAULT 0 CHECK(keep IN (0,1)),
        status TEXT NOT NULL DEFAULT 'ready' CHECK(status IN ('ready','awarded')),
        awarded_operation_id TEXT REFERENCES operations(id) ON DELETE SET NULL,
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0),
        created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL)""",
    # Added 2026-12-10: treasure the party has found but not yet brought back
    # to safety (aose/campaigns/treasure_xp.py). Its XP is pending until the
    # referee returns it to base; the award then links its receipt.
    # found_operation_id: the award that handed the treasure out, if any.
    """CREATE TABLE IF NOT EXISTS treasure_hauls (
        id TEXT PRIMARY KEY,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        name TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
        participants TEXT NOT NULL DEFAULT '[]', entries TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','awarded')),
        awarded_operation_id TEXT REFERENCES operations(id) ON DELETE SET NULL,
        found_operation_id TEXT REFERENCES operations(id) ON DELETE SET NULL,
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0),
        created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
        adventure_id TEXT, encounter_id TEXT, marks TEXT NOT NULL DEFAULT '{}',
        divided_operation_id TEXT)""",
    # Added 2026-12-14 (aose/campaigns/sessions.py): an adventure runs from
    # leaving safety to coming back (one Back in town award closes it); a play
    # session is one evening at the table, its label the award session label.
    # Hauls made while a session is open join its adventure (adventure_id).
    """CREATE TABLE IF NOT EXISTS adventures (
        id TEXT PRIMARY KEY,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','closed')),
        closed_operation_id TEXT,
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0),
        created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS play_sessions (
        id TEXT PRIMARY KEY,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        adventure_id TEXT REFERENCES adventures(id) ON DELETE SET NULL,
        number INTEGER NOT NULL, label TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','ended')),
        attendance TEXT NOT NULL DEFAULT '{}',
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0),
        started_at INTEGER NOT NULL, ended_at INTEGER)""",
    """CREATE INDEX IF NOT EXISTS play_sessions_campaign
        ON play_sessions(campaign_id,number)""",
    # The referee's encounters (aose/campaigns/encounters.py): ``monsters`` is a
    # JSON list of monster instances, each with its own hit points; ``log``
    # the encounter's recent rolls and hit point changes; ``party`` the
    # campaign characters, retainers and animals in it (references only) and
    # ``combat`` its round, turn and initiative (_ADDED_ENCOUNTER_COLUMNS).
    """CREATE TABLE IF NOT EXISTS encounters (
        id TEXT PRIMARY KEY,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        name TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
        monsters TEXT NOT NULL DEFAULT '[]', log TEXT NOT NULL DEFAULT '[]',
        party TEXT NOT NULL DEFAULT '[]', combat TEXT NOT NULL DEFAULT '{}',
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0),
        created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'planned', outcome TEXT NOT NULL DEFAULT '{}')""",
    # Added 2026-12-13: the referee's dungeon turn clock, one per campaign
    # (aose/campaigns/turn_clock.py): ``state`` is the clock
    # (aose/engine/turn_clock.py), ``log`` its recent events.
    """CREATE TABLE IF NOT EXISTS turn_clocks (
        campaign_id TEXT PRIMARY KEY REFERENCES campaigns(id) ON DELETE CASCADE,
        state TEXT NOT NULL, log TEXT NOT NULL DEFAULT '[]',
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0),
        updated_at INTEGER NOT NULL)""",
    # The referee's own rollable tables (aose/campaigns/tables.py): ``entries``
    # is a JSON list in the shape of aose/models/tables.py TableEntry.
    """CREATE TABLE IF NOT EXISTS roll_tables (
        id TEXT PRIMARY KEY,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        name TEXT NOT NULL, kind TEXT NOT NULL, die TEXT NOT NULL,
        wilderness INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '',
        entries TEXT NOT NULL DEFAULT '[]',
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0),
        created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL)""",
    # The referee's recent table, check and treasure results (the last 30 per
    # campaign), so a rolled monster can be added to an encounter later.
    """CREATE TABLE IF NOT EXISTS table_results (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        title TEXT NOT NULL, result TEXT NOT NULL, created_at INTEGER NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS idx_table_results_campaign ON table_results(campaign_id, id)",
    # Retainers for hire: see _RETAINERS_DDL.
    _RETAINERS_DDL.format(name="campaign_retainers"),
    _RETAINERS_INDEX,
    # Added 2026-12-13: the campaign's dice log (aose/campaigns/rolls.py). Only
    # rolls made for everyone ('public') or for the referee alone ('referee')
    # are kept; a roll for the roller alone is never stored.
    """CREATE TABLE IF NOT EXISTS campaign_rolls (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
        roller_uid TEXT NOT NULL, roller_name TEXT NOT NULL,
        character_id TEXT NOT NULL, character_name TEXT NOT NULL,
        visibility TEXT NOT NULL CHECK(visibility IN ('public','referee')),
        label TEXT NOT NULL, notation TEXT NOT NULL, dice TEXT NOT NULL DEFAULT '[]',
        total INTEGER NOT NULL, outcome TEXT NOT NULL DEFAULT '',
        created_at INTEGER NOT NULL)""",
    """CREATE INDEX IF NOT EXISTS campaign_rolls_campaign
        ON campaign_rolls(campaign_id,id)""",
    """CREATE TRIGGER IF NOT EXISTS assignment_removed
        AFTER DELETE ON assignments BEGIN
          UPDATE campaigns SET revision=revision+1 WHERE id=OLD.campaign_id;
          DELETE FROM award_previews WHERE campaign_id=OLD.campaign_id;
        END""",
)


# Columns added to ``campaigns`` after it first shipped, with their DDL. An
# older hosted DB gains them at startup (``Database.__init__``).
_ADDED_CAMPAIGN_COLUMNS = {
    "no_magic_shop": ("ALTER TABLE campaigns ADD COLUMN no_magic_shop "
                      "INTEGER NOT NULL DEFAULT 0 CHECK(no_magic_shop IN (0,1))"),
    "magic_item_xp": ("ALTER TABLE campaigns ADD COLUMN magic_item_xp "
                      "INTEGER NOT NULL DEFAULT 0 CHECK(magic_item_xp IN (0,1))"),
    # Every campaign before games existed plays OSE.
    "game": "ALTER TABLE campaigns ADD COLUMN game TEXT NOT NULL DEFAULT 'ose'",
    # 2026-12-11, hireable characters: players may hire their own for-hire
    # characters into their campaign characters.
    "players_hire_own": ("ALTER TABLE campaigns ADD COLUMN players_hire_own "
                         "INTEGER NOT NULL DEFAULT 0 CHECK(players_hire_own IN (0,1))"),
    # 2026-12-14, session flow: how Back in town divides the party's XP
    # ('book' | 'per_fight') and when Monster XP is paid ('town' | 'immediate').
    "xp_division": "ALTER TABLE campaigns ADD COLUMN xp_division TEXT NOT NULL DEFAULT 'book'",
    "monster_xp_timing": ("ALTER TABLE campaigns ADD COLUMN monster_xp_timing "
                          "TEXT NOT NULL DEFAULT 'town'"),
}


# Columns added to ``campaign_retainers`` after it first shipped: an offer's
# pay terms (2026-12-11, retainer pay; copper and every game's shares, two
# games Phase 4a). A table older than pay gains them in today's shape.
_ADDED_RETAINER_COLUMNS = {
    "wage_gp": ("ALTER TABLE campaign_retainers ADD COLUMN wage_gp "
                "INTEGER NOT NULL DEFAULT 0 CHECK(wage_gp >= 0)"),
    "wage_cp": ("ALTER TABLE campaign_retainers ADD COLUMN wage_cp "
                "INTEGER NOT NULL DEFAULT 0 CHECK(wage_cp >= 0)"),
    "share": ("ALTER TABLE campaign_retainers ADD COLUMN share "
              "TEXT NOT NULL DEFAULT 'half' " + _SHARE_CHECK),
}


# Columns added to ``assignments`` after it first shipped: the referee's
# modifier on the character's grant rolls under Strict Mode (DPB p92 Rune
# Granted, Ruling A83; two games Phase 4c). An older build names its own
# columns on insert, so the default keeps its rows valid.
_ADDED_ASSIGNMENT_COLUMNS = {
    "grant_roll_modifier": ("ALTER TABLE assignments ADD COLUMN grant_roll_modifier "
                            "INTEGER NOT NULL DEFAULT 0 "
                            "CHECK(grant_roll_modifier BETWEEN -2 AND 2)"),
}


# Added 2026-12-13: the encounter combat tracker (aose/campaigns/encounters.py).
_ADDED_ENCOUNTER_COLUMNS = {
    "party": "ALTER TABLE encounters ADD COLUMN party TEXT NOT NULL DEFAULT '[]'",
    "combat": "ALTER TABLE encounters ADD COLUMN combat TEXT NOT NULL DEFAULT '{}'",
    # 2026-12-14, session flow: 'planned' | 'running' | 'ended', and the End
    # fight outcome (aose/campaigns/sessions.py).
    "status": "ALTER TABLE encounters ADD COLUMN status TEXT NOT NULL DEFAULT 'planned'",
    "outcome": "ALTER TABLE encounters ADD COLUMN outcome TEXT NOT NULL DEFAULT '{}'",
}


# Added 2026-12-14, session flow: a haul's adventure and encounter, who was
# held back or died in its fight (``marks``) and the award that divided a
# haul recorded by hand (``divided_operation_id``). Existing hauls keep
# working: no adventure, no marks.
_ADDED_HAUL_COLUMNS = {
    "adventure_id": "ALTER TABLE treasure_hauls ADD COLUMN adventure_id TEXT",
    "encounter_id": "ALTER TABLE treasure_hauls ADD COLUMN encounter_id TEXT",
    "marks": "ALTER TABLE treasure_hauls ADD COLUMN marks TEXT NOT NULL DEFAULT '{}'",
    "divided_operation_id": "ALTER TABLE treasure_hauls ADD COLUMN divided_operation_id TEXT",
}


def add_campaign_columns(conn) -> None:
    """Idempotent: add each missing late column to an existing campaigns,
    campaign_retainers, assignments, encounters or treasure_hauls table."""
    for table, columns in (("campaigns", _ADDED_CAMPAIGN_COLUMNS),
                           ("campaign_retainers", _ADDED_RETAINER_COLUMNS),
                           ("assignments", _ADDED_ASSIGNMENT_COLUMNS),
                           ("encounters", _ADDED_ENCOUNTER_COLUMNS),
                           ("treasure_hauls", _ADDED_HAUL_COLUMNS)):
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                            (table,)).fetchone():
            continue
        present = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        for column, ddl in columns.items():
            if column not in present:
                conn.execute(ddl)
                if (table, column) == ("encounters", "status"):
                    # An encounter already in combat reads as running.
                    conn.execute("UPDATE encounters SET status='running' WHERE "
                                 "COALESCE(json_extract(combat,'$.round'),0) > 0")


def _offers_need_rebuild(conn) -> bool:
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' "
                       "AND name='campaign_retainers'").fetchone()
    return row is not None and _OLD_SHARE_CHECK in (row[0] or "")


_RETAINER_COPY_COLUMNS = ("id, campaign_id, character_id, spec, note, status, hired_by, "
                          "hired_character_id, wage_gp, share, revision, created_at, updated_at")


def migrate_retainer_offers(path: Path) -> None:
    """Rebuild ``campaign_retainers`` in place for every game's shares and
    copper wages (two games, Phase 4a): SQLite cannot change the old
    ``CHECK(share IN ('half','full','none'))``, which both historical shapes
    hold (in the CREATE TABLE, or from pay's ALTER). Every row and constraint
    is kept; ``wage_cp`` is ``wage_gp`` × 100.

    Runs from ``Database.__init__`` (after ``add_campaign_columns``) on its own
    connection, as ``_migrate_characters`` does: never from ``ensure_schema``,
    which runs per request, sometimes inside the request's transaction. A
    no-op without the table (a fresh database gets the new DDL) or once
    rebuilt; the check is repeated under the write lock.
    """
    conn = sqlite3.connect(path, timeout=5, isolation_level=None)
    try:
        if not _offers_need_rebuild(conn):
            return
        conn.execute("PRAGMA foreign_keys = OFF")     # ignored inside a transaction
        conn.execute("BEGIN IMMEDIATE")
        try:
            if not _offers_need_rebuild(conn):        # a concurrent opener did it
                conn.execute("COMMIT")
                return
            conn.execute("DROP TABLE IF EXISTS campaign_retainers_new")
            conn.execute(_RETAINERS_DDL.format(name="campaign_retainers_new"))
            conn.execute(
                f"INSERT INTO campaign_retainers_new({_RETAINER_COPY_COLUMNS}, wage_cp) "
                f"SELECT {_RETAINER_COPY_COLUMNS}, wage_gp * 100 FROM campaign_retainers")
            conn.execute("DROP TABLE campaign_retainers")
            conn.execute("ALTER TABLE campaign_retainers_new RENAME TO campaign_retainers")
            conn.execute(_RETAINERS_INDEX)
            problems = conn.execute("PRAGMA foreign_key_check(campaign_retainers)").fetchall()
            if problems:
                raise RuntimeError(f"Retainer offer migration would break foreign keys: {problems!r}")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
        log.info("Rebuilt the retainer offers table for every game's shares at %s", path)
    finally:
        conn.close()


def open_adventure_id(conn, campaign_id):
    """The adventure new hauls join: the open session's while its adventure
    is open, else the open adventure (between sessions), else none."""
    row = conn.execute("SELECT s.adventure_id FROM play_sessions s JOIN adventures a ON a.id=s.adventure_id "
                       "WHERE s.campaign_id=? AND s.status='open' AND a.status='open' "
                       "ORDER BY s.number DESC LIMIT 1", (campaign_id,)).fetchone()
    if row is not None:
        return row["adventure_id"]
    row = conn.execute("SELECT id FROM adventures WHERE campaign_id=? AND status='open' "
                       "ORDER BY created_at DESC LIMIT 1", (campaign_id,)).fetchone()
    return row["id"] if row is not None else None


def initialize_schema(conn):
    for statement in SCHEMA:
        conn.execute(statement)


init_schema = initialize_schema


# The tables added after the schema first shipped: all present means every
# statement above has already run.
_LATE_TABLES = ("party_stashes", "party_stash_log", "operation_stash", "treasure_packages",
                "treasure_hauls", "campaign_retainers", "campaign_rolls", "encounters",
                "turn_clocks", "roll_tables", "table_results", "adventures", "play_sessions")


def ensure_schema(database):
    """An already initialized service must not acquire a writer lock on GET.
    Every statement is idempotent, so an older DB just gains the new tables."""
    with database.connect() as conn:
        present = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name IN (%s)"
            % ",".join("?" * len(_LATE_TABLES)), _LATE_TABLES)}
    if present == set(_LATE_TABLES):
        return
    with database.transaction() as conn:
        initialize_schema(conn)


@contextmanager
def read_snapshot(database):
    """Read one authority/data snapshot without blocking an active writer."""
    with database.connect() as conn:
        own_transaction = not conn.in_transaction
        if own_transaction:
            conn.execute('BEGIN')
        try:
            yield conn
        except BaseException:
            if own_transaction:
                conn.rollback()
            raise
        else:
            if own_transaction:
                conn.commit()
