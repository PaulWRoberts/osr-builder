"""The per-game profile: labels and tables that differ between game packs.

Every field defaults to OSE's value, so bare fixture folders and ``GameData()``
still work. Imports only ``Ability`` (no cycle with ``ruleset``).
"""
from fractions import Fraction
from math import lcm
from typing import Any, Literal

from pydantic import (BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt,
                      field_validator, model_validator)

from .ability import Ability
from .skill import SkillRules

GameId = Literal["ose", "dolmenwood"]
# The game a ruleset without one belongs to. A ruleset omits it from its dump
# when it is this one, so an OSE ruleset is stored exactly as it was before games.
DEFAULT_GAME_ID: GameId = "ose"
# The core source of a bare data folder (no ``game.yaml``) and the source a
# hand-built content object defaults to. A real pack names its own in
# ``game.yaml``; the loader stamps it on whatever omits ``source``.
DEFAULT_CORE_SOURCE = "ose_core"
SaveKey = Literal["death", "wands", "paralysis", "breath", "spells"]
DenomId = Literal["pp", "gp", "ep", "sp", "cp"]
# An armour's weight class (CC2 p29); lives here because item.py imports game.py.
WeightClass = Literal["light", "medium", "heavy"]
# How a game reads INT for reading and writing (OSE PB p21, DW p23).
LiteracyTier = Literal["illiterate", "basic", "literate"]
# A retainer's share of treasure (OSE PB p116: half or full; DPB p135: a
# quarter to full). The pack's ``retainer_terms.shares`` lists those offered.
ShareId = Literal["none", "quarter", "third", "half", "two_thirds", "full"]
SHARE_FRACTION: dict[str, Fraction] = {
    "none": Fraction(0), "quarter": Fraction(1, 4), "third": Fraction(1, 3),
    "half": Fraction(1, 2), "two_thirds": Fraction(2, 3), "full": Fraction(1)}
SHARE_LABEL: dict[str, str] = {
    "none": "no share", "quarter": "quarter share", "third": "third share",
    "half": "half share", "two_thirds": "two-thirds share", "full": "full share"}


class Terms(BaseModel):
    model_config = ConfigDict(extra="forbid")
    race: str = "Race"
    races: str = "Races"
    # "a race" / "a kindred": the race term with its article, for running copy.
    a_race: str = "a race"
    # How the demihuman-method step names non-human characters and the class
    # that is both race and class (OSE PB p13, p18).
    demihumans: str = "Demihumans"
    race_class: str = "Demihuman class"
    race_class_summary: str = "An archetypal demihuman class such as dwarf or elf."
    prime_requisite: str = "Prime requisite"
    # The compact prime-requisite label (column heads, chips).
    prime_short: str = "Prime"
    # What the sheet calls the XP adjustment ("+10% prime req." / "+10% XP").
    xp_adjustment: str = "prime req."
    movement: str = "Movement"
    equipped: str = "Equipped"
    packed: str = "Packed"
    slot: str = "item"
    slots: str = "items"
    # Learning and studying spells (magical research). OSE's wording by default.
    learn_spell: str = "Learn a spell"
    learn_spell_action: str = "Add to spell book"
    learn_spell_hint: str = ""
    study_spell: str = "Copy"
    study_failed: str = "copy failed"
    study_spell_hint: str = ""
    # What a spell's level is called ("level"; Dolmenwood "Rank", DPB p78).
    # "level" reads as OSE's ordinal circles ("1st circle"); any other word
    # labels a level as "<Word> N" ("Rank 1").
    spell_level: str = "level"
    # The two kinds of magic by caster type (Dolmenwood's holy magic, DPB p100).
    caster_types: dict[str, str] = Field(
        default_factory=lambda: {"arcane": "Arcane", "divine": "Divine"})


class SaveLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: SaveKey
    label: str
    short: str


class MagicResistance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = "Wisdom"
    unconditional: list[SaveKey] = Field(default_factory=lambda: ["spells", "wands"])
    conditional: list[SaveKey] = Field(default_factory=lambda: ["death", "paralysis"])


