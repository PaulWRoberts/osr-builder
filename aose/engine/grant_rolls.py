"""Grant rolls: a roll a class makes at each Level gained (from its
``from_level``), whose result may add one pick to one of the class's choice
groups (the enchanter's Rune Granted roll). The totals live on
``CharacterSpec.grant_rolls`` (roll id -> {Level: total}); a result counts only
while the class has reached that Level, so energy drain takes it away.

Cycle-free: imports models, the loader and ``dice``. ``level_choices``
imports this module (``granted_picks`` feeds its talent capacities).
"""
from __future__ import annotations

import random
from typing import Optional

from aose.data.loader import GameData
from aose.engine.dice import dice_range
from aose.engine.dice import roll as roll_dice
from aose.models import CharacterSpec, GrantRoll, GrantRollResult

MODIFIER_RANGE = range(-2, 3)


class GrantRollError(ValueError):
    """Nothing to roll, an unknown roll, or a referee modifier out of range."""


def level_bonus(roll: GrantRoll, level: int) -> int:
    """The roll's bonus at ``level``: the greatest ``level_bonus`` key <= it, else 0."""
    bands = [n for n in roll.level_bonus if n <= level]
    return roll.level_bonus[max(bands)] if bands else 0


def total_range(roll: GrantRoll, level: int, modifier: Optional[int] = None) -> tuple[int, int]:
    """The least and greatest totals the roll can make at ``level``: its dice
    plus the Level bonus, with the referee's modifier at either end (or, when
    ``modifier`` is given, exactly that one)."""
    lo, hi = dice_range(roll.dice)
    bonus = level_bonus(roll, level)
    if modifier is not None:
        return lo + bonus + modifier, hi + bonus + modifier
    return lo + bonus + MODIFIER_RANGE[0], hi + bonus + MODIFIER_RANGE[-1]


def result_for(roll: GrantRoll, total: int) -> GrantRollResult:
    """The first row whose ``max`` >= ``total``, else the open last row."""
    for row in roll.results:
        if row.max is None or total <= row.max:
            return row
    return roll.results[-1]


def _rolls(spec: CharacterSpec, data: GameData):
    """(class id, class Level, roll) for each grant roll of the character's classes."""
    for entry in spec.classes:
        cls = data.classes.get(entry.class_id)
        if cls is None:
            continue
        for gr in cls.grant_rolls:
            yield entry.class_id, entry.level, gr


def pending(spec: CharacterSpec, data: GameData) -> list[tuple[str, GrantRoll, int]]:
    """(class id, roll, Level) for each Level from the roll's ``from_level`` to
    the class's Level not yet rolled, lowest Level first."""
    out = []
    for class_id, level, gr in _rolls(spec, data):
        made = spec.grant_rolls.get(gr.id, {})
        out += [(class_id, gr, lvl) for lvl in range(gr.from_level, level + 1) if lvl not in made]
    return sorted(out, key=lambda t: t[2])


def roll_grant(spec: CharacterSpec, data: GameData, roll_id: str,
               rng: Optional[random.Random] = None, modifier: int = 0) -> tuple[int, int]:
    """Roll the lowest pending Level of ``roll_id``: dice + level bonus + the
    referee's ``modifier`` (-2 to +2). Stores the total under that Level and
    returns (Level, total)."""
    if modifier not in MODIFIER_RANGE:
        raise GrantRollError("The referee modifier must be from -2 to +2.")
    due = next(((gr, lvl) for _c, gr, lvl in pending(spec, data) if gr.id == roll_id), None)
    if due is None:
        raise GrantRollError("Nothing to roll.")
    gr, lvl = due
    total = roll_dice(gr.dice, rng) + level_bonus(gr, lvl) + modifier
    spec.grant_rolls = {**spec.grant_rolls, gr.id: {**spec.grant_rolls.get(gr.id, {}), lvl: total}}
    return lvl, total


def granted_picks(spec: CharacterSpec, data: GameData, group_id: str) -> int:
    """Picks in ``group_id`` granted by stored rolls at Levels the class has reached."""
    count = 0
    for _class_id, level, gr in _rolls(spec, data):
        for lvl, total in spec.grant_rolls.get(gr.id, {}).items():
            if lvl <= level and result_for(gr, total).group == group_id:
                count += 1
    return count


def results(spec: CharacterSpec, data: GameData) -> list[tuple[GrantRoll, int, int, GrantRollResult]]:
    """(roll, Level, total, result) for each stored roll at a reached Level, by Level."""
    out = [(gr, lvl, total, result_for(gr, total))
           for _class_id, level, gr in _rolls(spec, data)
           for lvl, total in spec.grant_rolls.get(gr.id, {}).items() if lvl <= level]
    return sorted(out, key=lambda t: t[1])
