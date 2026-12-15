"""Item front door — the one sanctioned way to read an item off an instance.

``catalog_item`` reads the raw catalog entry for any holder with a
``catalog_id``.  ``effective_item`` composes an ``ItemInstance`` through the
ordered ``_LAYERS`` pipeline (catalog -> material -> condition ->
enchantment).  Each layer returns the item unchanged when it does not apply,
or ``None`` when the instance cannot be resolved.  A non-intact weapon's
condition suffix (" (bent)") is appended after the whole pipeline, so it ends
the name even when the enchantment re-templates it ("Bronze Sword +1 (bent)").

``item_weight_cn`` is one unit's composed weight (carried or stowed alike), and
``unit_price_cp`` / ``instance_price_cp`` are the material prices (CC5 p16-17)
the shop charges, sells and refunds at — copper-exact, rounded up.

Imports ``enchant`` and ``materials``; ``enchant``'s legacy delegates import
this module lazily.
"""
from __future__ import annotations

import math
from fractions import Fraction
from typing import Callable

from aose.data.loader import GameData
from aose.engine import enchant, materials
from aose.models import Ammunition, Armor, Breakage, Container, Item, ItemInstance, RuleSet, Weapon


def catalog_item(obj, data: GameData) -> Item | None:
    """The raw catalog entry for anything carrying a ``catalog_id``; a bonded
    companion's own stat block (``AnimalInstance.stats``, engine/bonds.py)
    stands in for one."""
    stats = getattr(obj, "stats", None)
    if stats is not None:
        return stats
    return data.items.get(obj.catalog_id)


def _material_layer(item: Item, inst: ItemInstance, data: GameData) -> Item | None:
    """Apply ``inst.material_id``'s typed effect for the item's nature.  No-op
    for steel (None), an unknown material, or a nature the material has no
    effect for.  Applied whatever the current rules: owned items keep it."""
    material = data.materials.get(inst.material_id) if inst.material_id else None
    effect = material.effects.get(materials.nature(item)) if material else None
    if effect is None:
        return item
    update: dict = {"material_id": material.id,
                    "notes": [*item.notes, *effect.notes]}
    if isinstance(item, Ammunition):
        update["name"] = f"{material.name} {item.unit_name or item.name}"
        update["bundle_count"] = 1
        update["attack_adjust"] = item.attack_adjust + effect.attack_adjust
        update["damage_adjust"] = item.damage_adjust + effect.damage_adjust
        return item.model_copy(update=update)
    update["name"] = f"{material.name} {item.name}"
    update["weight_multiplier"] = min(item.weight_multiplier, effect.weight_multiplier)
    if isinstance(item, Weapon):
        update["attack_adjust"] = item.attack_adjust + effect.attack_adjust
        update["damage_adjust"] = item.damage_adjust + effect.damage_adjust
        update["base_weapon"] = item.base_weapon or inst.catalog_id
    elif isinstance(item, Armor):
        if item.is_shield:
            update["ac_bonus"] = item.ac_bonus + effect.ac_adjust
        else:
            # Descending AC: a better (+) material lowers the number.
            update["ac_descending"] = item.ac_descending - effect.ac_adjust
            if item.untailored_ac_descending is not None:
                update["untailored_ac_descending"] = (
                    item.untailored_ac_descending - effect.ac_adjust)
        if effect.movement_impact is not None:
            update["movement_impact"] = effect.movement_impact
        update["base_armor"] = item.base_armor or inst.catalog_id
    return item.model_copy(update=update)


_CONDITION_EFFECTS: dict[str, dict] = {
    "bent": {"attack": -1, "damage": -1, "halve": False,
             "note": "Bent: −1 to attack and damage until repaired"},
    "broken": {"attack": -1, "damage": 0, "halve": True,
               "note": "Broken: −1 to attack, half damage until repaired"},
    "destroyed": {"attack": 0, "damage": 0, "halve": False, "note": None},
}
_CANNOT_FIRE_NOTE = "Broken: cannot fire until repaired"


