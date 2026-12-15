"""Shared acquisition — one validate/apply/price core for the sheet shop, the
creation wizard and GM campaign awards.

An :class:`~aose.models.acquisition.AcquisitionLine` names a thing to take on;
``validate`` checks it against an :class:`AcquisitionContext`, ``apply`` composes
the existing per-kind add primitives onto a holder (a ``CharacterSpec`` or a
``PartyStash``), ``price_cp`` / ``buy`` charge for catalog lines.  Nothing else
imports this module; it only composes lower engine modules."""
from __future__ import annotations

import copy
import random
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

from aose.engine.items import (
    availability, catalog_item, effective_item, item_weight_cn, unit_bundle, unit_price_cp)
from aose.data.loader import GameData
from aose.engine import (
    companions, enchant, identify, magic, materials, possessions, shop, slots, spell_sources,
    valuables,
)
from aose.engine.equip import is_stackable
from aose.engine.proficiency import (
    NO_BAR, KindredBar, WeaponAllowance, gear_gates)
from aose.engine.shop import MaterialOption, ShopCategory
from aose.engine.sources import content_available
from aose.models import (
    AdventuringGear, Ammunition, CharacterSpec, Animal, Armor, Container, Grimoire, ItemInstance, MagicItem,
    PartyStash, RuleSet, Vehicle, Weapon,
)
from aose.models.acquisition import AcquisitionLine, ShopReceiptLine
from aose.models.storage import StorageLocation

if TYPE_CHECKING:  # layering: the sheet view imports engine modules, not the reverse
    from aose.engine.proficiency import WeaponAllowance
    from aose.sheet.view import SpellSourceAddOptions

_TAB_FOR_KIND = {
    "catalog": "shop", "enchanted": "enchant", "spell_source": "scribe",
    "gem": "treasure", "jewellery": "treasure", "possession": "treasure",
}

class AcquisitionError(ValueError):
    """A line that cannot be validated, applied or priced (routes map to 400)."""


class AcquisitionDisabled(AcquisitionError):
    """The item or enchantment is disabled by content-source rules (routes map to 403)."""


STRICT_SHOP = ("This campaign has a strict shop: your referee records what you find. "
               "You can still write a note.")


@dataclass(frozen=True)
class AcquisitionContext:
    ruleset: RuleSet
    allow_magic: bool
    allow_companions: bool
    modes: frozenset[str]
    tabs: tuple[str, ...]
    allowed_weapons: "WeaponAllowance | None" = None
    allowed_armor: "set[str] | str" = "all"
    allow_shields: bool = True
    # Every shop category starts folded (the referee's pickers lead with
    # search); otherwise only the game pack's rarely bought ones do.
    fold_all: bool = False
    # Free additions (found or given, no coins). A campaign's strict shop
    # closes them to players, all but the free-text note.
    free_adds: bool = True


def default_count(item) -> int:
    """Units granted per purchase: the item's bundle size, else 1."""
    return shop._bundle_count(item)


def _validate_material(line: AcquisitionLine, base, data: GameData, ruleset: RuleSet) -> None:
    """A line's material must exist, be enabled by ``ruleset`` and fit ``base``."""
    if not line.material_id:
        return
    material = data.materials.get(line.material_id)
    if material is None:
        raise AcquisitionError(f"{line.material_id!r} is not a material")
    if not materials.enabled(material, ruleset):
        raise AcquisitionError(f"{material.name} is not available under these rules.")
    if not materials.fits(base, material, ruleset):
        raise AcquisitionError(f"{material.name} cannot be used for {base.name}.")


def _is_magic(item) -> bool:
    return getattr(item, "item_type", None) == "magic" or bool(getattr(item, "magic", False))


def _require_enabled(obj, ruleset: RuleSet, what: str) -> None:
    if not content_available(obj, ruleset):
        raise AcquisitionDisabled(f"This {what} is disabled by the content rules.")


