from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from aose.engine.items import catalog_item, effective_item, item_weight_cn
from aose.data.loader import GameData
from aose.engine.age import is_immortal, lifespan_shown
from aose.engine.cults import active_cult
from aose.engine import high_level
from aose.engine import secondary_skills as secondary_skills_engine
from aose.engine import ability_mods, armor_class, attack_bonus, death, hp, saves, spells as spell_engine
from aose.engine import currency as currency_engine
from aose.engine import spell_sources as spell_source_engine
from aose.engine.death import ResurrectionStatus
from aose.engine import valuables as valuables_engine
from aose.engine import states as state_engine
from aose.engine.attacks import AttackProfile, attack_modifiers_detail, attack_profiles
from aose.engine.encumbrance import (
    MAX_LOAD,
    EncumbranceTable,
    armor_movement_class,
    band_label,
    banding_weight_cn,
    carried_weight_cn,
    effective_movement,
    encumbrance_table,
    treasure_weight_cn,
    weight_band,
)
from aose.engine.languages import (
    broken_speech, display_name, granted_languages, known_languages, literacy,
    tongue_alignment,
)
from aose.engine.leveling import ClassAdvancement, all_advancement
from aose.engine.detail import DetailCard, item_card, spell_card
from aose.engine.slots import SlotEncumbranceView, SlotFill, container_slots, slot_encumbrance_view, slot_mode
from aose.engine.shop import CoinRow, ContainerView, OwnerCaps, TopLevelGroup, _build_row
from aose.engine.proficiency import WeaponAllowance
from aose.sheet.companions_view import BondsBlock, CompanionsBlock, bonds_block, companions_block
from aose.engine.skills import SkillRow, SkillTableView, skill_tables, skills_detail
from aose.engine.turning import TurningView, turning_views
from aose.sheet.specialists_view import SpecialistsBlock, specialists_block
from aose.sheet.strongholds_view import StrongholdsBlock, strongholds_block
from aose.engine.sources import rule_allows, separate_race
from aose.engine.features import (character_hp_best_of, feature_applies, feature_text, is_race_as_class, open_doors_category_bonus,
                                  initiative_notes, race_feature_reached, race_level,
                                  reached_tiers, selected_options)
from aose.engine.initiative import initiative_detail
from aose.engine.innate import innate_abilities as _innate_abilities
from aose.engine import grant_rolls as grant_roll_engine
from aose.engine.magic import active_modifiers, apply_modifiers, effective_abilities
from aose.engine.identify import is_disguised_id
from aose.models import (
    Ability, Ammunition, CharacterSpec, Grimoire, MagicItem, MagicItemInstance, RuleSet,
    ShipWeapon,
)
from aose.models.omit import OmitWhen
from aose.models.optional_rules import CatalogueRule, supplement_bool_nodes

if TYPE_CHECKING:
    from aose.engine.proficiency import WeaponAllowance

ABILITY_ORDER = [Ability.STR, Ability.INT, Ability.WIS, Ability.DEX, Ability.CON, Ability.CHA]

ALIGNMENT_LABELS = {"law": "Lawful", "neutral": "Neutral", "chaos": "Chaotic"}

# Supplement rule names for the sheet's rule list; core rule names come from
# the optional-rules catalogue (GameData.optional_rules).
OPTIONAL_RULE_LABELS = {n["field"]: n["name"] for n in supplement_bool_nodes()}

ENCUMBRANCE_DESCRIPTIONS = {
    "none": "Encumbrance is ignored entirely.",
    "basic": ("{movement} is set by armour worn and whether you carry significant "
              "treasure. Only treasure weight is tracked, against the 1,600 cn cap."),
    "detailed": ("{movement} is set by total weight: armour and weapons by listed "
                 "weight, {gear}, plus all treasure."),
    "slots": ("{movement} is set by the items you carry: {equipped} and {packed} items "
              "are counted separately, and the slower band applies."),
}


def _gear_weight_phrase(misc_gear_cn: int | None) -> str:
    """How the Detailed encumbrance text weighs adventuring gear: OSE's flat
    allowance (PB p221), or each item's own weight (DPB p148)."""
    if misc_gear_cn is not None:
        return f"miscellaneous gear as a flat {misc_gear_cn} cn"
    return "adventuring gear by each item's weight"


class AbilityModLine(BaseModel):
    source: str           # item/feature name, or "Temporary"
    effect: str           # "+2", "−1", "set to 18" …
    conditional: bool     # True when the modifier carries a condition
    note: str             # condition label ("" when unconditional)


class AbilityTableCell(BaseModel):
    label: str            # column name (e.g. "Open Doors")
    value: str            # banded value for the computed score
    note: str = ""        # explanatory note (e.g. gargantua category bump)


class AbilityRow(BaseModel):
    ability: str
    score: int            # final effective score (clamped) — the headline
    modifier: int
    base_score: int = 0   # real underlying score
    equip_delta: int = 0  # magic-effective minus base (works for add & set ops)
    temp_delta: int = 0   # temporary modifier (signed)
    modified: bool = False
    lines: list[AbilityModLine] = Field(default_factory=list)
    table: list[AbilityTableCell] = Field(default_factory=list)
    has_conditional: bool = False


class SheetSaveLine(BaseModel):
    source: str
    bonus: int
    conditional: bool
    note: str


class SheetSave(BaseModel):
    name: str
    label: str
    base: int
    modified: int
    lines: list[SheetSaveLine]


class SheetState(BaseModel):
    """A switchable feature state (aose/engine/states.py) for its sheet toggle."""
    id: str
    name: str
    on: bool
    sources: list[str]              # the features that depend on it
    bonus_hp_dice: str | None = None  # rolled when switched on
    bonus_hp_left: int = 0


class SheetSituationalSave(BaseModel):
    bonus: int
    vs: str            # joined display, e.g. "fire & lightning"
    source: str

    @classmethod
    def from_bonus_things(cls, bonus: int, things: list[str], source: str) -> "SheetSituationalSave":
        if len(things) <= 1:
            vs = things[0] if things else ""
        elif len(things) == 2:
            vs = f"{things[0]} & {things[1]}"
        else:
            vs = ", ".join(things[:-1]) + f" & {things[-1]}"
        return cls(bonus=bonus, vs=vs, source=source)


class SheetACLine(BaseModel):
    source: str
    effect: str
    conditional: bool
    note: str


class SheetAttackLine(BaseModel):
    source: str
    bonus: int
    conditional: bool
    note: str


class MatrixCell(BaseModel):
    """One attack-matrix entry: the d20 roll needed to hit descending ``ac``."""
    ac: int
    roll: int


class SheetFeature(OmitWhen):
    omit_when = {"innate_id": None}

    name: str
    text: str
    source: str
    spell_detail: DetailCard | None = None
    # data flag ``mechanical.referee_option``: a creation-time option (e.g. the
    # race's NPC-only classes) — kept for print, left off the live sheet's face
    referee_option: bool = False
    # the id of the innate row this feature is (it carries ``daily_uses``): the
    # ability card finds its use period by id, never by name
    innate_id: str | None = None


class InnateAbilityRow(OmitWhen):
    omit_when = {"period": "day"}

    id: str
    name: str
    text: str
    source: str
    max_uses: int
    used: int
    remaining: int
    spell_detail: DetailCard | None = None
    # How the uses come back: "day" (a rest), "level", "week", "year", "ever".
    period: str = "day"


# Sheet III item glyphs (game-icons.net, self-hosted under static/icons/): picked
# by an item's catalog type or category, never by its id. A category without a
# fitting icon gets none rather than a wrong one.
_GLYPH_BY_ITEM_TYPE = {"container": "backpack"}
_GLYPH_BY_CATEGORY = {"magic_rods_staves_wands": "wizard-staff", "scrolls": "scroll-unfurled"}


def item_glyph(item) -> str | None:
    """The icon name for a catalog item, from its type/category alone."""
    return (_GLYPH_BY_ITEM_TYPE.get(getattr(item, "item_type", ""))
            or _GLYPH_BY_CATEGORY.get(getattr(item, "category", "")))


class ItemMeta(BaseModel):
    """Per-catalog-id facts the Possessions ledger shows beside a row.  No
    weight here: a row's weight depends on its instance (mithral halves it),
    so every row carries its own effective ``weight_cn``."""
    glyph: str | None = None


def _item_meta(spec: CharacterSpec, data: GameData) -> dict[str, "ItemMeta"]:
    ids: set[str] = set()
    for s in [spec, *(r.spec for r in spec.retainers)]:
        ids.update(i.catalog_id for i in s.items)
        ids.update(c.catalog_id for c in s.containers)
        ids.update(m.catalog_id for m in s.magic_items)
    ids.update(a.armor_id for a in spec.animals if a.armor_id)
    out = {}
    for cid in sorted(ids):
        item = data.items.get(cid)
        if item is not None:
            out[cid] = ItemMeta(glyph=item_glyph(item))
    return out


class EquippedRow(BaseModel):
    slot: str
    item_name: str
    item_id: str = ""
    catalog_id: str = ""        # the catalog item (item_id is the PC's instance id)
    weight_cn: int = 0          # the worn item's effective weight (mithral halves it)


class ProficientWeaponView(BaseModel):
    id: str
    name: str
    damage: str
    specialised: bool = False


class ProficiencyView(BaseModel):
    category: str
    penalty: int | None          # None unless Non-proficient attacks is on
    slots_total: int
    slots_spent: int
    weapons: list[ProficientWeaponView]


class WeaponQualityRef(BaseModel):
    id: str
    name: str
    description: str


class MagicItemView(BaseModel):
    instance_id: str | None
    catalog_id: str
    name: str
    description: str | None
    equippable: bool
    equipped: bool
    charges_remaining: int | None
    charges_max: int | None
    note: str
    modifier_summary: list[str]
    cost_gp: int = 0
    class_allowed: bool = True   # False when the wearer's class can't use it
    category: str = "magic"      # "magic" | "enchanted"
    # an enchanted weapon/armour's stats card (its composed item; unidentified
    # → the mundane item only, so the card never reveals the enchantment)
    detail: DetailCard | None = None


class WeaponSetView(BaseModel):
    """One of the two weapon loadouts (``aose/engine/loadouts.py``)."""
    n: int                    # 1 or 2, the route's slot number
    numeral: str              # "I" / "II"
    empty: bool               # nothing saved: dimmed, applying does nothing
    active: bool              # what is in hand now is exactly this set


class AmmoRow(BaseModel):
    instance_id: str
    name: str
    count: int
    magic: bool
    detail: DetailCard | None = None
    whole_stack: bool = False   # moves/sells whole; only "use" takes part (a power cell)
    unlimited: bool = False     # never spent (a void cell)


class AmmoOption(BaseModel):
    instance_id: str
    name: str
    count: int


class SpellEntryView(BaseModel):
    id: str
    name: str
    level: int
    description: str
    reversible: bool
    reverse_name: str | None = None
    detail: DetailCard | None = None
    cult_name: str | None = None        # a cult spell: whose, and what it replaces
    replaces_name: str | None = None


class FaithView(BaseModel):
    """The cult a character worships (CC4 p10, CC6 p10, DG p15): its card and
    the marks of servitude for every spell level reached so far."""
    card: dict
    marks_earned: list[dict]


class SlotView(BaseModel):
    index: int          # index into ClassEntry.slots (for cast/clear/restore)
    spell_id: str
    name: str
    display_name: str   # reverse name when reversed
    level: int
    reversible: bool
    reversed: bool
    spent: bool
    detail: DetailCard | None = None


class SpellLevelGroup(BaseModel):
    level: int
    cap: int                  # memorizable slots at this level
    free: int                 # cap − filled
    slots: list[SlotView]     # filled slots at this level


class BookTarget(BaseModel):
    id: str                     # a spell book's instance id, or "new" (a blank book)
    name: str


class SpellClassView(OmitWhen):
    # The book-writing fields (A74) are left out while empty, so sheets that
    # don't use them dump exactly as before.
    omit_when = {"book_targets": [], "book_languages": []}

    class_id: str
    class_name: str
    caster_type: str            # "arcane" | "divine"
    can_learn: bool             # arcane only
    can_forget: bool            # arcane + standard spell book + not strict mode
    known: list[SpellEntryView]
    slot_groups: list[SpellLevelGroup]
    learnable: list[SpellEntryView]
    # Advanced spell books: beginning spells (+ cantrips) the book may still take
    # freely — a hired retainer's empty book. 0 under the standard rules.
    starting_left: int = 0
    # Where the game caps its spell books, a learned spell is written into one
    # (A74, DPB p78): the to-hand books with room, then "new" for an on-person
    # blank book; ``book_languages`` (the character's) name the new book's.
    book_targets: list[BookTarget] = Field(default_factory=list)
    book_languages: list["LanguageOption"] = Field(default_factory=list)


class SpellSourceEntryView(BaseModel):
    spell_id: str
    name: str                 # the written form's name (the reverse name when reversed)
    reversed: bool = False
    level: int
    copy_failed: bool
    can_cast: bool
    can_copy: bool
    detail: DetailCard | None = None


class SpellSourceView(BaseModel):
    instance_id: str
    kind: str                 # "spellbook" | "scroll"
    caster_type: str
    name: str                 # display label (falls back to a default)
    author: str = ""          # who scribed it (optional)
    grimoire: bool = False    # a premade grimoire (catalog_id names a Grimoire)
    description: str = ""     # the grimoire's look and magical property
    language: str = ""        # divine scroll / grimoire language display (blank otherwise)
    unlocked: bool = False    # arcane scroll deciphered?
    can_read: bool = False    # arcane scroll, not unlocked, Read Magic memorized
    arcane_class_id: str | None  # the class whose book a Copy targets, if any
    entries: list[SpellSourceEntryView]


class SpellSourceOptionGroup(BaseModel):
    list_id: str | None       # set for arcane spellbook lists; None for scroll type buckets
    label: str
    caster_type: str
    spells: list[SpellEntryView]


class LanguageOption(BaseModel):
    id: str
    name: str


class SpellSourceAddOptions(BaseModel):
    advanced: bool = False                       # spell books can be studied (gates them): OSE Advanced rule, or Dolmenwood
    arcane_lists: list[SpellSourceOptionGroup]   # spellbook: one group per arcane list
    arcane_spells: list[SpellEntryView]          # scroll arcane: all arcane spells
    divine_spells: list[SpellEntryView]          # scroll divine: all divine spells
    languages: list[LanguageOption] = Field(default_factory=list)  # divine scroll language picker
    # The game gates study on a book's language (Dolmenwood): spell books take
    # a language too, offered from ``languages``.
    book_language: bool = False


class GemRow(BaseModel):
    instance_id: str
    value: int
    count: int
    label: str
    stack_value: int


class JewelleryRow(BaseModel):
    instance_id: str
    value: int           # full value
    damaged: bool
    label: str
    effective_value: int


class ValuablesView(BaseModel):
    gems: list[GemRow]
    jewellery: list[JewelleryRow]
    total_value: int



class SpellDiceView(OmitWhen):
    """A spell's roll at this caster level (aose/engine/effects.py)."""
    omit_when = {"note": ""}

    key: str            # the roll route's key: "<modal_id>:<index>" ("…:d" the duration)
    label: str
    kind: str           # damage | healing | count | duration
    expr: str           # "5d6", "1d8+3", "2d4 rounds"
    note: str = ""


class SpellEffectChoice(BaseModel):
    """One effect the spell can put on its caster (``effects.effect_choices``)."""
    effect: int         # -1: every unnamed effect of the form
    name: str
    reversed: bool


