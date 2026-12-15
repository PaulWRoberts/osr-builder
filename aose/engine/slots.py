"""Slot (item-based) encumbrance, Carcass Crawler 2 pp28-29.

What a thing costs in slots, and how many slots a character carries equipped
and packed. *Equipped* is everything carried that is not inside a container in
use; *packed* is the contents of carried containers, except a container whose
contents count as equipped (a Dolmenwood belt pouch). Containers in use cost
nothing themselves unless bulky. Every number comes from
``data.game.slot_encumbrance``.

Pure derivations. Imports only models, items, magic and ability_mods, so
storage, equip, shop, companions and encumbrance can all import it.
"""
from __future__ import annotations

import math

from pydantic import BaseModel

from aose.data.loader import GameData
from aose.engine.ability_mods import ability_modifier
from aose.engine.items import catalog_item, effective_item
from aose.engine.magic import effective_abilities
from aose.models import Ability, Armor, CharacterSpec, ContainerInstance, Item, Weapon
from aose.models.game import SlotRules
from aose.models.storage import StorageLocation

_CARRIED = StorageLocation(kind="carried")


def slot_mode(spec: CharacterSpec) -> bool:
    return spec.ruleset.encumbrance == "slots"


def unit_slots(item: Item, rules: SlotRules) -> int:
    """Slots one unit of ``item`` costs; the first matching rule wins."""
    if item.tiny:
        return 0
    if item.slots is not None:
        return item.slots
    if item.bulky and rules.bulky is not None:
        return rules.bulky
    if item.category in rules.category_slots:
        return rules.category_slots[item.category]
    if isinstance(item, Armor):
        if item.is_shield:
            return rules.shield
        weight_class = item.weight_class
        return rules.default if weight_class is None else rules.armour.get(weight_class, rules.default)
    if isinstance(item, Weapon) and item.hands == 2:
        return rules.two_handed
    return rules.default


def bundle_size(item: Item, rules: SlotRules) -> int:
    """How many units share one slot cost."""
    if item.slot_bundle is not None:
        return item.slot_bundle
    count = getattr(item, "bundle_count", 1)
    if count > 1:
        return rules.bundle_size if rules.bundle_size is not None else count
    return 1


def stack_slots(item: Item, count: int, rules: SlotRules) -> int:
    return unit_slots(item, rules) * math.ceil(count / bundle_size(item, rules))


def place_slots(world: CharacterSpec, loc: StorageLocation, data: GameData) -> int:
    """The cost of everything at exactly ``loc`` in ``world``. Container
    instances there add nothing, except a bulky one (a chest), which costs
    the pack's ``bulky`` in use too (DPB p149)."""
    rules = data.game.slot_encumbrance
    total = 0
    for inst in world.items:
        if inst.location != loc:
            continue
        item = effective_item(inst, data)
        if item is not None:
            total += stack_slots(item, inst.count, rules)
    for mi in world.magic_items:
        if mi.location != loc:
            continue
        item = catalog_item(mi, data)
        if item is not None:
            total += unit_slots(item, rules)
    total += rules.default * sum(1 for s in world.spell_sources if s.location == loc)
    pooled = (sum(c.count for c in world.coins if c.location == loc)
              + sum(g.count for g in world.gems if g.location == loc))
    total += math.ceil(pooled / rules.coins_per_slot)
    total += rules.jewellery * sum(1 for j in world.jewellery if j.location == loc)
    if rules.bulky is not None:
        total += rules.bulky * sum(
            1 for c in world.containers
            if c.location == loc and getattr(catalog_item(c, data), "bulky", False))
    return total


def container_slots(world: CharacterSpec, container: ContainerInstance, data: GameData) -> int:
    """Slots the contents of ``container`` count. A container whose catalogue
    ``weight_multiplier`` is below 1 (a bag of holding) scales them, rounding up
    (Call 25: CC2 is silent; this mirrors the cn rule)."""
    inside = place_slots(world, StorageLocation(kind="container", id=container.instance_id), data)
    item = catalog_item(container, data)
    multiplier = getattr(item, "weight_multiplier", 1.0)
    if multiplier < 1:
        return math.ceil(inside * multiplier)
    return inside


class SlotLoad(BaseModel):
    equipped: int
    packed: int
    containers: dict[str, int]


