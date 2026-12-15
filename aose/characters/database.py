"""Transactional storage for all hosted characters."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
import logging
import sqlite3
import uuid

from aose.data.games import Games
from aose.models.game import DEFAULT_GAME_ID
from .shape_migration import migrate_stored_shapes


_connections: ContextVar[dict[str, sqlite3.Connection]] = ContextVar("aose_connections", default={})
log = logging.getLogger(__name__)


class _Connection(sqlite3.Connection):
    """Post-commit filesystem cleanup never runs for a failed transaction."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.after_commit_callbacks = []

    def commit(self):
        super().commit()
        pending, self.after_commit_callbacks = self.after_commit_callbacks, []
        for callback in pending:
            try:
                callback()
            except Exception:
                # The database commit already succeeded. Keep its result and
                # let durable operation markers make cleanup safe to retry.
                log.exception("Post-commit cleanup failed")

    def rollback(self):
        super().rollback()
        self.after_commit_callbacks.clear()


_CHARACTERS_DDL = """CREATE TABLE IF NOT EXISTS {name} (
    id TEXT PRIMARY KEY, owner_uid TEXT NOT NULL,
    spec TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
    shared INTEGER NOT NULL DEFAULT 0 CHECK(shared IN (0,1)))"""


def _migrate_characters(path: Path) -> None:
    """Convert a pre-stable-id hosted DB (slug column + ``public_shares``) in place.

    Runs on its own connection before normal initialisation, and only when the
    old ``slug`` column is present, so it is a no-op on every later open. The
    table swap needs foreign keys off, and ``PRAGMA foreign_keys`` is ignored
    inside a transaction, so it is set before it. The connection is closed
    straight after, so there is nothing to switch back on.
    """
    conn = sqlite3.connect(path, timeout=5, isolation_level=None)
    try:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(characters)")}
        if "slug" not in columns:
            return
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN IMMEDIATE")
        try:
            # Re-check under the write lock: a concurrent opener may have
            # migrated already, and redoing it would reset every share to 0.
            if "slug" not in {row[1] for row in conn.execute("PRAGMA table_info(characters)")}:
                conn.execute("COMMIT")
                return
            has_shares = conn.execute("""SELECT 1 FROM sqlite_master
                WHERE type = 'table' AND name = 'public_shares'""").fetchone()
            shared = ("EXISTS(SELECT 1 FROM public_shares p WHERE p.character_id = c.id)"
                      if has_shares else "0")
            conn.execute("DROP TABLE IF EXISTS characters_new")
            conn.execute(_CHARACTERS_DDL.format(name="characters_new"))
            conn.execute(f"""INSERT INTO characters_new(id, owner_uid, spec, revision, shared)
                SELECT c.id, c.owner_uid, c.spec, c.revision, {shared} FROM characters c""")
            conn.execute("DROP TABLE IF EXISTS public_shares")
            conn.execute("DROP TABLE characters")
            conn.execute("ALTER TABLE characters_new RENAME TO characters")
            conn.execute("CREATE INDEX IF NOT EXISTS characters_owner ON characters(owner_uid)")
            problems = conn.execute("PRAGMA foreign_key_check").fetchall()
            if problems:
                raise RuntimeError(f"Character migration would break foreign keys: {problems!r}")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
        log.info("Migrated hosted characters table to stable ids at %s", path)
    finally:
        conn.close()


def _migrate_retainer_offers(path: Path) -> None:
    """The retainer offers table's share CHECK, rebuilt once for every
    game's shares (``aose.campaigns.repository.migrate_retainer_offers``)."""
    from aose.campaigns.repository import migrate_retainer_offers
    migrate_retainer_offers(path)


def _migrate_seeded_games(conn) -> None:
    """``seeded_games``: the games whose example characters each hosted user
    has been given (aose.web.auth.workspace.seed_user_workspace).

    A user with a ``hosted_users`` row but no ``seeded_games`` row was seeded
    by a build from before per-game seeding, which seeded OSE's examples, so
    the backfill records OSE for them. It runs on every start, in the caller's
    transaction, and is idempotent; it also catches users an older build adds
    while it still shares the database (that build ignores this table). A user
    seeded per game always has at least one row, so is never backfilled.
    """
    conn.execute("""CREATE TABLE IF NOT EXISTS seeded_games (
        uid TEXT NOT NULL, game TEXT NOT NULL, PRIMARY KEY(uid, game))""")
    conn.execute("""INSERT OR IGNORE INTO seeded_games(uid, game)
        SELECT h.uid, ? FROM hosted_users h
        WHERE NOT EXISTS (SELECT 1 FROM seeded_games s WHERE s.uid = h.uid)""",
                 (DEFAULT_GAME_ID,))