class SpellRow(OmitWhen):
    omit_when = {"period": "day", "dice": [], "effects": [], "caster_level": None,
                 "duration_text": ""}

    # display
    spell_id: str
    name: str
    display_name: str
    level: int
    reversible: bool = False
    reversed: bool = False
    description: str = ""
    detail: DetailCard | None = None
    # provenance
    source_label: str
    source_kind: str            # "class" | "scroll" | "innate"
    modal_id: str
    # pips (unified): class = unspent/spent slots; scroll = charges/0; innate = remaining/used
    ready: int = 0
    spent: int = 0
    known: bool = False         # class arcane book spell, not memorised
    castable: bool = True
    block_reason: str | None = None
    cult_name: str | None = None        # a cult spell: whose, and what it replaces
    replaces_name: str | None = None
    # action payloads consumed by the modal macro (source-specific)
    class_id: str | None = None
    ready_slots: list[int] = Field(default_factory=list)
    spent_slots: list[int] = Field(default_factory=list)
    scroll_instance_id: str | None = None
    ability_id: str | None = None
    max_uses: int = 0
    used: int = 0
    ability_text: str = ""
    spell_detail: DetailCard | None = None   # innate: nested spell card for its modal
    period: str = "day"                       # innate: how its uses come back (as InnateAbilityRow)
    # Spell dice and effects at this caster level (aose/engine/effects.py).
    caster_level: int | None = None
    dice: list[SpellDiceView] = Field(default_factory=list)
    duration_text: str = ""                   # the parsed duration at this level
    effects: list[SpellEffectChoice] = Field(default_factory=list)


class SpellListLevel(BaseModel):
    level: int                  # 0 == Cantrips
    cap: int = 0                # summed memorisable slots at this level (class)
    used: int = 0               # summed filled slots at this level (class)
    rows: list[SpellRow] = Field(default_factory=list)


class SpellListBlock(BaseModel):
    caster_type: str            # "arcane" | "divine"
    show_labels: bool = False   # block draws from 2+ distinct source labels
    levels: list[SpellListLevel]


class MentalPowerRow(BaseModel):
    power_id: str
    name: str
    detail: DetailCard | None = None


class MentalPowersBlock(BaseModel):
    class_id: str
    class_name: str
    cap: int                       # powers known at this level
    known: list[MentalPowerRow]
    addable: list[MentalPowerRow]  # on-list powers not yet known
    can_add: bool                  # len(known) < cap
    uses_total: int                # 2 x level
    uses_used: int
    uses_remaining: int


class LevelUpModal(BaseModel):
    class_id: str
    class_name: str
    current_level: int
    next_level: int
    hit_die: str
    con_mod: int
    at_name_level: bool
    flat_hp: int
    pending: int | None
    # Every die of a best-of roll (Blessed), and the feature granting it.
    pending_dice: list[int] = []
    hp_best_of: str | None = None
    strict_mode: bool
    can_level: bool


class GrantRollRow(BaseModel):
    """A grant roll made: its name, the Level it was made for, the total and
    the result's text."""
    name: str
    level: int
    total: int
    text: str


class EffectModLine(BaseModel):
    text: str           # "+1 attack", "AC 4", "+2 saves vs fire (situational)"


class EffectView(BaseModel):
    """An active effect on the character (aose/engine/effects.py)."""
    id: str
    name: str
    source: str
    time_left: str      # "6 turns", "until removed"
    rounds_left: int | None
    lines: list[EffectModLine]
    note: str = ""
    bonus_hp_left: int = 0


class ConditionOption(BaseModel):
    id: str
    name: str
    description: str
    page: str = ""
    lines: list[EffectModLine]
    duration: str = ""


class EffectsBlock(BaseModel):
    """The Effects strip: what is on the character now, the pack's condition
    catalogue for the Add picker and the targets a custom effect may name."""
    active: list[EffectView] = Field(default_factory=list)
    catalog: list[ConditionOption] = Field(default_factory=list)
    targets: list[list[str]] = Field(default_factory=list)   # [target, label]


_TARGET_LABELS = {"ac": "AC", "attack": "attack", "damage": "damage", "save:all": "all saves",
                  "initiative": "initiative", "thac0": "THAC0"}


def _mod_text(m, ascending: bool = False) -> str:
    """One effect modifier in words: "+1 attack", "AC 4", "+2 saves vs fire"."""
    t = m.target
    if t.startswith("ability:"):
        label = t.split(":", 1)[1]
    elif t.startswith("save:vs:"):
        label = "saves vs " + t.split(":", 2)[2].replace("_", " ")
    elif t.startswith("save:"):
        label = _TARGET_LABELS.get(t) or ("save vs " + t.split(":", 1)[1])
    else:
        label = _TARGET_LABELS.get(t, t.replace("_", " "))
    if t == "ac" and m.op in ("set", "set_max"):
        # AC values are stored descending; an ascending sheet reads 19 − N
        body = f"AC {19 - m.value if ascending else m.value}"
        if m.op == "set_max":
            body += " (flat)"
    elif m.op == "set":
        body = f"{label} {m.value}"
    elif m.op == "add":
        body = f"{m.value:+d} {label}"
    else:
        body = f"{label} {'at least' if m.op == 'set_min' else 'at most'} {m.value}"
    when = m.note or (m.condition.replace("_", " ") if m.condition else "")
    return f"{body} ({when})" if when else body


def effects_block(spec: CharacterSpec, data: GameData, ascending: bool = False) -> EffectsBlock:
    from aose.engine import effects as effect_engine
    active = [EffectView(id=e.id, name=e.name, source=e.source,
                         time_left=effect_engine.describe_rounds(e.rounds_left),
                         rounds_left=e.rounds_left,
                         lines=[EffectModLine(text=_mod_text(m, ascending)) for m in e.modifiers],
                         note=e.note, bonus_hp_left=e.bonus_hp_left)
              for e in spec.active_effects]
    catalog = [ConditionOption(id=c.id, name=c.name, description=c.description, page=c.page,
                               lines=[EffectModLine(text=_mod_text(m, ascending)) for m in c.modifiers],
                               duration=c.duration or "")
               for c in sorted(data.conditions.values(), key=lambda c: c.name)]
    targets = [[t, _TARGET_LABELS.get(t, t.split(":", 1)[-1])]
               for t in effect_engine.CUSTOM_TARGETS]
    return EffectsBlock(active=active, catalog=catalog, targets=targets)


class CharacterSheet(OmitWhen):
    omit_when = {"bonds": None, "slot_encumbrance": None, "skills": None, "skill_tables": [],
                 "turning": [],
                 "race_size": None, "race_creature_type": None,
                 "initiative_notes": [], "immortal": False, "talent_rolls": {},
                 "grant_roll_results": [], "grant_roll_modifier": 0,
                 "secondary_skills_label": "Secondary skill",
                 "dying_round": "bleed", "revival": "weakened", "can_bind_wounds": True,
                 "death_chance_text": "", "subdual_recovery": 0, "gear_warning": "",
                 "learn_book_choice": True}

    name: str
    race_name: str
    # The kindred's size and creature type for display ("Small", "Fairy");
    # None, and so left out, when the race names none (OSE).
    race_size: str | None = None
    race_creature_type: str | None = None
    race_as_class: bool  # true → omit race from subtitle (avoids "Dwarf · Dwarf 1")
    class_summary: str
    alignment: str
    xp: int                                  # total XP across all classes
    next_level: int | None
    xp_to_next: int | None
    advancement: list[ClassAdvancement]      # one entry per class (own XP/level)
    level_up_modals: list[LevelUpModal] = Field(default_factory=list)
    faith: FaithView | None = None
    faith_offer: bool = False                # a clerical caster who may join a cult
    faith_options: list[dict] = Field(default_factory=list)

    abilities: list[AbilityRow]

    max_hp: int
    current_hp: int                  # includes bonus_hp
    # Temporary hit points from switched-on states (Drunken Fighting).
    bonus_hp: int = 0
    states: list[SheetState] = Field(default_factory=list)
    effects: EffectsBlock = Field(default_factory=EffectsBlock)
    is_dead: bool
    # Death (aose/engine/death.py): effective state, death's door, Weakened.
    death_state: str = "alive"
    is_dying: bool = False
    weakened: bool = False
    revive_turns: int | None = None
    resurrections: int = 0
    deaths_door: bool = False
    # How death's door plays in this game (GameProfile.deaths_door), set only
    # under the rule: "bleed" or "roll" each round, "weakened" or
    # "ability_loss" on revival, whether Bind wounds is offered, and the roll's
    # chance ("2-in-6"). Omitted at OSE's values.
    dying_round: str = "bleed"
    revival: str = "weakened"
    can_bind_wounds: bool = True
    death_chance_text: str = ""
    can_act: bool = True            # not down or weakened: may cast / use abilities
    can_undo_death: bool = False
    # Subduing (PB p241): the subdual tally and whether it has reached current HP.
    subduing: bool = False
    subdual_taken: int = 0
    is_subdued: bool = False
    # Non-lethal points recovered an hour at the character's Level (DPB p168),
    # only under the rule and where the game has a rate. Omitted at 0.
    subdual_recovery: int = 0
    # Disallowed armour or a disallowed shield worn (DPB p119): what the
    # character can't do meanwhile. Omitted while "".
    gear_warning: str = ""
    # Whether learning a spell asks which book it goes into: not under Simple
    # spell books (DPB p78), where it goes into the one book. Omitted while True.
    learn_book_choice: bool = True
    resurrection: ResurrectionStatus = Field(
        default_factory=lambda: ResurrectionStatus(allowed=False, reason="Not dead"))
    ac_descending: int
    ac_ascending: int
    unarmored_ac_descending: int
    unarmored_ac_ascending: int
    ac_system: str
    ac_lines: list[SheetACLine]
    ac_has_conditional: bool
    thac0: int
    # Descending AC with the attack matrix only: the THAC0 row, AC 9 .. -3
    # (``attack_bonus.attack_matrix_row``, the one source of the AC list for the
    # live, retainer and print sheets). Empty under the other AC systems.
    attack_matrix: list[MatrixCell] = Field(default_factory=list)
    attack_bonus: int
    attack_lines: list[SheetAttackLine]
    attack_has_conditional: bool
    # High-level play (PB p93): martial classes attack 2/3/4 times a round at
    # 20th/25th/30th level. 1 otherwise.
    attacks_per_round: int = 1
    individual_initiative: bool
    initiative_modifier: int
    initiative_lines: list[SheetAttackLine]
    initiative_has_conditional: bool
    # Feature notes on the initiative line ("Decisiveness: wins tied
    # initiative"); left out while empty.
    initiative_notes: list[str] = []

    saves: list[SheetSave]
    situational_saves: list[SheetSituationalSave]

    languages: list[str]
    literacy: str                    # "illiterate" / "basic" / "literate"
    broken_speech: bool              # INT 3 — speaks only in broken sentences
    movement_base: int               # effective exploration move (after encumbrance)
    movement_encounter: int          # = movement_base // 3
    movement_overland: int           # miles/day = exploration // 5, or Travel Points
    movement_unencumbered: int       # race base, for "before encumbrance" reference
    carried_weight_cn: int | None    # None when encumbrance is "none"
    armor_movement_class: str        # "none" / "leather" / "metal"
    current_weight_band: str | None  # human-readable band label, None in basic/none modes
    encumbrance_table: EncumbranceTable | None  # full threshold table for the sheet
    slot_encumbrance: SlotEncumbranceView | None = None   # slot mode only

    race_features: list[SheetFeature]
    class_features: list[SheetFeature]

    equipped: list[EquippedRow]
    inventory: list[str]
    attacks: list[AttackProfile]
    weapon_sets: list[WeaponSetView] = Field(default_factory=list)

    secondary_skills: list[str]
    # What the sheet calls them: a kindred's "Background" (DPB p19).
    secondary_skills_label: str = "Secondary skill"
    # d6 skills (None, and so left out, when the character has none).
    skills: list[SkillRow] | None = None
    # The classes' printed skills tables at their Levels (percentile thief
    # skills, PB p66); left out while empty.
    skill_tables: list[SkillTableView] = Field(default_factory=list)
    # The classes' turning tables at their Levels (turning the undead, PB
    # p50); left out while empty.
    turning: list[TurningView] = Field(default_factory=list)
    proficiencies: ProficiencyView | None
    weapon_proficiency_active: bool
    weapon_qualities_reference: list[WeaponQualityRef]

    magic_items: list[MagicItemView]
    spells: list[SpellClassView]
    spell_lists: list[SpellListBlock] = Field(default_factory=list)
    mental_powers: list[MentalPowersBlock] = Field(default_factory=list)
    # The Grimoire page shows: something can be cast now (``casts_now``).
    grimoire: bool = False
    innate_abilities: list[InnateAbilityRow] = Field(default_factory=list)
    spell_sources: list[SpellSourceView] = Field(default_factory=list)
    valuables: ValuablesView = Field(default_factory=lambda: ValuablesView(
        gems=[], jewellery=[], total_value=0))
    ammo: list[AmmoRow] = Field(default_factory=list)
    ammo_load_options: dict[str, list[AmmoOption]] = Field(default_factory=dict)
    companions: CompanionsBlock | None = None
    # Companion grants (beast master, hunter, steed, familiar...): None with none.
    bonds: BondsBlock | None = None
    # Planned and built strongholds (player characters only; None on a retainer).
    strongholds: StrongholdsBlock | None = None
    # Hired specialists (player characters only; None on a retainer).
    specialists: SpecialistsBlock | None = None
    race_id: str = ""
    retainer_class_options: list[dict] = Field(default_factory=list)
    retainer_race_options: list[dict] = Field(default_factory=list)
    other_possessions: list[str] = Field(default_factory=list)
    notes: str = ""

    coins: dict[str, int] = Field(default_factory=dict)   # {"pp":..,"gp":..,...}
    treasure_value_gp: int = 0
    treasure_weight_cn: int = 0
    carrying_treasure: bool = False
    max_load: int = MAX_LOAD
    item_meta: dict[str, ItemMeta] = Field(default_factory=dict)  # catalog id → glyph

    inventory_groups: list[TopLevelGroup] = Field(default_factory=list)
    total_wealth_gp: int = 0

    armor_tailorable: bool = False   # equipped body armour can be tailored (full plate)
    armor_tailored: bool = True      # and is currently fitted to this wearer

    pending_rest_heal: int | None = None
    strict_mode: bool = False

    # Age (always editable) and the Age and Lifespan rule's lifespan, set only
    # when this viewer may see it (aose/engine/age.lifespan_shown).
    age: int | None = None
    lifespan: int | None = None
    lifespan_reached: bool = False
    # An immortal kindred under the Age and Lifespan rule (a DW elf or
    # grimalkin, DPB p37, p41): no lifespan, and the sheet says so.
    immortal: bool = False

    enabled_optional_rules: list[str]
    encumbrance_mode: str
    encumbrance_description: str

    # Unspent level-up selections (proficiency slots, talent picks).
    level_choices: list = Field(default_factory=list)
    # Weapon options for the inline proficiency picker (base types only).
    proficiency_weapon_options: list = Field(default_factory=list)
    # Whether that picker offers "specialise" (Weapon specialisation, martial).
    proficiency_can_specialise: bool = False
    # Available talent options per group id, keyed by group_id.
    talent_options: dict = Field(default_factory=dict)
    # Group id -> die for each level-up group with a roll table and picks
    # left (glamours, runes): the picker offers a Roll beside the select.
    talent_rolls: dict[str, str] = Field(default_factory=dict)
    # Grant rolls made at reached Levels (runes granted), lowest Level first.
    grant_roll_results: list[GrantRollRow] = Field(default_factory=list)
    # The referee's modifier on those rolls under Strict Mode (A83), set by
    # the web layer from the campaign; the player's picker shows it.
    grant_roll_modifier: int = 0