def _condition_layer(item: Item, inst: ItemInstance, data: GameData) -> Item | None:
    """Weapons only: bent -1 attack/-1 damage; broken -1 attack, half damage
    (or, for a cannot-fire breakage, unable to fire); destroyed just marks the
    item (equip/attack consumers act on it)."""
    fx = _CONDITION_EFFECTS.get(inst.condition)
    if fx is None or not isinstance(item, Weapon):
        return item
    if inst.condition == "broken":
        spec = breakage_for(inst, data)
        if spec is not None and spec.broken_effect == "cannot_fire":
            return item.model_copy(update={
                "condition": inst.condition, "cannot_fire": True,
                "notes": [*item.notes, _CANNOT_FIRE_NOTE]})
    return item.model_copy(update={
        "condition": inst.condition,
        "attack_adjust": item.attack_adjust + fx["attack"],
        "damage_adjust": item.damage_adjust + fx["damage"],
        "halve_damage": item.halve_damage or fx["halve"],
        "notes": [*item.notes, *([fx["note"]] if fx["note"] else [])],
    })


def _condition_suffix(item: Item) -> Item:
    """Final naming step: a non-intact weapon's name ends with its condition."""
    if isinstance(item, Weapon) and item.condition != "intact":
        return item.model_copy(update={"name": f"{item.name} ({item.condition})"})
    return item


_LAYERS: list[Callable[[Item, ItemInstance, GameData], Item | None]] = [
    _material_layer,
    _condition_layer,
    enchant.apply_enchantment,
]


def effective_item(inst: ItemInstance, data: GameData) -> Item | None:
    """The instance's composed item, or None if it cannot be resolved."""
    item = catalog_item(inst, data)
    if item is None:
        return None
    for layer in _LAYERS:
        item = layer(item, inst, data)
        if item is None:
            return None
    return _condition_suffix(item)


def separate_stack(inst: ItemInstance, data: GameData | None) -> bool:
    """A stack that never merges and moves, sells and drops whole (a power
    cell, whose count is its charges); only "use" takes part of it."""
    item = catalog_item(inst, data) if data is not None else None
    return bool(getattr(item, "separate_stacks", False))


def stack_key(inst: ItemInstance) -> tuple:
    """Instances with equal keys may merge into one stack."""
    loc = inst.location
    return (inst.catalog_id, inst.enchantment_id, inst.material_id, inst.condition,
            inst.identified, inst.appearance, (loc.kind, loc.id))


def item_weight_cn(item: Item) -> int:
    """One unit's encumbrance weight: the listed weight scaled by the composed
    ``weight_multiplier`` (mithral, enchanted armour).  A container's
    multiplier scales its *contents*, not itself, so it is ignored here."""
    mult = 1 if isinstance(item, Container) else getattr(item, "weight_multiplier", 1)
    return int(item.weight_cn * mult)


# -- prices (CC5 p16-17; spec §4) -------------------------------------------

def material_capable(item: Item, ruleset: RuleSet, data: GameData) -> bool:
    """Whether a dominant-table (weaker) material fits this item, i.e. whether
    its steel price is local to the setting's dominant material.  Read from fit
    data whatever the rules: rope, shields, leather armour and arrows are never
    bone or bronze, so a plain one keeps its catalog price in a bronze world."""
    return any(m.price.kind == "dominant_table" and materials.fits(item, m, ruleset)
               for m in data.materials.values())


def _unit_priced(item: Item, material) -> bool:
    """Material ammunition is priced (and sold) one unit at a time."""
    return (material is not None and isinstance(item, Ammunition)
            and item.id in material.price.unit_prices)


def availability(item, ruleset: RuleSet | None) -> str:
    """How easily ``item`` is found where the ruleset sets it (an energy
    weapon: CC2 p24): ``commonplace``, ``exceptional`` (ten times the price)
    or ``artefacts`` (never sold). An item naming no availability rule is
    commonplace."""
    field = getattr(item, "availability", None)
    if field is None or ruleset is None:
        return "commonplace"
    return getattr(ruleset, field, "commonplace")


