from typing import Any, ClassVar, Literal

from pydantic import (BaseModel, ConfigDict, Field, PositiveInt, field_validator, model_serializer,
                      model_validator)

from .ability import Ability
from .item import Animal
from .game import ShareId
from .effect import ActiveEffect
from .modifier import Modifier
from .omit import OmitWhen
from .research import CustomSpell, ResearchProject
from .ruleset import RaceMethod, RuleSet, fixed_race_method
from .storage import CoinStack, StorageLocation
from .specialist import HiredSpecialist
from .stronghold import Stronghold
from .turning import TurningUse
from .valuable import GemStack, JewelleryPiece
from .acquisition import ShopReceiptLine

EquipSlot = Literal["armor", "main_hand", "off_hand"]
# Stored death state (aose/engine/death.py). `dead_final` = a failed survival
# roll under Limits on magical resurrection: no Resurrect, no Undo.
DeathState = Literal["alive", "dying", "dead", "dead_final"]


class ItemInstance(BaseModel):
    """One owned catalog item, with identity — plain, enchanted, or stacked."""
    model_config = ConfigDict(extra="forbid")

    instance_id: str                       # uuid4 hex
    catalog_id: str                        # references a Weapon / Armor / gear / Ammunition item
    location: StorageLocation = Field(default_factory=lambda: StorageLocation(kind="carried"))
    enchantment_id: str | None = None      # None = plain; else references an Enchantment
    count: int = 1
    equip: EquipSlot | None = None
    tailored: bool = True
    loaded_ammo_id: str | None = None      # launcher weapons only; an ammo ItemInstance id
    charges_max: int | None = None
    charges_remaining: int | None = None
    extra_modifiers: list[Modifier] = Field(default_factory=list)  # escape hatch
    note: str = ""                                                  # escape hatch
    # Referee-awarded magic arrives unidentified (see engine/identify.py):
    # stats still apply, but name/charges/actions are disguised until the
    # referee identifies it.  ``appearance`` is the referee's description.
    identified: bool = True
    appearance: str = ""
    # Item materials (CC5 p16-17): None = steel.  Condition is weapons-only
    # (bent/broken/destroyed by the material's breakage track).
    material_id: str | None = None
    condition: Literal["intact", "bent", "broken", "destroyed"] = "intact"


class MagicItemInstance(BaseModel):
    """A specific magic item the character owns — per-instance state separate
    from the catalog ``MagicItem``.  Tracked here (not in ``inventory``) only
    when the catalog item is ``equippable`` or has charges; stateless magic
    items (potions, magic weapons/armour) stay plain inventory ids.

    Modifiers apply only while ``equipped`` is True.
    """
    model_config = ConfigDict(extra="forbid")

    instance_id: str                         # uuid4 hex
    catalog_id: str                          # references a MagicItem
    location: StorageLocation = Field(default_factory=lambda: StorageLocation(kind="carried"))
    equipped: bool = False
    charges_max: int | None = None
    charges_remaining: int | None = None
    extra_modifiers: list[Modifier] = Field(default_factory=list)  # escape hatch
    note: str = ""                                                 # escape hatch
    identified: bool = True                  # see ItemInstance.identified
    appearance: str = ""


class ContainerInstance(BaseModel):
    """A specific container the character owns — per-instance state, separate
    from the catalog ``Container`` item.  Items inside the container carry
    ``location=StorageLocation(kind="container", id=<this instance_id>)`` in
    ``CharacterSpec.items``; moving the container moves them for free.
    """
    model_config = ConfigDict(extra="forbid")

    instance_id: str
    catalog_id: str
    # carried/stashed/animal/vehicle only — never "container" (no nesting).
    location: StorageLocation = Field(default_factory=lambda: StorageLocation(kind="carried"))

    @model_validator(mode="after")
    def _no_nesting(self):
        if self.location.kind == "container":
            raise ValueError("a container cannot live inside another container")
        return self