def _coins_dict(spec) -> dict[str, int]:
    """Aggregate all coin stacks into a {denom: total_count} dict (all locations)."""
    totals: dict[str, int] = {"pp": 0, "gp": 0, "ep": 0, "sp": 0, "cp": 0}
    for s in spec.coins:
        totals[s.denom] = totals.get(s.denom, 0) + s.count
    return totals


def _summarize_modifier(m) -> str:
    """Return a human-readable one-line description of a Modifier."""
    t = m.target
    if t.startswith("ability:"):
        ab = t.split(":", 1)[1]
        return (
            f"{ab} → {m.value}"
            if m.op in ("set", "set_min", "set_max")
            else f"{ab} {'+' if m.value >= 0 else ''}{m.value}"
        )
    if t == "ac":
        return f"+{m.value} AC" if m.op == "add" else f"AC {m.value}"
    if t == "save:all":
        return f"+{m.value} all saves" if m.op == "add" else f"saves {m.value}"
    if t.startswith("save:"):
        cat = t.split(":", 1)[1]
        return f"+{m.value} {cat} save" if m.op == "add" else f"{cat} save {m.value}"
    if t == "attack":
        return f"+{m.value} to hit"
    if t == "damage":
        return f"+{m.value} damage"
    if t == "carry_capacity":
        return f"+{m.value} cn capacity"
    if t == "thac0":
        return f"THAC0 {m.value}" if m.op != "add" else f"+{m.value} THAC0"
    return f"{t} {m.op} {m.value}"


def _magic_bonus_summary(item) -> list[str]:
    """Return mechanical bullet-points for a plain-inventory magic weapon or armour."""
    from aose.models import Armor, Weapon
    out: list[str] = []
    if isinstance(item, Weapon) and item.magic_bonus:
        out.append(f"+{item.magic_bonus} to hit & damage")
        if item.conditional_bonus:
            out.append(
                f"+{item.magic_bonus + item.conditional_bonus.bonus}"
                f" vs {item.conditional_bonus.vs}"
            )
    if isinstance(item, Armor) and item.magic_bonus:
        out.append(f"+{item.magic_bonus} AC")
    return out


def magic_items_view(
    magic_items: list[MagicItemInstance],
    inventory: list[str],
    data: GameData,
) -> list[MagicItemView]:
    """Build the Magic Items view rows from raw instance + inventory lists.

    (a) Every ``MagicItemInstance`` → a row with instance_id set; summary
        combines catalog.modifiers + inst.extra_modifiers via
        ``_summarize_modifier``.
    (b) Plain-inventory items whose catalog ``.magic`` is True → a row with
        instance_id None; deduped by catalog_id; summary via
        ``_magic_bonus_summary``.

    This is the canonical implementation.  ``_magic_items`` is a thin wrapper
    so ``build_sheet`` stays unchanged; the wizard can call this helper directly
    with raw draft lists.
    """
    views: list[MagicItemView] = []

    # Instance-tracked magic items (equippable / charged)
    for inst in magic_items:
        catalog = catalog_item(inst, data)
        is_magic = isinstance(catalog, MagicItem)
        summary = (
            [_summarize_modifier(m) for m in catalog.modifiers] if is_magic else []
        ) + [_summarize_modifier(m) for m in inst.extra_modifiers]
        if is_disguised_id(inst.catalog_id):
            summary = []   # disguised: bonuses apply, but the row doesn't spell them out
        views.append(MagicItemView(
            instance_id=inst.instance_id,
            catalog_id=inst.catalog_id,
            name=catalog.name if catalog else inst.catalog_id,
            description=catalog.description if catalog else None,
            equippable=bool(is_magic and catalog.equippable),
            equipped=inst.equipped,
            charges_remaining=inst.charges_remaining,
            charges_max=inst.charges_max,
            note=inst.note,
            modifier_summary=summary,
            cost_gp=int(catalog.cost_gp) if catalog else 0,
        ))

    # Plain-inventory magic items (deduped by catalog_id; V1 has no count field)
    seen: set[str] = set()
    for item_id in inventory:
        if item_id in seen:
            continue
        item = data.items.get(item_id)
        if item is None or not getattr(item, "magic", False):
            continue
        seen.add(item_id)
        views.append(MagicItemView(
            instance_id=None,
            catalog_id=item_id,
            name=item.name,
            description=item.description,
            equippable=False,
            equipped=False,
            charges_remaining=None,
            charges_max=None,
            note="",
            modifier_summary=_magic_bonus_summary(item),
            cost_gp=int(item.cost_gp),
        ))

    return views


def _magic_items(spec: CharacterSpec, data: GameData) -> list[MagicItemView]:
    """Thin wrapper — delegates to the public ``magic_items_view`` helper."""
    inv = [i.catalog_id for i in spec.items if i.location.kind == "carried"]
    return magic_items_view(spec.magic_items, inv, data)


def enchanted_items_view(enchanted, data: GameData,
                         allowed_weapons: "WeaponAllowance | None" = None,
                         allowed_armor: "set[str] | str" = "all",
                         allow_shields: bool = True, *,
                         ruleset: RuleSet) -> list[MagicItemView]:
    """Build Magic-Items rows for EnchantedInstance items.  Each resolves to a
    synthetic weapon/armour for its display name; the summary combines the
    enchantment's magic_bonus, passive modifiers, and per-instance
    extra_modifiers.  All enchanted items are equippable, but ``class_allowed``
    reflects whether the wearer's class may actually use the base item — via the
    same ``class_allows`` predicate the mundane inventory rows use, so the Equip
    button is hidden (→ "Not usable") for gear the class can't wield.  ``detail``
    is the item's stats card under ``ruleset`` (the owner's): material,
    condition and magic bonus, its own weight and price."""
    from aose.engine.shop import class_allows
    views: list[MagicItemView] = []
    for inst in enchanted:
        # Ammunition has its own count/load/detail UI; never offer Equip or
        # render it a second time as wearable enchanted equipment.
        if isinstance(catalog_item(inst, data), Ammunition):
            continue
        ench = data.enchantments.get(inst.enchantment_id)
        resolved = effective_item(inst, data)
        name = resolved.name if resolved is not None else inst.enchantment_id
        summary: list[str] = []
        if ench is not None and ench.magic_bonus:
            if ench.kind == "weapon":
                summary.append(f"+{ench.magic_bonus} to hit & damage")
                if ench.conditional_bonus:
                    summary.append(
                        f"+{ench.magic_bonus + ench.conditional_bonus.bonus}"
                        f" vs {ench.conditional_bonus.vs}")
            else:
                summary.append(f"+{ench.magic_bonus} AC")
        if ench is not None:
            summary += [_summarize_modifier(m) for m in ench.modifiers]
        summary += [_summarize_modifier(m) for m in inst.extra_modifiers]
        disguised = is_disguised_id(inst.enchantment_id)
        if disguised:
            summary = []   # disguised: bonuses apply, but the row doesn't spell them out
        shown = (effective_item(inst.model_copy(update={"enchantment_id": None}), data)
                 if disguised else resolved)
        views.append(MagicItemView(
            instance_id=inst.instance_id,
            catalog_id=inst.catalog_id,
            name=name,
            description=ench.description if ench is not None else None,
            equippable=True,
            equipped=inst.equip is not None,
            charges_remaining=inst.charges_remaining,
            charges_max=inst.charges_max,
            note=inst.note,
            modifier_summary=summary,
            class_allowed=class_allows(
                resolved, allowed_weapons, allowed_armor, allow_shields),
            category="enchanted",
            detail=_instance_card(inst, shown, data, ruleset) if shown is not None else None,
        ))
    return views


def _class_summary(spec: CharacterSpec, data: GameData) -> str:
    parts = []
    for entry in spec.classes:
        cls = data.classes[entry.class_id]
        parts.append(f"{cls.name} {entry.level}")
    return " / ".join(parts)


def _xp_to_next(spec: CharacterSpec, data: GameData) -> tuple[int | None, int | None]:
    """Legacy single-class shim kept for the existing CharacterSheet fields.

    Multi-class characters return (None, None) here — read ``sheet.advancement``
    instead for the per-class story.  All cap/limit logic now lives in
    :mod:`aose.engine.leveling`.
    """
    if len(spec.classes) != 1:
        return None, None
    from aose.engine.leveling import class_advancement
    adv = class_advancement(spec, data, spec.classes[0])
    if adv.at_max:
        return None, None
    return adv.next_level, adv.next_threshold


def _feature_row(feat, source: str, data: GameData, spec: CharacterSpec) -> SheetFeature:
    spell_id = getattr(feat, "spell_id", None)
    detail = spell_card(data.spells[spell_id], terms=data.game.terms) if spell_id in (data.spells or {}) else None
    referee = bool((getattr(feat, "mechanical", None) or {}).get("referee_option"))
    innate_id = feat.id if getattr(feat, "daily_uses", None) is not None else None
    return SheetFeature(name=feat.name, text=feature_text(feat, spec), source=source,
                        spell_detail=detail, referee_option=referee, innate_id=innate_id)


def _feature_visible(feat, spec: CharacterSpec) -> bool:
    """The sheet lists a feature exactly when the engine applies it
    (``features.feature_applies``: its ``mechanical.requires_rule`` in play)."""
    return feature_applies(feat, spec)


def _race_features(spec: CharacterSpec, data: GameData) -> list[SheetFeature]:
    if _is_race_as_class(spec, data) or spec.monster is not None:
        return []   # a monster NPC's stat block is self-contained
    race = data.races[spec.race_id]
    source = f"{data.game.terms.race}: {race.name}"   # ParticularsSheet strips this prefix
    # a kindred trait gained at a later Level (DW p33 gaze) shows once reached
    rows = [_feature_row(f, source, data, spec)
            for f in race.features
            if f.sheet and race_feature_reached(f, spec) and _feature_visible(f, spec)]
    # each chosen option, then its tiers reached at the character's Level
    rows += [_feature_row(f, source, data, spec)
             for o in selected_options(race, spec.feature_choices)
             if race_feature_reached(o, spec) and _feature_visible(o, spec)
             for f in (o, *reached_tiers(o, race_level(spec), spec))]
    return rows


def _class_features(spec: CharacterSpec, data: GameData) -> list[SheetFeature]:
    """Class features and chosen options; for a monster NPC (a normal-human
    retainer), the abilities of its stat block in their place."""
    out: list[SheetFeature] = []
    monster = data.monsters.get(spec.monster.monster_id) if spec.monster else None
    if monster is not None:
        return [_feature_row(a, monster.name, data, spec) for a in monster.abilities]
    for entry in spec.classes:
        cls = data.classes[entry.class_id]
        for f in cls.features:
            if f.gained_at_level <= entry.level and _feature_visible(f, spec):
                out.append(_feature_row(f, f"Class: {cls.name}", data, spec))
        for o in selected_options(cls, spec.feature_choices):
            if _feature_visible(o, spec):
                out.append(_feature_row(o, f"Class: {cls.name}", data, spec))
                out += [_feature_row(t, f"Class: {cls.name}", data, spec)
                        for t in reached_tiers(o, entry.level, spec)]
    return out


_WEAPON_SLOTS = {"main_hand", "off_hand"}


def _equipped(spec: CharacterSpec, data: GameData) -> list[EquippedRow]:
    """Worn items (armour / shield / barding) only. Weapon slots render as
    attack profiles, not as worn rows — including them double-renders the weapon.
    A shield also lives in a hand slot but makes no attack profile, so it stays."""
    from aose.models import Weapon
    rows: list[EquippedRow] = []
    for inst in spec.items:
        if inst.equip is None:
            continue
        item = effective_item(inst, data)
        if inst.equip in _WEAPON_SLOTS and (item is None or isinstance(item, Weapon)):
            continue
        name = item.name if item is not None else inst.catalog_id
        rows.append(EquippedRow(slot=inst.equip, item_name=name, item_id=inst.instance_id,
                                catalog_id=inst.catalog_id,
                                weight_cn=item_weight_cn(item) if item is not None else 0))
    return rows


def _inventory(spec: CharacterSpec, data: GameData) -> list[str]:
    return [(eff.name if eff is not None else i.catalog_id)
            for i in spec.items if i.location.kind == "carried"
            for eff in [effective_item(i, data)]]


def _enabled_optional_rules(rs: RuleSet, data: GameData, *, separate: bool = True) -> list[str]:
    """Names of the rules a character plays with: a non-default AC system,
    then every pick-any rule switched on (core in book order, then supplements
    the game doesn't pin).
    ``separate`` is False for a demihuman-class character: the race-and-class
    rules (``sources.RACE_AND_CLASS_RULES``) never apply to it, so aren't listed."""
    from aose.engine.sources import RACE_AND_CLASS_RULES
    if not separate:
        rs = rs.model_copy(update={rule: False for rule in RACE_AND_CLASS_RULES})
    catalogue = data.optional_rules
    labels = []
    ac = next((options for field, _n, options in catalogue.choices() if field == "ac_system"), [])
    if rs.ac_system != RuleSet.model_fields["ac_system"].default:
        labels += [o.name for o in ac if o.id == rs.ac_system]
    for row in catalogue.rows():
        if isinstance(row, CatalogueRule) and row.setting is not None and getattr(rs, row.setting):
            labels.append(row.name)
    # A supplement rule the game pins isn't optional there (DW p19 pins the
    # rolled kit, CC2's Quick equipment), so it isn't listed.
    pinned = data.game.pinned_rules
    return labels + [label for field, label in OPTIONAL_RULE_LABELS.items()
                     if getattr(rs, field) and field not in pinned]


def _proficiency_view(spec: CharacterSpec, data: GameData) -> "ProficiencyView | None":
    """Per-weapon proficiency view for the sheet.  None when the rule is off."""
    from aose.engine.proficiency import (
        category_for_classes,
        penalty_for_classes,
        penalty_in_force,
        slots_spent,
        specialisation_in_force,
        total_proficiency_slots,
    )
    from aose.models import Weapon

    if not spec.ruleset.weapon_proficiency:
        return None

    classes = [data.classes[e.class_id] for e in spec.classes if e.class_id in data.classes]
    pairs = [(data.classes[e.class_id], e.level) for e in spec.classes
             if e.class_id in data.classes]
    use_variable = spec.ruleset.variable_weapon_damage
    specialise = specialisation_in_force(spec.ruleset)
    weapons: list[ProficientWeaponView] = []
    for wid in spec.weapon_proficiencies:
        item = data.items.get(wid)
        if not isinstance(item, Weapon):
            continue
        weapons.append(ProficientWeaponView(
            id=item.id,
            name=item.type_name or item.name,
            damage=(item.damage.variable if use_variable else item.damage.default),
            specialised=specialise and wid in spec.weapon_specialisations,
        ))
    weapons.sort(key=lambda w: w.name)
    return ProficiencyView(
        category=category_for_classes(classes) if classes else "non_martial",
        penalty=((penalty_for_classes(classes) if classes else -5)
                 if penalty_in_force(spec.ruleset) else None),
        slots_total=total_proficiency_slots(pairs),
        slots_spent=slots_spent(spec),
        weapons=weapons,
    )


