import typing
from typing import Annotated, Any, Callable, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .game import DEFAULT_CORE_SOURCE, SaveKey, WeightClass
from .modifier import Modifier, RolledModifier
from .ruleset import RuleSet
from .source import CoreTagged

# The three availability levels an item's ``availability`` rule may choose
# between (CC2 p25): list price, ×10, or not sold at all.
AVAILABILITY_LEVELS = ("commonplace", "exceptional", "artefacts")


# Armour movement_impact -> CC2 weight class (p29).
WEIGHT_CLASS: dict[str, WeightClass] = {"leather": "light", "medium": "medium", "metal": "heavy"}


def _bool_rule(name: str) -> bool:
    f = RuleSet.model_fields.get(name)
    return f is not None and f.annotation is bool


class ItemBase(CoreTagged):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    category: str
    cost_gp: float
    weight_cn: int = 0
    description: str | None = None   # long flavour / rules text
    magic: bool = False              # drives Magic Items section + Add-only acquisition
    source: str = DEFAULT_CORE_SOURCE
    # Where the entry sits in its book ("PB p96"): the public view points
    # readers there in place of the book's text.
    page: str = ""
    additional_sources: list[str] = Field(default_factory=list)  # reprinted, same catalog identity
    # In the 1981 Basic/Expert game (data/<game>/bx_content.yaml; set by the loader).
    bx: bool = False
    # A RuleSet bool that alone puts this item in play, whatever its source's
    # content switch says (sources.content_available); ``source`` then only
    # attributes it.
    rule: str | None = None
    # Extra copy shown while an optional rule is on: RuleSet flag -> markdown
    # appended to ``description`` (see ``text_under``).
    rule_text: dict[str, str] = Field(default_factory=dict)
    # A RuleSet choose-one field of AVAILABILITY_LEVELS setting how this item is
    # sold: list price, ×10, or not at all (items.availability).
    availability: str | None = None
    # Never enchanted and never made in another material (item_match.admits).
    no_variants: bool = False
    # Slot encumbrance (CC2 pp28-29): explicit cost per unit, free ("tiny"), or
    # units sharing one slot.
    slots: int | None = Field(None, ge=0)
    tiny: bool = False
    slot_bundle: int | None = Field(None, ge=1)
    # Large or heavy, carried in two hands (DPB p149: barrel, casket, chest, a
    # 10' pole): costs the pack's ``slot_encumbrance.bulky`` and, where the pack
    # says so, can't be stowed in a container in slot mode.
    bulky: bool = False

    @model_validator(mode="after")
    def _tiny_has_no_slots(self):
        if self.tiny and self.slots is not None:
            raise ValueError("a tiny item costs no slots; drop either tiny or slots")
        if self.tiny and self.bulky:
            raise ValueError("an item can't be both tiny and bulky")
        return self

    @field_validator("rule")
    @classmethod
    def _rule_is_flag(cls, v):
        if v is not None and not _bool_rule(v):
            raise ValueError(f"rule names unknown RuleSet flag {v!r}")
        return v

    @field_validator("rule_text")
    @classmethod
    def _rule_text_names_rules(cls, v: dict[str, str]) -> dict[str, str]:
        unknown = [r for r in v if not _bool_rule(r)]
        if unknown:
            raise ValueError(f"rule_text names unknown RuleSet flags: {unknown}")
        return v

    @field_validator("availability")
    @classmethod
    def _availability_is_choice(cls, v):
        if v is None:
            return v
        f = RuleSet.model_fields.get(v)
        if f is None or typing.get_args(f.annotation) != AVAILABILITY_LEVELS:
            raise ValueError(f"availability names no availability choice: {v!r}")
        return v

    def text_under(self, applies: Callable[[str], bool]) -> str | None:
        """``description`` plus the ``rule_text`` of every rule ``applies``
        says is on; None when there is no text at all."""
        parts = [p for p in [self.description,
                             *(t for r, t in self.rule_text.items() if applies(r))] if p]
        return "\n\n".join(parts) or None


class WeaponDamage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # "1d6" is the standard-rule damage for every weapon and the SOLE place 1d6
    # lives — weapon YAML omits both fields unless overriding (a differentiated
    # variable die, or "" for a no-damage weapon like the net/blowgun).
    default: str = "1d6"
    variable: str = "1d6"