def validate(line: AcquisitionLine, data: GameData, context: AcquisitionContext,
             mode: str) -> None:
    """Raise ``AcquisitionError`` (player-readable) unless ``line`` is allowed."""
    if mode not in context.modes:
        raise AcquisitionError(f"You cannot {mode} here.")
    if mode == "add" and not context.free_adds and line.kind != "possession":
        raise AcquisitionDisabled(STRICT_SHOP)
    if _TAB_FOR_KIND[line.kind] not in context.tabs:
        raise AcquisitionError("That kind of acquisition is not available here.")
    if mode == "buy" and line.kind != "catalog":
        raise AcquisitionError("Only catalog items can be bought.")
    if line.material_id and line.kind not in ("catalog", "enchanted"):
        raise AcquisitionError("Only items and enchanted items have a material.")

    if line.kind == "catalog":
        item = catalog_item(line, data)
        if item is None:
            raise AcquisitionError(f"No item with id {line.catalog_id!r}")
        if _is_magic(item) and not context.allow_magic:
            raise AcquisitionError("Magic items are not available here.")
        if isinstance(item, (Animal, Vehicle)) and not context.allow_companions:
            raise AcquisitionError("Animals and vehicles are not available here.")
        _require_enabled(item, context.ruleset, "item")
        _validate_material(line, item, data, context.ruleset)
        if mode == "buy":
            if availability(item, context.ruleset) == "artefacts":
                raise AcquisitionError(f"{item.name} is not sold here: it can only be found.")
            price_cp(line, data, context.ruleset)  # enforces the one-bundle rule
    elif line.kind == "enchanted":
        if not context.allow_magic:
            raise AcquisitionError("Magic items are not available here.")
        base = catalog_item(line, data)
        if not isinstance(base, (Weapon, Armor, Ammunition)):
            raise AcquisitionError(
                f"{line.catalog_id!r} is not a base weapon, armour or ammunition")
        ench = data.enchantments.get(line.enchantment_id)
        if ench is None:
            raise AcquisitionError(f"{line.enchantment_id!r} is not an enchantment")
        if not enchant.is_compatible(base, ench):
            raise AcquisitionError(
                f"{base.name} cannot carry the enchantment {ench.name_template.format(base=base.name)}.")
        _require_enabled(base, context.ruleset, "item")
        _require_enabled(ench, context.ruleset, "enchantment")
        _validate_material(line, base, data, context.ruleset)
    elif line.kind == "spell_source":
        if line.count != 1:
            raise AcquisitionError("Spell books and scrolls are added one at a time.")
        try:
            spell_sources.new_spell_source(
                line.source_kind, line.caster_type, line.spell_ids, data,
                line.name, (line.list_id or None) if line.source_kind == "spellbook" else None,
                line.language, line.author, line.reversed)
        except ValueError as e:  # every primitive's error type subclasses ValueError
            raise AcquisitionError(str(e)) from e
    elif line.kind == "gem":
        if (line.value or 0) <= 0:
            raise AcquisitionError("a gem must be worth more than 0 gp")
    elif line.kind == "jewellery":
        if line.value is not None and line.value <= 0:
            raise AcquisitionError("a jewellery piece must be worth more than 0 gp")
    elif line.kind == "possession":
        if not line.text.strip():
            raise AcquisitionError("Describe the possession.")


def _loc(holder) -> StorageLocation:
    return StorageLocation(kind="stashed" if isinstance(holder, PartyStash) else "carried")


def _list(holder, name: str, what: str) -> list:
    lst = getattr(holder, name, None)
    if lst is None:
        raise AcquisitionError(f"A party stash cannot hold {what}.")
    return lst


def apply(holder, line: AcquisitionLine, data: GameData,
          rng: random.Random | None = None) -> None:
    """Add ``line`` to ``holder`` (free; no validation of context or price)."""
    try:
        _apply(holder, line, data, rng)
    except AcquisitionError:
        raise
    except ValueError as e:  # every primitive's error type subclasses ValueError
        raise AcquisitionError(str(e)) from e