def _weapon_qualities_reference(spec: CharacterSpec, data: GameData) -> list[WeaponQualityRef]:
    """Quality definitions for qualities present on the character's equipped or
    owned weapons — for the in-game reference block."""
    from aose.models import Weapon

    present: set[str] = set()
    for inst in spec.items:
        item = effective_item(inst, data)
        if not isinstance(item, Weapon):    # gear that is also a weapon (a flask)
            item = item.as_weapon() if hasattr(item, "as_weapon") else None
        if item is not None:
            present.update(item.quality_ids)
    refs = [
        WeaponQualityRef(id=q.id, name=q.name, description=q.description)
        for qid in sorted(present)
        if (q := data.qualities.get(qid)) is not None
    ]
    return refs


def _is_race_as_class(spec: CharacterSpec, data: GameData) -> bool:
    """True when the character's (single) class is race-locked to their race.

    Multi-class characters never trigger this — the subtitle would still need
    to surface the race separately from each class. Thin alias over the engine
    predicate so the sheet and the modifier pipeline agree on what counts.
    """
    return is_race_as_class(spec, data)


def _cult_note(spell, data: GameData) -> dict:
    """``cult_name`` / ``replaces_name`` for a cult spell, else empty."""
    cult = data.cults.get(spell.cult) if getattr(spell, "cult", None) else None
    if cult is None:
        return {}
    replaced = next((data.spells[a.replaces] for a in cult.alternative_spells
                     if a.spell == spell.id and a.replaces in data.spells), None)
    return {"cult_name": cult.name, "replaces_name": replaced.name if replaced else None}


def _spell_entry(spell, data: GameData | None = None, *, terms=None) -> SpellEntryView:
    return SpellEntryView(
        id=spell.id, name=spell.name, level=spell.level,
        description=spell.description, reversible=spell.reversible,
        reverse_name=spell.reverse_name if spell.reversible else None,
        detail=spell_card(spell, terms=data.game.terms if data else terms),
        **(_cult_note(spell, data) if data else {}),
    )


def faith_view(spec: CharacterSpec, data: GameData) -> tuple[FaithView | None, bool, list[dict]]:
    """(faith, offer, options): the active cult with its earned marks; whether
    this clerical caster may join or change faith; the cards to choose from."""
    from aose.engine.cults import active_cult, available_cults, clerical_entries, marks_earned
    from aose.sheet.faith import cult_card, faith_groups, ordinal
    classes = [data.classes[e.class_id] for e in spec.classes if e.class_id in data.classes]
    cult = active_cult(spec, data)
    faith = None
    if cult is not None:
        faith = FaithView(
            card=cult_card(cult, data, classes),
            marks_earned=[{"level": lvl, "ordinal": ordinal(lvl), "text": text}
                          for lvl, text in marks_earned(spec, data, cult)])
    cults = available_cults(spec.ruleset, data) if clerical_entries(spec, data) else []
    if not cults:
        return faith, False, []
    groups = faith_groups(cults, data, classes)
    for group in groups:                 # the character's own alignment, too
        for card in group["cults"]:
            if card["blocked"] is None and spec.alignment not in card["alignments"]:
                card["blocked"] = f"Worshippers must be {card['alignments_label']}"
    return faith, True, groups


def _slot_display_name(spell, reversed: bool) -> str:
    if reversed:
        return spell.reverse_name or f"{spell.name} (reversed)"
    return spell.name


def spells_view(spec: CharacterSpec, data: GameData, *, strict: bool = False) -> list[SpellClassView]:
    """One block per casting class entry; shared by the live sheet and the
    wizard review.  Arcane blocks expose learnable spells; divine know their
    whole accessible list.  Memorized spells are grouped into per-level slot
    rows (filled slots + free count)."""
    out: list[SpellClassView] = []
    int_score = int(effective_abilities(spec, data)[Ability.INT])
    for entry in spec.classes:
        cls = data.classes[entry.class_id]
        ctype = spell_engine.caster_type_of(cls, data)
        if ctype is None or ctype == "mental":
            continue
        known = spell_engine.known_spells(entry, cls, data, spec.ruleset,
                                          cult=active_cult(spec, data))
        caps = spell_engine.memorizable_slots(entry, cls, data, spec.ruleset)
        groups: list[SpellLevelGroup] = []
        for level in sorted(caps):
            filled = [
                SlotView(
                    index=i,
                    spell_id=slot.spell_id,
                    name=data.spells[slot.spell_id].name,
                    display_name=_slot_display_name(data.spells[slot.spell_id], slot.reversed),
                    level=slot.level,
                    reversible=data.spells[slot.spell_id].reversible,
                    reversed=slot.reversed,
                    spent=slot.spent,
                    detail=spell_card(data.spells[slot.spell_id], reversed=slot.reversed, terms=data.game.terms),
                )
                for i, slot in enumerate(entry.slots)
                if slot.spell_id is not None
                and slot.level == level
                and slot.spell_id in data.spells
            ]
            groups.append(SpellLevelGroup(
                level=level, cap=caps[level],
                free=caps[level] - len(filled), slots=filled,
            ))
        is_arcane = ctype == "arcane"
        learnable = spell_engine.learnable_spells(entry, cls, data, spec.ruleset)
        if data.game.spell_books.study.failure_scope == "level":   # A79: a failed study bars it
            learnable = [s for s in learnable
                         if not spell_source_engine.study_barred(entry, s.id)]
        starting_left = 0
        if spec.ruleset.advanced_spell_books:
            left = {cantrip: spell_engine.starting_spells_left(
                        entry, cls, data, spec.ruleset, int_score, cantrip=cantrip)
                    for cantrip in (False, True)}
            starting_left = left[False] + left[True]
            learnable = [s for s in learnable if left[s.level == 0] > 0]
        out.append(SpellClassView(
            class_id=entry.class_id,
            class_name=cls.name,
            caster_type=ctype,
            can_learn=is_arcane,
            can_forget=(
                is_arcane
                and not spec.ruleset.advanced_spell_books
                and not strict
            ),
            known=[_spell_entry(s, data) for s in known],
            slot_groups=groups,
            learnable=[_spell_entry(s, terms=data.game.terms) for s in learnable],
            starting_left=starting_left,
            **_book_targets(spec, data, cls),
        ))
    return out


def _book_targets(spec: CharacterSpec, data: GameData, cls,
                  spell_id: str | None = None) -> dict:
    """The book choices for a learned spell (A74; the Mentor form, or
    research's final week for ``spell_id``): empty unless learning writes into
    a book in this game."""
    if not spell_source_engine.learning_writes_book(cls, data, spec.ruleset):
        return {}
    targets = [BookTarget(id=s.instance_id, name=_default_source_name(s))
               for s in spell_source_engine.books_with_room(spec, data, spell_id)]
    languages: list[LanguageOption] = []
    # Simple spell books (DPB p78): the one book, or a blank book with none.
    simple = spec.ruleset.simple_spell_books and spell_source_engine.the_book(spec, data)
    blank = None if simple else spell_source_engine.blank_book(spec, data)
    if blank is not None:
        item = catalog_item(blank, data)
        targets.append(BookTarget(id=spell_source_engine.NEW_BOOK,
                                  name=f"{item.name if item else 'Blank book'}: a new book"))
        languages = [LanguageOption(id=l, name=display_name(l, data.languages))
                     for l in sorted(spell_source_engine.character_languages(spec, data))]
    return {"book_targets": targets, "book_languages": languages}




def _scroll_spell_rows(spec: CharacterSpec, data: GameData,
                       ctype: str) -> dict[int, list[SpellRow]]:
    """Castable-by-type scrolls turned into per-level SpellRows (one per
    scroll+spell). Charges become ready pips; not-yet-castable scrolls are
    locked with a reason."""
    by_level: dict[int, list[SpellRow]] = {}
    scroll_n = 0
    for source in spec.spell_sources:
        if source.kind != "scroll" or source.caster_type != ctype:
            continue
        scroll_n += 1
        label = source.name or f"scroll {scroll_n}"
        reason = spell_source_engine.scroll_cast_block_reason(source, spec, data)
        counts: dict[str, int] = {}
        order: list[str] = []
        for e in source.entries:
            if e.spell_id not in counts:
                order.append(e.spell_id)
            counts[e.spell_id] = counts.get(e.spell_id, 0) + 1
        for sid in order:
            spell = data.spells.get(sid)
            if spell is None:
                continue
            by_level.setdefault(spell.level, []).append(SpellRow(
                spell_id=sid, name=spell.name, display_name=spell.name,
                level=spell.level, description=spell.description,
                detail=spell_card(spell, terms=data.game.terms),
                source_label=label, source_kind="scroll",
                modal_id=f"modal-scroll-{source.instance_id}-{sid}",
                ready=counts[sid], spent=0,
                castable=reason is None, block_reason=reason,
                scroll_instance_id=source.instance_id,
                **_spell_extras(spell, f"modal-scroll-{source.instance_id}-{sid}",
                                race_level(spec)),
            ))
    return by_level


def _spell_extras(spell, modal_id: str, level: int, rev: bool = False) -> dict:
    """SpellRow fields for a spell's dice, duration and effects at caster
    ``level``: {} for a spell with none, so its row dumps as before."""
    from aose.engine import effects as effect_engine
    dice_rows = [SpellDiceView(key=f"{modal_id}:{i}", label=r.label, kind=r.kind,
                               expr=effect_engine.roll_label(r, effect_engine.roll_expr(r, level)),
                               note=r.note)
                 for i, r in enumerate(spell.rolls) if r.reversed == rev]
    duration = effect_engine.parse_duration(spell.duration)
    if duration is not None and duration.sides:
        dice_rows.append(SpellDiceView(key=f"{modal_id}:d", label="Duration", kind="duration",
                                       expr=duration.expr(level)))
    choices = [SpellEffectChoice(effect=i, name=n, reversed=r)
               for i, n, r in effect_engine.effect_choices(spell) if r == rev]
    if not dice_rows and not choices and duration is None:
        return {}
    return {"caster_level": level, "dice": dice_rows, "effects": choices,
            "duration_text": duration.expr(level) if duration is not None else ""}


def _routed_innate(spec: CharacterSpec, data: GameData):
    """(innate_ability, caster_type, spell) for innate abilities whose spell maps
    to an arcane/divine list. Non-spell innate (and spells on no known list) are
    left to innate_view."""
    out = []
    for ab in _innate_abilities(spec, data):
        if not ab.spell_id:
            continue
        spell = data.spells.get(ab.spell_id)
        if spell is None:
            continue
        ctype = spell_source_engine._spell_caster_type(spell, data)
        if ctype in ("arcane", "divine"):
            out.append((ab, ctype, spell))
    return out


def _class_spell_rows(entry, cls, data, ruleset, ctype, cult=None):
    """(rows_by_level, caps_by_level, used_by_level) for one casting class."""
    caps = spell_engine.memorizable_slots(entry, cls, data, ruleset)
    known = spell_engine.known_spells(entry, cls, data, ruleset, cult=cult)
    known_ids = {s.id for s in known}
    ready: dict[tuple[int, str, bool], int] = {}
    spent: dict[tuple[int, str, bool], int] = {}
    ready_idx: dict[tuple[int, str, bool], list[int]] = {}
    spent_idx: dict[tuple[int, str, bool], list[int]] = {}
    used_by_level: dict[int, int] = {}
    for i, slot in enumerate(entry.slots):
        if slot.spell_id is None:
            continue
        key = (slot.level, slot.spell_id, slot.reversed)
        if slot.spent:
            spent[key] = spent.get(key, 0) + 1
            spent_idx.setdefault(key, []).append(i)
        else:
            ready[key] = ready.get(key, 0) + 1
            ready_idx.setdefault(key, []).append(i)
        used_by_level[slot.level] = used_by_level.get(slot.level, 0) + 1

    def _row(spell, level: int, rev: bool) -> SpellRow:
        key = (level, spell.id, rev)
        return SpellRow(
            spell_id=spell.id, name=spell.name,
            display_name=_slot_display_name(spell, rev),
            level=spell.level, reversible=spell.reversible, reversed=rev,
            description=spell.description, detail=spell_card(spell, reversed=rev, terms=data.game.terms),
            source_label=cls.name, source_kind="class",
            modal_id=f"modal-spell-{entry.class_id}-{spell.id}-{'r' if rev else 'n'}",
            known=spell.id in known_ids,
            ready=ready.get(key, 0), spent=spent.get(key, 0),
            class_id=entry.class_id,
            ready_slots=ready_idx.get(key, []), spent_slots=spent_idx.get(key, []),
            **_cult_note(spell, data),
            **_spell_extras(spell, f"modal-spell-{entry.class_id}-{spell.id}-{'r' if rev else 'n'}",
                            entry.level, rev),
        )

    rows_by_level: dict[int, list[SpellRow]] = {}
    for level in sorted(caps):
        rows: list[SpellRow] = []
        memo_keys = {(sid, rev)
                     for (lv, sid, rev) in list(ready) + list(spent) if lv == level}
        if ctype == "arcane":
            level_known = [s for s in known if s.level == level]
            known_at = {s.id for s in level_known}
            for s in level_known:
                rows.append(_row(s, level, False))
            for (sid, rev) in sorted(memo_keys):
                if not rev and sid in known_at:
                    continue
                s = data.spells.get(sid)
                if s is not None:
                    rows.append(_row(s, level, rev))
        else:
            for (sid, rev) in sorted(memo_keys):
                s = data.spells.get(sid)
                if s is not None:
                    rows.append(_row(s, level, rev))
        rows_by_level[level] = rows
    return rows_by_level, dict(caps), used_by_level


def spell_lists_view(spec: CharacterSpec, data: GameData) -> list[SpellListBlock]:
    """One block per caster type (arcane/divine), merging every casting class,
    every scroll, and every spell-backed innate ability into a single per-level
    list of unified SpellRows. Source labels are shown only when a block draws
    from 2+ distinct sources."""
    ruleset = spec.ruleset
    rows: dict[str, dict[int, list[SpellRow]]] = {}
    caps: dict[str, dict[int, int]] = {}
    used: dict[str, dict[int, int]] = {}
    labels: dict[str, set[str]] = {}

    def _bucket(ctype: str) -> None:
        rows.setdefault(ctype, {})
        caps.setdefault(ctype, {})
        used.setdefault(ctype, {})
        labels.setdefault(ctype, set())

    # 1) classes
    for entry in spec.classes:
        cls = data.classes[entry.class_id]
        ctype = spell_engine.caster_type_of(cls, data)
        if ctype not in ("arcane", "divine"):
            continue
        _bucket(ctype)
        rbl, cbl, ubl = _class_spell_rows(entry, cls, data, ruleset, ctype,
                                          cult=active_cult(spec, data))
        for lv, rws in rbl.items():
            rows[ctype].setdefault(lv, []).extend(rws)
            if rws:
                labels[ctype].add(cls.name)
        for lv, c in cbl.items():
            caps[ctype][lv] = caps[ctype].get(lv, 0) + c
        for lv, u in ubl.items():
            used[ctype][lv] = used[ctype].get(lv, 0) + u

    # 2) scrolls (Task 2 fills _scroll_spell_rows; for now it returns {} and is a no-op)
    for ctype in ("arcane", "divine"):
        for lv, rws in _scroll_spell_rows(spec, data, ctype).items():
            if not rws:
                continue
            _bucket(ctype)
            rows[ctype].setdefault(lv, []).extend(rws)
            for r in rws:
                labels[ctype].add(r.source_label)

    # 3) spell-backed innate (Task 3 fills _routed_innate; for now returns [])
    for ab, ctype, spell in _routed_innate(spec, data):
        _bucket(ctype)
        rows[ctype].setdefault(spell.level, []).append(SpellRow(
            spell_id=ab.spell_id, name=spell.name, display_name=spell.name,
            level=spell.level, description=spell.description,
            detail=spell_card(spell, terms=data.game.terms),
            source_label=ab.source, source_kind="innate",
            modal_id=f"modal-innate-{ab.id}",
            ready=ab.remaining, spent=ab.used,
            ability_id=ab.id, max_uses=ab.max_uses, used=ab.used,
            ability_text=ab.text, spell_detail=spell_card(spell, terms=data.game.terms),
            period=ab.period,
            **_spell_extras(spell, f"modal-innate-{ab.id}", race_level(spec)),
        ))
        labels[ctype].add(ab.source)

    out: list[SpellListBlock] = []
    for ctype in ("arcane", "divine"):
        if ctype not in rows:
            continue
        all_levels = set(rows[ctype]) | set(caps[ctype])
        levels: list[SpellListLevel] = []
        for lv in sorted(all_levels):
            lvl_rows = sorted(rows[ctype].get(lv, []),
                              key=lambda r: (r.name, r.source_label, r.reversed))
            levels.append(SpellListLevel(
                level=lv, cap=caps[ctype].get(lv, 0),
                used=used[ctype].get(lv, 0), rows=lvl_rows))
        out.append(SpellListBlock(
            caster_type=ctype, show_labels=len(labels[ctype]) > 1, levels=levels))
    return out