class ConditionalBonus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    vs: str          # creature-category label, e.g. "undead"
    bonus: int       # ADDITIONAL bonus on top of magic_bonus when it applies


class QualityRef(BaseModel):
    """A weapon's reference to a quality, optionally carrying a parameter.
    Authored in YAML as a bare id (``melee``) or a one-key mapping
    (``{missile: [10, 20, 30]}``, ``{versatile: "1d8+1"}``)."""
    model_config = ConfigDict(extra="forbid")
    id: str
    param: Any = None


class BuiltInBonus(BaseModel):
    """A non-magical attack and damage bonus built into a weapon, shown under
    its own label (an ion weapon's "Ion +1")."""
    model_config = ConfigDict(extra="forbid")
    value: int
    label: str


class Breakage(BaseModel):
    """How a weapon breaks and is repaired (items.breakage_for). Built from a
    weaker material's ``breakage``, or declared by a catalog weapon."""
    model_config = ConfigDict(extra="forbid")
    track: Literal["bend", "break"]     # intact→bent→broken, or intact→broken
    destroyable: bool = True            # a further step to destroyed
    repair_gp: float | None = None      # fixed repair price; None = ⅓ / ½ of price
    repair_by: str | None = None        # repaired at no price by this specialist (gunsmith)
    broken_effect: Literal["impaired", "cannot_fire"] = "impaired"
    tip: str | None = None              # the damage button's tip

    @model_validator(mode="after")
    def _one_repair(self):
        if self.repair_gp is not None and self.repair_by is not None:
            raise ValueError("breakage takes repair_gp or repair_by, not both")
        return self


CombatCategory = Literal["martial", "semi_martial", "non_martial"]


class Weapon(ItemBase):
    item_type: Literal["weapon"]
    damage: WeaponDamage = Field(default_factory=WeaponDamage)
    qualities: list[QualityRef] = Field(default_factory=list)
    accepts_ammo: list[str] = Field(default_factory=list)  # ammo groups this launcher fires
    groups: list[str] = Field(default_factory=list)        # enchantment matching tags
    magic_bonus: int = 0
    conditional_bonus: ConditionalBonus | None = None
    base_weapon: str | None = None   # magic/variant: mundane type for proficiency
    # Weapon size (DW p116): class lists name it ("Small weapons") and a Small
    # kindred can't use Large ones (KindredBar). None: unsized (OSE). A
    # catalogue variant takes its base weapon's size at load.
    size: Literal["small", "medium", "large"] | None = None
    built_in_bonus: BuiltInBonus | None = None
    # Least combat category (proficiency.combat_category) that may use it; a
    # weapon with one is an exception to "any weapon" (WeaponAllowance.allows).
    min_combat_category: CombatCategory | None = None
    # False: decided by combat category alone, ignoring the class's weapon list.
    class_list: bool = True
    type_name: str | None = None     # weapon-type name for proficiency pickers
    # A RuleSet bool that lets a class with a religious weapon doctrine use this
    # ``class_list: false`` weapon (WeaponAllowance.allows).
    doctrine_rule: str | None = None
    # RuleSet bool -> short note on the weapon's own attack row while it is on.
    rule_notes: dict[str, str] = Field(default_factory=dict)
    breakage: Breakage | None = None
    cannot_fire: bool = False        # composed: broken with a cannot-fire breakage
    # Composed by the item front door's material/condition layers
    # (aose/engine/items.py); catalog weapons leave them at their defaults.
    attack_adjust: int = 0           # non-magical to-hit (adamantine +1, bent/broken -1)
    damage_adjust: int = 0           # non-magical damage (bone -1, bent -1)
    halve_damage: bool = False       # broken: half damage, rounded up
    weight_multiplier: float = 1.0   # mithral 0.5
    notes: list[str] = Field(default_factory=list)   # attack-line notes
    material_id: str | None = None   # None = steel
    condition: str = "intact"        # intact / bent / broken / destroyed

    @field_validator("doctrine_rule")
    @classmethod
    def _doctrine_rule_is_flag(cls, v):
        if v is not None and not _bool_rule(v):
            raise ValueError(f"doctrine_rule names unknown RuleSet flag {v!r}")
        return v

    @field_validator("rule_notes")
    @classmethod
    def _rule_notes_name_rules(cls, v: dict[str, str]) -> dict[str, str]:
        unknown = [r for r in v if not _bool_rule(r)]
        if unknown:
            raise ValueError(f"rule_notes names unknown RuleSet flags: {unknown}")
        return v

    @field_validator("qualities", mode="before")
    @classmethod
    def _parse_qualities(cls, v):
        if not v:
            return []
        out: list[dict] = []
        for entry in v:
            if isinstance(entry, str):
                out.append({"id": entry})
            elif isinstance(entry, QualityRef):
                out.append({"id": entry.id, "param": entry.param})  # already validated
            elif isinstance(entry, dict) and set(entry) <= {"id", "param"}:
                out.append(entry)              # already structured (e.g. enchant copy)
            elif isinstance(entry, dict) and len(entry) == 1:
                (key, val), = entry.items()
                out.append({"id": key, "param": val})
            else:
                raise ValueError(f"bad weapon quality entry: {entry!r}")
        return out

    def _q(self, qid: str) -> "QualityRef | None":
        return next((q for q in self.qualities if q.id == qid), None)

    @property
    def quality_ids(self) -> set[str]:
        return {q.id for q in self.qualities}

    @property
    def melee(self) -> bool:
        return "melee" in self.quality_ids

    @property
    def ranged(self) -> bool:
        return "missile" in self.quality_ids

    @property
    def hands(self) -> int:
        return 2 if "two_handed" in self.quality_ids else 1

    @property
    def versatile(self) -> bool:
        return "versatile" in self.quality_ids

    @property
    def _ranges(self) -> "tuple[int, int, int] | None":
        q = self._q("missile")
        return tuple(q.param) if q and q.param else None

    @property
    def range_short(self) -> int | None:
        r = self._ranges
        return r[0] if r else None

    @property
    def range_medium(self) -> int | None:
        r = self._ranges
        return r[1] if r else None

    @property
    def range_long(self) -> int | None:
        r = self._ranges
        return r[2] if r else None

    @property
    def club_damage(self) -> str | None:
        """The die of the ``clubbing`` quality (a gun swung in melee), or None."""
        q = self._q("clubbing")
        return q.param if q else None

    @property
    def misfire(self) -> "tuple[int, int] | None":
        """The ``misfire`` quality's (normal, damp) top unmodified roll, or None."""
        q = self._q("misfire")
        return (q.param[0], q.param[1]) if q and q.param else None

    @property
    def two_handed_damage(self) -> str | None:
        q = self._q("versatile")
        return q.param if q else None

    @property
    def deals_damage(self) -> bool:
        return bool(self.damage.default)