class Database:
    def __init__(self, path: Path, users_root: Path | None = None):
        """Open (creating if needed) the hosted DB and migrate stored shapes.

        ``users_root`` holds the per-user workspaces whose drafts the shape
        migration upgrades; it defaults to ``users/`` beside the DB file (the
        state root).
        """
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._key = str(self.path.resolve())
        _migrate_characters(self.path)
        with self.transaction() as conn:
            conn.execute(_CHARACTERS_DDL.format(name="characters"))
            conn.execute("CREATE INDEX IF NOT EXISTS characters_owner ON characters(owner_uid)")
            conn.execute("CREATE TABLE IF NOT EXISTS hosted_users (uid TEXT PRIMARY KEY)")
            # Site-wide usernames (aose.web.auth.usernames): insert-only.
            conn.execute("""CREATE TABLE IF NOT EXISTS usernames (
                uid TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS hosted_finalizations (
                owner_uid TEXT NOT NULL, draft_id TEXT NOT NULL, character_id TEXT NOT NULL,
                PRIMARY KEY(owner_uid, draft_id))""")
            _migrate_seeded_games(conn)
            # The full-access list (aose.characters.access): additive tables.
            from aose.characters.access import ensure_access_schema
            ensure_access_schema(conn)
            # Pre-2026 rulesets/specs (and Strict Mode's move to the campaign),
            # in this same transaction. A no-op once migrated.
            migrate_stored_shapes(conn, self.path.parent, users_root=users_root)
            from aose.campaigns.repository import add_campaign_columns
            add_campaign_columns(conn)
        # After the pay columns exist: its own connection, its own lock.
        _migrate_retainer_offers(self.path)

    @contextmanager
    def connect(self):
        """Reuse the current request's connection, otherwise open a short read."""
        current = _connections.get().get(self._key)
        if current is not None:
            yield current
            return
        conn = sqlite3.connect(self.path, timeout=5, isolation_level=None,
                               check_same_thread=False, factory=_Connection)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        token = _connections.set({**_connections.get(), self._key: conn})
        try:
            yield conn
        finally:
            _connections.reset(token)
            conn.close()

    @contextmanager
    def transaction(self):
        """Lock before reading; nested callers share the transaction safely."""
        with self.connect() as conn:
            nested = conn.in_transaction
            callback_count = len(conn.after_commit_callbacks)
            savepoint = "nested_" + uuid.uuid4().hex
            conn.execute(f"SAVEPOINT {savepoint}" if nested else "BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                if nested:
                    conn.execute(f"ROLLBACK TO {savepoint}")
                    conn.execute(f"RELEASE {savepoint}")
                    del conn.after_commit_callbacks[callback_count:]
                else:
                    conn.rollback()
                raise
            else:
                if nested:
                    conn.execute(f"RELEASE {savepoint}")
                else:
                    conn.commit()

    def after_commit(self, callback):
        """Queue cleanup on the active connection; nested rollback cancels it."""
        conn = _connections.get().get(self._key)
        if conn is None or not conn.in_transaction:
            raise RuntimeError("after_commit requires an active transaction")
        conn.after_commit_callbacks.append(callback)


@dataclass(frozen=True)
class HostedCharacters:
    database: Database
    uid: str
    games: Games | None = field(default=None, compare=False, repr=False)
    loaded_revisions: dict[str, int] = field(default_factory=dict, compare=False, repr=False)
    loaded_identities: dict[str, str] = field(default_factory=dict, compare=False, repr=False)

    def row(self, character_id: str, *, identity: str | None = None):
        """Return fresh identity/revision metadata for one of this owner's characters."""
        with self.database.connect() as conn:
            row = conn.execute("SELECT * FROM characters WHERE owner_uid = ? AND id = ?",
                               (self.uid, character_id)).fetchone()
        if row is None or (identity is not None and row["id"] != identity):
            raise FileNotFoundError(f"Character '{character_id}' not found")
        return row

    def revision(self, character_id: str) -> int:
        return self.row(character_id)["revision"]
