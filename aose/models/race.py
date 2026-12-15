from typing import Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator
from typing import Annotated

from .game import DEFAULT_CORE_SOURCE
from .source import CoreTagged
from .ability import Ability
from .companion import CompanionGrant
from .modifier import GrantedModifier
from .choice import DailyUses, FeatureChoice, FeatureState
from .kit import KitSpec
from .secondary_skill import SecondarySkillEntry


class RaceFeature(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    text: str
    mechanical: dict[str, Any] | None = None
    granted_modifiers: list[GrantedModifier] = Field(default_factory=list)
    daily_uses: DailyUses | None = None
    spell_id: str | None = None
    # Switchable state gating granted_modifiers (see FeatureState).
    state: FeatureState | None = None
    # The character Level (highest class level) the feature applies from:
    # a breggle's gaze from Level 4 (DW p33). Every OSE race feature: 1.
    gained_at_level: int = Field(default=1, ge=1)
    # Of a magical nature (DPB p119: refused in disallowed armour).
    magical: bool = False
    # Bonded companions it lets the character keep (models/companion).
    companions: CompanionGrant | None = None
    # False for a note that only matters while making the character (height
    # and weight, choosing a class, starting equipment): the wizard's race card
    # shows it, the sheet's Special Abilities leaves it out.
    sheet: bool = True


class AgeRoll(BaseModel):
    """``base + dice × times`` years, e.g. ``15 + 1d4`` or ``200 + 5d8 × 10``
    (DW p48); ``times`` multiplies the dice only."""
    model_config = ConfigDict(extra="forbid")

    base: int
    dice: str
    times: int = Field(default=1, ge=1)

    def __str__(self) -> str:
        dice = f"{self.dice} × {self.times}" if self.times > 1 else self.dice
        return f"{self.base} + {dice}" if self.base else dice


class AgeLifespan(BaseModel):
    """A race's row of the Age and Lifespan table (PB p30). ``lifespan`` of
    ``None`` is an immortal kindred (a DW elf or grimalkin): no lifespan is
    ever rolled."""
    model_config = ConfigDict(extra="forbid")

    starting: AgeRoll
    lifespan: AgeRoll | None


class BackgroundTable(BaseModel):
    """A kindred's background table (DPB p19: optional, rolled or chosen; each
    kindred's own d20, the human's d100). It runs on the secondary-skills
    engine: every face is one entry's ``weight``, so the weights fill the die,
    and no row says "roll twice"."""
    model_config = ConfigDict(extra="forbid")

    page: str
    die: Literal[20, 100]
    label: str = "Background"
    entries: list[SecondarySkillEntry]

    @model_validator(mode="after")
    def _fills_the_die(self) -> "BackgroundTable":
        total = sum(e.weight for e in self.entries)
        if total != self.die:
            raise ValueError(f"background weights must sum to {self.die} (got {total})")
        if any(e.roll_twice for e in self.entries):
            raise ValueError("a background table has no roll_twice entry")
        if len({e.name for e in self.entries}) != len(self.entries):
            raise ValueError("background names must be unique")
        return self


class Race(CoreTagged):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    source: str = DEFAULT_CORE_SOURCE
    # Where the entry sits in its book ("PB p96"): the public view points
    # readers there in place of the book's text.
    page: str = ""
    # The race of a character whose class sets none: a non-race-locked class
    # under race-as-class, or a retainer hired without a race pick. Exactly
    # one race carries it (GameData.default_race_id).
    default: bool = False
    # In the 1981 Basic/Expert game (data/<game>/bx_content.yaml; set by the loader).
    bx: bool = False
    ability_requirements: dict[Ability, int] = Field(default_factory=dict)
    ability_maxima: dict[Ability, int] = Field(default_factory=dict)
    ability_minima: dict[Ability, int] = Field(default_factory=dict)
    ability_modifiers: dict[Ability, int] = Field(default_factory=dict)
    # Applied on top of ability_modifiers only when the human_racial_abilities
    # optional rule is active (today: Human +1 CHA / +1 CON). Empty otherwise.
    optional_ability_modifiers: dict[Ability, int] = Field(default_factory=dict)
    infravision: int = 0
    base_movement: int = 120
    # Size and creature type (DW p16): display data. None: the game doesn't
    # say (OSE).
    size: Literal["small", "medium", "large"] | None = None
    creature_type: str | None = None
    languages: list[str] = Field(default_factory=list)
    # Languages this race can never learn (DW p27: fairies and demi-fey can't
    # learn Liturgic). Never offered as an additional language, and refused.
    barred_languages: list[str] = Field(default_factory=list)
    # Empty allowed_classes means "any class allowed" (the Human case).
    # Listed entries restrict to only those classes.
    allowed_classes: list[str] = Field(default_factory=list)
    # Per-class level caps. Missing entry = no cap.
    class_level_caps: dict[str, int] = Field(default_factory=dict)
    features: list[RaceFeature] = Field(default_factory=list)
    feature_choices: list[FeatureChoice] = Field(default_factory=list)
    # Age and lifespan optional rule (PB p30). None: the race is not in the
    # table, so it never rolls an age or a lifespan.
    age_lifespan: AgeLifespan | None = None
    # The race's own starting-kit steps (the pack's {step: race} slot).
    kit: KitSpec | None = None
    # Items this kindred gets in place of others from any starting kit, item
    # id to item id (DW p49: a mossling's rolled chainmail becomes bark
    # armour, plate mail pinecone armour). Applied after a grant's by_size.
    # A list names alternatives: the first the character's class can wear or
    # wield wins, else the first (Ruling A65: a mossling knight, who scorns
    # Light armour, gets pinecone armour for chainmail). One id is a list of one.
    kit_swaps: dict[str, Annotated[list[str], BeforeValidator(
        lambda v: [v] if isinstance(v, str) else v)]] = Field(default_factory=dict)
    # The kindred's background table (DPB p34 and on), rolled or chosen at
    # creation on the secondary-skills engine. None: the race has none (OSE).
    backgrounds: BackgroundTable | None = None