class Armor(ItemBase):
    item_type: Literal["armor"]
    ac_descending: int
    movement_impact: Literal["none", "leather", "medium", "metal"] = "metal"
    is_shield: bool = False
    groups: list[str] = Field(default_factory=list)  # enchantment matching tags
    ac_bonus: int = 0                # AC improvement while worn (shields: 1)
    magic_bonus: int = 0
    weight_multiplier: float = 1.0   # 0.5 for enchanted armour
    base_armor: str | None = None    # for magic/variant armour: the mundane
                                     # armour id it counts as for class allowances
    # Tailorable armour (full plate): worn by its fitted owner it grants
    # ``ac_descending``; worn by anyone else, the worse ``untailored_ac_descending``.
    tailorable: bool = False
    untailored_ac_descending: int | None = None
    notes: list[str] = Field(default_factory=list)   # material notes
    material_id: str | None = None   # None = steel (material layer)

    @property
    def weight_class(self) -> WeightClass | None:
        if self.is_shield:
            return None
        return WEIGHT_CLASS.get(self.movement_impact)


class GearWeapon(BaseModel):
    """Gear that also serves as a weapon (DPB p118: a flaming torch, thrown
    holy water and burning oil): its attack, read by the attack rows while
    the character carries the gear (``AdventuringGear.as_weapon``)."""
    model_config = ConfigDict(extra="forbid")
    name: str | None = None          # the row's name; None: the gear's own
    damage: str
    size: Literal["small", "medium", "large"] | None = None
    qualities: list[Any] = Field(default_factory=list)   # as a weapon's (melee, {missile: [...]})