class AnimalInstance(OmitWhen):
    """A specific animal the character owns — per-instance state separate from
    the catalog ``Animal``.  Acts as a top-level storage location: items carried
    on it have ``location=StorageLocation(kind="animal", id=<this instance_id>)``."""
    model_config = ConfigDict(extra="forbid")
    # A bought animal's dump stays as it was before bonded companions.
    omit_when: ClassVar[dict[str, Any]] = {"bond": None, "stats": None, "owner_hp": 0}

    instance_id: str                 # uuid4 hex
    catalog_id: str                  # references an Animal
    name: str = ""                   # optional label
    hp_damage: int = 0               # current hp = max(0, catalog.hp - hp_damage)
    armor_id: str | None = None      # references an AnimalArmor in catalog.armor_fits
    magic_note: str = ""             # free-text placeholder until magic items land
    # The VehicleInstance this animal is hitched to (same spec). A hitched
    # animal carries no pack load and wears no barding.
    hitched_to: str | None = None
    # A bonded companion (aose/engine/bonds.py): the grant that lets the
    # character keep it (a feature's id, or a companions.yaml grant's), and
    # its own stat block (from the monster catalogue, a catalogue animal or
    # typed in), which stands in for the catalog entry ``catalog_id`` names.
    bond: str | None = None
    stats: Animal | None = None
    # What it adds to its owner's maximum hit points while it serves (a
    # familiar's 1d4, DG p143), rolled when bonded.
    owner_hp: int = 0


class VehicleInstance(BaseModel):
    """A specific vehicle the character owns.  Acts as a top-level storage
    location; cargo items carry ``location=StorageLocation(kind="vehicle", id=<instance_id>)``."""
    model_config = ConfigDict(extra="forbid")

    instance_id: str
    catalog_id: str                  # references a Vehicle
    name: str = ""
    hull_max: int                    # resolved from catalog.hull_points at purchase
    hull_damage: int = 0
    note: str = ""
    # Removable ShipWeapon catalog ids mounted on the vessel (built-ins are the
    # catalog's ``built_in_weapons``, never stored here).
    weapons: list[str] = Field(default_factory=list)
    sections: int = 1                # rafts: 10' x 10' sections (Vehicle.per_section)

    @model_validator(mode="before")
    @classmethod
    def _drop_extra_animals(cls, value):
        # The old "double draft team" checkbox: the team is now the animals
        # hitched to the vehicle (AnimalInstance.hitched_to).
        if isinstance(value, dict) and "extra_animals" in value:
            value = {k: v for k, v in value.items() if k != "extra_animals"}
        return value


class SpellSourceEntry(BaseModel):
    """One spell recorded in a SpellSource document.  ``copy_failed`` is set when
    an Advanced-rule copy attempt from THIS source failed — it bars retrying the
    same spell from this source only, never from any other source, and is never
    recorded on the character."""
    model_config = ConfigDict(extra="forbid")

    spell_id: str
    reversed: bool = False      # written in its reversed form (e.g. Darkness for Light)
    copy_failed: bool = False


class SpellSource(BaseModel):
    """A physical document the character owns — an arcane spell book or a magic
    scroll — with custom contents chosen at acquisition (Add-only, sheet).  Not
    stored in ``inventory``; carries its own existence like ContainerInstance.
    Scroll spells are expended (the entry removed) when cast; spell books are
    never expended.  ``caster_type`` is always ``arcane`` for a spellbook."""
    model_config = ConfigDict(extra="forbid")

    instance_id: str                              # uuid4 hex
    kind: Literal["spellbook", "scroll"]
    caster_type: Literal["arcane", "divine"]
    name: str = ""                                # optional label
    author: str = ""                              # optional: who scribed it
    catalog_id: str | None = None                 # a premade Grimoire (data.items), if any
    language: str = "Common"
    unlocked: bool = False
    location: StorageLocation = Field(default_factory=lambda: StorageLocation(kind="carried"))
    entries: list[SpellSourceEntry] = Field(default_factory=list)