def casts_now(spec: CharacterSpec, data: GameData,
              blocks: list[SpellListBlock], powers: list[MentalPowersBlock]) -> bool:
    """Whether the character can cast something now: a class with a spell slot
    at its level ("Once a cleric has proven their faith (from 2nd level)"; a half-elf's
    arcane spells begin at 2nd), a spell-like innate ability, a scroll it can
    cast, or mental powers. A class whose casting is still to come doesn't
    count, so its Grimoire page stays hidden until then."""
    if powers:
        return True
    for entry in spec.classes:
        cls = data.classes.get(entry.class_id)
        if cls is not None and spell_engine.caster_type_of(cls, data) in ("arcane", "divine") \
                and spell_engine.accessible_levels(entry, cls, data, spec.ruleset):
            return True
    return any(row.source_kind == "innate" or (row.source_kind == "scroll" and row.castable)
               for block in blocks for level in block.levels for row in level.rows)


def mental_powers_view(spec: CharacterSpec, data: GameData) -> list[MentalPowersBlock]:
    """One block per mental caster class: known powers, addable powers, and the
    daily-use pool (2 x level activations)."""
    out: list[MentalPowersBlock] = []
    for entry in spec.classes:
        cls = data.classes[entry.class_id]
        if spell_engine.caster_type_of(cls, data) != "mental":
            continue
        cap = spell_engine.powers_known_cap(entry, cls)
        known = [
            MentalPowerRow(power_id=s.id, name=s.name, detail=spell_card(s, terms=data.game.terms))
            for s in spell_engine.known_spells(entry, cls, data)
        ]
        addable = [
            MentalPowerRow(power_id=s.id, name=s.name, detail=spell_card(s, terms=data.game.terms))
            for s in spell_engine.learnable_spells(entry, cls, data)
        ]
        total = spell_engine.power_pool(entry)
        out.append(MentalPowersBlock(
            class_id=entry.class_id, class_name=cls.name, cap=cap,
            known=known, addable=addable, can_add=len(known) < cap,
            uses_total=total, uses_used=entry.powers_used,
            uses_remaining=max(0, total - entry.powers_used),
        ))
    return out


def innate_view(spec: CharacterSpec, data: GameData) -> list[InnateAbilityRow]:
    routed = {ab.id for ab, _ctype, _spell in _routed_innate(spec, data)}
    rows: list[InnateAbilityRow] = []
    for ab in _innate_abilities(spec, data):
        if ab.id in routed:
            continue
        detail = spell_card(data.spells[ab.spell_id], terms=data.game.terms) if ab.spell_id in data.spells else None
        rows.append(InnateAbilityRow(
            id=ab.id, name=ab.name, text=ab.text, source=ab.source,
            max_uses=ab.max_uses, used=ab.used, remaining=ab.remaining,
            spell_detail=detail, period=ab.period,
        ))
    return rows


def _first_arcane_class_id(spec: CharacterSpec, data: GameData) -> str | None:
    for entry in spec.classes:
        cls = data.classes.get(entry.class_id)
        if cls is not None and spell_engine.caster_type_of(cls, data) == "arcane":
            return entry.class_id
    return None


def _default_source_name(source) -> str:
    if source.name:
        return source.name
    kind = "Spell Book" if source.kind == "spellbook" else "Scroll"
    n = len(source.entries)
    return f"{kind} ({n} spell{'s' if n != 1 else ''})"


def spell_sources_view(spec: CharacterSpec, data: GameData,
                       location=None) -> list[SpellSourceView]:
    """One row per owned spell book / scroll, with per-spell cast/copy flags.

    ``can_cast`` (scrolls): the character has a class matching the scroll's caster
    type.  ``can_copy`` (advanced rule only): arcane caster, arcane source, spell
    castable-level + on-list + not known + not failed on this source.

    When ``location`` is given, only sources at that ``StorageLocation`` are
    returned.  Omit to return all sources (retainer/wizard sheet use case)."""
    arcane_cid = _first_arcane_class_id(spec, data)
    arcane_entry = None
    arcane_cls = None
    if arcane_cid is not None:
        arcane_entry = next(e for e in spec.classes if e.class_id == arcane_cid)
        arcane_cls = data.classes[arcane_cid]

    study_on = spell_source_engine.study_available(spec.ruleset, data)
    language_gate = data.game.spell_books.study.language_gate
    # only the study language gate reads the character's tongues here
    languages = (spell_source_engine.character_languages(spec, data)
                 if study_on and language_gate and arcane_entry is not None
                 and spec.spell_sources else None)
    out: list[SpellSourceView] = []
    for source in spec.spell_sources:
        if location is not None and source.location != location:
            continue
        castable = spell_source_engine.can_cast_scroll(source, spec, data)
        grimoire = catalog_item(source, data) if source.catalog_id else None
        is_grimoire = isinstance(grimoire, Grimoire)
        # Arcane scrolls AND arcane spell books (a captured grimoire) are
        # unreadable until deciphered with Read Magic; divine scrolls are not.
        # A premade grimoire is unlocked by a week's study instead.
        can_read = (source.caster_type == "arcane"
                    and not is_grimoire
                    and not source.unlocked
                    and spell_source_engine.ready_read_magic_slot(spec, data) is not None)
        copyable: set[str] = set()
        if study_on and arcane_entry is not None:
            copyable = spell_source_engine.copyable_spell_ids(
                source, arcane_entry, arcane_cls, data, languages=languages,
                to_hand=spell_source_engine.to_hand(spec, source))
        entries: list[SpellSourceEntryView] = []
        for e in source.entries:
            spell = data.spells.get(e.spell_id)
            written = (spell.reverse_name or spell.name) if spell and e.reversed                 else (spell.name if spell else e.spell_id)
            entries.append(SpellSourceEntryView(
                spell_id=e.spell_id,
                name=written,
                reversed=e.reversed,
                level=spell.level if spell else 0,
                copy_failed=e.copy_failed or (
                    arcane_entry is not None
                    and spell_source_engine.study_barred(arcane_entry, e.spell_id)),
                can_cast=castable,
                can_copy=e.spell_id in copyable,
                detail=spell_card(spell, reversed=e.reversed, terms=data.game.terms) if spell else None,
            ))
        out.append(SpellSourceView(
            instance_id=source.instance_id,
            kind=source.kind,
            caster_type=source.caster_type,
            name=_default_source_name(source),
            author=source.author,
            grimoire=is_grimoire,
            description=(grimoire.description or "") if is_grimoire else "",
            language=(display_name(source.language, data.languages)
                      if is_grimoire or (source.kind == "scroll" and source.caster_type == "divine")
                      or (language_gate and source.kind == "spellbook")
                      else ""),
            unlocked=source.unlocked,
            can_read=can_read,
            arcane_class_id=arcane_cid,
            entries=entries,
        ))
    return out


def spell_source_add_options(data: GameData, ruleset: RuleSet) -> SpellSourceAddOptions:
    """Selectable spells for the Add-document form, grouped for the UI, filtered
    by the active ruleset: only lists whose source content is enabled are shown,
    and level-0 cantrips appear only when the Cantrips optional rule is on."""
    from aose.engine.sources import content_available

    def list_enabled(lid: str) -> bool:
        sl = data.spell_lists.get(lid)
        return sl is not None and content_available(sl, ruleset)

    def offered(s) -> bool:
        # Cantrips (level-0 spells) are only available under the Cantrips rule.
        return ruleset.cantrips or s.level > 0

    arcane_list_ids = {lid for lid, sl in data.spell_lists.items()
                       if sl.caster_type == "arcane" and list_enabled(lid)}
    divine_list_ids = {lid for lid, sl in data.spell_lists.items()
                       if sl.caster_type == "divine" and list_enabled(lid)}

    arcane_lists: list[SpellSourceOptionGroup] = []
    for lid in sorted(arcane_list_ids):
        sl = data.spell_lists[lid]
        spells = sorted(
            (s for s in data.spells.values() if lid in s.spell_lists and offered(s)),
            key=lambda s: (s.level, s.name),
        )
        arcane_lists.append(SpellSourceOptionGroup(
            list_id=lid, label=sl.name, caster_type="arcane",
            spells=[_spell_entry(s, terms=data.game.terms) for s in spells],
        ))

    def bucket(list_ids) -> list[SpellEntryView]:
        spells = sorted(
            (s for s in data.spells.values()
             if set(s.spell_lists) & list_ids and offered(s)),
            key=lambda s: (s.level, s.name),
        )
        return [_spell_entry(s, terms=data.game.terms) for s in spells]

    # The game's first-listed tongue first (OSE Common, Dolmenwood Woldish), then by name.
    first = next(iter(data.languages.names), None)
    langs = sorted(data.languages.names.items(),
                   key=lambda kv: (kv[0] != first, kv[1]))
    return SpellSourceAddOptions(
        advanced=spell_source_engine.study_available(ruleset, data),
        book_language=data.game.spell_books.study.language_gate,
        arcane_lists=arcane_lists,
        arcane_spells=bucket(arcane_list_ids),
        divine_spells=bucket(divine_list_ids),
        languages=[LanguageOption(id=k, name=v) for k, v in langs],
    )


def valuables_view(spec: CharacterSpec) -> ValuablesView:
    """Gem stacks + jewellery pieces with computed values, plus the section
    total.  Weightless — never touches encumbrance."""
    gems = [
        GemRow(
            instance_id=g.instance_id, value=g.value, count=g.count,
            label=g.label, stack_value=valuables_engine.gem_stack_value(g),
        )
        for g in spec.gems
    ]
    jewellery = [
        JewelleryRow(
            instance_id=j.instance_id, value=j.value, damaged=j.damaged,
            label=j.label, effective_value=valuables_engine.jewellery_value(j),
        )
        for j in spec.jewellery
    ]
    gems.sort(key=lambda r: (-r.value, r.label))
    jewellery.sort(key=lambda r: (-r.value, r.label))
    return ValuablesView(
        gems=gems, jewellery=jewellery,
        total_value=valuables_engine.total_value(spec),
    )


def _instance_card(inst, item, data: GameData, ruleset) -> DetailCard:
    """An owned thing's card: its composed item, its own weight and price."""
    from aose.engine.items import instance_price_cp
    return item_card(item, price_cp=instance_price_cp(inst, data, ruleset),
                     weight_cn=item_weight_cn(item),
                     variable_damage=ruleset.variable_weapon_damage, ruleset=ruleset)


def _ammo_row(inst, data: GameData, ruleset) -> AmmoRow:
    """One ammunition row, wherever the stack sits (carried, stashed, stowed in
    a container): a power cell's ``whole_stack`` / ``unlimited`` ride along."""
    from aose.engine.ammo import resolve_ammo
    base = effective_item(inst, data)
    return AmmoRow(
        instance_id=inst.instance_id, name=resolve_ammo(inst, data)["name"],
        count=inst.count, magic=inst.enchantment_id is not None,
        whole_stack=bool(getattr(base, "separate_stacks", False)),
        unlimited=bool(getattr(base, "unlimited", False)),
        detail=_instance_card(inst, base, data, ruleset) if base is not None else None)


def ammo_view(spec, data: GameData) -> tuple[list[AmmoRow], dict[str, list[AmmoOption]]]:
    """Build ammo rows and per-launcher load options from ``spec.items``."""
    from aose.engine.ammo import accepts, resolve_ammo
    from aose.models import Weapon

    ammo_items = [i for i in spec.items if isinstance(catalog_item(i, data), Ammunition)]

    ammo_rows = [_ammo_row(inst, data, spec.ruleset) for inst in ammo_items]

    attacks = attack_profiles(spec, data)
    load_options: dict[str, list[AmmoOption]] = {}
    for prof in attacks:
        weapon = data.items.get(prof.weapon_id)
        if weapon is None or not isinstance(weapon, Weapon) or not weapon.accepts_ammo:
            continue
        opts = []
        for inst in ammo_items:
            base = catalog_item(inst, data)
            if isinstance(base, Ammunition) and accepts(weapon, base):
                v = resolve_ammo(inst, data)
                opts.append(AmmoOption(instance_id=inst.instance_id, name=v["name"],
                                       count=inst.count))
        if opts and prof.manageable_item_id:
            load_options[prof.manageable_item_id] = opts

    return ammo_rows, load_options


def _effect_str(m) -> str:
    """Human-readable effect for an ability modifier line."""
    if m.op == "add":
        return f"+{m.value}" if m.value >= 0 else f"−{abs(m.value)}"
    if m.op == "set":
        return f"set to {m.value}"
    if m.op == "set_min":
        return f"at least {m.value}"
    if m.op == "set_max":
        return f"at most {m.value}"
    return str(m.value)


def _labeled_ability_mods(spec: CharacterSpec, data: GameData) -> list[tuple]:
    """``(modifier, source_label)`` for every equipped item's ``ability:*``
    modifier. The label is the modifier's own ``source`` if set, else the
    catalog/enchantment display name."""
    out: list[tuple] = []
    for inst in spec.magic_items:
        if not inst.equipped:
            continue
        catalog = catalog_item(inst, data)
        name = getattr(catalog, "name", inst.catalog_id)
        item_mods = list(catalog.modifiers) if isinstance(catalog, MagicItem) else []
        item_mods += list(inst.extra_modifiers)
        out += [(m, m.source or name) for m in item_mods if m.target.startswith("ability:")]
    for inst in spec.items:
        if inst.equip is None or inst.enchantment_id is None:
            continue
        ench = data.enchantments.get(inst.enchantment_id)
        name = getattr(ench, "name", inst.enchantment_id)
        ench_mods = list(ench.modifiers) if ench is not None else []
        ench_mods += list(inst.extra_modifiers)
        out += [(m, m.source or name) for m in ench_mods if m.target.startswith("ability:")]
    # A race or class feature's situational ability grant (the elf's +2 CHA
    # with mortals, DPB p37) is a conditional line; it never changes the score.
    from aose.engine.features import feature_modifiers
    out += [(m, m.source) for m in feature_modifiers(spec, data)
            if m.target.startswith("ability:") and m.condition is not None]
    return out


