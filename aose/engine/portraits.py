"""Which portrait a character shows, and what the picker offers.

Pure: reads a pack's portrait library (``GameData.portraits``, in manifest
order). A character stores a portrait id or nothing; nothing means its race's
default, the race's first portrait. A stored id the pack no longer has falls
back to the default too.
"""
from __future__ import annotations

from aose.models import CharacterSpec, Portrait


def race_portraits(data, race_id: str) -> list[Portrait]:
    """The race's portraits, in manifest order."""
    return [p for p in data.portraits.values() if race_id in p.races]


def default_portrait(data, race_id: str) -> Portrait | None:
    """The race's first portrait; ``None`` for a race with none."""
    own = race_portraits(data, race_id)
    return own[0] if own else None


def chosen_portrait(data, race_id: str, portrait_id: str | None) -> Portrait | None:
    """The portrait ``portrait_id`` names, else the race's default."""
    if portrait_id and portrait_id in data.portraits:
        return data.portraits[portrait_id]
    return default_portrait(data, race_id)


def character_portrait(spec: CharacterSpec, data) -> Portrait | None:
    return chosen_portrait(data, spec.race_id, spec.portrait)


def portrait_choices(data, race_id: str) -> list[tuple[Portrait, bool]]:
    """Every portrait, the race's own first (``True``), then the rest of the
    library in manifest order (``False``)."""
    own = race_portraits(data, race_id)
    mine = {p.id for p in own}
    return [(p, True) for p in own] + [(p, False) for p in data.portraits.values()
                                       if p.id not in mine]