def _apply(holder, line: AcquisitionLine, data: GameData,
           rng: random.Random | None) -> None:
    from aose.engine.storage import (
        add_item, held_container_lands_loose, landing_location, landing_location_for,
        loose_container_location)
    loc = _loc(holder)

    def landing(count: int):
        if isinstance(holder, CharacterSpec):
            return landing_location(holder, line.catalog_id, count, data,
                                    material_id=line.material_id or None)
        return loc

    def stowed(collection: str, thing):
        if isinstance(holder, CharacterSpec):
            return landing_location_for(holder, collection, thing, data)
        return loc
    kind = line.kind
    if kind == "catalog":
        item = catalog_item(line, data)
        if item is None:
            raise AcquisitionError(f"No item with id {line.catalog_id!r}")
        identified = line.identified if identify.is_identifiable_catalog(item) else True
        appearance = line.appearance if identify.is_identifiable_catalog(item) else ""
        if isinstance(item, Container):
            lst = _list(holder, "containers", "containers")
            for _ in range(line.count):
                # A held container needs a hand; with none free it is packed
                # away unused (else loose). Re-checked per unit: the first sack
                # takes the last free hand.
                if (isinstance(holder, CharacterSpec)
                        and held_container_lands_loose(holder, line.catalog_id, data)):
                    add_item(holder, line.catalog_id, 1,
                             loose_container_location(holder, line.catalog_id, data), data)
                else:
                    lst.append(shop.new_container_instance(line.catalog_id, data, loc))
        elif isinstance(item, Animal):
            lst = _list(holder, "animals", "animals")
            for _ in range(line.count):
                lst[:] = companions.add_free_animal(lst, line.catalog_id, data)
        elif isinstance(item, Vehicle):
            lst = _list(holder, "vehicles", "vehicles")
            for _ in range(line.count):
                lst[:] = companions.add_free_vehicle(lst, line.catalog_id, data, rng)
        elif isinstance(item, Grimoire):
            for _ in range(line.count):
                src = spell_sources.new_grimoire_source(line.catalog_id, data)
                src.location = stowed("spell_sources", src)
                holder.spell_sources.append(src)
        elif isinstance(item, MagicItem) and magic.needs_instance(item):
            for _ in range(line.count):
                inst = magic.new_magic_instance(line.catalog_id, data, rng)
                inst.identified = identified
                inst.appearance = appearance
                inst.location = landing(1)
                holder.magic_items.append(inst)
        else:
            add_item(holder, line.catalog_id, line.count, landing(line.count), data,
                     identified=identified, appearance=appearance,
                     material_id=line.material_id or None)
    elif kind == "enchanted":
        base = catalog_item(line, data)
        if isinstance(base, Ammunition):
            inst = enchant.new_enchanted_instance(
                line.catalog_id, line.enchantment_id, data, rng)
            inst.count = line.count
            inst.material_id = line.material_id or None
            inst.identified = line.identified
            inst.appearance = line.appearance
            inst.location = loc
            holder.items.append(inst)
        else:
            for _ in range(line.count):
                inst = enchant.new_enchanted_instance(
                    line.catalog_id, line.enchantment_id, data, rng)
                inst.material_id = line.material_id or None
                inst.identified = line.identified
                inst.appearance = line.appearance
                inst.location = loc
                holder.items.append(inst)
    elif kind == "spell_source":
        is_book = line.source_kind == "spellbook"
        new = spell_sources.add_spell_source(
            [], line.source_kind, line.caster_type, line.spell_ids, data,
            line.name, (line.list_id or None) if is_book else None, line.language,
            line.author, line.reversed)
        for src in new:
            src.location = stowed("spell_sources", src)
            holder.spell_sources.append(src)
    elif kind == "gem":
        holder.gems[:] = valuables.add_gem(
            holder.gems, line.value or 0, line.count, line.label, loc)
    elif kind == "jewellery":
        for _ in range(line.count):
            value = line.value if line.value is not None \
                else valuables.roll_jewellery_value(rng)
            holder.jewellery[:] = valuables.add_jewellery(
                holder.jewellery, value, line.damaged, line.label, loc)
    elif kind == "possession":
        lst = _list(holder, "other_possessions", "other possessions")
        if not line.text.strip():
            raise AcquisitionError("Describe the possession.")
        for _ in range(line.count):
            lst[:] = possessions.add_possession(lst, line.text)