def _level_choice_extras(spec: CharacterSpec, data: GameData) -> dict:
    """Compute level_choices, proficiency_weapon_options, and talent_options
    for the CharacterSheet."""
    from aose.engine.level_choices import all_capacities
    from aose.models import Weapon as _W
    from aose.engine.proficiency import base_weapon_id as _bwid, allowed_weapon_ids as _awi

    caps = all_capacities(spec, data)

    # Weapon options for the proficiency picker.
    prof_weapon_opts: list = []
    allow_special = False
    if any(c.kind == "proficiency" for c in caps):
        from aose.engine.proficiency import equipment_profiles as _ep
        classes = _ep(spec, data)
        from aose.engine.features import kindred_bar as _kb
        allowed = _awi(classes, data, spec.ruleset, bar=_kb(spec, data))
        from aose.engine.proficiency import MAX_SPECIALISATIONS, specialisation_allowed
        allow_special = (specialisation_allowed(classes, spec.ruleset)
                         and len(spec.weapon_specialisations) < MAX_SPECIALISATIONS)
        for w in sorted(

            (i for i in data.items.values() if isinstance(i, _W) and _bwid(i) == i.id),
            key=lambda w: w.name,
        ):
            if allowed.allows(w) and (rule_allows(w, spec.ruleset)
                                      or w.id in spec.weapon_proficiencies):
                if w.id in spec.weapon_proficiencies and (
                    not allow_special or w.id in spec.weapon_specialisations
                ):
                    continue
                prof_weapon_opts.append({"id": w.id, "name": w.type_name or w.name})

    # Available options per talent group.
    from aose.engine.feature_choices import taken_options
    from aose.engine.level_choices import choice_group, choice_owners
    talent_opts: dict = {}
    talent_rolls: dict[str, str] = {}
    for c in caps:
        if c.kind != "talent":
            continue
        grp = choice_group(spec, data, c.group_id)
        if grp is None:
            continue
        if grp.roll_dice:
            talent_rolls[c.group_id] = grp.roll_dice
        # Its own picks, and any other group's from a shared table.
        already = (set(spec.feature_choices.get(c.group_id, []))
                   | taken_options(grp, choice_owners(spec, data), spec.feature_choices))
        from aose.engine.proficiency import specialisable_weapons
        # A weapon param picks from the weapons it may name (by name).
        weapon_choices = (specialisable_weapons(spec, data)
                          if any(o.param and o.param.kind == "weapon" for o in grp.options)
                          else [])
        talent_opts[c.group_id] = [
            {"id": o.id, "name": o.name,
             "param": (o.param.model_dump() if o.param else None)}
            | ({"weapons": weapon_choices} if o.param and o.param.kind == "weapon" else {})
            for o in grp.options
            if (o.repeatable or o.id not in already)   # DW p64: may be taken again
            and not (o.excluded_when_rule and getattr(spec.ruleset, o.excluded_when_rule, False))
        ]

    return {
        "level_choices": caps,
        "proficiency_weapon_options": prof_weapon_opts,
        "proficiency_can_specialise": allow_special,
        "talent_options": talent_opts,
        "talent_rolls": talent_rolls,
        "grant_roll_results": [
            GrantRollRow(name=gr.name, level=lvl, total=total, text=row.text)
            for gr, lvl, total, row in grant_roll_engine.results(spec, data)],
    }


def _retainer_class_options(spec: CharacterSpec, data: GameData) -> list[dict]:
    """What a retainer may be hired as: hireable monsters first (a 0-level
    normal human: ``monster: true``, no level), then the hireable classes."""
    from aose.engine.retainers import retainer_class_ids, retainer_monster_ids
    ids = retainer_class_ids(spec, data)
    from aose.engine.alignment import allowed_alignments
    order = ["law", "neutral", "chaos"]
    monsters = [{"id": m.id, "name": m.name, "monster": True, "alignments": order}
                for m in sorted(data.monsters.values(), key=lambda m: m.name)
                if m.id in retainer_monster_ids(data)]
    return monsters + [
        {"id": c.id, "name": c.name, "monster": False,
         "alignments": [a for a in order if a in allowed_alignments([c])]}
        for c in data.classes.values()
        if c.id in ids
    ]


def _retainer_race_options(spec: CharacterSpec, data: GameData) -> list[dict]:
    """Race choices for a race-and-class retainer hire (content-filtered).
    Empty for a demihuman-class character, whose retainers have no
    separately-chosen race.

    Each dict carries ``allowed`` (list of class ids valid for this race) and
    ``caps`` (dict of class_id → level cap) so the client can filter the class
    dropdown without a round-trip."""
    from aose.engine.sources import race_available, class_allowed_for_race, class_level_cap, separate_race
    from aose.engine.retainers import retainer_class_ids, retainer_monster_ids
    if not separate_race(spec):
        return []
    avail = retainer_class_ids(spec, data)
    monsters = [data.monsters[mid] for mid in sorted(retainer_monster_ids(data))]
    result = []
    for r in sorted(data.races.values(), key=lambda r: r.name):
        if not race_available(r, spec.ruleset):
            continue
        # a monster that is a PC race (the normal human) is offered under it
        allowed = sorted([m.id for m in monsters if m.race_id == r.id]
                         + [cid for cid in avail if class_allowed_for_race(cid, r, spec.ruleset)])
        caps = {cid: cap for cid in avail
                if (cap := class_level_cap(r, cid, spec.ruleset)) is not None}
        result.append({"id": r.id, "name": r.name, "allowed": allowed, "caps": caps})
    return result


# Parts of a retainer's own CharacterSheet the retainer view never reads: its
# inventory lives in the PC's inventory_groups (kind "retainer"), it hires no
# retainers of its own, and it has no shop or proficiency pickers. Its talent
# and grant-roll pickers (and its carried spell books) it does show.
_RETAINER_SHEET_EXCLUDE = {
    "inventory_groups", "companions", "strongholds", "specialists", "retainer_class_options",
    "retainer_race_options", "inventory", "valuables",
    "proficiency_weapon_options", "proficiency_can_specialise",
    "level_up_modals",
    "encumbrance_table", "ammo_load_options",
}


def _retainer_cards(spec: CharacterSpec, data: GameData, *, strict: bool = False) -> list:
    from aose.sheet.companions_view import RetainerCard
    from aose.engine.shop import _build_row
    cards = []
    for r in spec.retainers:
        rs = build_sheet(r.spec, data, reveal=True, strict=strict, retainer=True)   # already disguised above; recursive; bounded (retainer.spec.retainers is empty)
        from aose.engine.retainers import promotion_class_ids, referee_promotes
        from aose.engine.retainer_pay import offer_of, terms_text
        from aose.engine.detail import gp_value
        from aose.engine.death import is_dead
        monster = data.monsters.get(r.spec.monster.monster_id) if r.spec.monster else None
        race_name = data.races[r.spec.race_id].name if r.spec.race_id in data.races else ""
        if monster is not None:
            descriptor, xp = monster.name, r.spec.monster.xp
            # Strict Mode: the referee promotes a townsfolk (A97), from the
            # campaign page; the owner's card offers no Promote.
            promote = ([] if strict and referee_promotes(r, data) else
                       [{"id": cid, "name": data.classes[cid].name}
                        for cid in sorted(promotion_class_ids(r, spec, data),
                                          key=lambda c: data.classes[c].name)])
        else:
            entry = r.spec.classes[0]
            cls = data.classes.get(entry.class_id)
            descriptor = f"{race_name} {cls.name} {entry.level}".strip() if cls else ""
            xp, promote = entry.xp, []
        equipped_names = {inst.equip: eff.name
                         for inst in r.spec.items
                         if inst.equip is not None
                         for eff in [effective_item(inst, data)] if eff is not None}
        inv_rows = [_build_row(i.catalog_id, i.count, data, inst=i, ruleset=r.spec.ruleset)
                    for i in r.spec.items if i.location.kind == "carried"]
        inv_rows.sort(key=lambda x: x.name)
        cards.append(RetainerCard(
            id=r.id, name=r.spec.name, descriptor=descriptor, monster=monster is not None,
            promote_options=promote,
            ac_descending=rs.ac_descending, ac_ascending=rs.ac_ascending,
            hp_current=rs.current_hp, hp_max=rs.max_hp, thac0=rs.thac0,
            saves={s.name: s.modified for s in rs.saves},
            equipped=equipped_names,
            loyalty=r.loyalty, role=r.role, inventory=inv_rows, xp=xp,
            wage_gp=gp_value(r.wage_cp), share=r.share, terms_text=terms_text(r),
            days_paid=r.days_paid, wages_paid_gp=gp_value(r.wages_paid_cp),
            shares_paid_gp=r.shares_paid_cp / 100, alive=not is_dead(r.spec, data),
            offer=offer_of(r, data), earns_xp=monster is None or monster.earns_xp,
            sheet=rs.model_dump(exclude=_RETAINER_SHEET_EXCLUDE)))
    return cards


def _with_retainers(block, spec: CharacterSpec, data: GameData, class_options=None, *,
                    strict: bool = False):
    from aose.sheet.companions_view import CompanionsBlock
    from aose.engine.ability_mods import max_retainers
    cards = _retainer_cards(spec, data, strict=strict)
    if block is None and not cards and not class_options:
        return None
    block = block or CompanionsBlock()
    block.retainers = cards
    cha = int(spec.abilities.get(Ability.CHA, 9))
    block.max_retainers = max_retainers(cha)
    from aose.engine.shop import coins_at_cp
    from aose.engine.death import is_dead
    from aose.engine.detail import gp_value
    block.daily_gp = gp_value(sum(r.wage_cp for r in spec.retainers if not is_dead(r.spec, data)))
    block.stashed_gp = coins_at_cp(spec, "stashed") / 100
    block.carried_gp = coins_at_cp(spec, "carried") / 100
    return block


def _instance_row(inst, data, aw=None, aa="all", ash=True, *,
                  two_weapon=False, eligible=False, off_full=False, ruleset):
    """One InventoryRow for a single ItemInstance, always carrying its real
    instance_id + category. The single per-instance row builder — every place
    that renders an ItemInstance (loose, equipped, container/animal/vehicle
    contents) goes through here so action forms always target the instance.
    Named by its material and condition; priced under ``ruleset`` (the owner's)."""
    from aose.engine.shop import _build_row
    r = _build_row(inst.catalog_id, inst.count, data, aw, aa, ash,
                   two_weapon=two_weapon, eligible=eligible, off_full=off_full,
                   inst=inst, ruleset=ruleset)
    cat = "enchanted" if inst.enchantment_id is not None else "item"
    return r.model_copy(update={"instance_id": inst.instance_id, "category": cat})


def _item_rows_at(spec, loc, data, aw, aa, ash, *, two_weapon, eligible, gargantua):
    """Per-instance InventoryRows for plain items at ``loc``.  One row per
    ItemInstance (equippables stay distinct; stackables are already one merged
    instance).  Each row carries its real instance_id + category='item'."""
    off_full = any(i.equip == "off_hand" for i in spec.items)
    rows = []
    for inst in spec.items:
        if inst.enchantment_id is not None or inst.location != loc:
            continue
        if isinstance(catalog_item(inst, data), Ammunition):
            continue
        if inst.equip is not None:
            continue   # equipped rows are built separately
        rows.append(_instance_row(inst, data, aw, aa, ash, two_weapon=two_weapon,
                                  eligible=eligible, off_full=off_full,
                                  ruleset=spec.ruleset))
    rows.sort(key=lambda r: r.name)
    return rows


def _equipped_item_rows(spec, data, aw, aa, ash, *, two_weapon, eligible, gargantua):
    """Per-instance InventoryRows for equipped plain items (slot occupants)."""
    rows = []
    for inst in spec.items:
        if inst.equip is None or inst.enchantment_id is not None:
            continue
        rows.append(_instance_row(inst, data, aw, aa, ash,
                                  two_weapon=two_weapon, eligible=eligible,
                                  ruleset=spec.ruleset))
    rows.sort(key=lambda r: r.name)
    return rows


