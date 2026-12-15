"""Weapon loadouts: two saved weapon sets, I and II, per player character.

A loadout records which item instance is in each hand, by instance id only.
It adds no rules of its own and never moves an item: applying one unequips
both hands, then equips the saved instances through ``equip.equip`` with the
sheet's own gates (``proficiency.equip_gates``), main hand first because
``validate_wield`` refuses an off-hand weapon while the main hand is empty.

Applying is all or nothing: the steps run on a copy and the character changes
only if every step succeeds; otherwise the step's error (disguised for an
unidentified item, as the equip route does) is raised and nothing changes.
Armour, magic items, loaded ammunition and storage are not part of a loadout.
"""
from __future__ import annotations

from aose.data.loader import GameData
from aose.engine.equip import equipped_instance
from aose.engine.inventory_actions import equip_thing
from aose.engine.proficiency import equip_gates
from aose.models import CharacterSpec, Loadout

SLOTS = (1, 2)
NUMERALS = {1: "I", 2: "II"}
HANDS = ("main_hand", "off_hand")


def _slot(spec: CharacterSpec, n: int) -> Loadout:
    if n not in SLOTS:
        raise ValueError(f"There is no weapon set {n!r}")
    return spec.loadouts[n - 1]


def is_empty(loadout: Loadout) -> bool:
    return loadout.main_hand is None and loadout.off_hand is None


def snapshot(spec: CharacterSpec) -> Loadout:
    """The instances in the character's hands now."""
    held = {hand: equipped_instance(spec, hand) for hand in HANDS}
    return Loadout(**{hand: inst.instance_id if inst is not None else None
                      for hand, inst in held.items()})


def matches(spec: CharacterSpec, loadout: Loadout) -> bool:
    """True when a non-empty loadout is exactly what the hands hold now."""
    return not is_empty(loadout) and snapshot(spec) == loadout


def save(spec: CharacterSpec, n: int) -> None:
    """Record the current hands in set ``n``; two empty hands empty it."""
    _slot(spec, n)
    spec.loadouts[n - 1] = snapshot(spec)


def apply(spec: CharacterSpec, data: GameData, n: int) -> None:
    """Put set ``n`` in the character's hands, all or nothing. An empty set
    does nothing. Raises ValueError (or WieldError) and leaves ``spec``
    untouched when any step fails."""
    loadout = _slot(spec, n)
    if is_empty(loadout):
        return
    work = spec.model_copy(deep=True)
    for hand in HANDS:
        held = equipped_instance(work, hand)
        if held is not None:
            held.equip = None
    gates = equip_gates(work, data)
    for hand in HANDS:
        instance_id = getattr(loadout, hand)
        if instance_id is None:
            continue
        if not any(i.instance_id == instance_id for i in work.items):
            raise ValueError(f"An item in weapon set {NUMERALS[n]} is no longer "
                             "among your gear; save the set again.")
        equip_thing(work, "item", instance_id, data=data, slot=hand, **gates)
    spec.items = work.items