def price_cp(line: AcquisitionLine, data: GameData, ruleset: RuleSet) -> int:
    """Copper cost of buying ``line`` under ``ruleset``: one bundle of a catalog
    item in its material (material ammunition: one unit)."""
    if line.kind != "catalog":
        raise AcquisitionError("Only catalog items can be bought.")
    item = catalog_item(line, data)
    if item is None:
        raise AcquisitionError(f"No item with id {line.catalog_id!r}")
    material_id = line.material_id or None
    per_buy = unit_bundle(line.catalog_id, material_id, data)
    if line.count != per_buy:
        named = effective_item(ItemInstance(instance_id="", catalog_id=line.catalog_id,
                                            material_id=material_id), data) or item
        raise AcquisitionError(f"{named.name} is sold {per_buy} at a time.")
    return unit_price_cp(line.catalog_id, material_id, data, ruleset)


def buy(spec, line: AcquisitionLine, data: GameData, ruleset: RuleSet, *,
        from_containers: bool = False) -> None:
    """Spend carried coins for ``line`` (priced under ``ruleset``, the one the
    line was validated against), then add it to ``spec``. ``from_containers``:
    the coins in carried containers may pay too (the wizard's kit gold in its
    belt pouch)."""
    cost = price_cp(line, data, ruleset)
    coins = copy.deepcopy(spec.coins)
    (shop.spend_cp_on_person if from_containers else shop.spend_cp)(spec, cost)
    try:
        apply(spec, line, data)
    except AcquisitionError:
        spec.coins[:] = coins
        raise


# -- the receipt -----------------------------------------------------------

def _owned_ids(spec) -> set[str]:
    return {x.instance_id for coll in (spec.items, spec.containers, spec.animals, spec.vehicles)
            for x in coll}


def buy_with_receipt(spec, line: AcquisitionLine, data: GameData, ruleset: RuleSet, *,
                     from_containers: bool = False) -> ShopReceiptLine:
    """:func:`buy`, then the receipt line that undoes it: the price paid, and
    what came in (the units of a stack it merged into, or the new instances)."""
    import uuid
    before = _owned_ids(spec)
    paid = price_cp(line, data, ruleset)
    buy(spec, line, data, ruleset, from_containers=from_containers)
    item = catalog_item(line, data)
    made = effective_item(ItemInstance(instance_id="", catalog_id=line.catalog_id,
                                       material_id=line.material_id or None), data) or item
    stacked = _stacks(item)
    wait = (data.materials[line.material_id].wait
            if line.material_id and line.material_id in data.materials else None)
    return ShopReceiptLine(
        id=uuid.uuid4().hex[:10], name=made.name, catalog_id=line.catalog_id,
        material_id=line.material_id, units=line.count, paid_cp=paid, stacked=stacked,
        instances=[] if stacked else sorted(_owned_ids(spec) - before), wait=wait)