def contents_equipped(container: ContainerInstance, data: GameData) -> bool:
    """Whether what ``container`` holds counts as equipped (its catalogue
    ``contents_equipped``: a Dolmenwood belt pouch, DPB p149)."""
    return getattr(catalog_item(container, data), "contents_equipped", False)


def carried_load(spec: CharacterSpec, data: GameData) -> SlotLoad:
    """``containers`` is every carried container's fill; a container whose
    contents count as equipped adds its fill to ``equipped``, the rest to
    ``packed``."""
    carried = [c for c in spec.containers if c.location == _CARRIED]
    containers = {c.instance_id: container_slots(spec, c, data) for c in carried}
    worn = sum(containers[c.instance_id] for c in carried if contents_equipped(c, data))
    return SlotLoad(equipped=place_slots(spec, _CARRIED, data) + worn,
                    packed=sum(containers.values()) - worn, containers=containers)


def held_container_hands(spec: CharacterSpec, data: GameData) -> int:
    """Hands the carried containers in use fill: one each for a ``held`` container,
    only when the pack's ``held_containers_fill_hand`` is on and the mode is slots."""
    if not slot_mode(spec) or not data.game.slot_encumbrance.held_containers_fill_hand:
        return 0
    return sum(1 for c in spec.containers
               if c.location == _CARRIED and getattr(catalog_item(c, data), "held", False))


def carrier_slots(world: CharacterSpec, loc: StorageLocation, data: GameData) -> int:
    """Everything at ``loc`` plus the contents of the containers there, with no
    equipped/packed split (mounts and vehicles)."""
    return place_slots(world, loc, data) + sum(
        container_slots(world, c, data) for c in world.containers if c.location == loc)


# ── Movement ───────────────────────────────────────────────────────────────

def band_index(count: int, uppers: list[int]) -> int | None:
    """The first band whose upper limit holds ``count``, else None."""
    for i, upper in enumerate(uppers):
        if count <= upper:
            return i
    return None


def str_shift(spec: CharacterSpec, data: GameData) -> int:
    """The melee STR modifier added to each packed band (CC2 p29), when on."""
    if not spec.ruleset.slot_str_modifier:
        return 0
    return ability_modifier(effective_abilities(spec, data)[Ability.STR])


def packed_uppers(spec: CharacterSpec, data: GameData) -> list[int]:
    shift = str_shift(spec, data)
    return [b + shift for b in data.game.slot_encumbrance.packed_bands]


def slot_movement(spec: CharacterSpec, data: GameData) -> int:
    rules = data.game.slot_encumbrance
    load = carried_load(spec, data)
    equipped = band_index(load.equipped, rules.equipped_bands)
    packed = band_index(load.packed, packed_uppers(spec, data))
    if equipped is None or packed is None:
        return 0
    return rules.movement[max(equipped, packed)]


# ── Sheet view ─────────────────────────────────────────────────────────────

class SlotFill(BaseModel):
    """How full one container is, in slots, against its optional capacity."""
    used: int
    capacity: int | None


class SlotEncumbranceView(BaseModel):
    equipped: int
    packed: int
    equipped_bands: list[int]
    packed_bands: list[int]          # already shifted by the STR option
    movement: list[int]
    encounter: list[int]             # each band's encounter speed (a third, as the sheet's)
    equipped_band: int | None
    packed_band: int | None
    band: int | None                 # the slower of the two; None when either is None
    str_shift: int
    page: str


def slot_encumbrance_view(spec: CharacterSpec, data: GameData) -> SlotEncumbranceView | None:
    """The sheet's slot counters and band table, or None outside slot mode."""
    if not slot_mode(spec):
        return None
    rules = data.game.slot_encumbrance
    load = carried_load(spec, data)
    uppers = packed_uppers(spec, data)
    equipped_band = band_index(load.equipped, rules.equipped_bands)
    packed_band = band_index(load.packed, uppers)
    band = None if equipped_band is None or packed_band is None else max(equipped_band, packed_band)
    return SlotEncumbranceView(
        equipped=load.equipped, packed=load.packed,
        equipped_bands=list(rules.equipped_bands), packed_bands=uppers,
        movement=list(rules.movement), encounter=[mv // 3 for mv in rules.movement],
        equipped_band=equipped_band, packed_band=packed_band, band=band,
        str_shift=str_shift(spec, data), page=rules.page)
