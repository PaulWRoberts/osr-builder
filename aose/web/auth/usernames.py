"""Hosted, site-wide usernames: chosen once at first sign-in, never changed.

Stored in the ``usernames`` table (created by ``Database``). Uniqueness is
case-insensitive (``COLLATE NOCASE``); the case the user typed is kept for
display. Campaign ``members`` / ``join_requests`` keep a denormalized copy in
their ``display_name`` column, rewritten here when the username is claimed.
"""
from __future__ import annotations

import re
import sqlite3

USERNAME_RE = re.compile(r"^[A-Za-z0-9_-]{3,24}$")

_FORMAT = "Usernames are 3–24 letters, numbers, _ or -."
_TAKEN = "That username is taken."
_ALREADY_SET = "Your username is already set."


class UsernameError(ValueError):
    """A refused claim; the message is shown to the user."""


class UsernameAlreadySet(UsernameError):
    """The uid already has its (permanent) username."""

    def __init__(self):
        super().__init__(_ALREADY_SET)


def username_for(database, uid: str) -> str | None:
    with database.connect() as conn:
        row = conn.execute("SELECT username FROM usernames WHERE uid = ?", (uid,)).fetchone()
    return row[0] if row else None


def session_username(request) -> str | None:
    """The signed-in user's username for the plaque; ``None`` when auth is
    off, signed out, or not chosen yet (only possible on ``/welcome``)."""
    from aose.web.auth.identity import safe_uid

    if getattr(request.app.state, "auth_config", None) is None:
        return None
    session = request.scope.get("session") or {}
    uid = session.get("uid")
    return username_for(request.app.state.database, safe_uid(uid)) if uid else None


def _has_table(conn, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                        (name,)).fetchone() is not None


def claim_username(database, uid: str, username: str) -> str:
    """Give ``uid`` its permanent ``username``; returns the stored spelling."""
    username = (username or "").strip()
    if not USERNAME_RE.fullmatch(username):
        raise UsernameError(_FORMAT)
    with database.transaction() as conn:
        if conn.execute("SELECT 1 FROM usernames WHERE uid = ?", (uid,)).fetchone():
            raise UsernameAlreadySet()
        try:
            conn.execute("INSERT INTO usernames(uid, username) VALUES (?, ?)", (uid, username))
        except sqlite3.IntegrityError as exc:
            # A racing claim for the same uid (e.g. a double submit) breaks the
            # uid key, not the username key: report it as already set.
            if conn.execute("SELECT 1 FROM usernames WHERE uid = ?", (uid,)).fetchone():
                raise UsernameAlreadySet() from exc
            raise UsernameError(_TAKEN) from exc
        for table in ("members", "join_requests"):
            if _has_table(conn, table):
                conn.execute(f"UPDATE {table} SET display_name = ? WHERE uid = ?", (username, uid))
    return username