def return_purchase(spec, receipt: ShopReceiptLine, data: GameData) -> None:
    """Undo one receipt line at full price: take back what it brought in and
    credit what it cost to the carried coins. Refuses (``AcquisitionError``,
    nothing changed) when what it bought is gone, or a container or a beast
    still holds something."""
    from aose.engine import storage as _storage
    from aose.engine.companions import clear_armor, remove_animal, remove_vehicle
    if receipt.stacked:
        stacks = [i for i in spec.items
                  if i.catalog_id == receipt.catalog_id
                  and (i.material_id or "") == receipt.material_id
                  and not getattr(i, "enchantment_id", None)]
        if sum(i.count for i in stacks) < receipt.units:
            raise AcquisitionError(
                f"You no longer have {receipt.units} {receipt.name}: sell what is left instead.")
        left = receipt.units
        for inst in reversed(stacks):     # the newest stack first
            take = min(left, inst.count)
            shop.sell_instance(spec, inst.instance_id, "drop", data, count=take)
            left -= take
            if not left:
                break
    else:
        owned = _owned_ids(spec)
        if any(i not in owned for i in receipt.instances):
            raise AcquisitionError(f"You no longer have the {receipt.name}.")
        for iid in receipt.instances:
            for kind, coll in (("container", spec.containers), ("animal", spec.animals),
                               ("vehicle", spec.vehicles)):
                if any(x.instance_id == iid for x in coll) and _storage.holdings_count(
                        spec, StorageLocation(kind=kind, id=iid)):
                    raise AcquisitionError(f"Empty the {receipt.name} first.")
        for iid in receipt.instances:
            if any(c.instance_id == iid for c in spec.containers):
                shop.sell_container(spec, iid, "drop", data)
            elif any(a.instance_id == iid for a in spec.animals):
                # worn barding comes back to the character, as on a sale
                spec.items, spec.animals = clear_armor(spec.items, spec.animals, iid, data)
                spec.animals, _ = remove_animal(spec.animals, 0, iid, "drop", data)
            elif any(v.instance_id == iid for v in spec.vehicles):
                spec.vehicles, _ = remove_vehicle(spec.vehicles, 0, iid, "drop", data)
            else:
                shop.sell_instance(spec, iid, "drop", data)
    shop.credit_cp(spec, receipt.paid_cp)


# -- catalog ---------------------------------------------------------------

_MODE_ORDER = ("buy", "add")
_TAB_ORDER = ("shop", "enchant", "scribe", "treasure")


class EnchantBase(BaseModel):
    id: str
    name: str
    default_count: int = 1
    # Materials that fit this base (prices are those of the plain item; the
    # Enchant tab only uses id/name).  Empty when only steel fits.
    materials: list[MaterialOption] = Field(default_factory=list)


class EnchantChoice(BaseModel):
    id: str
    name_template: str
    kind: str
    bases: list[EnchantBase]


class AcquisitionCatalog(BaseModel):
    modes: list[str]
    tabs: list[str]
    shop: list[ShopCategory] = Field(default_factory=list)
    enchant: list[EnchantChoice] = Field(default_factory=list)
    scribe: "SpellSourceAddOptions | None" = None
    treasure: bool = False
    # False: only the free-text note may be added for free (a strict shop).
    free_adds: bool = True
    # What the weight column shows: coins ("cn", detailed encumbrance),
    # slots ("slots"), or nothing (no encumbrance, or basic: weight uncounted).
    weight: Literal["cn", "slots"] | None = None
    # Shop category ids that start folded (one click away; a search opens
    # them): the rarely bought ones, or every one for the referee.
    folded: list[str] = Field(default_factory=list)


def _material_weight(item, material_id: str, data: GameData) -> int:
    """One unit of ``item`` made of ``material_id`` ("" = steel): its weight."""
    made = effective_item(ItemInstance(instance_id="", catalog_id=item.id,
                                       material_id=material_id or None), data)
    return item_weight_cn(made or item)


def material_options(item, data: GameData, ruleset: RuleSet) -> list[MaterialOption]:
    """The material drop-down for ``item`` under ``ruleset``: steel (id "")
    first, then each available material in data order, each priced for one
    purchase.  The default is the dominant material when it fits, else steel.
    Empty when only steel is available (no drop-down)."""
    available = materials.available_materials(item, ruleset, data)
    if not available:
        return []
    default = materials.default_material(item, ruleset, data) or ""
    out = []
    for mid, name in [("", "Steel"), *((m.id, m.name) for m in available)]:
        out.append(MaterialOption(
            id=mid, name=name,
            cost_gp=unit_price_cp(item.id, mid or None, data, ruleset) / 100,
            bundle_count=unit_bundle(item.id, mid or None, data),
            weight_cn=_material_weight(item, mid, data),
            default=mid == default,
            wait=data.materials[mid].wait if mid in data.materials else None))
    return out