def build_inventory_groups(spec: CharacterSpec, data: GameData) -> list[TopLevelGroup]:
    """Build the top-level inventory groups for the sheet (Carried, Stashed, each
    carrier/retainer).  Each group contains equipped rows, loose rows, coin rows,
    treasure rows (gems/jewellery), and container views for its location."""
    from aose.models import Container as _Container
    from aose.models.storage import StorageLocation
    from aose.engine.proficiency import equipment_profiles

    def _owner_allowances(owner: CharacterSpec):
        """The (weapons, armour, shields) allowance triple for a character — the
        inputs the enchanted/magic view needs to compute ``class_allowed``."""
        from aose.engine.features import kindred_bar
        from aose.engine.proficiency import gear_gates
        gates = gear_gates(equipment_profiles(owner, data), data, owner.ruleset,
                           bar=kindred_bar(owner, data))
        return gates["allowed_weapons"], gates["allowed_armor"], gates["allow_shields"]

    from aose.engine.proficiency import two_weapon_eligible as _twe
    from aose.engine.features import one_handed_two_handed_weapons as _oth
    _pc_aw, _pc_aa, _pc_as = _owner_allowances(spec)
    _pc_classes = [data.classes[e.class_id] for e in spec.classes if e.class_id in data.classes]
    _pc_eligible = _twe(_pc_classes)
    _pc_gargantua = _oth(spec, data)

    # ``world`` is whose record holds the treasure: the PC's (default) or a
    # retainer's own spec (where their Carried is ``kind="carried"``).
    def _coin_rows(loc: StorageLocation, world=None) -> list[CoinRow]:
        return [CoinRow(denom=s.denom, count=s.count)
                for s in (world or spec).coins if s.location == loc and s.count > 0]

    def _gem_rows(loc: StorageLocation, world=None) -> list:
        return [
            GemRow(instance_id=g.instance_id, value=g.value, count=g.count,
                   label=g.label, stack_value=valuables_engine.gem_stack_value(g))
            for g in (world or spec).gems if g.location == loc
        ]

    def _jewellery_rows(loc: StorageLocation, world=None) -> list:
        return [
            JewelleryRow(instance_id=j.instance_id, value=j.value, damaged=j.damaged,
                         label=j.label, effective_value=valuables_engine.jewellery_value(j))
            for j in (world or spec).jewellery if j.location == loc
        ]

    def _container_views_from(source: list, loc: StorageLocation,
                              owner_items=None, world=None) -> list[ContainerView]:
        """Build ContainerView list; owner_items defaults to spec.items for PC,
        pass retainer.spec.items for retainer containers (and ``world`` = the
        retainer's spec, whose treasure/magic/sources are stowed there)."""
        w = world or spec
        items_list = owner_items if owner_items is not None else spec.items
        views = []
        for c in source:
            if c.location != loc:
                continue
            catalog = catalog_item(c, data)
            if not isinstance(catalog, _Container):
                continue
            here = StorageLocation(kind="container", id=c.instance_id)
            container_items = [i for i in items_list if i.location == here]
            plain_items = [i for i in container_items
                           if i.enchantment_id is None
                           and not isinstance(catalog_item(i, data), Ammunition)]
            content_rows = sorted(
                [_instance_row(i, data, ruleset=w.ruleset) for i in plain_items],
                key=lambda r: r.name,
            )
            raw_used = sum(
                item_weight_cn(eff) * i.count
                for i in container_items
                for eff in [effective_item(i, data)] if eff is not None
            )
            ammo_here = [i for i in container_items
                         if isinstance(catalog_item(i, data), Ammunition)]
            stowed_ammo_rows = [_ammo_row(inst, data, spec.ruleset) for inst in ammo_here]
            ench_here = [i for i in container_items if i.enchantment_id is not None]
            views.append(ContainerView(
                instance_id=c.instance_id, catalog_id=c.catalog_id,
                name=catalog.name, state=loc.kind,
                capacity_cn=catalog.capacity_cn, used_cn=raw_used,
                weight_multiplier=catalog.weight_multiplier,
                own_weight_cn=catalog.weight_cn,
                effective_weight_cn=(
                    catalog.weight_cn + int(catalog.weight_multiplier * raw_used)
                    if loc.kind == "carried" else 0
                ),
                contents=content_rows, detail=item_card(catalog),
                stowed_coins=_coin_rows(here, w),
                stowed_gems=_gem_rows(here, w),
                stowed_jewellery=_jewellery_rows(here, w),
                stowed_magic=magic_items_view(
                    [mi for mi in w.magic_items if mi.location == here], [], data),
                stowed_enchanted=enchanted_items_view(
                    ench_here, data, _pc_aw, _pc_aa, _pc_as, ruleset=w.ruleset),
                stowed_ammo=stowed_ammo_rows,
                stowed_spell_sources=spell_sources_view(w, data, here),
                slot_fill=(SlotFill(used=container_slots(w, c, data),
                                    capacity=catalog.slot_capacity)
                           if slot_mode(w) else None),
            ))
        return views

    def _carrier_container_views(loc: StorageLocation, owner_items=None) -> list[ContainerView]:
        return _container_views_from(spec.containers, loc, owner_items)

    def _plain_items_at(items_list, kind: str) -> list:
        """Non-enchanted, non-ammo items at location kind."""
        return [i for i in items_list
                if i.location.kind == kind
                and i.enchantment_id is None
                and not isinstance(catalog_item(i, data), Ammunition)]

    def _enchanted_at(items_list, loc: StorageLocation) -> list:
        return [i for i in items_list if i.enchantment_id is not None and i.location == loc]

    def _ammo_rows_at(ammo_by_iid: dict, items_list, loc: StorageLocation) -> list:
        return [ammo_by_iid[i.instance_id]
                for i in items_list
                if isinstance(catalog_item(i, data), Ammunition)
                and i.location == loc and i.instance_id in ammo_by_iid]

    # Per-instance row builders (replace catalog-collapsed inv_view for carried/stashed/equipped)
    carried_loc = StorageLocation(kind="carried")
    stashed_loc = StorageLocation(kind="stashed")
    _eq_kwargs = dict(two_weapon=spec.ruleset.two_weapon_fighting,
                      eligible=_pc_eligible, gargantua=_pc_gargantua)
    pc_equipped_rows = _equipped_item_rows(spec, data, _pc_aw, _pc_aa, _pc_as, **_eq_kwargs)
    pc_carried_rows = _item_rows_at(spec, carried_loc, data, _pc_aw, _pc_aa, _pc_as, **_eq_kwargs)
    pc_stashed_rows = _item_rows_at(spec, stashed_loc, data, _pc_aw, _pc_aa, _pc_as, **_eq_kwargs)
    groups: list[TopLevelGroup] = []

    # ── Carried ───────────────────────────────────────────────────────────────
    pc_attacks = attack_profiles(spec, data)
    pc_worn = _equipped(spec, data)
    all_ammo_rows, _ = ammo_view(spec, data)
    _ammo_by_iid = {r.instance_id: r for r in all_ammo_rows}
    carried_magic_insts = [mi for mi in spec.magic_items if mi.location == carried_loc]
    all_carried_magic = magic_items_view(carried_magic_insts, [], data)
    pc_magic_equipped = [mi for mi in all_carried_magic if mi.equipped]
    pc_magic_unequipped = [mi for mi in all_carried_magic if not mi.equipped]
    pc_enchanted = enchanted_items_view(
        _enchanted_at(spec.items, carried_loc), data, _pc_aw, _pc_aa, _pc_as,
        ruleset=spec.ruleset)
    pc_spell_sources = spell_sources_view(spec, data, carried_loc)
    pc_ammo = _ammo_rows_at(_ammo_by_iid, spec.items, carried_loc)
    groups.append(TopLevelGroup(
        kind="carried", label=spec.name,
        caps=OwnerCaps(has_equipped=True, can_wield=True, can_stash=True,
                       class_filter_equip=True, bucket_label="Carried"),
        has_equipped=bool(pc_attacks or pc_worn or pc_magic_equipped),
        equipped=pc_equipped_rows,
        equipped_attacks=pc_attacks,
        equipped_worn=pc_worn,
        equipped_magic=pc_magic_equipped,
        loose=pc_carried_rows,
        coins=_coin_rows(carried_loc),
        treasure_gems=_gem_rows(carried_loc),
        treasure_jewellery=_jewellery_rows(carried_loc),
        containers=_container_views_from(spec.containers, carried_loc),
        magic_items=pc_magic_unequipped,
        enchanted=pc_enchanted,
        spell_sources=pc_spell_sources,
        ammo=pc_ammo,
    ))

    # ── Stashed ───────────────────────────────────────────────────────────────
    groups.append(TopLevelGroup(
        kind="stashed", label="Stashed",
        caps=OwnerCaps(has_equipped=False, can_wield=False, can_stash=False,
                       bucket_label="Stowed"),
        loose=pc_stashed_rows,
        coins=_coin_rows(stashed_loc),
        treasure_gems=_gem_rows(stashed_loc),
        treasure_jewellery=_jewellery_rows(stashed_loc),
        containers=_container_views_from(spec.containers, stashed_loc),
        magic_items=magic_items_view(
            [mi for mi in spec.magic_items if mi.location == stashed_loc], [], data),
        enchanted=enchanted_items_view(
            _enchanted_at(spec.items, stashed_loc), data, _pc_aw, _pc_aa, _pc_as,
                ruleset=spec.ruleset),
        ammo=_ammo_rows_at(_ammo_by_iid, spec.items, stashed_loc),
        spell_sources=spell_sources_view(spec, data, stashed_loc),
    ))

    # ── Animals ───────────────────────────────────────────────────────────────
    for animal in spec.animals:
        animal_loc = StorageLocation(kind="animal", id=animal.instance_id)
        catalog = catalog_item(animal, data)
        label = animal.name or (catalog.name if catalog else animal.catalog_id)
        animal_plain = _plain_items_at(spec.items, "animal")
        animal_plain = [i for i in animal_plain if i.location == animal_loc]
        barding = ([_build_row(animal.armor_id, 1, data, ruleset=spec.ruleset).model_copy(
                        update={"instance_id": animal.instance_id + "_barding",
                                "category": "item"})]
                   if animal.armor_id else [])
        barding_worn = (
            [EquippedRow(slot="barding",
                         item_name=(data.items[animal.armor_id].name
                                    if animal.armor_id in data.items else animal.armor_id),
                         # the modal key of the worn row (``equipped`` below)
                         item_id=animal.instance_id + "_barding",
                         catalog_id=animal.armor_id,
                         weight_cn=(item_weight_cn(data.items[animal.armor_id])
                                    if animal.armor_id in data.items else 0))]
            if animal.armor_id else []
        )
        groups.append(TopLevelGroup(
            kind="animal", id=animal.instance_id, label=label,
            caps=OwnerCaps(has_equipped=True, can_wield=False, can_stash=False,
                           bucket_label="Carried"),
            has_equipped=bool(barding_worn), equipped=barding,
            equipped_worn=barding_worn,
            loose=sorted([_instance_row(i, data, ruleset=spec.ruleset)
                          for i in animal_plain], key=lambda r: r.name),
            coins=_coin_rows(animal_loc),
            treasure_gems=_gem_rows(animal_loc),
            treasure_jewellery=_jewellery_rows(animal_loc),
            containers=_carrier_container_views(animal_loc),
            magic_items=magic_items_view(
                [mi for mi in spec.magic_items if mi.location == animal_loc], [], data),
            enchanted=enchanted_items_view(
                _enchanted_at(spec.items, animal_loc), data, _pc_aw, _pc_aa, _pc_as,
                ruleset=spec.ruleset),
            ammo=_ammo_rows_at(_ammo_by_iid, spec.items, animal_loc),
            spell_sources=spell_sources_view(spec, data, animal_loc),
        ))

    # ── Vehicles ──────────────────────────────────────────────────────────────
    for vehicle in spec.vehicles:
        vehicle_loc = StorageLocation(kind="vehicle", id=vehicle.instance_id)
        catalog = catalog_item(vehicle, data)
        label = vehicle.name or (catalog.name if catalog else vehicle.catalog_id)
        vehicle_plain = [i for i in spec.items
                         if i.location == vehicle_loc
                         and i.enchantment_id is None
                         and not isinstance(catalog_item(i, data), Ammunition)]
        # Mounted ship weapons are the vessel's equipped rows (as worn barding
        # is an animal's): Unequip takes one off into the hold.
        from aose.engine.companions import weapon_row_id
        mounted = [(weapon_row_id(vehicle.instance_id, i, wid), wid)
                   for i, wid in enumerate(vehicle.weapons)
                   if isinstance(data.items.get(wid), ShipWeapon)]
        groups.append(TopLevelGroup(
            kind="vehicle", id=vehicle.instance_id, label=label,
            caps=OwnerCaps(has_equipped=bool(getattr(catalog, "weapon_slots", None)),
                           can_wield=False, can_stash=False, bucket_label="Stowed"),
            has_equipped=bool(mounted),
            equipped=[_build_row(wid, 1, data, ruleset=spec.ruleset).model_copy(
                          update={"instance_id": row_id, "category": "item"})
                      for row_id, wid in mounted],
            equipped_worn=[EquippedRow(slot=data.items[wid].weapon_kind,
                                       item_name=data.items[wid].name, item_id=row_id,
                                       catalog_id=wid,
                                       weight_cn=item_weight_cn(data.items[wid]))
                           for row_id, wid in mounted],
            loose=sorted([_instance_row(i, data, ruleset=spec.ruleset)
                          for i in vehicle_plain], key=lambda r: r.name),
            coins=_coin_rows(vehicle_loc),
            treasure_gems=_gem_rows(vehicle_loc),
            treasure_jewellery=_jewellery_rows(vehicle_loc),
            containers=_carrier_container_views(vehicle_loc),
            magic_items=magic_items_view(
                [mi for mi in spec.magic_items if mi.location == vehicle_loc], [], data),
            enchanted=enchanted_items_view(
                _enchanted_at(spec.items, vehicle_loc), data, _pc_aw, _pc_aa, _pc_as,
                ruleset=spec.ruleset),
            ammo=_ammo_rows_at(_ammo_by_iid, spec.items, vehicle_loc),
            spell_sources=spell_sources_view(spec, data, vehicle_loc),
        ))

    # ── Retainers ─────────────────────────────────────────────────────────────
    for retainer in spec.retainers:
        ret_carried = StorageLocation(kind="carried")
        ret_stashed = StorageLocation(kind="stashed")
        ret_items = retainer.spec.items
        ret_coins = [CoinRow(denom=s.denom, count=s.count)
                     for s in retainer.spec.coins
                     if s.location == ret_carried and s.count > 0]
        ret_attacks = attack_profiles(retainer.spec, data)
        ret_worn = [
            EquippedRow(slot=inst.equip,
                        item_name=(eff.name if eff is not None else inst.catalog_id),
                        item_id=inst.instance_id, catalog_id=inst.catalog_id,
                        weight_cn=item_weight_cn(eff) if eff is not None else 0)
            for inst in ret_items
            for eff in [effective_item(inst, data)]
            if inst.equip is not None and inst.equip not in _WEAPON_SLOTS
        ]
        ret_equipped = [_instance_row(inst, data, ruleset=retainer.spec.ruleset).model_copy(
                            update={"count": 1, "category": "item"})
                        for inst in ret_items if inst.equip is not None]
        ret_containers = (
            _container_views_from(retainer.spec.containers, ret_carried, ret_items, retainer.spec) +
            _container_views_from(retainer.spec.containers, ret_stashed, ret_items, retainer.spec)
        )
        ret_all_ammo, _ = ammo_view(retainer.spec, data)
        ret_ammo_by_iid = {r.instance_id: r for r in ret_all_ammo}
        # worn/wielded gear is listed once, under Equipped
        ret_plain_carried = [i for i in _plain_items_at(ret_items, "carried") if i.equip is None]
        ret_loose = sorted([_instance_row(i, data, ruleset=retainer.spec.ruleset)
                            for i in ret_plain_carried], key=lambda r: r.name)
        groups.append(TopLevelGroup(
            kind="retainer", id=retainer.id, label=retainer.spec.name,
            caps=OwnerCaps(has_equipped=bool(ret_attacks or ret_worn),
                           can_wield=True, can_stash=False,
                           class_filter_equip=False, bucket_label="Carried"),
            has_equipped=bool(ret_attacks or ret_worn), equipped=ret_equipped,
            equipped_attacks=ret_attacks,
            equipped_worn=ret_worn,
            loose=ret_loose,
            coins=ret_coins,
            treasure_gems=_gem_rows(ret_carried, retainer.spec),
            treasure_jewellery=_jewellery_rows(ret_carried, retainer.spec),
            containers=ret_containers,
            magic_items=magic_items_view(
                [mi for mi in retainer.spec.magic_items if mi.location == ret_carried],
                [], data),
            enchanted=enchanted_items_view(
                _enchanted_at(ret_items, ret_carried), data,
                ruleset=retainer.spec.ruleset),
            ammo=_ammo_rows_at(ret_ammo_by_iid, ret_items, ret_carried),
            spell_sources=spell_sources_view(retainer.spec, data, ret_carried),
        ))

    return groups


def party_stash_group(stash, data: GameData, *, ruleset, reveal: bool = False):
    """A campaign's Party stash as an inventory pane (kind ``party``) plus the
    glyph/weight meta for its catalog ids.  Built like the personal Stashed
    pane from a throwaway world under the campaign's ``ruleset`` (so its
    game's own rules); unidentified things are disguised unless
    ``reveal``, and per-thing notes (a depositor's private jottings) are
    dropped, as in every campaign projection."""
    from aose.engine.identify import disguise
    from aose.engine.party_stash import stash_world
    world = stash_world(stash, ruleset=ruleset)
    for inst in [*world.items, *world.magic_items]:
        inst.note = ""
    shown, shown_data = (world, data) if reveal else disguise(world, data)
    group = next(g for g in build_inventory_groups(shown, shown_data) if g.kind == "stashed")
    group.kind, group.label = "party", "Party stash"
    return group, _item_meta(shown, shown_data)


def _weapon_sets(spec: CharacterSpec) -> list[WeaponSetView]:
    from aose.engine import loadouts
    return [WeaponSetView(n=n, numeral=loadouts.NUMERALS[n],
                          empty=loadouts.is_empty(spec.loadouts[n - 1]),
                          active=loadouts.matches(spec, spec.loadouts[n - 1]))
            for n in loadouts.SLOTS]


def _gear_warning(spec: CharacterSpec, data: GameData) -> str:
    """The sheet's line while disallowed armour or a shield is worn. It names
    each reached magical capability with no use to refuse (no ``daily_uses``:
    the bard's Counter Charm, A95); one with uses is refused when spent."""
    from aose.engine.features import iter_reached
    from aose.engine.proficiency import gear_blocks_magic
    if not gear_blocks_magic(spec, data):
        return ""
    standing = list(dict.fromkeys(
        feat.name for feat, _level, _src in iter_reached(spec, data)
        if getattr(feat, "magical", False) and getattr(feat, "daily_uses", None) is None))
    magic = "no magic" + (f", including {', '.join(standing)}" if standing else "")
    return ("Disallowed armour or shield: no capabilities that rely on stealth, "
            f"reactions or agility, and {magic} ({data.game.disallowed_gear.page}).")