class AdventuringGear(ItemBase):
    item_type: Literal["gear"]
    bundle_count: int = 1   # individual units granted per purchase
    weapon_profile: GearWeapon | None = None

    @model_validator(mode="after")
    def _profile_is_a_weapon(self):
        self.as_weapon()          # a bad quality entry fails at load
        return self

    def as_weapon(self) -> "Weapon | None":
        """The gear as the weapon it can be used as, or None."""
        p = self.weapon_profile
        if p is None:
            return None
        return Weapon(item_type="weapon", id=self.id, name=p.name or self.name,
                      category="weapons", source=self.source, cost_gp=self.cost_gp,
                      weight_cn=self.weight_cn, size=p.size,
                      damage=WeaponDamage(variable=p.damage), qualities=list(p.qualities))


class Poison(ItemBase):
    """One vial of poison (PB p100). Bloodstream poisons coat a blade (or up to
    6 arrows/bolts); ingested ones poison one victim."""
    item_type: Literal["poison"]
    delivery: Literal["bloodstream", "ingested"]
    save_modifier: int | None = None    # to the victim's save vs poison; None = none
    detection_chance: int               # percent: per round (blade) or by smell/taste
    onset: str
    effect_on_fail: str
    effect_on_save: str
    core_type: str | None = None        # the PB table type it names, e.g. "III"


class Container(ItemBase):
    item_type: Literal["container"]
    capacity_cn: int | None = None
    weight_multiplier: float = 1.0
    slot_capacity: int | None = Field(None, ge=1)   # None = referee judges
    held: bool = False                              # sack-like: carried in hand
    stow_priority: int | None = Field(None, ge=1)   # lowest fills first; None = never
    # Slot mode: what it holds counts as equipped, not packed (DPB p149: "items
    # in a belt pouch"). OSE's belt pouch is packed (CC2).
    contents_equipped: bool = False


class MagicItem(ItemBase):
    item_type: Literal["magic"]
    equippable: bool = False
    modifiers: list[Modifier] = Field(default_factory=list)
    rolled_modifiers: list[RolledModifier] = Field(default_factory=list)
    max_charges: int | None = None     # fixed charge ceiling, OR…
    charge_dice: str | None = None     # …rolled at acquisition (e.g. "2d6")


class Grimoire(ItemBase):
    """A premade arcane spell book with an author and a magical property (CC4
    p21). Never an inventory item: acquiring one lands a ``SpellSource`` spell
    book that names this entry as its ``catalog_id``."""
    item_type: Literal["grimoire"]
    magic: bool = True
    author: str
    language: str = "common"               # a language id (data/<game>/languages.yaml)
    spell_ids: list[str] = Field(min_length=1)
    reversed_spell_ids: list[str] = Field(default_factory=list)  # written reversed


class Ammunition(ItemBase):
    item_type: Literal["ammunition"]
    groups: list[str] = Field(default_factory=list)   # match tags (e.g. [arrow])
    bundle_count: int = 1                              # units granted per purchase
    unit_name: str | None = None                       # one unit, for per-unit material pricing
    attack_adjust: int = 0                             # material to-hit (adamantine +1)
    damage_adjust: int = 0                             # material damage (DW cold iron -1)
    notes: list[str] = Field(default_factory=list)     # material notes
    material_id: str | None = None                     # None = steel (material layer)
    # Each purchase is its own stack that never merges and moves/sells whole
    # (a power cell's count is its charges); only "use" takes part of it.
    separate_stacks: bool = False
    unlimited: bool = False                            # never spent (void cell)
    # weight_cn defaults to 0 (ItemBase) — ammo never contributes encumbrance.