def _enchant_choices(data: GameData, ruleset: RuleSet, bar=None) -> list[EnchantChoice]:
    """Each enabled enchantment with its compatible base items, sorted by kind
    then id. A base weapon the kindred ``bar`` refuses isn't offered, as in the
    plain shop; an enchantment left with no base isn't either."""
    out = []
    options: dict[str, list[MaterialOption]] = {}   # per base id, shared across enchantments
    for ench in sorted(data.enchantments.values(), key=lambda e: (e.kind, e.id)):
        if not content_available(ench, ruleset):
            continue
        bases = enchant.compatible_bases(ench, data)
        if bar:
            bases = [b for b in bases if not (isinstance(b, Weapon) and bar.refuses(b))]
        if not bases:
            continue
        for b in bases:
            if b.id not in options:
                options[b.id] = material_options(b, data, ruleset)
        out.append(EnchantChoice(
            id=ench.id, name_template=ench.name_template, kind=ench.kind,
            bases=[EnchantBase(id=b.id, name=b.name, default_count=default_count(b),
                               materials=options[b.id])
                   for b in bases]))
    return out


def _resolve_catalog_types() -> None:
    """Resolve the ``scribe`` forward reference (kept lazy so importing this
    module does not import the sheet view)."""
    if AcquisitionCatalog.__pydantic_complete__:
        return
    from aose.sheet.view import SpellSourceAddOptions
    AcquisitionCatalog.model_rebuild(
        _types_namespace={"SpellSourceAddOptions": SpellSourceAddOptions})


def _stacks(item) -> bool:
    """Whether ``apply`` lands a catalog line as one stack of ``count`` (else
    ``count`` separate instances, roster entries or containers)."""
    if isinstance(item, (Container, Animal, Vehicle, Grimoire)) or magic.needs_instance(item):
        return False
    return is_stackable(item)


def _shop(data: GameData, context: AcquisitionContext) -> list[ShopCategory]:
    categories = shop.shop_categories(
        data, context.ruleset, include_magic=context.allow_magic,
        allowed_weapons=context.allowed_weapons, allowed_armor=context.allowed_armor,
        allow_shields=context.allow_shields, include_companions=context.allow_companions)
    mode = context.ruleset.encumbrance
    slot_rules = data.game.slot_encumbrance
    flat = data.game.misc_gear_cn
    for category in categories:
        if mode == "detailed" and flat is not None and any(
                isinstance(data.items[r.id], AdventuringGear) for r in category.items):
            category.weight_note = f"Gear without a weight here counts together as {flat} cn"
        for row in category.items:
            item = data.items[row.id]
            if mode == "slots":
                row.slots = slots.stack_slots(item, row.bundle_count, slot_rules)
            elif mode == "detailed" and flat is not None and isinstance(item, AdventuringGear):
                row.weight_cn = 0     # its own weight is untracked (PB p221)
            row.stackable = _stacks(item)
            row.identifiable = identify.is_identifiable_catalog(item)
            row.cost_gp = unit_price_cp(row.id, None, data, context.ruleset) / 100
            row.buyable = availability(item, context.ruleset) != "artefacts"
            row.materials = material_options(item, data, context.ruleset)
    # A weapon the kindred can't use isn't offered at all (a class's own
    # limits only flag the row: a retainer may carry it).
    bar = context.allowed_weapons.bar if context.allowed_weapons is not None else None
    if bar:
        for category in categories:
            category.items = [row for row in category.items
                              if not (isinstance(data.items[row.id], Weapon)
                                      and bar.refuses(data.items[row.id]))]
        categories = [c for c in categories if c.items]
    return categories