def _deaths_door_fields(spec: CharacterSpec, data: GameData) -> dict:
    """The death's door panel's copy switches (GameProfile.deaths_door),
    only while the rule is on: off, every sheet keeps the defaults (and so
    leaves them out of its dump)."""
    if not spec.ruleset.deaths_door:
        return {}
    rules = data.game.deaths_door
    return {"dying_round": rules.each_round, "revival": rules.revival,
            "can_bind_wounds": rules.bind_wounds,
            "death_chance_text": (f"{rules.death_chance}-in-{rules.death_die}"
                                  if rules.each_round == "roll" else "")}


def build_sheet(spec: CharacterSpec, data: GameData, *, reveal: bool = False,
                strict: bool = False, retainer: bool = False,
                grant_roll_modifier: int = 0) -> CharacterSheet:
    """Assemble the live sheet.  Unidentified magic items are disguised unless
    ``reveal`` (the referee's campaign view) — see ``aose/engine/identify.py``.
    ``strict``: the character's campaign is in Strict Mode (looked up by the
    web layer; never part of the spec) — re-roll and forget controls lock.
    ``retainer``: a retainer's own sheet, which skips the player-character-only
    parts (strongholds, specialists). ``grant_roll_modifier``: the referee's
    modifier on grant rolls, from the campaign (shown only under ``strict``;
    a retainer rolls at 0)."""
    if not reveal:
        from aose.engine.identify import disguise
        spec, data = disguise(spec, data)
    from aose.engine.custom_spells import with_custom_spells
    data = with_custom_spells(data, spec)   # the player's own spells, this character only
    race = data.races[spec.race_id]
    _lifespan = lifespan_shown(spec, race, strict=strict, reveal=reveal)

    eff = effective_abilities(spec, data)
    mods = active_modifiers(spec, data)
    labeled_ability_mods = _labeled_ability_mods(spec, data)
    prime_abilities = {
        a.value
        for entry in spec.classes
        for a in data.classes[entry.class_id].prime_requisites
    }
    od_bonus, od_source = open_doors_category_bonus(spec, data)
    od_label = next((c.label for c in data.game.ability_columns[Ability.STR]
                     if c.id == "open_doors"), None)
    abilities = []
    for ab in ABILITY_ORDER:
        base = spec.abilities[ab]
        if ab == Ability.CON:
            base -= spec.resurrections   # permanent: 1 CON per return from death
        base -= spec.ability_losses.get(ab, 0)   # permanent: death's door (DPB p168)
        target = f"ability:{ab.value}"
        after_equip = (
            apply_modifiers(base, mods, target)
            if any(m.target == target for m in mods)
            else base
        )
        final = eff[ab]

        lines = [
            AbilityModLine(
                source=label,
                effect=_effect_str(m),
                conditional=m.condition is not None,
                note=(m.note or m.condition.replace("_", " ")) if m.condition else "",
            )
            for (m, label) in labeled_ability_mods if m.target == target
        ]
        if ab == Ability.CON and spec.resurrections:
            lines.append(AbilityModLine(
                source=f"Returned from death ×{spec.resurrections}",
                effect=f"−{spec.resurrections}", conditional=False, note="",
            ))
        if spec.ability_losses.get(ab):
            lost = spec.ability_losses[ab]
            lines.append(AbilityModLine(
                source="Back from death's door",
                effect=f"−{lost}", conditional=False, note="",
            ))
        temp = spec.temp_ability_modifiers.get(ab, 0)
        if temp:
            lines.append(AbilityModLine(
                source="Temporary",
                effect=f"+{temp}" if temp >= 0 else f"−{abs(temp)}",
                conditional=False, note="",
            ))

        abilities.append(AbilityRow(
            ability=ab.value,
            score=final,
            modifier=ability_mods.ability_modifier(final),
            base_score=base,
            equip_delta=after_equip - base,
            temp_delta=temp,
            modified=(final != base),
            lines=lines,
            has_conditional=any(ln.conditional for ln in lines),
            table=[
                AbilityTableCell(
                    label=lbl, value=val,
                    note=(f"+{od_bonus} category ({od_source})"
                          if ab == Ability.STR and od_bonus and lbl == od_label
                          else ""),
                )
                for lbl, val in ability_mods.ability_table_row(
                    data.game.ability_columns[ab], final,
                    is_prime=ab.value in prime_abilities,
                    open_doors_category_bonus=(od_bonus if ab == Ability.STR else 0))
            ],
        ))

    ac_breakdown = armor_class.armor_class_detail(spec, data)
    desc_ac, asc_ac = ac_breakdown.descending, ac_breakdown.ascending
    un_desc, un_asc = ac_breakdown.unarmored_descending, ac_breakdown.unarmored_ascending
    ac_line_rows = [
        SheetACLine(source=ln.source, effect=ln.effect,
                    conditional=ln.conditional, note=ln.note)
        for ln in ac_breakdown.lines
    ]
    save_detail = saves.saving_throws_detail(spec, data)
    save_rows = [
        SheetSave(
            name=sv.key,
            label=sv.label,
            base=save_detail[sv.key].base,
            modified=save_detail[sv.key].modified,
            lines=[
                SheetSaveLine(source=ln.source, bonus=ln.bonus,
                              conditional=ln.conditional, note=ln.note)
                for ln in save_detail[sv.key].lines
            ],
        )
        for sv in data.game.saves
        if sv.key in save_detail
    ]
    situational_save_rows = [
        SheetSituationalSave.from_bonus_things(b.bonus, b.things, b.source)
        for b in saves.situational_save_bonuses(spec, data)
    ]

    next_level, xp_to_next = _xp_to_next(spec, data)
    advancement_rows = all_advancement(spec, data)

    eff_abilities = effective_abilities(spec, data)
    con_mod = ability_mods.ability_modifier(eff_abilities[Ability.CON])
    level_up_modal_list = []
    hp_sets, hp_best_of_name = character_hp_best_of(spec, data)
    for entry, adv in zip(spec.classes, advancement_rows):
        cls = data.classes[entry.class_id]
        next_lv = adv.next_level if adv.next_level is not None else entry.level + 1
        level_up_modal_list.append(LevelUpModal(
            class_id=entry.class_id,
            class_name=cls.name,
            current_level=entry.level,
            next_level=next_lv,
            hit_die=cls.rolled_hit_die(spec.ruleset),
            con_mod=con_mod,
            at_name_level=(entry.level >= cls.name_level),
            flat_hp=cls.hp_after_name_level,
            pending=spec.pending_level_up.get(entry.class_id),
            pending_dice=spec.pending_level_up_dice.get(entry.class_id, []),
            hp_best_of=hp_best_of_name if hp_sets > 1 else None,
            strict_mode=strict,
            can_level=adv.can_level,
        ))

    attacks = attack_profiles(spec, data)
    attack_breakdown = attack_modifiers_detail(spec, data)
    attack_line_rows = [
        SheetAttackLine(source=ln.source, bonus=ln.bonus,
                        conditional=ln.conditional, note=ln.note)
        for ln in attack_breakdown.lines
    ]
    init_detail = initiative_detail(spec, data)
    initiative_line_rows = [
        SheetAttackLine(source=ln.source, bonus=ln.bonus,
                        conditional=ln.conditional, note=ln.note)
        for ln in init_detail.lines
    ]
    ammo_rows, ammo_options = ammo_view(spec, data)

    _armor_inst = next((i for i in spec.items if i.equip == "armor"), None)
    _armor_item = effective_item(_armor_inst, data) if _armor_inst else None
    _armor_tailorable = bool(getattr(_armor_item, "tailorable", False))

    faith, faith_offer, faith_options = faith_view(spec, data)
    if strict and spec.cult:             # Strict Mode: a faith once taken is kept
        faith_offer, faith_options = False, []
    spell_blocks = spell_lists_view(spec, data)
    powers = mental_powers_view(spec, data)
    return CharacterSheet(
        faith=faith, faith_offer=faith_offer, faith_options=faith_options,
        name=spec.name,
        race_name=race.name,
        race_size=race.size.capitalize() if race.size else None,
        race_creature_type=race.creature_type,
        race_as_class=_is_race_as_class(spec, data),
        class_summary=_class_summary(spec, data),
        alignment=ALIGNMENT_LABELS[spec.alignment],
        xp=sum(e.xp for e in spec.classes) + (spec.monster.xp if spec.monster else 0),
        next_level=next_level,
        xp_to_next=xp_to_next,
        advancement=advancement_rows,
        level_up_modals=level_up_modal_list,
        abilities=abilities,
        max_hp=hp.max_hp(spec, data),
        current_hp=hp.current_hp(spec, data),
        bonus_hp=state_engine.bonus_hp(spec),
        effects=effects_block(spec, data, ascending=spec.ruleset.ac_system == "ascending"),
        states=[
            SheetState(id=o.state.id, name=o.state.name,
                       on=state_engine.is_on(spec, o.state.id),
                       sources=list(o.sources), bonus_hp_dice=o.bonus_hp_dice,
                       bonus_hp_left=(spec.state_hp.get(o.state.id, 0)
                                      if state_engine.is_on(spec, o.state.id) else 0))
            for o in state_engine.offered_states(spec, data)
        ],
        is_dead=death.is_dead(spec, data),
        death_state=death.effective_state(spec, data),
        is_dying=death.is_dying(spec, data),
        weakened=spec.weakened,
        revive_turns=spec.revive_turns,
        resurrections=spec.resurrections,
        deaths_door=spec.ruleset.deaths_door,
        **_deaths_door_fields(spec, data),
        can_act=not death.is_down(spec, data) and not spec.weakened,
        can_undo_death=death.can_undo(spec, data),
        subduing=spec.ruleset.subduing,
        subdual_taken=spec.subdual_taken if spec.ruleset.subduing else 0,
        is_subdued=death.is_subdued(spec, data),
        subdual_recovery=(death.recovery_per_hour(spec, data)
                          if spec.ruleset.subduing else 0),
        gear_warning=_gear_warning(spec, data),
        learn_book_choice=not spec.ruleset.simple_spell_books,
        resurrection=death.resurrection_status(spec, data),
        ac_descending=desc_ac,
        ac_ascending=asc_ac,
        unarmored_ac_descending=un_desc,
        unarmored_ac_ascending=un_asc,
        ac_system=spec.ruleset.ac_system,
        ac_lines=ac_line_rows,
        ac_has_conditional=ac_breakdown.has_conditional,
        thac0=attack_bonus.thac0(spec, data),
        attack_matrix=([MatrixCell(ac=ac, roll=roll)
                        for ac, roll in attack_bonus.attack_matrix_row(attack_bonus.thac0(spec, data))]
                       if spec.ruleset.ac_system == "descending_matrix" else []),
        attack_bonus=attack_bonus.attack_bonus(spec, data),
        attack_lines=attack_line_rows,
        attack_has_conditional=attack_breakdown.has_conditional,
        attacks_per_round=max((high_level.attacks_per_round(data.classes[e.class_id], e.level)
                               for e in spec.classes), default=1),
        individual_initiative=spec.ruleset.individual_initiative,
        initiative_modifier=init_detail.total,
        initiative_lines=initiative_line_rows,
        initiative_has_conditional=init_detail.has_conditional,
        initiative_notes=initiative_notes(spec, data),
        saves=save_rows,
        situational_saves=situational_save_rows,
        languages=[
            display_name(lang, data.languages)
            for lang in known_languages(
                spec.languages, race, tongue_alignment(spec.alignment, spec.ruleset),
                data.languages,
                granted=granted_languages(spec, data),
            )
        ],
        literacy=literacy(spec, data),
        broken_speech=broken_speech(spec.abilities[Ability.INT], data.game),
        movement_base=effective_movement(spec, data),
        movement_encounter=effective_movement(spec, data) // 3,
        # Miles a day (exploration ÷ 5), or Travel Points (Speed ÷ 5, DPB p147).
        movement_overland=(effective_movement(spec, data) // 3 // 5
                           if data.game.overland == "travel_points"
                           else effective_movement(spec, data) // 5),
        movement_unencumbered=race.base_movement,
        carried_weight_cn=(
            carried_weight_cn(spec, data)
            if spec.ruleset.encumbrance in ("basic", "detailed") else None
        ),
        slot_encumbrance=slot_encumbrance_view(spec, data),
        armor_movement_class=armor_movement_class(spec, data),
        current_weight_band=(
            band_label(weight_band(banding_weight_cn(spec, data)))
            if spec.ruleset.encumbrance == "detailed"
            else None
        ),
        encumbrance_table=encumbrance_table(spec, data),
        race_features=_race_features(spec, data),
        class_features=_class_features(spec, data),
        equipped=_equipped(spec, data),
        inventory=_inventory(spec, data),
        attacks=attacks,
        weapon_sets=_weapon_sets(spec),
        secondary_skills=list(spec.secondary_skills),
        secondary_skills_label=secondary_skills_engine.label_for(spec, data),
        skills=skills_detail(spec, data),
        skill_tables=skill_tables(spec, data),
        turning=turning_views(spec, data),
        proficiencies=_proficiency_view(spec, data),
        weapon_proficiency_active=spec.ruleset.weapon_proficiency,
        weapon_qualities_reference=_weapon_qualities_reference(spec, data),
        magic_items=_magic_items(spec, data) + enchanted_items_view(
            [i for i in spec.items if i.enchantment_id is not None], data,
            ruleset=spec.ruleset),
        spells=spells_view(spec, data, strict=strict),
        spell_lists=spell_blocks,
        mental_powers=powers,
        grimoire=casts_now(spec, data, spell_blocks, powers),
        innate_abilities=innate_view(spec, data),
        spell_sources=spell_sources_view(spec, data),
        valuables=valuables_view(spec),
        ammo=ammo_rows,
        ammo_load_options=ammo_options,
        companions=_with_retainers(companions_block(spec, data), spec, data,
                                   class_options=_retainer_class_options(spec, data), strict=strict),
        strongholds=None if retainer else strongholds_block(spec, data),
        bonds=None if retainer else bonds_block(spec, data),
        specialists=None if retainer else specialists_block(spec, data),
        race_id=spec.race_id,
        retainer_class_options=_retainer_class_options(spec, data),
        retainer_race_options=_retainer_race_options(spec, data),
        other_possessions=list(spec.other_possessions),
        notes=spec.notes,
        coins=_coins_dict(spec),
        treasure_value_gp=currency_engine.total_value_gp(spec),
        treasure_weight_cn=treasure_weight_cn(spec, data),
        carrying_treasure=spec.carrying_treasure,
        max_load=MAX_LOAD,
        inventory_groups=build_inventory_groups(spec, data),
        item_meta=_item_meta(spec, data),
        total_wealth_gp=valuables_engine.total_wealth_gp(spec),
        enabled_optional_rules=_enabled_optional_rules(spec.ruleset, data, separate=separate_race(spec)),
        encumbrance_mode=spec.ruleset.encumbrance,
        encumbrance_description=ENCUMBRANCE_DESCRIPTIONS.get(
            spec.ruleset.encumbrance, ""
        ).format(movement=data.game.terms.movement,
                 equipped=data.game.terms.equipped.lower(),
                 packed=data.game.terms.packed.lower(),
                 gear=_gear_weight_phrase(data.game.misc_gear_cn)),
        armor_tailorable=_armor_tailorable,
        armor_tailored=(_armor_inst.tailored if _armor_inst is not None else True),
        pending_rest_heal=spec.pending_rest_heal,
        strict_mode=strict,
        grant_roll_modifier=grant_roll_modifier if strict and not retainer else 0,
        age=spec.age,
        lifespan=_lifespan,
        lifespan_reached=(_lifespan is not None and spec.age is not None and spec.age >= _lifespan),
        immortal=is_immortal(race, spec.ruleset),
        **_level_choice_extras(spec, data),
    )