class AbilityColumn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    label: str
    # A compact label for narrow layouts; None: the label is short enough.
    short: str | None = None
    bands: dict[int, str]


class Denomination(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: DenomId
    name: str


class Adjustment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lowerable: list[Ability] = Field(
        default_factory=lambda: [Ability.STR, Ability.INT, Ability.WIS])
    floor: int = 9
    raise_cap: int = 18


class SlotRules(BaseModel):
    """Slot (item-based) encumbrance: the table a game's slot rule reads.
    Defaults are OSE's, Carcass Crawler 2 p28-29. Each band list holds the
    inclusive upper count of its band; past the last band a character cannot move."""
    model_config = ConfigDict(extra="forbid")

    page: str = "CC2 p28-29"
    equipped_bands: list[int] = Field(default_factory=lambda: [3, 5, 7, 9])
    packed_bands: list[int] = Field(default_factory=lambda: [10, 12, 14, 16])
    movement: list[int] = Field(default_factory=lambda: [120, 90, 60, 30])
    default: NonNegativeInt = 1
    two_handed: NonNegativeInt = 2
    shield: NonNegativeInt = 1
    armour: dict[WeightClass, NonNegativeInt] = Field(
        default_factory=lambda: {"light": 1, "heavy": 2})
    bundle_size: PositiveInt | None = 3   # None: a bundle as bought counts as 1
    coins_per_slot: PositiveInt = 100
    jewellery: NonNegativeInt = 0
    category_slots: dict[str, NonNegativeInt] = Field(
        default_factory=lambda: {"ammunition": 0, "magic_rings": 0})
    carrier_cn_per_slot: PositiveInt = 100
    held_containers_fill_hand: bool = False
    # What an item marked ``bulky`` costs (None: bulky means nothing here and
    # the item counts as any other), and whether one may go into a container
    # (DPB p149: bulky items "cannot be stowed").
    bulky: NonNegativeInt | None = None
    bulky_stowable: bool = True

    @field_validator("equipped_bands", "packed_bands")
    @classmethod
    def _bands_increase(cls, v: list[int]) -> list[int]:
        if not v or v[0] < 0 or any(b <= a for a, b in zip(v, v[1:])):
            raise ValueError("bands must be strictly increasing")
        return v

    @field_validator("movement")
    @classmethod
    def _movement_decreases(cls, v: list[int]) -> list[int]:
        if not v or v[-1] <= 0 or any(b >= a for a, b in zip(v, v[1:])):
            raise ValueError("movement must be strictly decreasing")
        return v

    @model_validator(mode="after")
    def _same_length(self):
        if not (len(self.equipped_bands) == len(self.packed_bands) == len(self.movement)):
            raise ValueError("equipped_bands, packed_bands and movement must be the same length")
        return self


_MELEE = {3: "\u22123", 4: "\u22122", 6: "\u22121", 9: "None", 13: "+1", 16: "+2", 18: "+3"}
_DEX_INIT = {3: "\u22122", 4: "\u22121", 9: "None", 13: "+1", 18: "+2"}


def _col(id: str, label: str, bands: dict[int, str], short: str | None = None) -> AbilityColumn:
    return AbilityColumn(id=id, label=label, short=short, bands=dict(bands))


def _ose_ability_columns() -> dict[Ability, list[AbilityColumn]]:
    return {
        Ability.STR: [
            _col("melee", "Melee", _MELEE),
            _col("open_doors", "Open Doors", {3: "1-in-6", 9: "2-in-6", 13: "3-in-6",
                                              16: "4-in-6", 18: "5-in-6"}),
        ],
        Ability.INT: [
            _col("spoken_languages", "Spoken Languages", {
                3: "Native (broken speech)", 4: "Native", 13: "Native + 1 additional",
                16: "Native + 2 additional", 18: "Native + 3 additional"}, "Languages"),
            _col("literacy", "Literacy", {3: "Illiterate", 6: "Basic", 9: "Literate"}),
        ],
        Ability.DEX: [
            _col("ac", "AC", _MELEE),
            _col("missile", "Missile", _MELEE),
            _col("initiative", "Initiative", _DEX_INIT),
        ],
        Ability.WIS: [_col("magic_saves", "Magic Saves", _MELEE)],
        Ability.CON: [_col("hit_points", "Hit Points", _MELEE)],
        Ability.CHA: [
            _col("npc_reactions", "NPC Reactions", {3: "\u22122", 4: "\u22121", 9: "None",
                                                    13: "+1", 18: "+2"}, "Reactions"),
            _col("retainers_max", "Retainers Max", {3: "1", 4: "2", 6: "3", 9: "4",
                                                    13: "5", 16: "6", 18: "7"}, "Retainers"),
            _col("retainers_loyalty", "Retainers Loyalty", {3: "4", 4: "5", 6: "6", 9: "7",
                                                            13: "8", 16: "9", 18: "10"}, "Loyalty"),
        ],
    }


def _ose_saves() -> list[SaveLabel]:
    return [
        SaveLabel(key="death", label="Death / Poison", short="D"),
        SaveLabel(key="wands", label="Magic Wands", short="W"),
        SaveLabel(key="paralysis", label="Paralysis / Petrify", short="P"),
        SaveLabel(key="breath", label="Breath Attacks", short="B"),
        SaveLabel(key="spells", label="Spells / Rods / Staves", short="S"),
    ]


def _ose_currency() -> list[Denomination]:
    return [
        Denomination(id="pp", name="platinum"),
        Denomination(id="gp", name="gold"),
        Denomination(id="ep", name="electrum"),
        Denomination(id="sp", name="silver"),
        Denomination(id="cp", name="copper"),
    ]


class StudyRules(BaseModel):
    """How a caster learns a spell from a book or scroll it holds.

    ``check``: OSE's INT copy table, or the game's ability check (an INT
    check against ``GameProfile.ability_check``). ``failure_scope``:
    "source", a failure marks that one book's entry (OSE); "level", the spell
    is barred from every book until the class's next Level (DPB p78).
    ``requires_rule``: the bool ``RuleSet`` flag that must be on to study at
    all (None: always). ``language_gate``: the caster must read the book's
    language. ``from_scrolls``: scrolls can be studied too."""
    model_config = ConfigDict(extra="forbid")

    check: Literal["int_table", "ability_check"] = "int_table"
    failure_scope: Literal["source", "level"] = "source"
    requires_rule: str | None = "advanced_spell_books"
    language_gate: bool = False
    from_scrolls: bool = True


class SpellBookRules(BaseModel):
    """How arcane spell books work in a game.

    ``capacity``: the most spells one spell book (a ``SpellSource`` of kind
    ``spellbook``, a grimoire, a starting book) holds; None: unlimited (OSE).
    ``known_capped``: under the standard (non-Advanced) rules, the spells a
    caster may learn are capped per level at its memorisable count (OSE PB
    p132). False: learning has no such cap (Dolmenwood, DPB p78).
    ``study``: learning a spell from a held book or scroll.
    ``weight_cn``: what one spell book weighs under weight encumbrance
    (Dolmenwood 50, DPB p116; OSE lists none, 0)."""
    model_config = ConfigDict(extra="forbid")

    capacity: PositiveInt | None = None
    known_capped: bool = True
    weight_cn: NonNegativeInt = 0
    study: StudyRules = Field(default_factory=StudyRules)


class AbilityCheck(BaseModel):
    """A game's generic ability check (DPB p144: 1d6 + the modifier, 4 or
    more succeeds; a natural 1 fails and a natural 6 succeeds)."""
    model_config = ConfigDict(extra="forbid")

    die: int = Field(6, ge=2)
    target: int = 4
    auto_fail: int = 1
    auto_succeed: int = 6
    page: str = ""


class RollRules(BaseModel):
    """How the sheet's own rolls play (``aose/engine/checks.py``). Defaults
    are OSE's: an ability check is 1d20 at or under the score, a natural 1
    always succeeding and a natural 20 always failing (PB p222); saves have
    no natural results (PB p223); a natural 20 attack always hits and a
    natural 1 always misses (PB p239); CC1's d6 skills have none (CC1 p29).
    Dolmenwood (DPB p144–145) rolls its ``ability_check`` (``modifier``)
    and gives saves and skill checks natural results too."""
    model_config = ConfigDict(extra="forbid")

    page: str = "PB p222"
    # "roll_under": 1d20 at or under the score; "modifier": the profile's
    # ``ability_check`` (a die plus the modifier against a target).
    ability_check: Literal["roll_under", "modifier"] = "roll_under"
    save_naturals: bool = False     # a natural 1 fails, a natural 20 succeeds
    skill_naturals: bool = False    # a natural 1 fails, a natural 6 succeeds
    attack_naturals: bool = True    # a natural 20 hits, a natural 1 misses


class ReactionBand(BaseModel):
    """One row of the reaction table: totals up to ``max`` (the last band,
    ``max: null``, takes everything above) read as ``result``."""
    model_config = ConfigDict(extra="forbid")
    max: int | None = None
    result: str


class EncounterRollRules(BaseModel):
    """The rolls that open an encounter (``checks.initiative_roll``,
    ``encounters.surprise_both`` and the rest). Each side rolls
    ``surprise_die`` and is surprised at or under ``surprised_on``; each side
    rolls ``initiative_die`` and the higher acts first, a tie read as
    ``initiative_tie``; a reaction is ``reaction_dice`` plus the speaker's
    modifier from the CHA ability column ``reaction_column``, read on
    ``reaction_table``. Defaults are OSE's (PB p234–235); Dolmenwood sets its own."""
    model_config = ConfigDict(extra="forbid")

    page: str = "PB p234–235"
    surprise_die: PositiveInt = 6
    surprised_on: PositiveInt = 2
    initiative_die: PositiveInt = 6
    initiative_tie: str = "both sides roll again, or both act at once"
    reaction_dice: str = "2d6"
    reaction_column: str = "npc_reactions"
    reaction_table: list[ReactionBand] = Field(default_factory=lambda: [
        ReactionBand(max=2, result="Attacks"),
        ReactionBand(max=5, result="Hostile, may attack"),
        ReactionBand(max=8, result="Unsure, confused, cautious"),
        ReactionBand(max=11, result="Indifferent, may negotiate"),
        ReactionBand(max=None, result="Eager, friendly")])


class FailureRoll(BaseModel):
    """A chance of failure: roll 1d``die``; at or below ``fail_at_or_below`` fails."""
    model_config = ConfigDict(extra="forbid")

    die: int = Field(100, ge=2)
    fail_at_or_below: int = Field(15, ge=1)

    @model_validator(mode="after")
    def _below_the_die(self):
        if self.fail_at_or_below >= self.die:
            raise ValueError("fail_at_or_below must be less than the die")
        return self


class RewriteRules(BaseModel):
    """Rewriting a lost spell book's learned spells (OSE PB p133). ``fails``:
    whether the rewrite rolls the research failure chance (A73: it doesn't).
    ``blank_book_item``: the catalogue item bought as the new book, if any. It
    is also the blank book every other book-writing path consumes when it
    starts a new book (A74: a Mentor lesson or a research success in a game
    with a book ``capacity``)."""
    model_config = ConfigDict(extra="forbid")

    weeks_per_level: PositiveInt = 1
    gp_per_level: PositiveInt = 1000
    blank_book_item: str | None = None
    fails: bool = False
    page: str = "PB p133"


class Offer(BaseModel):
    """One of a game's typical wages (DPB p135): its hiring-reaction modifier,
    the daily rate a classless retainer takes, and the share a classed one
    takes."""
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    reaction: int = 0
    wage_cp: NonNegativeInt
    share: ShareId


class RetainerTerms(BaseModel):
    """What a retainer may be paid (OSE PB p116; DPB p135): the shares of
    treasure on offer, in the order the forms list them, and the game's
    wage offers (none in OSE: a free fee and share). With offers, a hire
    starts on ``default_offer``."""
    model_config = ConfigDict(extra="forbid")

    page: str = "PB p116"
    shares: list[ShareId] = Field(default_factory=lambda: ["half", "full", "none"], min_length=1)
    offers: list[Offer] = Field(default_factory=list)
    default_offer: str | None = None
    # The Level of a quick-made adventurer (DPB p134: "Independent, Level 1
    # adventurers"): the hire form's default, and under Strict Mode the
    # player's cap (A96). None: any Level up to the employer's (OSE).
    hire_level: PositiveInt | None = None

    @model_validator(mode="after")
    def _offers_ok(self):
        ids = [o.id for o in self.offers]
        if len(ids) != len(set(ids)):
            raise ValueError("retainer_terms: offer ids must be unique")
        if self.offers and self.default_offer not in ids:
            raise ValueError(f"retainer_terms: default_offer {self.default_offer!r} names no offer")
        if not self.offers and self.default_offer is not None:
            raise ValueError("retainer_terms: default_offer without offers")
        for o in self.offers:
            if o.share not in self.shares:
                raise ValueError(f"retainer_terms: offer {o.id!r} takes a {o.share!r} share, "
                                 f"which shares does not list")
        return self

    def offer(self, offer_id: str | None) -> Offer | None:
        return next((o for o in self.offers if o.id == offer_id), None)

    @property
    def share_unit(self) -> int:
        """The fraction party shares are counted in: the lcm of the offered
        shares' denominators (OSE 2: halves; Dolmenwood 12: twelfths)."""
        return lcm(*(SHARE_FRACTION[s].denominator for s in self.shares))

    def payload(self) -> dict:
        """The front end's block: the shares, their unit, and the offers
        (``wage_gp`` the daily rate, an int while whole gp)."""
        def gp(cp: int) -> int | float:
            return cp // 100 if cp % 100 == 0 else round(cp / 100, 2)
        return {"shares": list(self.shares), "share_unit": self.share_unit,
                "default_offer": self.default_offer,
                "offers": [{"id": o.id, "name": o.name, "reaction": o.reaction,
                            "wage_gp": gp(o.wage_cp), "share": o.share,
                            "share_label": SHARE_LABEL[o.share]} for o in self.offers],
                **({"hire_level": self.hire_level} if self.hire_level is not None else {})}


class ResearchRules(BaseModel):
    """Researching a new spell (OSE PB p134): time and cost per spell level,
    the chance of failure, and rewriting a lost book."""
    model_config = ConfigDict(extra="forbid")

    page: str = "PB p134"
    weeks_per_level: PositiveInt = 2
    gp_per_level: PositiveInt = 1000
    failure: FailureRoll = Field(default_factory=FailureRoll)
    rewrite: RewriteRules = Field(default_factory=RewriteRules)


class XpAwardRules(BaseModel):
    """How the referee's XP awards price what the party earns.
    ``monster_table``: foes are priced from a Hit Dice table (OSE Referee's
    Tome p11); off, the referee types each foe's XP (Dolmenwood, whose table
    is in the Campaign Book: Ruling A87). ``magic_item_xp``: the game offers
    the optional XP for magic items rule."""
    model_config = ConfigDict(extra="forbid")

    monster_table: bool = True
    magic_item_xp: bool = True


class LightKind(BaseModel):
    """A light source the turn clock offers: how many turns one torch, or
    one flask of oil in a lantern, burns."""
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    turns: int = Field(ge=1, le=1000)


def _ose_lights() -> list[LightKind]:
    # PB p97: a torch burns 1 hour (6 turns); oil fuels a lantern 4 hours (24 turns)
    return [LightKind(id="torch", name="Torch", turns=6),
            LightKind(id="lantern", name="Lantern (flask of oil)", turns=24)]


class TurnClockRules(BaseModel):
    """The referee's dungeon turn clock defaults (each is a campaign setting):
    ``rest_every``: 1 turn in N is rest; ``rest_penalty``: what a party that
    skips its rest suffers; wandering monster checks every ``check_every``
    turns at ``check_chance``-in-6; the light sources on offer. Defaults are
    OSE's."""
    model_config = ConfigDict(extra="forbid")

    page: str = ""
    rest_every: int = Field(default=6, ge=2, le=24)
    rest_penalty: str = "−1 to attack and damage rolls until the party rests"
    check_every: int = Field(default=2, ge=1, le=24)
    check_chance: int = Field(default=1, ge=0, le=6)
    lights: list[LightKind] = Field(default_factory=_ose_lights)


class DeathsDoorRules(BaseModel):
    """Hovering at death's door: a game's numbers for the shared
    ``RuleSet.deaths_door`` rule (A85). Defaults are OSE's (PB p224).

    ``dying_from``: a blow leaving a living character at this HP or above
    (and at most 0) knocks them out; lower kills. ``floor``: the lowest HP
    reads; a dying character dies there. ``each_round``: "bleed", lose 1 hp a
    round; "roll", roll 1d``death_die`` and die at ``death_chance`` or below.
    ``revival``: magical healing wakes them "weakened" (OSE), or at 1 HP with
    a point lost from a random ability ("ability_loss", DPB p168).
    ``bind_wounds``: whether an ally's bandaging saves them."""
    model_config = ConfigDict(extra="forbid")

    page: str = "PB p224"
    dying_from: int = Field(-3, le=0)
    floor: int = Field(-10, le=0)
    each_round: Literal["bleed", "roll"] = "bleed"
    death_chance: int = Field(2, ge=1)
    death_die: int = Field(6, ge=2)
    revival: Literal["weakened", "ability_loss"] = "weakened"
    bind_wounds: bool = True

    @model_validator(mode="after")
    def _ordered(self):
        if self.floor > self.dying_from:
            raise ValueError("deaths_door: floor must be at or below dying_from")
        if self.death_chance >= self.death_die:
            raise ValueError("deaths_door: death_chance must be less than the die")
        return self


class SubdualRules(BaseModel):
    """Subdual (non-lethal) damage: a game's numbers for the shared
    ``RuleSet.subduing`` rule (A85). Defaults are OSE's (PB p241: healing
    leaves it, and it clears as the referee rules).

    ``magic_heals_first``: magical healing takes the tally down first, any
    excess restoring hit points (DPB p168). ``recovery_per_level_per_hour``:
    points recovered per Level an hour (0: no recovery rate)."""
    model_config = ConfigDict(extra="forbid")

    page: str = "PB p241"
    magic_heals_first: bool = False
    recovery_per_level_per_hour: NonNegativeInt = 0


class TrainingRules(BaseModel):
    """Training before a Level: a game's prices for the shared
    ``RuleSet.training`` rule (A85), in copper per week per current Level.
    Defaults are OSE's (PB p91: 400gp with a mentor; alone the total cost is
    halved over twice the time, 100gp a week)."""
    model_config = ConfigDict(extra="forbid")

    page: str = "PB p91"
    mentor_cp_per_level: PositiveInt = 40000
    alone_cp_per_level: PositiveInt = 10000


class DisallowedGearRules(BaseModel):
    """Using disallowed weapons and armour (DPB p119): the penalties for gear
    a character's class or kindred bars. ``attack``: on each disallowed
    weapon's Attack Rolls. ``ac``: for disallowed armour and for a
    disallowed shield, each (A88)."""
    model_config = ConfigDict(extra="forbid")

    page: str
    attack: int = Field(-4, le=0)
    ac: int = Field(-2, le=0)


class ShopCategoryLabel(BaseModel):
    """One shop category as the game pack names and orders it."""
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    rarely: bool = False


def _ose_shop_categories() -> list[ShopCategoryLabel]:
    everyday = [("weapons", "Weapons"), ("armor", "Armour"), ("ammunition", "Ammunition"),
                ("adventuring_gear", "Adventuring gear"), ("scrolls", "Scrolls and grimoires"),
                ("magic_potions", "Potions"), ("magic_rings", "Rings"),
                ("magic_rods_staves_wands", "Rods, staves and wands"),
                ("miscellaneous_magic_items", "Miscellaneous magic items")]
    rarely = [("animals", "Animals"), ("tack_and_harness", "Tack and harness"),
              ("vehicles", "Vehicles"), ("ship_weaponry", "Ship weaponry"), ("poisons", "Poisons")]
    return ([ShopCategoryLabel(id=i, label=n) for i, n in everyday]
            + [ShopCategoryLabel(id=i, label=n, rarely=True) for i, n in rarely])


class GameProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: GameId = DEFAULT_GAME_ID
    name: str = "Old-School Essentials"
    # The brand's short form ("OSE"); None: the full name is the brand.
    short_name: str | None = None
    # The site's title, subtitle and legal notices (shown in the footer). A
    # pack leaves them unset; its public view sets them from public.yaml, as
    # the published product must (aose/data/public.py).
    title: str | None = None
    subtitle: str | None = None
    notices: list[str] = Field(default_factory=list)
    order: int = 1
    first_preset: str = "beginner"
    # The shop's categories in the order every shop lists them, with their
    # labels. ``rarely`` ones (mounts, ships, poisons) come after a bar and
    # start folded: still one click away, and a search opens them. A
    # category missing here comes last, named from its id. The default is
    # OSE's list.
    shop_categories: list[ShopCategoryLabel] = Field(default_factory=_ose_shop_categories)
    # The id of the pack's core book (a ``core: true`` entry in sources.yaml).
    # Required in every game.yaml (the loader refuses a file without it).
    core_source: str = DEFAULT_CORE_SOURCE
    terms: Terms = Field(default_factory=Terms)
    saves: list[SaveLabel] = Field(default_factory=_ose_saves)
    magic_resistance: MagicResistance = Field(default_factory=MagicResistance)
    ability_columns: dict[Ability, list[AbilityColumn]] = Field(
        default_factory=_ose_ability_columns)
    currency: list[Denomination] = Field(default_factory=_ose_currency)
    adjustment: Adjustment = Field(default_factory=Adjustment)
    slot_encumbrance: SlotRules = Field(default_factory=SlotRules)
    skills: SkillRules = Field(default_factory=SkillRules)
    spell_books: SpellBookRules = Field(default_factory=SpellBookRules)
    # The generic ability check (None: the game has none; OSE).
    ability_check: AbilityCheck | None = None
    # The sheet's rolls: checks, saves, skills and attacks (on-sheet dice).
    rolls: RollRules = Field(default_factory=RollRules)
    # Surprise, initiative and reaction.
    encounter_rolls: EncounterRollRules = Field(default_factory=EncounterRollRules)
    # Spell research and rewriting lost books.
    research: ResearchRules = Field(default_factory=ResearchRules)
    # Retainers' pay: the shares of treasure on offer.
    retainer_terms: RetainerTerms = Field(default_factory=RetainerTerms)
    # The referee's XP awards: a foe table, and XP for magic items.
    xp_awards: XpAwardRules = Field(default_factory=XpAwardRules)
    # The referee's dungeon turn clock: rest, wandering checks, light sources.
    turn_clock: TurnClockRules = Field(default_factory=TurnClockRules)
    # How movement reads: OSE's feet per turn with the encounter rate in
    # brackets, or Dolmenwood's single Speed figure.
    movement_display: Literal["feet", "speed"] = "feet"
    # What a day's overland travel reads as: OSE's miles (exploration ÷ 5,
    # PB p231) or Dolmenwood's Travel Points (Speed ÷ 5, DPB p147).
    overland: Literal["miles", "travel_points"] = "miles"
    # Basic encumbrance's row labels (no armour, light, heavy) and its two
    # treasure columns (DPB p148: None / Light / Medium or Heavy).
    basic_encumbrance_rows: list[str] = Field(
        default_factory=lambda: ["Unarmoured", "Light armour", "Heavy armour"],
        min_length=3, max_length=3)
    basic_encumbrance_columns: list[str] = Field(
        default_factory=lambda: ["Without Treasure", "Carrying Treasure"],
        min_length=2, max_length=2)
    # Detailed encumbrance: the flat weight carried adventuring gear adds
    # (OSE PB p221), or None to count each gear item's own weight.
    misc_gear_cn: NonNegativeInt | None = 80
    # Literacy by INT: each key is the lowest score of its band.
    literacy: dict[int, LiteracyTier] = Field(
        default_factory=lambda: {3: "illiterate", 6: "basic", 9: "literate"})
    # The INT score at or below which a character speaks in broken sentences;
    # None: no broken speech.
    broken_speech_at: int | None = 3
    # Parameters of optional rules both games share (A85): the RuleSet field
    # switches the rule on, the block says how it plays in this game.
    deaths_door: DeathsDoorRules = Field(default_factory=DeathsDoorRules)
    subdual: SubdualRules = Field(default_factory=SubdualRules)
    training: TrainingRules = Field(default_factory=TrainingRules)
    # A game whose catalogue offers disallowed gear must give its penalties.
    disallowed_gear: DisallowedGearRules | None = None
    pinned_rules: dict[str, Any] = Field(default_factory=dict)

    @field_validator("saves")
    @classmethod
    def _saves_once_each(cls, v: list[SaveLabel]) -> list[SaveLabel]:
        keys = [s.key for s in v]
        want = set(SaveKey.__args__)
        if len(keys) != len(set(keys)) or set(keys) != want:
            raise ValueError(f"saves must name each of {sorted(want)} exactly once")
        return v

    @field_validator("ability_columns")
    @classmethod
    def _all_abilities(cls, v):
        missing = set(Ability) - set(v)
        if missing:
            raise ValueError(
                f"ability_columns missing abilities: {sorted(a.value for a in missing)}")
        return v

    @field_validator("currency")
    @classmethod
    def _currency_ok(cls, v: list[Denomination]) -> list[Denomination]:
        if not v:
            raise ValueError("currency must not be empty")
        ids = [d.id for d in v]
        if len(ids) != len(set(ids)):
            raise ValueError("currency ids must be unique")
        return v

    @field_validator("literacy")
    @classmethod
    def _literacy_bands(cls, v: dict[int, str]) -> dict[int, str]:
        if not v or min(v) > 3:
            raise ValueError("literacy bands must start at or below INT 3")
        return dict(sorted(v.items()))

    @property
    def brand_name(self) -> str:
        """The short brand ("OSE"), or the full name when there is none."""
        return self.short_name or self.name

    def literacy_at(self, int_score: int) -> LiteracyTier:
        """The literacy band ``int_score`` falls in."""
        tier = next(iter(self.literacy.values()))
        for floor, band in self.literacy.items():
            if int_score >= floor:
                tier = band
        return tier

    def save_label(self, key: SaveKey) -> str:
        for s in self.saves:
            if s.key == key:
                return s.label
        raise KeyError(key)

    def payload(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "short_name": self.brand_name,
            "title": self.title or f"{self.brand_name} Character Builder",
            "subtitle": self.subtitle,
            "notices": list(self.notices),
            "movement_display": self.movement_display,
            # The pack pins one AC system: the sheet shows no "other notation".
            "ac_system_pinned": "ac_system" in self.pinned_rules,
            "overland": self.overland,
            "ability_columns": {
                ability.value: [{"id": c.id, "label": c.label, "short": c.short}
                                for c in columns]
                for ability, columns in self.ability_columns.items()},
            "terms": self.terms.model_dump(mode="json"),
            "saves": [s.model_dump(mode="json") for s in self.saves],
            "currency": [d.model_dump(mode="json") for d in self.currency],
            "skills": self.skills.payload(),
            # Where books are capped, a freely learned spell is written into
            # one (A74): the Mentor form asks which.
            "spell_book_capacity": self.spell_books.capacity,
            # Retainers' pay: shares on offer, their unit and the wage offers.
            "retainer_terms": self.retainer_terms.payload(),
        }