def catalog(data: GameData, context: AcquisitionContext) -> AcquisitionCatalog:
    """Everything the acquisition UI may offer under ``context``."""
    _resolve_catalog_types()
    from aose.sheet.view import spell_source_add_options
    tabs = [t for t in _TAB_ORDER if t in context.tabs]
    shop_rows = _shop(data, context) if "shop" in tabs else []
    enchant_choices = (_enchant_choices(data, context.ruleset,
                                        bar=(context.allowed_weapons.bar
                                             if context.allowed_weapons is not None else None))
                       if "enchant" in tabs and context.allow_magic else [])
    # A tab with nothing in it isn't offered (Dolmenwood has no enchantments).
    if not enchant_choices:
        tabs = [t for t in tabs if t != "enchant"]
    return AcquisitionCatalog(
        modes=[m for m in _MODE_ORDER if m in context.modes],
        tabs=tabs,
        shop=shop_rows,
        enchant=enchant_choices,
        scribe=spell_source_add_options(data, context.ruleset) if "scribe" in tabs else None,
        treasure="treasure" in tabs,
        free_adds=context.free_adds,
        weight={"detailed": "cn", "slots": "slots"}.get(context.ruleset.encumbrance),
        folded=[c.id for c in shop_rows if context.fold_all or c.rarely],
    )


# -- presets ---------------------------------------------------------------

def _allowance(class_ids: list[str], data: GameData, ruleset: RuleSet,
               cult=None, bar: KindredBar = NO_BAR) -> dict:
    """The shop's weapon, armour and shield gates: the classes' allowance and
    the kindred's ``bar`` (a Small kindred sees no Large weapons)."""
    from aose.engine.cults import apply_weapon_doctrine
    classes = apply_weapon_doctrine([data.classes[c] for c in class_ids if c in data.classes], cult)
    return gear_gates(classes, data, ruleset, bar=bar)


def sheet_context(spec: CharacterSpec, data: GameData, *,
                  strict_shop: bool = False) -> AcquisitionContext:
    """The live sheet's shop. ``strict_shop`` (a campaign's Strict shop
    restriction) drops magic catalog items and the Enchant and Scribe tabs,
    and closes free additions to all but the free-text note: the referee
    records what is found."""
    return AcquisitionContext(
        ruleset=spec.ruleset, allow_magic=not strict_shop, allow_companions=True,
        modes=frozenset({"buy", "add"}), free_adds=not strict_shop,
        tabs=(_TAB_ORDER if not strict_shop
              else tuple(t for t in _TAB_ORDER if t not in ("enchant", "scribe"))),
        **_allowance([e.class_id for e in spec.classes], data, spec.ruleset,
                     cult=_active_cult(spec, data), bar=_kindred_bar(spec, data)))


def wizard_context(ruleset: RuleSet, class_ids: list[str], data: GameData,
                   cult=None, bar: KindredBar = NO_BAR) -> AcquisitionContext:
    """The wizard's equipment shop; ``cult`` (the draft's chosen cult) applies a
    demon lord's cleric weapons, and ``bar`` is the draft's kindred bar."""
    return AcquisitionContext(
        ruleset=ruleset, allow_magic=False, allow_companions=True,
        modes=frozenset({"buy"}), tabs=("shop",),
        **_allowance(class_ids, data, ruleset, cult=cult, bar=bar))


def _kindred_bar(spec, data):
    from aose.engine.features import kindred_bar
    return kindred_bar(spec, data)


def _active_cult(spec, data):
    from aose.engine.cults import active_cult
    return active_cult(spec, data)


def award_context(campaign_rules: RuleSet, data: GameData) -> AcquisitionContext:
    return AcquisitionContext(
        ruleset=campaign_rules, allow_magic=True, allow_companions=False,
        modes=frozenset({"add"}), tabs=_TAB_ORDER, fold_all=True)
