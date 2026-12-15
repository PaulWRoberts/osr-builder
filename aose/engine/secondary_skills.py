"""Secondary-skill rolling (AOSE optional rule).

Cycle-free: imports ``random``, the leaf ``dice`` module (so a percentile
table's d100 lands in the dice tray) and the ``SecondarySkillEntry`` model.
A table is a list of weighted entries; exactly one may be ``roll_twice``.

The wizard rolls a press at a time with :func:`roll_step` /
:func:`resolved`: a "roll for two skills" result asks the player to roll twice
more, and a further roll-twice or a repeat trade is shown and rolled again.

A kindred's background table (``Race.backgrounds``) runs on the same engine:
:func:`table_for` picks the table a character rolls on.
"""
import random as _random
from typing import NamedTuple

from aose.engine.dice import roll_die
from aose.models import Race, RuleSet, SecondarySkillEntry


class SkillTable(NamedTuple):
    """The table a character's secondary skill comes from. ``optional``: the
    character may finish creation without one (a kindred background)."""
    entries: list[SecondarySkillEntry]
    die: int
    label: str
    optional: bool


def table_for(race: Race | None, data, ruleset: RuleSet) -> SkillTable | None:
    """The race's background table when it has one; else the pack's d100
    Secondary Skills table while that rule is on; else None. A kindred-class
    character passes the race its class is locked to."""
    if race is not None and race.backgrounds is not None:
        bg = race.backgrounds
        return SkillTable(bg.entries, bg.die, bg.label, True)
    if ruleset.secondary_skills:
        return SkillTable(data.secondary_skills, 100, "Secondary skill", False)
    return None


class SecondarySkillError(Exception):
    """Raised when a table cannot satisfy a roll (empty, or a roll-twice with
    fewer than two real trades to draw from)."""


def selectable_names(entries: list[SecondarySkillEntry]) -> list[str]:
    """Trade names a player may hand-pick — excludes the roll-twice entry."""
    return [e.name for e in entries if not e.roll_twice]


def _weighted_pick(
    entries: list[SecondarySkillEntry], rng: _random.Random
) -> SecondarySkillEntry:
    total = sum(e.weight for e in entries)
    return entry_for(entries, roll_die(total, rng))


def entry_for(
    entries: list[SecondarySkillEntry], value: int
) -> SecondarySkillEntry:
    """The table row a roll of ``value`` (1..sum of weights) lands on."""
    upto = 0
    for e in entries:
        upto += e.weight
        if value <= upto:
            return e
    return entries[-1]  # unreachable with positive integer weights


def roll_step(
    entries: list[SecondarySkillEntry],
    history: list[dict],
    rng: _random.Random | None = None,
) -> dict:
    """One press of the skill roll, given the earlier presses ``history``.
    Returns ``{"value", "name", "status"}``: ``kept`` (a trade the character
    has), ``roll_twice`` (the first roll said "roll for two skills") or
    ``reroll`` (a later roll-twice or a repeat trade, to be rolled again).
    Raises ``SecondarySkillError`` on an empty table, a roll-twice that cannot
    draw two distinct trades, or a press after the skill is settled. The
    press rolls 1d(sum of the weights): a kindred table's weights fill its
    die (the ``BackgroundTable`` validator checks it)."""
    _rng = rng or _random.Random()
    if not entries:
        raise SecondarySkillError("No secondary skills configured.")
    if resolved(history) is not None:
        raise SecondarySkillError("The secondary skill is already rolled.")
    total = sum(e.weight for e in entries)
    value = roll_die(total, _rng)
    e = entry_for(entries, value)
    if not history:
        if e.roll_twice and len(selectable_names(entries)) < 2:
            raise SecondarySkillError(
                "Roll-for-two needs at least two real trades in the table."
            )
        status = "roll_twice" if e.roll_twice else "kept"
    else:
        kept = {h["name"] for h in history if h["status"] == "kept"}
        status = "reroll" if e.roll_twice or e.name in kept else "kept"
    return {"value": value, "name": e.name, "status": status}


def resolved(history: list[dict]) -> list[str] | None:
    """The trades a press history settles on, or None while rolls remain."""
    if not history:
        return None
    if history[0]["status"] == "kept":
        return [history[0]["name"]]
    kept = [h["name"] for h in history[1:] if h["status"] == "kept"]
    return kept if len(kept) >= 2 else None


def roll(
    entries: list[SecondarySkillEntry],
    rng: _random.Random | None = None,
) -> list[str]:
    """Weighted pick over the table.  A normal pick returns ``[trade]``; the
    roll-twice outcome expands to two distinct real trades (never nesting).
    Raises ``SecondarySkillError`` on an empty table or a roll-twice that cannot
    draw two distinct trades."""
    _rng = rng or _random.Random()
    if not entries:
        raise SecondarySkillError("No secondary skills configured.")
    picked = _weighted_pick(entries, _rng)
    if not picked.roll_twice:
        return [picked.name]
    if len(selectable_names(entries)) < 2:
        raise SecondarySkillError(
            "Roll-for-two needs at least two real trades in the table."
        )
    chosen: list[str] = []
    while len(chosen) < 2:
        e = _weighted_pick(entries, _rng)
        if e.roll_twice or e.name in chosen:
            continue
        chosen.append(e.name)
    return chosen


def label_for(spec, data) -> str:
    """What the sheet calls the character's secondary skills: its table's
    label (a kindred's "Background") while it holds one, else "Secondary skill"."""
    table = table_for(data.races.get(spec.race_id), data, spec.ruleset)
    return table.label if spec.secondary_skills and table is not None else "Secondary skill"
