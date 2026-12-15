"""Spell dice, spell effects, conditions and active effects.

A spell's ``rolls`` are the dice its caster rolls (damage, healing, counts,
in-text durations); its ``effects`` are what it does to a subject's numbers
while it lasts. A ``Condition`` is a pack's catalogued state (stunned,
dazzled). Applying a spell effect, a condition or a custom one puts an
``ActiveEffect`` on the character: its resolved modifiers fold into
``magic.active_modifiers`` until it runs out (``rounds_left``) or is removed.
See ``aose/engine/effects.py``.
"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import ConfigDict, Field, field_validator, model_validator

from .modifier import GrantedModifier, Modifier
from .omit import OmitWhen

# NdX, NdX+K, or a plain number (Rage's 5 temporary hit points).
DICE_RE = re.compile(r"^(?:(\d*)d(\d+)([+-]\d+)?|(\d+))$")

TimeUnit = Literal["rounds", "turns", "hours", "days"]


class SpellRoll(OmitWhen):
    """One die roll a spell's text gives its caster (PB/DPB spell text)."""
    model_config = ConfigDict(extra="forbid")
    omit_when = {"per_levels": None, "count_by_level": None, "max_dice": None,
                 "bonus_per_level": 0, "unit": None, "note": "", "reversed": False}

    label: str
    kind: Literal["damage", "healing", "count", "duration"]
    dice: str
    # The die count is multiplied by caster level // per_levels (at least 1):
    # Fire Ball's "1d6 per level" is per_levels 1.
    per_levels: int | None = Field(None, ge=1)
    # Banded die count by caster level (greatest key <= level); wins over
    # per_levels.
    count_by_level: dict[int, int] | None = None
    max_dice: int | None = Field(None, ge=1)
    # Plus this many points per caster level (Shocking Grasp: 1d8 +1 per level).
    bonus_per_level: int = 0
    unit: TimeUnit | None = None        # duration kind only
    note: str = ""                      # "save versus spells for half"
    reversed: bool = False              # the reversed form's roll (Cause Light Wounds)

    @model_validator(mode="after")
    def _duration_unit(self):
        if self.kind == "duration" and self.unit is None:
            raise ValueError(f"duration roll {self.label!r} needs a unit")
        return self

    @field_validator("dice")
    @classmethod
    def _dice(cls, v: str) -> str:
        if not DICE_RE.match(v.replace(" ", "")):
            raise ValueError(f"bad dice {v!r} (want NdX, NdX+K or a number)")
        return v.replace(" ", "")


class SpellEffect(OmitWhen):
    """What a spell does to its subject's numbers while it lasts."""
    model_config = ConfigDict(extra="forbid")
    omit_when = {"name": None, "reversed": False, "modifiers": [], "bonus_hp": None,
                 "note": ""}

    name: str | None = None             # default: the spell's (reverse) name
    reversed: bool = False              # the reversed form's effect (Blight)
    modifiers: list[GrantedModifier] = Field(default_factory=list)
    bonus_hp: SpellRoll | None = None   # temporary hit points (Defy Death)
    note: str = ""                      # a line on what it does without numbers


class Condition(OmitWhen):
    """A catalogued condition (``data/<game>/conditions.yaml``)."""
    model_config = ConfigDict(extra="forbid")
    omit_when = {"page": "", "modifiers": [], "duration": None, "source": None}

    id: str
    name: str
    description: str = ""
    page: str = ""
    source: str | None = None
    modifiers: list[Modifier] = Field(default_factory=list)
    duration: str | None = None         # default, in the spell duration grammar


class ActiveEffect(OmitWhen):
    """A spell, condition or custom effect currently on a character."""
    model_config = ConfigDict(extra="forbid")
    omit_when = {"modifiers": [], "rounds_left": None, "note": "", "bonus_hp_left": 0}

    id: str
    name: str
    source: str                         # "spell:<id>" | "condition:<id>" | "custom"
    modifiers: list[Modifier] = Field(default_factory=list)
    rounds_left: int | None = None      # None: until removed
    note: str = ""
    bonus_hp_left: int = Field(0, ge=0)
