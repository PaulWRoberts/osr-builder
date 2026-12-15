"""Who may sign in, and to which game packs (the full-access list).

The list lives in SQLite (``access_grants``), so the admin script
(``python -m aose.admin``) and the app edit the same data and the nightly
backup carries it. It replaced ``whitelist.txt``, which is imported once (see
:func:`import_whitelist`) and then no longer read.

A grant names an email, a tier (``full`` today; ``public`` arrives with the
sanitized view), the game packs it covers (``*`` for every pack) and whether
the holder is an admin. Addresses in ``AOSE_ADMIN_EMAILS`` always count as
admins with every pack, so the owner can't lock themselves out.

Access is looked up on every request from the session's email and uid, never
cached in the cookie, so a grant or revoke takes effect on the user's next
page load. ``sign_ins`` pins each email to the first uid that used it: a later
sign-in by another account with the same (recycled) email is refused until an
admin confirms it (``access confirm``).
"""
from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path



def normalise_email(email: str) -> str:
    """Lowercase + strip (the same rule as ``aose.web.auth.identity``)."""
    return email.strip().lower()

log = logging.getLogger(__name__)

ALL_PACKS = "*"
TIERS = ("full", "public")
# The marker row :func:`import_whitelist` writes once it has read the file.
IMPORT_MARKER = "whitelist_import"


@dataclass(frozen=True)
class Access:
    """What one signed-in user may reach."""

    email: str
    tier: str
    packs: frozenset[str]
    is_admin: bool = False

    def covers(self, game_id: str) -> bool:
        return ALL_PACKS in self.packs or game_id in self.packs


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_access_schema(conn) -> None:
    """Create the access tables (idempotent; runs in the caller's transaction)."""
    conn.execute("""CREATE TABLE IF NOT EXISTS access_grants (
        email TEXT PRIMARY KEY,
        tier TEXT NOT NULL DEFAULT 'full',
        packs TEXT NOT NULL DEFAULT '*',
        is_admin INTEGER NOT NULL DEFAULT 0,
        granted_by TEXT NOT NULL DEFAULT '',
        granted_at TEXT NOT NULL DEFAULT '',
        note TEXT NOT NULL DEFAULT '')""")
    conn.execute("""CREATE TABLE IF NOT EXISTS access_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
        email TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '')""")
    conn.execute("""CREATE TABLE IF NOT EXISTS sign_ins (
        email TEXT PRIMARY KEY, uid TEXT NOT NULL,
        first_at TEXT NOT NULL, last_at TEXT NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS access_meta (
        key TEXT PRIMARY KEY, value TEXT NOT NULL)""")


def parse_packs(value: str) -> frozenset[str]:
    packs = frozenset(p.strip() for p in (value or "").split(",") if p.strip())
    return packs or frozenset()


def format_packs(packs) -> str:
    packs = set(packs)
    return ALL_PACKS if ALL_PACKS in packs else ",".join(sorted(packs))


def log_change(conn, actor: str, action: str, email: str, detail: str = "") -> None:
    conn.execute("INSERT INTO access_log(at, actor, action, email, detail) VALUES (?,?,?,?,?)",
                 (_now(), actor, action, email, detail))


def grant(conn, email: str, *, packs=(ALL_PACKS,), tier: str = "full", is_admin: bool = False,
          actor: str = "script", note: str = "") -> None:
    """Add or replace ``email``'s grant (in the caller's transaction)."""
    if tier not in TIERS:
        raise ValueError(f"unknown tier {tier!r} (expected one of {', '.join(TIERS)})")
    email = normalise_email(email)
    if not email or "@" not in email:
        raise ValueError(f"not an email address: {email!r}")
    packs_text = format_packs(packs)
    if not packs_text:
        raise ValueError("a grant needs at least one pack (or *)")
    conn.execute("""INSERT INTO access_grants(email, tier, packs, is_admin, granted_by, granted_at, note)
        VALUES (?,?,?,?,?,?,?)
        ON CONFLICT(email) DO UPDATE SET tier=excluded.tier, packs=excluded.packs,
            is_admin=excluded.is_admin, granted_by=excluded.granted_by,
            granted_at=excluded.granted_at, note=excluded.note""",
                 (email, tier, packs_text, int(is_admin), actor, _now(), note))
    log_change(conn, actor, "grant", email,
               f"tier={tier} packs={packs_text} admin={int(is_admin)}" + (f" note={note}" if note else ""))


def revoke(conn, email: str, *, actor: str = "script") -> bool:
    email = normalise_email(email)
    removed = conn.execute("DELETE FROM access_grants WHERE email = ?", (email,)).rowcount > 0
    if removed:
        log_change(conn, actor, "revoke", email)
    return removed


def confirm(conn, email: str, *, actor: str = "script") -> bool:
    """Forget the uid pinned to ``email``, so the next sign-in pins anew."""
    email = normalise_email(email)
    removed = conn.execute("DELETE FROM sign_ins WHERE email = ?", (email,)).rowcount > 0
    if removed:
        log_change(conn, actor, "confirm", email, "uid pin cleared")
    return removed


def _meta(conn, key: str):
    row = conn.execute("SELECT value FROM access_meta WHERE key = ?", (key,)).fetchone()
    return None if row is None else json.loads(row[0])


