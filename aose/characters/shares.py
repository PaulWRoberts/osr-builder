"""Read-only sharing: a per-character flag on the hosted ``characters`` row.

A shared character is readable by anyone at its one address,
``/character/<id>``. There is no separate token: the id is already an
unguessable uuid4, and turning sharing off and on again keeps the same URL.

Share state deliberately lives outside :class:`CharacterSpec`, so a
character's exported JSON never says whether it is public.
"""

from __future__ import annotations

from aose.characters.database import Database
from aose.models.character import CharacterSpec


def set_shared(database: Database, uid: str, character_id: str, shared: bool) -> None:
    """Turn sharing on or off for one of ``uid``'s characters.

    Owner-scoped: raises ``FileNotFoundError`` if ``character_id`` is not
    ``uid``'s, so one user can never flip another's switch.
    """
    with database.transaction() as conn:
        cursor = conn.execute(
            "UPDATE characters SET shared = ? WHERE owner_uid = ? AND id = ?",
            (1 if shared else 0, uid, character_id),
        )
        if cursor.rowcount == 0:
            raise FileNotFoundError(f"Character '{character_id}' not found")


def is_shared(database: Database, uid: str, character_id: str) -> bool:
    """Whether ``uid``'s character is shared (``False`` for anyone else's)."""
    with database.connect() as conn:
        row = conn.execute(
            "SELECT shared FROM characters WHERE owner_uid = ? AND id = ?",
            (uid, character_id),
        ).fetchone()
    return bool(row and row[0])


def shared_character_ids(database: Database, uid: str) -> frozenset[str]:
    """Every one of ``uid``'s characters that is shared, in one query."""
    with database.connect() as conn:
        return frozenset(row[0] for row in conn.execute(
            "SELECT id FROM characters WHERE owner_uid = ? AND shared = 1", (uid,)))


def owner_uid(database: Database, character_id: str) -> str | None:
    """The owning uid of a character, by id (read-only; for identity display)."""
    with database.connect() as conn:
        row = conn.execute("SELECT owner_uid FROM characters WHERE id = ?", (character_id,)).fetchone()
    return row[0] if row else None


def load_shared(database: Database, character_id: str) -> CharacterSpec | None:
    """The spec of a shared character, or ``None`` if unknown or unshared.

    Reads the spec column only: the caller learns nothing about the owner.
    """
    with database.connect() as conn:
        row = conn.execute(
            "SELECT spec FROM characters WHERE id = ? AND shared = 1", (character_id,)
        ).fetchone()
    return CharacterSpec.model_validate_json(row[0]) if row else None
