"""Enchantment engine — the cycle-free core for magic-item composition.

Imports only models, the data loader, and dice (like ``magic.py``).  The
derivation modules import *from here*, never the other way round.

A magic weapon/armour is composed at runtime from a base catalog item + a
reusable ``Enchantment``.  ``resolve_weapon`` / ``resolve_armor`` return a
synthetic ``Weapon`` / ``Armor``; nothing composed is persisted.

``aose.engine.items.effective_item`` is the single entry point: plain
ItemInstance → catalog item; enchanted ItemInstance → composed synthetic.  The old separate
list-based equip/unequip are gone (enchanted gear is now an ItemInstance in
spec.items, equipped via aose.engine.equip like any other item).
"""
from __future__ import annotations

import random
import uuid

from aose.data.loader import GameData
from aose.engine.dice import roll
from aose.engine.item_match import admits, nature
from aose.models import (
    Ammunition,
    Armor,
    Enchantment,
    ItemInstance,
    Weapon,
)


class UnknownEnchantment(ValueError):
    pass


class IncompatibleBase(ValueError):
    pass


class NoCharges(ValueError):
    pass


def is_compatible(base, ench: Enchantment) -> bool:
    """A base is compatible when its nature matches the enchantment kind and
    the enchantment's ``applies_to`` admits it (``item_match.admits``)."""
    return nature(base) == ench.kind and admits(base, ench.applies_to)


def compatible_bases(ench: Enchantment, data: GameData) -> list:
    """Every catalog base item compatible with ``ench``, sorted by name."""
    out = [item for item in data.items.values()
           if isinstance(item, (Weapon, Armor, Ammunition)) and is_compatible(item, ench)]
    out.sort(key=lambda i: i.name)
    return out


def resolve_weapon(base: Weapon, ench: Enchantment, instance_id: str,
                   base_id: str | None = None) -> Weapon:
    """Synthetic ``Weapon`` = base (as composed by earlier layers) + enchantment
    bonus.  A copy of ``base``, so every base field (material adjustments,
    notes, condition, …) carries through."""
    return base.model_copy(deep=True, update={
        "id": f"ench:{instance_id}",
        "name": ench.name_template.format(base=base.name),
        "description": None,
        "rule_text": {},
        "cost_gp": 0,
        "magic": True,
        "magic_bonus": ench.magic_bonus,
        "conditional_bonus": ench.conditional_bonus,
        "base_weapon": base_id or base.base_weapon or base.id,
    })


def resolve_armor(base: Armor, ench: Enchantment, instance_id: str,
                  base_id: str | None = None) -> Armor:
    """Synthetic ``Armor`` = base (as composed by earlier layers) + enchantment
    bonus.  Enchanted armour weighs half; a lighter material (mithral) keeps
    its own multiplier rather than stacking (spec §6)."""
    return base.model_copy(deep=True, update={
        "id": f"ench:{instance_id}",
        "name": ench.name_template.format(base=base.name),
        "description": None,
        "rule_text": {},
        "cost_gp": 0,
        "magic": True,
        "magic_bonus": ench.magic_bonus,
        "weight_multiplier": min(base.weight_multiplier, 0.5),
        "base_armor": base_id or base.base_armor or base.id,
    })


def _kind_of_instance(inst: ItemInstance, data: GameData) -> str | None:
    ench = data.enchantments.get(inst.enchantment_id) if inst.enchantment_id else None
    return ench.kind if ench else None


def _index(items: list[ItemInstance], instance_id: str) -> int:
    for i, m in enumerate(items):
        if m.instance_id == instance_id:
            return i
    raise UnknownEnchantment(f"No enchanted instance {instance_id!r}")


