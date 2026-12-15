"""A hosted DB from before stable ids is migrated in place on first open."""
import sqlite3

from aose.campaigns.repository import SCHEMA
from aose.characters.database import Database

# The pre-stable-id hosted shape (commit c937c88), verbatim.
_OLD_DDL = (
    """CREATE TABLE IF NOT EXISTS characters (
        id TEXT PRIMARY KEY, owner_uid TEXT NOT NULL, slug TEXT NOT NULL,
        spec TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
        UNIQUE(owner_uid, slug))""",
    """CREATE TABLE IF NOT EXISTS public_shares (
        token TEXT PRIMARY KEY, character_id TEXT NOT NULL UNIQUE
        REFERENCES characters(id) ON DELETE CASCADE)""",
    "CREATE TABLE IF NOT EXISTS hosted_users (uid TEXT PRIMARY KEY)",
    """CREATE TABLE IF NOT EXISTS hosted_finalizations (
        owner_uid TEXT NOT NULL, draft_id TEXT NOT NULL, character_id TEXT NOT NULL,
        PRIMARY KEY(owner_uid, draft_id))""",
)

SHARED, ASSIGNED = "a" * 32, "b" * 32


def _old_database(path):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    for statement in (*_OLD_DDL, *SCHEMA):
        conn.execute(statement)
    conn.execute("INSERT INTO characters VALUES (?, 'uid-alice', 'hero', '{\"name\":\"Hero\"}', 3)", (SHARED,))
    conn.execute("INSERT INTO characters VALUES (?, 'uid-alice', 'sidekick', '{\"name\":\"Kick\"}', 7)", (ASSIGNED,))
    conn.execute("INSERT INTO public_shares VALUES ('tok', ?)", (SHARED,))
    conn.execute("INSERT INTO campaigns(id, name, referee_uid, status) VALUES ('camp', 'C', 'uid-gm', 'active')")
    conn.execute("INSERT INTO assignments(id, campaign_id, character_id) VALUES ('asg', 'camp', ?)", (ASSIGNED,))
    conn.execute("INSERT INTO hosted_finalizations VALUES ('uid-alice', 'draft-1', ?)", (ASSIGNED,))
    conn.commit()
    conn.close()


def _snapshot(path):
    conn = sqlite3.connect(path)
    try:
        return {
            "schema": conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY name").fetchall(),
            "characters": conn.execute("SELECT * FROM characters ORDER BY id").fetchall(),
            "assignments": conn.execute("SELECT * FROM assignments").fetchall(),
            "finalizations": conn.execute("SELECT * FROM hosted_finalizations").fetchall(),
        }
    finally:
        conn.close()


def test_migrates_old_shape(tmp_path):
    path = tmp_path / "aose.sqlite3"
    _old_database(path)

    Database(path)

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    columns = [row["name"] for row in conn.execute("PRAGMA table_info(characters)")]
    assert "slug" not in columns
    assert "shared" in columns
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "public_shares" not in tables
    rows = {row["id"]: dict(row) for row in conn.execute("SELECT * FROM characters")}
    assert rows[SHARED] == {"id": SHARED, "owner_uid": "uid-alice", "spec": '{"name":"Hero"}',
                            "revision": 3, "shared": 1}
    assert rows[ASSIGNED] == {"id": ASSIGNED, "owner_uid": "uid-alice", "spec": '{"name":"Kick"}',
                              "revision": 7, "shared": 0}
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    joined = conn.execute("""SELECT c.id FROM assignments a JOIN characters c
        ON c.id = a.character_id WHERE a.id = 'asg'""").fetchone()
    assert joined[0] == ASSIGNED
    assert conn.execute("SELECT character_id FROM hosted_finalizations").fetchone()[0] == ASSIGNED
    assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'characters_owner'").fetchone()
    conn.close()


def test_migrated_assignment_still_cascades(tmp_path):
    """The assignments FK must point at the new characters table."""
    path = tmp_path / "aose.sqlite3"
    _old_database(path)
    db = Database(path)
    with db.transaction() as conn:
        conn.execute("DELETE FROM characters WHERE id = ?", (ASSIGNED,))
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM assignments").fetchone()[0] == 0


def test_migration_idempotent(tmp_path):
    path = tmp_path / "aose.sqlite3"
    _old_database(path)
    Database(path)
    first = _snapshot(path)
    Database(path)
    assert _snapshot(path) == first


def test_fresh_database_has_shared_column_and_no_public_shares(tmp_path):
    db = Database(tmp_path / "aose.sqlite3")
    with db.connect() as conn:
        columns = [row["name"] for row in conn.execute("PRAGMA table_info(characters)")]
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "shared" in columns and "slug" not in columns
    assert "public_shares" not in tables


def test_migrate_on_an_already_migrated_db_keeps_shares(tmp_path):
    """A second opener that lost the race must not reset shared flags."""
    from aose.characters.database import _migrate_characters

    path = tmp_path / "aose.sqlite3"
    _old_database(path)
    Database(path)
    _migrate_characters(path)
    conn = sqlite3.connect(path)
    assert conn.execute("SELECT shared FROM characters WHERE id = ?", (SHARED,)).fetchone()[0] == 1
    conn.close()


def test_migration_rechecks_under_the_write_lock(tmp_path, monkeypatch):
    """If slug disappears between the unlocked check and BEGIN, do nothing."""
    import aose.characters.database as database

    path = tmp_path / "aose.sqlite3"
    _old_database(path)
    Database(path)
    before = _snapshot(path)
    real_connect = sqlite3.connect

    class StaleFirstCheck:
        """Report the old shape once (the pre-lock check), then defer to the DB."""
        def __init__(self, conn):
            self.conn, self.first = conn, True

        def execute(self, sql, *args):
            if self.first and sql.startswith("PRAGMA table_info"):
                self.first = False
                return [(0, "slug")]
            return self.conn.execute(sql, *args)

        def close(self):
            self.conn.close()

    monkeypatch.setattr(database.sqlite3, "connect",
                        lambda *a, **k: StaleFirstCheck(real_connect(*a, **k)))
    database._migrate_characters(path)
    monkeypatch.undo()
    assert _snapshot(path) == before