_EXCEPTIONAL_PRICE = 10


def unit_price_cp(catalog_id: str, material_id: str | None, data: GameData,
                  ruleset: RuleSet) -> int:
    """Price of one purchase of ``catalog_id`` made of ``material_id`` (None =
    steel) under ``ruleset``, in copper, rounded up.  Exact fractions until the
    final ceiling, so a 6⅗ gp silver bolt costs 660 cp.

    * Material ammunition: its per-unit price × table[D][steel] (only when the
      ammunition is material-capable, else × 1), for one unit.
    * Plain items no weaker material fits: the catalog (bundle) price.
    * Otherwise catalog × ``materials.price_factor``: the local steel price for
      steel, table[D][M] for a weaker material, the item's local plain
      price × the multiplier for an enhanced one (table[D][steel] applies only
      to a material-capable item)."""
    item = data.items.get(catalog_id)
    if item is None:
        return 0
    material = data.materials.get(material_id) if material_id else None
    capable = material_capable(item, ruleset, data)
    # An enhanced material multiplies the item's LOCAL PLAIN price: the dominant
    # table's steel column only where the item is a material-capable one; a
    # plain shield or arrow is not, so it keeps its catalog price in any world.
    local_steel = data.material_price_table[materials.dominant(ruleset, data)]["steel"] if capable else 1
    if _unit_priced(item, material):
        gp = Fraction(str(material.price.unit_prices[catalog_id])) * local_steel
    elif material is None and (materials.dominant(ruleset, data) == "steel" or not capable):
        gp = Fraction(str(item.cost_gp))
    elif material is not None and material.price.kind == "steel_multiplier":
        gp = (Fraction(str(item.cost_gp)) * local_steel
              * Fraction(str(material.price.multiplier)))
    else:
        gp = Fraction(str(item.cost_gp)) * materials.price_factor(
            material.id if material is not None else None, ruleset, data)
    if availability(item, ruleset) == "exceptional":
        gp *= _EXCEPTIONAL_PRICE
    return math.ceil(gp * 100)


def unit_bundle(catalog_id: str, material_id: str | None, data: GameData) -> int:
    """Units one purchase grants: material ammunition one, else the catalog bundle."""
    item = data.items.get(catalog_id)
    if item is None:
        return 1
    material = data.materials.get(material_id) if material_id else None
    return 1 if _unit_priced(item, material) else getattr(item, "bundle_count", 1)


def instance_price_cp(inst: ItemInstance, data: GameData, ruleset: RuleSet) -> int:
    """The current material price of one purchase of what ``inst`` is (spec
    §5): its catalog item in its material under ``ruleset``, ignoring any
    enchantment and however it was acquired.  Destroyed: worthless."""
    if inst.condition == "destroyed":
        return 0
    return unit_price_cp(inst.catalog_id, inst.material_id, data, ruleset)


# -- condition: bend / break / destroy, repair (CC5 p16; spec §6) ------------

DAMAGE_TIPS = {
    "bend": "Weaker material: on a natural 1 attack roll this weapon bends "
            "(−1 attack and damage).",
    "break": "Weaker material: on a natural 1 attack roll this weapon breaks "
             "(−1 attack, half damage).",
    "destroy": "Weaker material: on a natural 1 attack roll this weapon is "
               "destroyed (cannot be repaired).",
}
_VERB = {"bent": "bend", "broken": "break", "destroyed": "destroy"}


def breakage_for(inst: ItemInstance, data: GameData) -> Breakage | None:
    """How this weapon breaks and is repaired, from exactly one place: its
    weaker material's ``breakage`` (bone, bronze, stone), else its catalog
    entry's own ``breakage`` (an energy gun), else None (it never breaks)."""
    item = catalog_item(inst, data)
    if not isinstance(item, Weapon):
        return None
    material = data.materials.get(inst.material_id) if inst.material_id else None
    effect = material.effects.get("weapon") if material else None
    if effect is not None and effect.breakage is not None:
        return Breakage(track=effect.breakage)
    return item.breakage