def import_whitelist(database, path: Path, packs, *, force: bool = False) -> dict | None:
    """Import ``whitelist.txt`` into ``access_grants``, once.

    Each address becomes a ``full`` grant for ``packs`` (the games the site
    offers at import time). A lone ``*`` line is never imported, since it would
    grant everyone; instead every known user's uid is kept so each of them is
    granted ``packs`` at their next sign-in or request (:func:`resolve_access`),
    and nobody already using the site is locked out.

    The marker row is written only once the file has been read, so a missing
    file imports nothing and is retried on the next start. ``force`` re-reads
    the file (adding its addresses; it never removes grants). Returns the
    marker written, or ``None`` when nothing ran.
    """
    path = Path(path)
    with database.transaction() as conn:
        ensure_access_schema(conn)
        if not force and _meta(conn, IMPORT_MARKER) is not None:
            return None
        if not path.is_file():
            log.warning("access import: %s not found; nothing imported (will retry next start)", path)
            return None
        wildcard = False
        imported = 0
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line == ALL_PACKS:
                wildcard = True
                continue
            email = normalise_email(line)
            exists = conn.execute("SELECT 1 FROM access_grants WHERE email = ?", (email,)).fetchone()
            if exists:
                continue
            try:
                grant(conn, email, packs=packs, actor="whitelist-import")
            except ValueError as exc:
                log.warning("access import: skipped %r: %s", line, exc)
                continue
            imported += 1
        marker = {"at": _now(), "imported": imported, "wildcard": wildcard,
                  "packs": format_packs(packs), "grandfather_uids": []}
        if wildcard:
            uids = [r[0] for r in conn.execute("SELECT uid FROM hosted_users ORDER BY uid")]
            marker["grandfather_uids"] = uids
            log.warning("access import: whitelist.txt held '*' (open sign-up), which is not "
                        "imported; %d existing users will be granted %s on their next visit. "
                        "List them with `python -m aose.admin access list`.",
                        len(uids), format_packs(packs))
        conn.execute("INSERT OR REPLACE INTO access_meta(key, value) VALUES (?, ?)",
                     (IMPORT_MARKER, json.dumps(marker)))
        log.info("access import: %d addresses imported from %s", imported, path)
        return marker


def _grant_access(row, admin: bool) -> Access:
    return Access(email=row["email"], tier=row["tier"], packs=parse_packs(row["packs"]),
                  is_admin=bool(row["is_admin"]) or admin)


def resolve_access(database, email: str, uid: str, *, admin_emails=frozenset(),
                   signing_in: bool = False, open_public: bool = False) -> Access | None:
    """``email``'s access for the account ``uid``, or ``None`` (not allowed in).

    Pins the email to its first uid (``sign_ins``), backfilling the pin for a
    session from before this table existed. Grandfathers a known user when the
    imported whitelist held ``*``. With ``signing_in`` it also records the
    sign-in time. A refusal writes nothing, so it is safe inside a transaction
    that the caller rolls back.

    ``open_public`` (``AOSE_PUBLIC_OPEN``): an email with no grant gets the
    public tier for every public pack instead of being refused. The uid pin
    still applies, so a recycled address can't take over an open account.
    """
    email = normalise_email(email or "")
    if not email or not uid:
        return None
    admin = email in admin_emails
    with database.connect() as conn:
        pin = conn.execute("SELECT uid FROM sign_ins WHERE email = ?", (email,)).fetchone()
        if pin is not None and pin["uid"] != uid:
            log.warning("access refused: %s is pinned to another account (uid %s, not %s); "
                        "confirm with `python -m aose.admin access confirm %s`",
                        email, pin["uid"], uid, email)
            return None
        row = conn.execute("SELECT * FROM access_grants WHERE email = ?", (email,)).fetchone()
        marker = _meta(conn, IMPORT_MARKER) if row is None and not admin else None
    grandfathered = (marker is not None and uid in marker.get("grandfather_uids", ()))
    opened = row is None and not admin and not grandfathered and open_public
    if row is None and not admin and not grandfathered and not opened:
        return None
    if pin is None or signing_in or grandfathered:
        try:
            with database.transaction() as conn:
                if row is None and grandfathered:
                    grant(conn, email, packs=parse_packs(marker["packs"]), actor="grandfather",
                          note="existing user while whitelist.txt held *")
                    row = conn.execute("SELECT * FROM access_grants WHERE email = ?", (email,)).fetchone()
                now = _now()
                conn.execute("""INSERT INTO sign_ins(email, uid, first_at, last_at) VALUES (?,?,?,?)
                    ON CONFLICT(email) DO UPDATE SET last_at = excluded.last_at""",
                             (email, uid, now, now))
        except sqlite3.OperationalError as exc:  # busy: the next request retries
            log.warning("access: could not record sign-in for %s: %s", email, exc)
    if opened:
        return Access(email=email, tier="public", packs=frozenset({ALL_PACKS}))
    if row is None:
        if not admin:  # grandfathering couldn't be written; let the next request retry
            return None
        return Access(email=email, tier="full", packs=frozenset({ALL_PACKS}), is_admin=True)
    if admin:
        return Access(email=email, tier="full", packs=frozenset({ALL_PACKS}), is_admin=True)
    return _grant_access(row, admin)


def list_grants(conn) -> list[dict]:
    rows = conn.execute("""SELECT g.*, s.uid AS uid, s.last_at AS last_sign_in
        FROM access_grants g LEFT JOIN sign_ins s ON s.email = g.email ORDER BY g.email""")
    return [dict(r) for r in rows]


def grandfather_pending(conn) -> list[str]:
    """Known uids the ``*`` import will still grant on their next visit."""
    marker = _meta(conn, IMPORT_MARKER) or {}
    pinned = {r[0] for r in conn.execute("SELECT uid FROM sign_ins")}
    return [u for u in marker.get("grandfather_uids", []) if u not in pinned]