class AnimalAttack(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str                       # "bite", "hoof", "kick"
    count: int = 1                  # attacks per round of this kind
    damage: str                     # "1d4", "1", "2d4"
    note: str | None = None         # e.g. "or" to flag an alternative routine


class Animal(ItemBase):
    item_type: Literal["animal"]
    hd: str                         # HD rating, e.g. "2", "1+2", "½" → THAC0/XP
    save_as_hd: int | str           # parenthesised save-as ("NH" or int) → saves
    hp: int                         # average hp (the parenthesised value)
    ac: int                         # descending; ascending derived (19 - ac)
    attacks: list[AnimalAttack] = Field(default_factory=list)
    morale: int
    alignment: Literal["law", "neutral", "chaos", "any"] = "neutral"
    xp: int = 0
    movement: str                   # "150' (50')" base (encounter)
    miles_per_day: int | None = None
    max_load_unencumbered_cn: int | None = None
    max_load_encumbered_cn: int | None = None
    movement_encumbered: str | None = None
    miles_per_day_encumbered: int | None = None
    # Pulling strength in half-draft-horses (draft horse 2, mule 1: the book's
    # "1 draft horse or 2 mules"). None = cannot be hitched to a vehicle.
    draft_units: int | None = None
    armor_fits: list[str] = Field(default_factory=list)
    traits: list[str] = Field(default_factory=list)
    # A stat block that prints its own saves and attack bonus (Dolmenwood,
    # DW p120-123). Unset, both come from the pack's monster tables by
    # ``save_as_hd`` and ``hd``; a pack with no monster tables must set both.
    saves: dict[SaveKey, int] | None = None
    attack_bonus: int | None = None


class VehicleTeam(BaseModel):
    """A land vehicle's draft team (OSE *Required Animals*): it must be pulled
    by ``min_units`` (in half-draft-horses) to move at all and carries
    ``cargo_capacity_cn``; with double that team it carries
    ``double_capacity_cn``. Nothing between the two tiers, nothing above."""
    model_config = ConfigDict(extra="forbid")
    min_units: int
    double_capacity_cn: int

    @property
    def max_units(self) -> int:
        return 2 * self.min_units


class Vehicle(ItemBase):
    item_type: Literal["vehicle"]
    vehicle_category: Literal["land_vehicle", "water_vessel"]
    ac: int                         # descending; ascending derived
    hull_points: str                # dice ("1d4") OR range ("60-90")
    cargo_capacity_cn: int          # the load it may move with (minimum team)
    team: VehicleTeam | None = None # land vehicles pulled by draft animals
    required_animals: str | None = None   # the book's display text
    required_crew: str | None = None
    miles_per_day: str | None = None
    movement: str | None = None
    max_mercenaries: int | None = None
    seaworthy: bool | None = None
    requires_captain: bool | None = None
    passengers: str | None = None
    dimensions: str | None = None
    traits: list[str] = Field(default_factory=list)
    # Ship weaponry (PB p110-113): mountable count per ShipWeapon.weapon_kind,
    # and weapons that come with the vessel (in its cost, never removable).
    weapon_slots: dict[str, int] = Field(default_factory=dict)
    built_in_weapons: list[str] = Field(default_factory=list)
    # Rafts are built in 10' x 10' sections: cost, cargo and hull are per
    # section, and an owned raft records how many it has (up to max_sections).
    per_section: bool = False
    max_sections: int | None = None


class AnimalArmor(ItemBase):
    item_type: Literal["animal_armor"]
    # Exactly one of: a descending AC that replaces the animal's (OSE barding),
    # or a bonus to the animal's own AC (Dolmenwood's +2, DW p120, p123).
    sets_ac: int | None = None
    ac_bonus: int = 0
    fits: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_ac_rule(self):
        if (self.sets_ac is None) == (not self.ac_bonus):
            raise ValueError("animal armour sets either sets_ac or ac_bonus, not both or neither")
        return self

    def ac_for(self, natural_ac: int) -> int:
        """The descending AC an animal of ``natural_ac`` has wearing this."""
        return self.sets_ac if self.sets_ac is not None else natural_ac - self.ac_bonus


class CatapultCrewRow(BaseModel):
    """One line of a catapult's crew table: more hands aim better, fire faster."""
    model_config = ConfigDict(extra="forbid")
    crew: int
    thac0: int
    attack_bonus: int
    fires_every_rounds: int


class ShipWeapon(ItemBase):
    """A ram or catapult mounted on a vessel (PB p113). Bought like barding and
    mounted on a vessel whose ``weapon_slots`` has room for its kind; ``fits``
    lists the vessel ids it can go on. ``weight_cn`` is what it takes of the
    vessel's cargo once mounted (a catapult's includes twenty rounds of shot)."""
    item_type: Literal["ship_weapon"]
    weapon_kind: Literal["ram", "catapult"]
    fits: list[str] = Field(default_factory=list)
    thac0: int = 19
    attack_bonus: int = 0
    damage_vs_ships: str | None = None
    damage_vs_monsters: str | None = None
    range: str | None = None
    crew_table: list[CatapultCrewRow] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


Item = Annotated[
    Union[Weapon, Armor, AdventuringGear, Poison, Container, MagicItem, Grimoire,
          Ammunition, Animal, Vehicle, AnimalArmor, ShipWeapon],
    Field(discriminator="item_type"),
]
