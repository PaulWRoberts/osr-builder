"""Turning the undead (PB p50 cleric, p62 paladin): the sheet's view of a
class's printed turning table. The roll is ``checks.turn_undead``.

The table is pack data (``ClassDef.turning``, ``aose/models/turning.py``);
nothing here names a class. A cell reads:
- a number: roll 2d6; at or over it the turning succeeds;
- ``T``: turned, no roll needed; ``D``: destroyed, no roll needed;
- ``–``: those undead can't be turned.
On a success the player rolls the table's ``affected`` dice (2d6) for the
Hit Dice turned or destroyed. At least one undead is always affected; the
referee spends the Hit Dice, lowest HD first (PB p50).

Limits on turning the undead (PB p135, ``RuleSet.limits_on_turning_undead``):
one attempt per encounter; each success allows one more attempt in the
following round, at a lower HD type, and the first failure ends them. The sheet keeps the
encounter's last attempt in ``CharacterSpec.turning`` (one per character,
so a cleric/paladin can't turn twice): after a success the column it was
against and those to its right stay open (two undead types can share a
column; the referee judges the types), after a failure none, and New
encounter clears it. A roll with the rule off clears it too. A roll for the referee alone records
``hidden``: the roller can't know how it went, so it closes the columns to
its left as a success would, and never reopens a failed encounter.
Turned undead are affected for 1 turn, then may return.
"""
from __future__ import annotations

from pydantic import BaseModel

from aose.data.loader import GameData
from aose.models import CharacterSpec
from aose.models.turning import TurningUse

from .sources import rule_applies

NO_CHANCE = "–"
LIMITS_RULE = "limits_on_turning_undead"


class TurningCell(BaseModel):
    id: str                # the column's id, the roll's key
    label: str             # the HD heading as printed: "2*", "7-9"
    note: str = ""         # the heading's footnote
    result: str            # "7", "T", "D" or "–"
    rollable: bool         # anything but "–"
    # Closed this encounter under Limits on turning the undead (a rollable
    # cell the limit stops); the reason in words.
    blocked: str = ""


class TurningView(BaseModel):
    class_id: str
    name: str              # "Turning the Undead"
    level: int             # the class's Level the row is for
    feature: str | None    # the explaining class feature's name, for its card
    affected: str          # "2d6"
    cells: list[TurningCell]
    # Limits on turning the undead in play, and this encounter's state in
    # words ("" while no attempt has been made); see the module docstring.
    limited: bool = False
    state: str = ""


def turning_views(spec: CharacterSpec, data: GameData) -> list[TurningView]:
    """One view per class of the character that turns the undead at its
    current Level (a paladin from 3rd)."""
    out: list[TurningView] = []
    for entry in spec.classes:
        cls = data.classes.get(entry.class_id)
        table = cls.turning if cls is not None else None
        if table is None:
            continue
        row = table.row(entry.level)
        if row is None:
            continue
        feature = next((f.name for f in cls.features if f.id == table.feature), None)
        limited = rule_applies(spec, LIMITS_RULE)
        use = spec.turning if limited else None
        cells = [TurningCell(id=col.id, label=col.label, note=col.note, result=cell,
                             rollable=cell != NO_CHANCE,
                             blocked=_blocked(table, use, col.id) if cell != NO_CHANCE else "")
                 for col, cell in zip(table.columns, row)]
        out.append(TurningView(class_id=cls.id, name=table.name, level=entry.level,
                               feature=feature, affected=table.affected, cells=cells,
                               limited=limited, state=_state(table, use)))
    return out


def _label(table, column_id: str) -> str:
    return next((c.label for c in table.columns if c.id == column_id), column_id)


def _blocked(table, use: TurningUse | None, column_id: str) -> str:
    """Why the limit closes ``column_id`` this encounter ("" while open)."""
    if use is None:
        return ""
    if use.outcome == "failed":
        return "A turning failed this encounter."
    ids = [c.id for c in table.columns]
    if column_id in ids and use.last in ids and ids.index(column_id) < ids.index(use.last):
        return f"Only undead of {_label(table, use.last)} HD or more may be turned next."
    return ""


def _state(table, use: TurningUse | None) -> str:
    if use is None:
        return ""
    label = _label(table, use.last)
    if use.outcome == "failed":
        return f"Turning {label} HD failed: no more attempts this encounter."
    if use.outcome == "hidden":
        return (f"Attempted {label} HD for the referee's eyes only: ask them whether "
                f"you may go on (another type of {label} HD or more).")
    return (f"Turned {label} HD: next round you may turn another undead type "
            f"of {label} HD or more.")


def check_allowed(spec: CharacterSpec, data: GameData, class_id: str, column_id: str) -> str:
    """Why the limit refuses this attempt now ("" when it may be made)."""
    cls = data.classes.get(class_id)
    if cls is None or cls.turning is None or not rule_applies(spec, LIMITS_RULE):
        return ""
    return _blocked(cls.turning, spec.turning, column_id)


def record_attempt(spec: CharacterSpec, class_id: str, column_id: str,
                   success: bool | None) -> TurningUse | None:
    """``spec.turning`` after an attempt on ``column_id`` (``success`` None:
    rolled for the referee alone). None while the limit is out of play, so
    a state left from before the rule went off doesn't come back with it.
    A hidden attempt never loosens the limit: after a failure it stays
    failed, and it closes the columns to its left like a success would."""
    if not rule_applies(spec, LIMITS_RULE):
        return None
    if success is None and spec.turning is not None and spec.turning.outcome == "failed":
        return spec.turning
    outcome = "hidden" if success is None else ("turned" if success else "failed")
    return TurningUse(class_id=class_id, last=column_id, outcome=outcome)
