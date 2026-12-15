from typing import Any, Callable, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, field_validator, model_validator

from .game import DEFAULT_CORE_SOURCE
from .source import CoreTagged
from .ability import Ability
from .ruleset import RuleSet
from .companion import CompanionGrant
from .modifier import GrantedModifier
from .choice import DailyUses, FeatureChoice, FeatureState
from .kit import KitSpec
from .skill import ClassSkills, SkillTable
from .stronghold import StrongholdGrant
from .turning import TurningTable


class ClassLevelData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    xp_required: int
    thac0: int
    # Input only: an attack-bonus row (Dolmenwood's "Attack +N") is stored as
    # ``thac0 = 19 - attack``, so the engine reads one number. Never dumped.
    attack: int | None = Field(default=None, exclude=True)
    saves: dict[str, int]
    # spell_level -> slot count; only set on spellcasting classes
    spell_slots: dict[int, int] | None = None
    # Number of "mental powers" known at this level (the mental caster type's
    # analogue of the magic-user's spell-book size). None for non-mental classes.
    powers_known: int | None = None
    # None: the normal spell list; a list restricts learning/memorising at
    # this class level. Scroll use remains governed by the full class list.
    allowed_spell_ids: list[str] | None = None

    @model_validator(mode="before")
    @classmethod
    def _attack_to_thac0(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("attack") is not None:
            if data.get("thac0") is not None:
                raise ValueError("a progression row gives attack or thac0, not both")
            data = {**data, "thac0": 19 - data["attack"]}
        return data


class XpBonusTier(BaseModel):
    """One prime-requisite experience-bonus tier.

    AOSE states a *per-class* rule for the +5%/+10% XP bonus, and multi-prime
    classes vary widely (one ≥13 vs both ≥13 vs a specific ability ≥16, …), so
    each class encodes its rule as data rather than deriving it from a single
    score.

    A tier is satisfied when *any* requirement set in ``any_of`` is fully met —
    i.e. every ability in that set is at or above its listed minimum. The
    character receives the highest ``bonus_pct`` among satisfied tiers; if none
    match there is no adjustment. The ``any_of`` list expresses OR across sets,
    AND within a set, which covers every stated pattern:

    - "one prime ≥13" → ``any_of: [{A: 13}, {B: 13}]``
    - "both ≥13"      → ``any_of: [{A: 13, B: 13}]``
    - "A ≥16 and B ≥13" (specific) → ``any_of: [{A: 16, B: 13}]``
    - "one ≥16, the other ≥13" (symmetric) →
      ``any_of: [{A: 16, B: 13}, {A: 13, B: 16}]``
    """

    model_config = ConfigDict(extra="forbid")

    bonus_pct: int
    any_of: list[dict[Ability, int]]


class HighLevelAdvancement(BaseModel):
    """The PB p93 High-Level Advancement row: additional XP and flat hit points
    for each level beyond 14th. Only classes the book's table lists carry one;
    any other class derives both (aose/engine/high_level.py)."""

    model_config = ConfigDict(extra="forbid")

    xp_per_level: int = Field(gt=0)
    hp_per_level: int = Field(ge=0)


def _is_rule_flag(name: str) -> bool:
    """Is ``name`` a ``RuleSet`` field holding an on/off flag?"""
    field = RuleSet.model_fields.get(name)
    return field is not None and field.annotation is bool


class GrantRollResult(BaseModel):
    """One row of a grant roll's table: totals up to ``max`` (the last row,
    with no ``max``, takes every higher total) give one more pick in the
    class's choice group ``group`` (None: nothing gained)."""
    model_config = ConfigDict(extra="forbid")

    max: int | None = None
    text: str = ""
    group: str | None = None


class GrantRoll(BaseModel):
    """A roll made at each Level gained from ``from_level`` (the enchanter's
    Rune Granted roll, DPB): ``dice`` plus the banded ``level_bonus`` (greatest
    key <= Level) plus a referee modifier (-2 to +2), read on ``results``."""
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    page: str = ""
    dice: str
    from_level: int = Field(default=2, ge=2)
    level_bonus: dict[int, int] = Field(default_factory=dict)
    results: list[GrantRollResult] = Field(min_length=1)


class ClassFeature(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    text: str
    gained_at_level: int = 1
    mechanical: dict[str, Any] | None = None
    granted_modifiers: list[GrantedModifier] = Field(default_factory=list)
    daily_uses: DailyUses | None = None
    spell_id: str | None = None
    # Extra copy for an optional rule that only changes what the ability says
    # (e.g. Increasing back-stab damage, PB p66): RuleSet flag -> markdown
    # appended to ``text`` while that rule applies. See ``text_under``.
    rule_text: dict[str, str] = Field(default_factory=dict)
    # Switchable state gating granted_modifiers (see FeatureState).
    state: FeatureState | None = None
    # Hidden while this RuleSet flag applies (e.g. CC1 d6 thief skills replace the percentile ones)
    excluded_when_rule: str | None = None
    # Of a magical nature (DPB p119: refused in disallowed armour).
    magical: bool = False
    # The class may build a stronghold from this feature's level (PB p123);
    # any price factor (a cleric in favour: half price). See models/stronghold.
    stronghold: StrongholdGrant | None = None
    # Bonded companions it lets the character keep (models/companion).
    companions: CompanionGrant | None = None

    @field_validator("rule_text")
    @classmethod
    def _rule_text_names_rules(cls, v: dict[str, str]) -> dict[str, str]:
        unknown = [r for r in v if not _is_rule_flag(r)]
        if unknown:
            raise ValueError(f"rule_text names unknown RuleSet flags: {unknown}")
        return v

    @field_validator("excluded_when_rule")
    @classmethod
    def _excluded_when_rule_names_a_flag(cls, v: str | None) -> str | None:
        if v is not None and not _is_rule_flag(v):
            raise ValueError(f"excluded_when_rule {v!r} is not a RuleSet flag")
        return v

    def text_under(self, applies: Callable[[str], bool]) -> str:
        """``text`` plus the ``rule_text`` of every rule ``applies`` says is on."""
        parts = [self.text] + [t for r, t in self.rule_text.items() if applies(r)]
        return "\n\n".join(parts)


AllowedList = Union[list[str], Literal["all"]]


class RetainerHiringRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_level: int                                     # hiring PC level this tier applies at
    allows: list[str] | Literal["any", "none"]         # class ids, or "any"/"none"


class StartingSpellBook(BaseModel):
    """One premade starting spell book: its name and the spells it holds."""
    model_config = ConfigDict(extra="forbid")

    name: str
    spell_ids: list[str] = Field(min_length=1)


class StartingSpellBooks(BaseModel):
    """A class's premade starting books (DPB p72: roll or choose one). The
    roll is 1d(number of books); ``language`` is the books' language id."""
    model_config = ConfigDict(extra="forbid")

    page: str = ""
    language: str
    books: list[StartingSpellBook] = Field(min_length=1)


class ResearchGrant(BaseModel):
    """The class can research new spells and rewrite lost books from
    ``from_level`` (GameProfile.research holds the time, cost and failure)."""
    model_config = ConfigDict(extra="forbid")

    from_level: PositiveInt = 1
    page: str = ""


class CharClass(CoreTagged):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    source: str = DEFAULT_CORE_SOURCE
    # Where the entry sits in its book ("PB p96"): the public view points
    # readers there in place of the book's text.
    page: str = ""
    # In the 1981 Basic/Expert game (data/<game>/bx_content.yaml; set by the loader).
    bx: bool = False
    prime_requisites: list[Ability]
    # Per-class prime-requisite XP-bonus rule (the +5%/+10% experience bonus).
    # Empty → fall back to the standard single-ability XP table on the lowest
    # prime score (correct for single-prime classes, and the only path that
    # carries the low-score XP penalty). Multi-prime classes MUST set this — the
    # single-ability table can't express "both ≥13". See aose/engine/leveling.py
    # and XpBonusTier above.
    xp_bonus_tiers: list[XpBonusTier] = Field(default_factory=list)
    ability_requirements: dict[Ability, int] = Field(default_factory=dict)
    max_level: int = 14
    hit_die: str
    # The optional higher AD&D-style Hit Die (PB p13), rolled instead of
    # `hit_die` while RuleSet.advanced_hit_dice is on. None: the class has none.
    advanced_hit_die: str | None = None
    # Name level: the last level at which this class rolls a Hit Die. Beyond it
    # the class gains a flat `hp_after_name_level` HP per level with NO CON
    # modifier (AOSE). 9 for almost every class; 8 for capped race-as-class
    # options whose max_level is also 8 (so the step never fires for them).
    name_level: int = 9
    hp_after_name_level: int = 0
    # High-level play (PB p93): the book's per-level XP/HP beyond 14th. None:
    # derived from the progression (see aose/engine/high_level.py).
    high_level: HighLevelAdvancement | None = None
    weapons_allowed: AllowedList
    # Catalogue weapon ids this class can't use whatever ``weapons_allowed``
    # says: a race-as-class's "cannot use longbows or two-handed swords" (PB
    # p72-86), whose weapon list is prose ("any appropriate to size") that
    # otherwise reads as any. Removed from every resolution of the list.
    weapons_barred: list[str] = Field(default_factory=list)
    # Weapons a class may use in combat ONLY when an optional rule is on.
    # Today this is the staff, gated by RuleSet.optional_staves (the AOSE
    # "Magic-Users/Illusionists and Staves" optional rules). Resolved through
    # the same path as weapons_allowed and unioned in by allowed_weapon_ids.
    optional_weapons_allowed: list[str] = Field(default_factory=list)
    # Weapon qualities that grant usage of every weapon bearing them.
    # Cleric/acolyte use [blunt] — "May be used by clerics".
    weapon_qualities_allowed: list[str] = Field(default_factory=list)
    # The blunt-only holy doctrine a demon lord cult replaces with its own
    # "cleric weapon restrictions" (DG p15: clerics only). See engine/cults.py.
    cult_weapon_restrictions: bool = False
    # False: refuses missile weapons on principle (the knight), even ones a
    # combat-category rule would grant (WeaponAllowance.allows).
    missile_weapons: bool = True
    armor_allowed: AllowedList
    shields_allowed: bool
    progression: dict[int, ClassLevelData] = Field(default_factory=dict)
    features: list[ClassFeature] = Field(default_factory=list)
    # "Pick/roll N at creation" groups (CC3). Chosen options live on
    # CharacterSpec.feature_choices and flow through aose/engine/features.py.
    feature_choices: list[FeatureChoice] = Field(default_factory=list)
    # Rolls made at each Level gained, each result adding a pick to one of
    # this class's choice groups (aose/engine/grant_rolls.py).
    grant_rolls: list[GrantRoll] = Field(default_factory=list)
    # Spell-list IDs this class casts from (e.g. ["magic_user"]). Empty = non-caster.
    # How-many-slots lives in progression[].spell_slots; this is which-pool.
    spell_lists: list[str] = Field(default_factory=list)
    # Earliest level granting access to caster-only magic items/scrolls.
    magic_item_min_level: int = Field(default=1, ge=1)
    # When set, this entry is a race-as-class option (e.g., classic OSE Dwarf).
    race_locked: str | None = None
    # Abilities this class forbids *lowering* during the ability-adjustment
    # step, layered on top of the {STR,INT,WIS} base set (forbid-only). Empty
    # = no extra restriction. Today: acrobat/assassin/thief forbid STR.
    non_reducible_abilities: list[Ability] = Field(default_factory=list)
    # Creation-time alignment restriction (typed; the descriptive `alignment`
    # feature text stays on `features` for the sheet). Empty = unrestricted
    # (any of the three). E.g. paladin=[law], ranger=[law, neutral].
    allowed_alignments: list[Literal["law", "neutral", "chaos"]] = Field(default_factory=list)
    retainer_hiring: list[RetainerHiringRule] = Field(default_factory=list)
    # The class's own starting-kit steps (data/<game>/quick_equipment.yaml's
    # {step: class} slot). None: the pack's per-class list or heuristic applies.
    kit: KitSpec | None = None

    # The class's skills (a table by level and/or expertise points); None: none.
    skills: ClassSkills | None = None
    # The class's printed skills table (percentile thief skills and the like,
    # PB p66); None: none.
    skill_table: SkillTable | None = None
    # The class's printed turning table (turning the undead, PB p50); None:
    # the class doesn't turn. See aose/engine/turning.py.
    turning: TurningTable | None = None
    # Premade starting spell books, one taken at creation instead of free
    # picks. None: the class picks its beginning spells freely.
    starting_spell_books: StartingSpellBooks | None = None
    # Spell research and rewriting lost books (magical research). None: the
    # class can't research. Needs spell_lists (the loader checks).
    research: ResearchGrant | None = None

    @field_validator("skills")
    @classmethod
    def _skill_rules_are_flags(cls, v: ClassSkills | None) -> ClassSkills | None:
        if v is not None:
            names = [v.requires_rule, v.expertise.requires_rule if v.expertise else None]
            for name in names:
                if name is not None and not _is_rule_flag(name):
                    raise ValueError(f"skills requires_rule {name!r} is not a RuleSet flag")
        return v

    @field_validator("skill_table")
    @classmethod
    def _skill_table_rule_is_a_flag(cls, v: SkillTable | None) -> SkillTable | None:
        if v is not None and v.excluded_when_rule is not None and not _is_rule_flag(v.excluded_when_rule):
            raise ValueError(f"skill_table excluded_when_rule {v.excluded_when_rule!r} is not a RuleSet flag")
        return v

    def rolled_hit_die(self, ruleset: RuleSet) -> str:
        """The Hit Die this class rolls under ``ruleset``: the Advanced one when
        the Advanced Hit Dice rule is on and the class has one (PB p13)."""
        if ruleset.advanced_hit_dice and self.advanced_hit_die:
            return self.advanced_hit_die
        return self.hit_die