def breakage_track(inst: ItemInstance, data: GameData) -> list[str]:
    """The condition steps this weapon can pass through, intact first."""
    spec = breakage_for(inst, data)
    if spec is None:
        return [inst.condition] if inst.condition != "intact" else []
    track = ["intact", "bent", "broken"] if spec.track == "bend" else ["intact", "broken"]
    return [*track, "destroyed"] if spec.destroyable else track


def next_condition(inst: ItemInstance, data: GameData) -> str | None:
    track = breakage_track(inst, data)
    if inst.condition in track:
        i = track.index(inst.condition)
        if i + 1 < len(track):
            return track[i + 1]
    return None


def damage_verb(inst: ItemInstance, data: GameData) -> str | None:
    """The next step's verb ("bend" | "break" | "destroy"), or None."""
    nxt = next_condition(inst, data)
    return _VERB.get(nxt) if nxt else None


def damage_tip(inst: ItemInstance, data: GameData) -> str:
    """The damage button's tip: the weapon's own breakage tip, else the
    material tip for the next step's verb ("" when it can't be damaged)."""
    verb = damage_verb(inst, data)
    if verb is None:
        return ""
    spec = breakage_for(inst, data)
    return (spec.tip if spec is not None and spec.tip else None) or DAMAGE_TIPS[verb]


def _owned(world, instance_id: str) -> ItemInstance:
    inst = next((i for i in world.items if i.instance_id == instance_id), None)
    if inst is None:
        raise ValueError(f"no item instance {instance_id!r}")
    return inst


def damage_weapon(world, instance_id: str, data: GameData) -> None:
    """Advance the weapon one condition step; destroyed unequips and unloads."""
    inst = _owned(world, instance_id)
    nxt = next_condition(inst, data)
    if nxt is None:
        raise ValueError("This weapon cannot be damaged further")
    inst.condition = nxt
    if nxt == "destroyed":
        inst.equip = None
        inst.loaded_ammo_id = None


def repair_by(inst: ItemInstance, data: GameData) -> str | None:
    """The specialist who repairs this damaged weapon at no price (a gun's
    gunsmith), or None."""
    if inst.condition not in ("bent", "broken"):
        return None
    spec = breakage_for(inst, data)
    return spec.repair_by if spec is not None else None


def repair_cost_cp(inst: ItemInstance, data: GameData, ruleset: RuleSet) -> int | None:
    """Repair price in copper (bent 1/3, broken 1/2 of the intact price under
    ``ruleset``, rounded up; a fixed ``repair_gp``; 0 for a specialist's
    ``repair_by``), or None when the weapon cannot be repaired."""
    if inst.condition not in ("bent", "broken"):
        return None
    spec = breakage_for(inst, data)
    if spec is not None and spec.repair_by is not None:
        return 0
    if spec is not None and spec.repair_gp is not None:
        return math.ceil(Fraction(str(spec.repair_gp)) * 100)
    price = instance_price_cp(inst.model_copy(update={"condition": "intact"}), data, ruleset)
    return -(-price // (3 if inst.condition == "bent" else 2))


def repair_weapon(world, instance_id: str, data: GameData, ruleset: RuleSet) -> None:
    """Pay carried coins to restore a bent or broken weapon to intact (nothing
    for a specialist's unpriced repair, e.g. a gunsmith's)."""
    from aose.engine.shop import spend_cp
    inst = _owned(world, instance_id)
    cost = repair_cost_cp(inst, data, ruleset)
    if cost is None:
        raise ValueError("Only a bent or broken weapon can be repaired")
    if cost:
        spend_cp(world, cost)
    inst.condition = "intact"