def apply_enchantment(item, inst: ItemInstance, data: GameData):
    """The enchantment layer: compose ``inst``'s enchantment onto ``item`` (the
    already-composed item from earlier layers).  Returns ``item`` unchanged for a
    plain instance, or None if the enchantment/base is unusable.  The synthetic's
    ``base_weapon``/``base_armor`` stay the catalog id (``inst.catalog_id``)."""
    if inst.enchantment_id is None:
        return item
    ench = data.enchantments.get(inst.enchantment_id)
    if ench is None or not isinstance(item, (Weapon, Armor, Ammunition)):
        return None
    if isinstance(item, Ammunition):
        return item.model_copy(update={
            "id": f"ench:{inst.instance_id}",
            "name": ench.name_template.format(base=item.name),
            "description": ench.description or item.description,
            "magic": True,
            "cost_gp": 0,
            "bundle_count": 1,
        })
    if ench.kind == "weapon":
        return resolve_weapon(item, ench, inst.instance_id, inst.catalog_id)
    return resolve_armor(item, ench, inst.instance_id, inst.catalog_id)


def new_enchanted_instance(base_id: str, enchantment_id: str, data: GameData,
                           rng: random.Random | None = None) -> ItemInstance:
    """Create a fresh enchanted ItemInstance.  Validates the base exists, the
    enchantment exists, and the two are compatible.  Rolls ``charge_dice`` or
    seeds ``max_charges``."""
    base = data.items.get(base_id)
    if not isinstance(base, (Weapon, Armor, Ammunition)):
        raise ValueError(f"{base_id!r} is not a base weapon, armour or ammunition")
    ench = data.enchantments.get(enchantment_id)
    if ench is None:
        raise UnknownEnchantment(f"{enchantment_id!r} is not an enchantment")
    if not is_compatible(base, ench):
        raise IncompatibleBase(f"{base_id!r} is not compatible with {enchantment_id!r}")
    charges_max: int | None = None
    if ench.charge_dice:
        charges_max = roll(ench.charge_dice, rng)
    elif ench.max_charges is not None:
        charges_max = ench.max_charges
    return ItemInstance(
        instance_id=uuid.uuid4().hex,
        catalog_id=base_id,
        enchantment_id=enchantment_id,
        equip=None,
        charges_max=charges_max,
        charges_remaining=charges_max,
    )


def add_free_enchanted(spec, base_id: str, enchantment_id: str, data: GameData) -> None:
    """Append a new enchanted ItemInstance to spec.items."""
    spec.items.append(new_enchanted_instance(base_id, enchantment_id, data))


def equipped_enchanted(spec, data: GameData, kind: str) -> list:
    """Resolved synthetic items for every EQUIPPED enchanted instance of the
    given ``kind`` (``weapon`` / ``armor`` / ``shield``)."""
    from aose.engine.items import effective_item
    out = []
    for inst in spec.items:
        if inst.enchantment_id is None or inst.equip is None:
            continue
        if _kind_of_instance(inst, data) != kind:
            continue
        resolved = effective_item(inst, data)
        if resolved is not None:
            out.append(resolved)
    return out


def use_charge(items: list[ItemInstance], instance_id: str) -> list[ItemInstance]:
    idx = _index(items, instance_id)
    inst = items[idx]
    if inst.charges_remaining is None or inst.charges_remaining <= 0:
        raise NoCharges(f"{inst.enchantment_id!r} has no charges left")
    updated = inst.model_copy(update={"charges_remaining": inst.charges_remaining - 1})
    return [*items[:idx], updated, *items[idx + 1:]]


def reset_charges(items: list[ItemInstance], instance_id: str) -> list[ItemInstance]:
    idx = _index(items, instance_id)
    updated = items[idx].model_copy(update={"charges_remaining": items[idx].charges_max})
    return [*items[:idx], updated, *items[idx + 1:]]


def remove(items: list[ItemInstance], instance_id: str) -> list[ItemInstance]:
    idx = _index(items, instance_id)
    return [*items[:idx], *items[idx + 1:]]


def set_note(items: list[ItemInstance], instance_id: str, note: str) -> list[ItemInstance]:
    idx = _index(items, instance_id)
    updated = items[idx].model_copy(update={"note": note})
    return [*items[:idx], updated, *items[idx + 1:]]
