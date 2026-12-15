"""Age and lifespan (PB p30).

Every character may carry an age (``CharacterSpec.age``), whatever the rules.
Under the Age and Lifespan optional rule (``RuleSet.age_lifespan``) a race with a
row in the table (``Race.age_lifespan``) rolls its starting age instead of the
player choosing it, and a lifespan is rolled too — by the player on the
Identity step (its own roll), or in secret when the character is finished under Strict Mode.
Races without a row never get either.

An immortal kindred (``AgeLifespan.lifespan`` of ``None``, a DW elf) rolls its
starting age and never a lifespan (``is_immortal``).

Reaching the lifespan has no mechanical effect here: the referee decides what
old age means. Under Strict Mode only the referee's campaign view shows it.
"""
from __future__ import annotations

from typing import Optional

from aose.engine.dice import roll, unrecorded
from aose.models import CharacterSpec, RuleSet
from aose.models.race import AgeLifespan, AgeRoll, Race


def age_table(race: Race, rules: RuleSet) -> Optional[AgeLifespan]:
    """The race's table row when the rule is on and the race is listed."""
    return race.age_lifespan if rules.age_lifespan else None


def is_immortal(race: Race, rules: RuleSet) -> bool:
    """Whether the rule is on for a listed race that has no lifespan: it
    rolls a starting age, and its lifespan counts as settled."""
    table = age_table(race, rules)
    return table is not None and table.lifespan is None


def _years(row: AgeRoll) -> int:
    return row.base + roll(row.dice) * row.times


def roll_starting_age(table: AgeLifespan) -> int:
    """Roll a starting age (the dice land in the open tray)."""
    return _years(table.starting)


def roll_lifespan(table: AgeLifespan, *, secret: bool = True) -> int | None:
    """Roll a lifespan, or None for an immortal kindred. ``secret`` (Strict
    Mode, or the referee's roll at creation) keeps the dice out of the tray,
    so the player never sees them land; the player's own roll on the Identity
    step is in the open."""
    if table.lifespan is None:
        return None
    if not secret:
        return _years(table.lifespan)
    with unrecorded():
        return _years(table.lifespan)


def lifespan_shown(spec: CharacterSpec, race: Race, *, strict: bool, reveal: bool) -> Optional[int]:
    """The lifespan this viewer may see, or None.

    Shown only while the rule is on for a listed race that has one rolled, and
    — in a Strict Mode campaign — only to the referee (``reveal``)."""
    if spec.lifespan is None or age_table(race, spec.ruleset) is None:
        return None
    if strict and not reveal:
        return None
    return spec.lifespan
