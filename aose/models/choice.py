import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, field_validator, model_validator

from .companion import CompanionGrant
from .modifier import GrantedModifier


# How often an innate ability's uses come back: a night's rest (day), a Level
# gained (level), by hand on the sheet (week, year), or never (ever: the
# ability is spent for good unless it is granted again).
Period = Literal["day", "week", "level", "year", "ever"]


class UsePeriod(BaseModel):
    """``uses`` per ``per`` (a fairy rune: once per Level, once per week)."""
    model_config = ConfigDict(extra="forbid")

    uses: PositiveInt = 1
    per: Period = "day"


class DailyUses(BaseModel):
    """A per-day usage limit on an innate ability (feature or chosen option).

    ``per_day`` is the flat number of uses; when ``scales_with_level`` is True the
    maximum equals the granting class's level instead (Mycelian fungal spores:
    once/day per level). Collected and tracked by ``aose/engine/innate.py``.
    """
    model_config = ConfigDict(extra="forbid")

    per_day: int = 1
    scales_with_level: bool = False
    # Level thresholds override the flat count (e.g. 1/day, 2/day at L5).
    per_day_by_level: dict[int, int] | None = None
    # Level bands (greatest key <= Level) of uses over a period other than the
    # day; a reached band wins over the per-day fields.
    period_by_level: dict[int, UsePeriod] | None = None


class FeatureState(BaseModel):
    """A switchable state a feature's grants depend on: drunk, mounted, in
    bright light. The sheet offers one on/off toggle per state id the
    character's reached features declare (``aose/engine/states.py``); no
    timers. While the state is on (its id in ``CharacterSpec.active_states``)
    the feature's ``granted_modifiers`` apply as authored, folding into the
    headline numbers; while off each is carried with ``condition=<id>``, a
    situational breakdown line. Several features may share one id (Light
    Sensitivity on every race and class that has it): one toggle drives all.

    ``bonus_hp`` maps a level band (greatest key <= the granting class level;
    the lowest band for a race feature) to dice rolled into a temporary pool
    when the state is switched on: lost first to damage, gone when it ends
    (Drunken Fighting). ``clears_on_rest``: a night's rest switches it off.
    """
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    bonus_hp: dict[int, str] = Field(default_factory=dict)
    clears_on_rest: bool = False

    @field_validator("bonus_hp")
    @classmethod
    def _dice(cls, v: dict[int, str]) -> dict[int, str]:
        bad = [d for d in v.values() if not re.fullmatch(r"\d+d\d+([+-]\d+)?", d)]
        if bad:
            raise ValueError(f"bonus_hp needs NdS dice, got {bad}")
        return v


class OptionParam(BaseModel):
    """A free player-chosen parameter attached to a ChoiceOption.

    ``kind="text"`` → a free-text value substituted into the option's modifier
    ``condition`` where it contains ``{param}`` (Slayer's enemy type).
    ``kind="weapon"`` → a base-weapon id written to
    ``CharacterSpec.weapon_specialisations`` (Weapon specialist).
    """
    model_config = ConfigDict(extra="forbid")

    kind: Literal["text", "weapon"]
    label: str


class OptionTier(BaseModel):
    """A later power of a chosen option, gained at a Level (a knack's Level 3
    and Level 5 abilities). Feature-shaped like the option itself, so every
    collector reading ``iter_reached`` handles it; it arrives right after its
    option, at the option's level and source, once ``gained_at_level`` is
    reached. Its ``id`` keys its own innate uses."""
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    text: str = ""
    gained_at_level: int = Field(default=1, ge=1)
    mechanical: dict[str, Any] | None = None
    granted_modifiers: list[GrantedModifier] = Field(default_factory=list)
    daily_uses: DailyUses | None = None
    # Of a magical nature (DPB p119), as its option is: a ``magical`` table
    # copies the flag onto each option's tiers too (a knack's talents).
    magical: bool = False
    spell_id: str | None = None
    # Bonded companions it lets the character keep (models/companion).
    companions: CompanionGrant | None = None


class ChoiceOption(BaseModel):
    """One selectable option in a ``FeatureChoice`` group. Deliberately
    feature-shaped (``mechanical`` + ``granted_modifiers`` + ``daily_uses``) so a
    chosen option reuses every existing feature-automation path. ``spell_id``
    references a real ``Spell`` for the sheet's feature-modal spell expander.
    """
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    text: str = ""
    # Number of outcomes this option occupies on a roll table.
    roll_weight: int = Field(default=1, ge=1)
    mechanical: dict[str, Any] | None = None
    granted_modifiers: list[GrantedModifier] = Field(default_factory=list)
    daily_uses: DailyUses | None = None
    spell_id: str | None = None
    excluded_when_rule: str | None = None
    param: OptionParam | None = None
    state: FeatureState | None = None
    # May be picked more than once ("may be chosen multiple times", DW p64's
    # Slayer and Weapon specialist). The n-th pick (n >= 2) keeps its text
    # param under ``choice_params["{id}#{n}"]``.
    repeatable: bool = False
    # Later powers of this option, each from its own Level.
    tiers: list[OptionTier] = Field(default_factory=list)
    # Of a magical nature (DPB p119: refused in disallowed armour). Options
    # copied from a ``magical`` table take it from the table.
    magical: bool = False
    # Bonded companions it lets the character keep (models/companion).
    companions: CompanionGrant | None = None


class FeatureChoice(BaseModel):
    """A "pick (or roll) N from this table" group on a Race/CharClass. Selection
    is *distinct* (no option appears twice) unless an option is ``repeatable``.
    """
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    text: str = ""
    pick: int = 1
    roll_dice: str | None = None     # e.g. "d8" / "d10" for the Roll button
    cosmetic: bool = False           # purely flavor (Fiendish Appearance)
    # The options, or ``options_from``: the id of a shared ``ChoiceTable``
    # whose options the loader copies in (so after loading ``options`` is
    # always filled). Groups sharing a table draw from it without repeats.
    options: list[ChoiceOption] = Field(default_factory=list)
    options_from: str | None = None
    requires_rule: str | None = None
    pick_by_level: dict[int, int] | None = None

    @model_validator(mode="after")
    def _has_options(self) -> "FeatureChoice":
        # Only "neither" is refused here: once the loader fills a shared
        # table's options both are set. A raw group holding both is refused
        # by the loader's fill step.
        if not self.options and self.options_from is None:
            raise ValueError(f"group {self.id!r} needs options or options_from")
        return self


class ChoiceTable(BaseModel):
    """An option table several kindreds and classes draw from without repeats
    (``data/<game>/choice_tables/<id>.yaml``, one table a file). A group names
    it with ``FeatureChoice.options_from``; the loader copies the options in,
    each taking ``option_uses`` as its ``daily_uses`` when it has none.
    """
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    page: str = ""
    option_uses: DailyUses | None = None
    # Every option is of a magical nature (glamours, runes; DPB p119).
    magical: bool = False
    options: list[ChoiceOption] = Field(min_length=1)
