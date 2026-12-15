"""Random retainer names from a pack's ``names.yaml`` (pure; ``GameData.names``).

A name is a start syllable plus an end, then a family name made the same way
when the race's table has family parts. Races with no table use ``default``."""
import random

from aose.data.loader import GameData


def _table(race_id: str | None, data: GameData) -> dict | None:
    tables = data.names or {}
    entry = tables.get(race_id or "") or tables.get("default")
    if entry and "like" in entry:
        entry = tables.get(entry["like"])
    return entry or None


def random_name(race_id: str | None, data: GameData,
                rng: random.Random | None = None) -> str:
    """A random name for a character of ``race_id``, or "" with no tables."""
    rng = rng or random.Random()
    table = _table(race_id, data)
    if table is None:
        return ""
    name = rng.choice(table["start"]) + rng.choice(table["end"])
    if table.get("family_start"):
        name += " " + rng.choice(table["family_start"]) + rng.choice(table["family_end"])
    return name