class SpellSlot(BaseModel):
    """One memorized-spell slot in a caster's daily loadout.

    A slot holds at most one spell of a fixed ``level``.  ``reversed`` is an
    arcane-only choice fixed at memorization (divine slots always store False;
    the normal/reversed choice for divine spells is made at cast time and not
    persisted).  ``spent`` flips True when the slot is cast and resets on rest.
    """
    model_config = ConfigDict(extra="forbid")

    level: int
    spell_id: str | None = None
    reversed: bool = False
    spent: bool = False


class TrainingState(BaseModel):
    """A class's training towards its next level under the Training optional
    rule (PB p91, DPB p25; aose/engine/training.py).  ``weeks`` is the base
    time (1d4 or the referee's call); training alone doubles it.  Each week
    trained is paid for as it is trained.

    ``cp_paid`` is stored as the legacy ``gp_paid`` while it is whole gp (so
    an OSE character's file is unchanged), and as ``cp_paid`` otherwise
    (Dolmenwood's 62.5gp a week alone). Either key reads back."""
    model_config = ConfigDict(extra="forbid")

    mentor: bool = True
    mentor_name: str = ""
    weeks: int = Field(1, ge=1)
    weeks_done: int = Field(0, ge=0)
    cp_paid: int = Field(0, ge=0)

    @model_validator(mode="before")
    @classmethod
    def _legacy_gp_paid(cls, value):
        if isinstance(value, dict) and "gp_paid" in value:
            value = dict(value)
            gp = value.pop("gp_paid")
            if "cp_paid" in value:
                raise ValueError("training: gp_paid and cp_paid together")
            if not isinstance(gp, int) or isinstance(gp, bool):
                raise ValueError("training: gp_paid must be a whole number")
            value["cp_paid"] = gp * 100
        return value

    @model_serializer(mode="wrap")
    def _whole_gp_as_gp_paid(self, handler):
        data = handler(self)
        if isinstance(data, dict) and "cp_paid" in data and data["cp_paid"] % 100 == 0:
            data = {("gp_paid" if k == "cp_paid" else k): (v // 100 if k == "cp_paid" else v)
                    for k, v in data.items()}
        return data


class ClassEntry(OmitWhen):
    model_config = ConfigDict(extra="forbid")
    omit_when = {"study_failed": {}}

    class_id: str
    level: int = 1
    # This class's own experience-point count.  Multi-class characters track XP
    # separately per class (XP earned is split evenly, then each class's
    # prime-requisite adjustment is applied to its share); single-class
    # characters keep the whole award here.  See aose/engine/leveling.py.
    xp: int = 0
    hp_rolls: list[int] = Field(default_factory=list)
    # Known spells/powers chosen by the character: the arcane spell book, or a
    # mental caster's known mental powers.  Empty for divine casters, who know
    # their whole list automatically; see aose/engine/spells.py.
    spellbook: list[str] = Field(default_factory=list)
    # Daily memorized loadout as individual slots; duplicates allowed (two slots,
    # same spell_id).  Hard-capped per spell level by spell_slots.  Replaces the
    # old flat ``prepared`` list — each slot also tracks reversed/spent state.
    slots: list[SpellSlot] = Field(default_factory=list)
    # Mental-powers daily-use pool counter: activations spent today. The pool
    # size is 2 x level (computed in spells.py); 0 for non-mental classes.
    powers_used: int = 0
    # Training for the next level (Training optional rule); None = not started.
    training: TrainingState | None = None
    # Spells this class failed to study, each with the Level it failed at: barred
    # from every book until the class's Level is higher (StudyRules
    # failure_scope "level", DPB p78). Omitted when empty.
    study_failed: dict[str, PositiveInt] = Field(default_factory=dict)


class MonsterEntry(BaseModel):
    """What makes an NPC a monster rather than a classed character: the stat
    block (``GameData.monsters``), its rolled hit points, and XP earned so far
    (kept when a normal human gains a class)."""
    model_config = ConfigDict(extra="forbid")

    monster_id: str
    hp_roll: int = Field(ge=1)
    xp: int = Field(0, ge=0)


class Loadout(BaseModel):
    """A saved weapon set: the item instance in each hand (ids only; see
    ``aose/engine/loadouts.py``). Both None is an empty set."""
    model_config = ConfigDict(extra="forbid")

    main_hand: str | None = None
    off_hand: str | None = None


class CharacterSpec(OmitWhen):
    model_config = ConfigDict(extra="forbid")
    # Hireable characters' keys (``for_hire``, ``employment``,
    # ``hire_campaign_id``) are omitted at their defaults too, so a character
    # that was never for hire dumps as it did before them.
    omit_when = {"expertise_points": {}, "custom_spells": [], "research": [], "grant_rolls": {},
                 "for_hire": False, "employment": None, "hire_campaign_id": None,
                 "ability_losses": {}, "turning": None, "active_effects": [],
                 "shop_visit": [], "portrait": None, "ammo_untracked": False}

    name: str
    # Free-text campaign label shown on the sheet header (<= 80, stripped).
    # Superseded on screen by the real campaign name while assigned.
    campaign: str = Field("", max_length=80)

    @field_validator("campaign", mode="before")
    @classmethod
    def _strip_campaign(cls, value):
        return value.strip() if isinstance(value, str) else value

    abilities: dict[Ability, int]
    race_id: str
    # A player character has one or more classes. A monster-type NPC (a
    # normal-human retainer, RB p97) has none and names its stat block in
    # ``monster`` instead; exactly one of the two is set.
    classes: list[ClassEntry] = Field(default_factory=list)
    monster: "MonsterEntry | None" = None
    alignment: Literal["law", "neutral", "chaos"]
    # The deity or demon lord worshipped (a data/<game>/cults id), if any. Only in
    # force while its book's cult rule is on (aose/engine/cults.active_cult).
    cult: str | None = None
    # Coins are located stackable items: at most one stack per (denom, location).
    # The shop spends only carried (on-person) stacks. See aose/engine/storage.py.
    coins: list[CoinStack] = Field(default_factory=list)
    # Basic-encumbrance referee toggle: carrying a significant amount of
    # treasure (drops the movement rate one step). Detailed mode ignores it.
    carrying_treasure: bool = False
    # Play-state: hit points of damage taken.  Current HP is derived as
    # max_hp − damage_taken, floored at 0 (or -10 under death's door) and pinned
    # at 1 while weakened (aose/engine/hp.py).  Tracks live max_hp shifts (e.g. a
    # CON-altering magic item) without rewriting stored state.
    damage_taken: int = 0
    # Subduing (PB p241): hits that could have hurt, tallied apart from
    # damage_taken. Never heals or kills; cleared by hand or on going down.
    subdual_taken: int = Field(0, ge=0)
    # Death (aose/engine/death.py). The stored state; a living character at
    # <= 0 hp reads as dead/dying (death.effective_state) until next written.
    death_state: DeathState = "alive"
    # damage_taken just before the character first went down: Undo's restore
    # point. None once revived, resurrected (or attempted), or for drain deaths.
    damage_before_death: int | None = None
    # After being revived / raised: 1 hp, half movement, no attacks, spells or
    # class abilities until two weeks' bed rest. Not shortened by magic.
    weakened: bool = False
    # Bind wounds' rolled 1d6 "wakes in N turns" note; cleared with weakened.
    revive_turns: int | None = None
    # Times magically returned from death. Each costs 1 CON (base score minus
    # this, see magic.effective_abilities); abilities[CON] stays the initial CON.
    resurrections: int = Field(0, ge=0)
    # Points permanently lost per ability (Dolmenwood's death's door revival,
    # DPB p168): subtracted from the base score, like resurrections from CON.
    # Omitted while empty.
    ability_losses: dict[Ability, PositiveInt] = Field(default_factory=dict)
    # The last turning attempt this encounter (one per character, whatever
    # its classes), kept only under Limits on turning the undead (PB p135;
    # aose/engine/turning.py). Cleared by the sheet's New encounter.
    turning: TurningUse | None = None
    # Per-class HP rolled but not yet confirmed at level-up.  Maps class_id ->
    # the rolled HP awaiting confirmation.  Cleared when the level-up is
    # confirmed or cancelled.  See aose/engine/leveling.py.
    pending_level_up: dict[str, int] = Field(default_factory=dict)
    # The hit dice behind each pending roll when a race feature rolls several
    # and keeps the best (Blessed); the kept one is in pending_level_up.
    pending_level_up_dice: dict[str, list[int]] = Field(default_factory=dict)
    # 1d3 HP healing roll for full-day rest, awaiting confirmation.  Cleared on confirm.
    pending_rest_heal: int | None = None
    # Play-state: temporary per-ability score adjustments set on the live sheet.
    # Signed deltas keyed by Ability; only non-zero entries are stored. They
    # stack with magic-item ability modifiers and clamp the final effective
    # score to [3, 18] (see aose/engine/magic.py). The real `abilities` are
    # never altered.
    temp_ability_modifiers: dict[Ability, int] = Field(default_factory=dict)
    # All owned catalog items (plain, enchanted, or stacked ammo) — unified.
    # Location, equip-state, and enchantment are on each instance.
    items: list[ItemInstance] = Field(default_factory=list)
    containers: list[ContainerInstance] = Field(default_factory=list)
    animals: list[AnimalInstance] = Field(default_factory=list)
    vehicles: list[VehicleInstance] = Field(default_factory=list)
    magic_items: list[MagicItemInstance] = Field(default_factory=list)
    # Owned spell books / scrolls (custom contents).  Not in `inventory`.
    spell_sources: list[SpellSource] = Field(default_factory=list)
    # Owned treasure — gems (stacked by value+label) and jewellery (individual).
    # Weightless; free to acquire; never in `inventory`.
    gems: list[GemStack] = Field(default_factory=list)
    jewellery: list[JewelleryPiece] = Field(default_factory=list)
    secondary_skills: list[str] = Field(default_factory=list)
    # Current age in years (None: never set). Set on the wizard's Identity step
    # and editable on the sheet. ``lifespan`` is the Age and Lifespan rule's
    # secret roll (PB p30), made once at creation and never edited; whether
    # it is shown is aose/engine/age.lifespan_shown.
    age: int | None = Field(None, ge=1, le=9999)
    lifespan: int | None = None
    # The receipt of the shop visit in progress (the sheet's Market &
    # Workshop): each purchase since the drawer opened, returnable at full
    # price until the visit ends (aose/engine/acquire.py). Omitted while empty.
    shop_visit: list[ShopReceiptLine] = Field(default_factory=list)
    # Free-text "other possessions" — discrete entries, each an implied item the
    # DM handed out ("a bronze key"). Untracked: no weight, value, or encumbrance.
    other_possessions: list[str] = Field(default_factory=list)
    # Open-ended scratch notes, unrelated to inventory.
    notes: str = ""
    # The portrait shown on the sheet: an id in the pack's portrait library
    # (data/<game>/portraits/). None shows the race's default (engine/portraits.py).
    portrait: str | None = None
    # Chosen *additional* languages only (INT-based picks).  Native (race) and
    # alignment tongues are derived at display time, never stored here.
    languages: list[str] = Field(default_factory=list)
    # Weapon Proficiency optional rule (per-weapon).  Specialised weapons must
    # also appear in weapon_proficiencies; specialisation costs a 2nd slot.
    weapon_proficiencies: list[str] = Field(default_factory=list)
    weapon_specialisations: list[str] = Field(default_factory=list)
    # CC3 feature choices: group id -> chosen option ids (distinct).
    feature_choices: dict[str, list[str]] = Field(default_factory=dict)
    # Free player-chosen params for parameterised choice options: option id ->
    # value. Slayer: enemy-type text. (Weapon specialist's weapon lives in
    # weapon_specialisations.)
    choice_params: dict[str, str] = Field(default_factory=dict)
    # d6 skills: class id -> skill id -> expertise points spent (CC1 p29, DW p75)
    expertise_points: dict[str, dict[str, PositiveInt]] = Field(default_factory=dict)
    # Innate daily-use ability id -> uses spent today (reset on rest).
    innate_uses: dict[str, int] = Field(default_factory=dict)
    # Grant rolls made (CharClass.grant_rolls): roll id -> {Level: total}.
    grant_rolls: dict[str, dict[int, int]] = Field(default_factory=dict)
    # Weapon sets I and II (player characters only; a retainer's stay empty).
    loadouts: list[Loadout] = Field(default_factory=lambda: [Loadout(), Loadout()],
                                    min_length=2, max_length=2)
    # Feature states switched on by the player (drunk, mounted, in bright
    # light): FeatureState ids. No timers; see aose/engine/states.py.
    active_states: list[str] = Field(default_factory=list)
    # Temporary bonus hit points an active state rolled (state id -> hp left).
    # Above max HP, lost to damage first, dropped when the state ends.
    state_hp: dict[str, int] = Field(default_factory=dict)
    # Spells, conditions and custom effects on the character now
    # (aose/engine/effects.py): their modifiers fold into the sheet.
    active_effects: list[ActiveEffect] = Field(default_factory=list)
    # Attack rolls with a launcher spend its loaded ammunition and are refused
    # when it has none (aose/engine/ammo.py ``fire``). True keeps the
    # permissive way: rolls neither need nor spend ammo. Strict Mode always
    # tracks. Covers the character's retainers too. Omitted while False.
    ammo_untracked: bool = False
    ruleset: RuleSet = Field(default_factory=RuleSet)
    # How this character was made: a race plus a class, or a demihuman class.
    # The character's identity; the ruleset is only what is allowed. Filled from
    # the ruleset when it fixes the method; required when it is "both". An
    # explicit value is kept even when it differs from the ruleset
    # (grandfathered campaign characters).
    race_method: RaceMethod | None = None
    retainers: list["Retainer"] = Field(default_factory=list)
    # Planned and built strongholds (PB p123-127; aose/engine/strongholds.py).
    # Player characters only: a retainer's stays empty.
    strongholds: list[Stronghold] = Field(default_factory=list)
    # Hired specialists (PB p120-121; aose/engine/specialists.py). Player
    # characters only: retainers keep this empty.
    specialists: list[HiredSpecialist] = Field(default_factory=list)
    # Magical research (aose/models/research.py): player-written spells and
    # research projects. Both omitted when empty.
    custom_spells: list[CustomSpell] = Field(default_factory=list)
    research: list[ResearchProject] = Field(default_factory=list)
    # Retainers as hireable characters (spec 2026-12-11-hireable-characters):
    # offered for hire as a retainer; ``employment`` is set while out on hire,
    # when this record is locked and the working copy lives in the employer's
    # ``retainers``. ``hire_campaign_id``: the campaign a quick-made retainer
    # was rolled for (it may always be hired back into that campaign).
    for_hire: bool = False
    employment: "Employment | None" = None
    hire_campaign_id: str | None = None

    @model_validator(mode="after")
    def _employed_is_for_hire(self):
        if self.employment is not None:
            self.for_hire = True
        return self

    @model_validator(mode="after")
    def _classes_or_monster(self):
        if bool(self.classes) == (self.monster is not None):
            raise ValueError("A character has classes or is a monster, exactly one")
        return self

    @model_validator(mode="after")
    def _fill_race_method(self):
        if self.race_method is None:
            method = fixed_race_method(self.ruleset)
            if method is None:
                raise ValueError("race_method is required when demihumans is 'both'")
            self.race_method = method
        return self


class Employment(BaseModel):
    """Who a for-hire character is out serving (see ``CharacterSpec.employment``).
    ``offer_id`` names the campaign offer it was hired from, if any."""
    model_config = ConfigDict(extra="forbid")

    employer_id: str
    employer_name: str = ""
    retainer_id: str
    offer_id: str | None = None
# A retainer's pay in copper, and the whole-gp key each is stored under.
_RETAINER_GP_KEYS = (("wage_gp", "wage_cp"), ("wages_paid_gp", "wages_paid_cp"))
# The record link (hireable characters), left out while unset.
_RETAINER_LINK_KEYS = ("character_id", "home_ruleset")


class Retainer(BaseModel):
    """A hired NPC the character employs. Wraps a full CharacterSpec so the
    whole engine (sheet, leveling, HP, saves, attacks, equip) works on it
    unchanged; a 0-level normal human's spec is a monster (``spec.monster``). ``loyalty`` is the current (editable) loyalty value; ``role`` is
    a free-text note. A retainer's own ``spec.retainers`` stays empty.

    Pay (OSE Advanced, *Wages and Upkeep*, *Shares of Treasure*; DPB p135):
    a negotiated fee of ``wage_cp`` a day plus a ``share`` of treasure
    recovered ("at very least a half share"; Dolmenwood offers a quarter to
    full). What they have been paid lands in their own purse and is tallied
    in ``days_paid``, ``wages_paid_cp`` and ``shares_paid_cp``
    (``aose/engine/retainer_pay.py``).

    Pay is copper inside (Dolmenwood's 2sp and 5sp rates). Stored, a whole-gp
    fee or tally keeps its legacy key (``wage_gp``, ``wages_paid_gp``) in the
    same place, so a retainer saved before copper pay re-saves byte for byte;
    only a fee or tally with silver or copper in it is written in cp."""
    model_config = ConfigDict(extra="forbid")

    id: str                       # uuid4 hex
    spec: CharacterSpec
    loyalty: int
    role: str = ""
    wage_cp: int = Field(default=0, ge=0, le=100_000_000)    # negotiated fee, cp a day
    share: ShareId = "half"                                  # of treasure recovered
    days_paid: int = Field(default=0, ge=0)
    wages_paid_cp: int = Field(default=0, ge=0)
    shares_paid_cp: int = Field(default=0, ge=0)
    # The character record this retainer was checked out of (None: a retainer
    # hired before 2026-12-11, with no record) and that record's own rules,
    # restored on dismissal. While employed it plays by its employer's rules.
    character_id: str | None = None
    home_ruleset: RuleSet | None = None

    @model_validator(mode="before")
    @classmethod
    def _legacy_gp_keys(cls, value):
        """``wage_gp`` / ``wages_paid_gp`` (whole gp) as copper."""
        if isinstance(value, dict) and any(gp in value for gp, _ in _RETAINER_GP_KEYS):
            value = dict(value)
            for gp_key, cp_key in _RETAINER_GP_KEYS:
                if gp_key in value:
                    gp = value.pop(gp_key)
                    if cp_key not in value:
                        value[cp_key] = gp * 100 if isinstance(gp, int) and not isinstance(gp, bool) else gp
        return value

    @model_serializer(mode="wrap")
    def _whole_gp_keys(self, handler):
        """A whole-gp fee or tally dumps under its legacy gp key, in place."""
        data = handler(self)
        if not isinstance(data, dict):
            return data
        cp_to_gp = {cp: gp for gp, cp in _RETAINER_GP_KEYS}
        out = {}
        for key, value in data.items():
            # A retainer with no record (hired before hireable characters, or
            # imported) dumps as it did before the link existed.
            if key in _RETAINER_LINK_KEYS and value is None:
                continue
            if key in cp_to_gp and isinstance(value, int) and value % 100 == 0:
                out[cp_to_gp[key]] = value // 100
            else:
                out[key] = value
        return out

    @model_validator(mode="after")
    def _own_carried_is_carried(self):
        """Inside a retainer's own spec their Carried is ``kind="carried"``.
        Coins and gems handed over before 2026-12-04 landed at
        ``kind="retainer"`` there, where nothing reads them: put them back."""
        carried = StorageLocation(kind="carried")
        coins: list[CoinStack] = []
        for c in self.spec.coins:
            if c.location.kind == "retainer":
                same = next((o for o in coins if o.denom == c.denom and o.location == carried), None) \
                    or next((o for o in self.spec.coins if o.denom == c.denom and o.location == carried), None)
                if same is not None:
                    same.count += c.count
                    continue
                c = c.model_copy(update={"location": carried})
            coins.append(c)
        self.spec.coins = coins
        for coll in (self.spec.gems, self.spec.jewellery, self.spec.magic_items,
                     self.spec.spell_sources, self.spec.items):
            for x in coll:
                if x.location.kind == "retainer":
                    x.location = carried
        return self


CharacterSpec.model_rebuild()
