"""Ammunition engine — cycle-free core for ammo stacks, loading, and the
magic-ammo bonus a loaded stack confers to its launcher.

Ammo is now a flat ItemInstance in spec.items (catalog_id = the ammo base id,
enchantment_id optional, count >= 1).  The loaded-state lives on the weapon's
ItemInstance: ``loaded_ammo_id`` is the instance_id of the loaded ammo item.

buy/add/adjust helpers that operated on the old list[AmmoStack] are removed;
shop.py handles those in the unified items bucket (Task 17).
"""
from __future__ import annotations

from aose.engine.equip import equipped_instance, slot_item
from aose.engine.items import effective_item
from aose.data.loader import GameData
from aose.models import Ammunition, ConditionalBonus, Weapon


class UnknownAmmo(ValueError):
    pass


class IncompatibleAmmo(ValueError):
    pass


class InsufficientGold(ValueError):
    pass


def accepts(weapon: Weapon, ammo_base: Ammunition) -> bool:
    """True when the launcher fires this ammo (a group/id token overlaps)."""
    tokens = {ammo_base.id, *ammo_base.groups}
    return any(t in weapon.accepts_ammo for t in tokens)


def _ammo_base(base_id: str, data: GameData) -> Ammunition:
    base = data.items.get(base_id)
    if not isinstance(base, Ammunition):
        raise UnknownAmmo(f"{base_id!r} is not ammunition")
    return base


def loaded_stack(weapon_inst, spec, data: GameData):
    """The ammo ItemInstance loaded into the weapon instance, or None."""
    if weapon_inst is None:
        return None
    ammo_id = getattr(weapon_inst, "loaded_ammo_id", None)
    if ammo_id is None:
        return None
    return next((i for i in spec.items if i.instance_id == ammo_id and i.count > 0), None)


def loaded_bonus(weapon_inst, spec, data: GameData) -> tuple[int, ConditionalBonus | None]:
    """The flat magic_bonus + conditional_bonus the loaded ammo confers."""
    stack = loaded_stack(weapon_inst, spec, data)
    if stack is None or stack.enchantment_id is None:
        return 0, None
    ench = data.enchantments.get(stack.enchantment_id)
    if ench is None:
        return 0, None
    return ench.magic_bonus, ench.conditional_bonus


def loaded_attack_adjust(weapon_inst, spec, data: GameData) -> int:
    """To-hit adjustment from the loaded ammo's material (not its magic)."""
    stack = loaded_stack(weapon_inst, spec, data)
    if stack is None:
        return 0
    item = effective_item(stack, data)
    return getattr(item, "attack_adjust", 0) if item is not None else 0


def is_unloaded(weapon_inst, weapon: Weapon, spec, data: GameData) -> bool:
    """True for a launcher (accepts_ammo non-empty) with no valid loaded ammo."""
    if not weapon.accepts_ammo:
        return False
    return loaded_stack(weapon_inst, spec, data) is None


def resolve_ammo(inst, data: GameData) -> dict:
    """Display view from an ammo ItemInstance: name (+ enchantment), magic_bonus,
    conditional_bonus.  inst.catalog_id is the base ammo id."""
    base = effective_item(inst, data)
    name = base.name if base else inst.catalog_id
    magic_bonus, conditional = 0, None
    if inst.enchantment_id:
        ench = data.enchantments.get(inst.enchantment_id)
        if ench:
            name = ench.name_template.format(base=name)
            magic_bonus, conditional = ench.magic_bonus, ench.conditional_bonus
    return {"instance_id": inst.instance_id, "name": name, "count": inst.count,
            "magic_bonus": magic_bonus, "conditional": conditional,
            "base_id": inst.catalog_id, "enchantment_id": inst.enchantment_id}


class OutOfAmmo(ValueError):
    """An attack roll refused: the weapon has nothing loaded, or can't fire."""


def _equipped_weapon(world, atk, data: GameData):
    """``(instance, Weapon)`` of the weapon in hand an attack row stands for,
    or ``(None, None)`` (unarmed, a feature weapon)."""
    for slot in ("main_hand", "off_hand"):
        inst = equipped_instance(world, slot)
        item = slot_item(world, slot, data)
        if inst is None or not isinstance(item, Weapon):
            continue
        if atk.manageable_item_id is not None:
            if inst.instance_id == atk.manageable_item_id:
                return inst, item
        elif item.id == atk.weapon_id:
            return inst, item
    return None, None


def fire(world, atk, data: GameData, *, thrown: bool = False) -> str | None:
    """Spend one shot for an attack roll with attack row ``atk``
    (``attacks.AttackProfile``) of ``world`` (the character's or a retainer's
    spec), as one roll is one shot: an arrow, a quarrel, a sling stone, a
    firearm's shot, an energy gun's charge (CC2: each shot uses 1 charge).

    Raises ``OutOfAmmo`` for a row that can't fire (``atk.unloaded``: a
    launcher with nothing loaded, an energy blade with no cell, a broken gun).
    A melee weapon that takes ammo (an energy blade spends its charges by the
    encounter, not by the blow) and a weapon thrown spend nothing; neither does
    ammunition that never runs out. The last unit drops the stack and unloads
    every weapon it was in. Returns what is left, for the roll's label
    (``"11 arrows left"``), or ``None`` when nothing was spent."""
    if atk.unloaded:
        label = atk.unloaded_label
        if label == "unloaded":
            raise OutOfAmmo(f"{atk.name} is out of ammunition: load some on its card first.")
        raise OutOfAmmo(f"{atk.name} can't attack: {label}.")
    if thrown or atk.melee:
        return None
    inst, weapon = _equipped_weapon(world, atk, data)
    if weapon is None or not weapon.accepts_ammo:
        return None
    stack = loaded_stack(inst, world, data)
    item = effective_item(stack, data) if stack is not None else None
    if item is None or getattr(item, "unlimited", False):
        return None
    stack.count -= 1
    if stack.count <= 0:
        world.items.remove(stack)
        for i in world.items:
            if i.loaded_ammo_id == stack.instance_id:
                i.loaded_ammo_id = None
        return f"no {units_left(item, 0)} left"
    return f"{stack.count} {units_left(item, stack.count)} left"


def units_left(item: Ammunition, n: int) -> str:
    """What ``n`` units of ammo are called in a count: ``arrow``/``arrows``,
    ``charges`` (a power cell), else the item's name less its bundle
    ("Blowgun Darts (pouch of 5)" → ``blowgun darts``)."""
    unit = item.unit_name
    if unit is None:
        return item.name.split(" (")[0].lower()
    return unit.lower() + ("" if n == 1 else "s")
