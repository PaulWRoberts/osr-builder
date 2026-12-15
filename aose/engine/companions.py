"""Acquisition + storage-location helpers for owned animals and vehicles.

Mirrors aose/engine/shop.py's container helpers: each buy creates a per-instance
roster entry rather than a flat inventory id. Draft animals hitch to land
vehicles; carriers past their load are over capacity (they cannot move) but are
never refused cargo for weight. The PC's
encumbrance is never affected — carrier contents live in their own lists.
"""
from __future__ import annotations

import math
import random
import uuid
from typing import Literal, Optional

from pydantic import BaseModel

from aose.engine.items import catalog_item
from aose.data.loader import GameData
from aose.engine.dice import roll
from aose.engine.shop import InsufficientGold, REMOVE_MODES, UnknownItem
from aose.engine.slots import carrier_slots, slot_mode
from aose.models import (
    Animal, AnimalInstance, AnimalArmor, CharacterSpec,
    ItemInstance, ShipWeapon, Vehicle, VehicleInstance,
)
from aose.models.omit import OmitWhen
from aose.models.storage import StorageLocation as _SL


def _require(data: GameData, item_id: str, kind: type, label: str):
    item = data.items.get(item_id)
    if item is None:
        raise UnknownItem(f"No item with id {item_id!r}")
    if not isinstance(item, kind):
        raise ValueError(f"{item_id!r} is not {label}")
    return item


def resolve_hull_max(hull_points: str, rng: Optional[random.Random] = None) -> int:
    """A dice expression ("1d4") is rolled; a range ("60-80") takes its maximum
    (a sound, newly-built vessel). Editable afterward by the player."""
    s = hull_points.strip()
    if "d" in s:
        return roll(s, rng)
    if "-" in s:
        return int(s.split("-")[-1])
    return int(s)


# ── Animals ────────────────────────────────────────────────────────────────

def buy_animal(animals: list[AnimalInstance], gold: int, catalog_id: str,
               data: GameData) -> tuple[list[AnimalInstance], int]:
    item = _require(data, catalog_id, Animal, "an animal")
    cost = int(item.cost_gp)
    if gold < cost:
        raise InsufficientGold(
            f"Cannot afford {item.name}: {cost} gp required, {gold} on hand")
    inst = AnimalInstance(instance_id=uuid.uuid4().hex, catalog_id=catalog_id)
    return [*animals, inst], gold - cost


def add_free_animal(animals: list[AnimalInstance], catalog_id: str,
                    data: GameData) -> list[AnimalInstance]:
    _require(data, catalog_id, Animal, "an animal")
    return [*animals, AnimalInstance(instance_id=uuid.uuid4().hex,
                                     catalog_id=catalog_id)]


def remove_animal(animals: list[AnimalInstance], gold: int, instance_id: str,
                  mode: str, data: GameData) -> tuple[list[AnimalInstance], int]:
    if mode not in REMOVE_MODES:
        raise ValueError(f"Unknown remove mode {mode!r}")
    idx = next((i for i, a in enumerate(animals)
                if a.instance_id == instance_id), None)
    if idx is None:
        raise ValueError(f"No animal with id {instance_id!r}")
    catalog = catalog_item(animals[idx], data)
    cost = int(catalog.cost_gp) if catalog else 0
    refund = cost if mode == "refund" else (cost // 2 if mode == "sell" else 0)
    return [*animals[:idx], *animals[idx + 1:]], gold + refund


# ── Vehicles ───────────────────────────────────────────────────────────────

def buy_vehicle(vehicles: list[VehicleInstance], gold: int, catalog_id: str,
                data: GameData, rng: Optional[random.Random] = None
                ) -> tuple[list[VehicleInstance], int]:
    item = _require(data, catalog_id, Vehicle, "a vehicle")
    cost = int(item.cost_gp)
    if gold < cost:
        raise InsufficientGold(
            f"Cannot afford {item.name}: {cost} gp required, {gold} on hand")
    inst = VehicleInstance(instance_id=uuid.uuid4().hex, catalog_id=catalog_id,
                           hull_max=resolve_hull_max(item.hull_points, rng))
    return [*vehicles, inst], gold - cost


def add_free_vehicle(vehicles: list[VehicleInstance], catalog_id: str,
                     data: GameData, rng: Optional[random.Random] = None
                     ) -> list[VehicleInstance]:
    item = _require(data, catalog_id, Vehicle, "a vehicle")
    return [*vehicles, VehicleInstance(
        instance_id=uuid.uuid4().hex, catalog_id=catalog_id,
        hull_max=resolve_hull_max(item.hull_points, rng))]


def remove_vehicle(vehicles: list[VehicleInstance], gold: int, instance_id: str,
                   mode: str, data: GameData
                   ) -> tuple[list[VehicleInstance], int]:
    if mode not in REMOVE_MODES:
        raise ValueError(f"Unknown remove mode {mode!r}")
    idx = next((i for i, v in enumerate(vehicles)
                if v.instance_id == instance_id), None)
    if idx is None:
        raise ValueError(f"No vehicle with id {instance_id!r}")
    cost = vehicle_cost_gp(vehicles[idx], data)
    refund = cost if mode == "refund" else (cost // 2 if mode == "sell" else 0)
    return [*vehicles[:idx], *vehicles[idx + 1:]], gold + refund


def vehicle_cost_gp(vehicle: VehicleInstance, data: GameData) -> int:
    """What this vessel cost: the catalog price, per section for a raft."""
    catalog = catalog_item(vehicle, data)
    if catalog is None:
        return 0
    return int(catalog.cost_gp) * (vehicle.sections if catalog.per_section else 1)


# ── Armour ─────────────────────────────────────────────────────────────────

def _find_animal(animals, instance_id):
    idx = next((i for i, a in enumerate(animals)
                if a.instance_id == instance_id), None)
    if idx is None:
        raise ValueError(f"No animal with id {instance_id!r}")
    return idx


def _within_reach(loc: _SL, containers, animal_id: str) -> bool:
    """Whether a thing at ``loc`` in the PC's own world is not on another
    carrier: carried, stashed, on this animal, or in a container at one of those."""
    if loc.kind == "container":
        box = next((c for c in containers if c.instance_id == loc.id), None)
        return box is not None and box.location.kind != "container" and \
            _within_reach(box.location, containers, animal_id)
    if loc.kind == "animal":
        return loc.id == animal_id
    return loc.kind in ("carried", "stashed")


def barding_sources(items: list[ItemInstance], containers, animal_id: str) -> list[ItemInstance]:
    """The PC's items that can go on animal ``animal_id`` from where they are:
    anywhere in the PC's own world except on another carrier, carried ones first."""
    near = [i for i in items if _within_reach(i.location, containers, animal_id)]
    return sorted(near, key=lambda i: i.location.kind != "carried")


def assign_armor(items: list[ItemInstance], animals: list[AnimalInstance],
                 instance_id: str, armor_id: str, data: GameData, containers=()
                 ) -> tuple[list[ItemInstance], list[AnimalInstance]]:
    """Move an AnimalArmor from the PC's items onto the animal. Validates fit.
    The barding may be anywhere :func:`barding_sources` allows (``containers``
    are the PC's, to see where a container's contents are)."""
    idx = _find_animal(animals, instance_id)
    animal = animals[idx]
    armor = _require(data, armor_id, AnimalArmor, "animal armour")
    catalog = catalog_item(animal, data)
    if animal.hitched_to:
        raise ValueError(f"Unhitch {animal.name or catalog.name} first: "
                         "a hitched animal wears no barding")
    if armor_id not in catalog.armor_fits:
        raise ValueError(f"{armor.name} does not fit {catalog.name}")
    _carried = _SL(kind="carried")
    armor_inst = next((i for i in barding_sources(items, containers, instance_id)
                       if i.catalog_id == armor_id), None)
    if armor_inst is None:
        raise ValueError(f"{armor_id!r} is not in inventory")
    new_items = [i if i is not armor_inst else i.model_copy(update={"count": i.count - 1})
                 for i in items if i is not armor_inst or i.count > 1]
    if animal.armor_id:
        new_items.append(ItemInstance(instance_id=uuid.uuid4().hex,
                                      catalog_id=animal.armor_id, location=_carried))
    updated = animal.model_copy(update={"armor_id": armor_id})
    return new_items, [*animals[:idx], updated, *animals[idx + 1:]]


def clear_armor(items: list[ItemInstance], animals: list[AnimalInstance],
                instance_id: str, data: GameData
                ) -> tuple[list[ItemInstance], list[AnimalInstance]]:
    idx = _find_animal(animals, instance_id)
    animal = animals[idx]
    new_items = list(items)
    if animal.armor_id:
        new_items.append(ItemInstance(instance_id=uuid.uuid4().hex,
                                      catalog_id=animal.armor_id,
                                      location=_SL(kind="carried")))
    updated = animal.model_copy(update={"armor_id": None})
    return new_items, [*animals[:idx], updated, *animals[idx + 1:]]


# ── Load / unload ──────────────────────────────────────────────────────────

def animal_capacity(animal: AnimalInstance, data: GameData) -> int | None:
    """Encumbered max load: the most it can carry and still move (a soft cap —
    past it the animal is over capacity and cannot move). None when the animal
    is not a beast of burden (dogs): it carries nothing at all."""
    catalog = catalog_item(animal, data)
    return catalog.max_load_encumbered_cn


def animal_load_cn(spec, animal: AnimalInstance, data: GameData) -> int:
    """Worn barding weight + items loaded on the animal. In slot mode the load
    is its items times ``carrier_cn_per_slot`` (barding stays in cn)."""
    from aose.engine.storage import location_load_cn
    from aose.models.storage import StorageLocation
    worn = (data.items[animal.armor_id].weight_cn
            if animal.armor_id and animal.armor_id in data.items else 0)
    loc = StorageLocation(kind="animal", id=animal.instance_id)
    if slot_mode(spec):
        return worn + carrier_slots(spec, loc, data) * data.game.slot_encumbrance.carrier_cn_per_slot
    return worn + location_load_cn(spec, loc, data)


def _find_vehicle(vehicles, instance_id):
    idx = next((i for i, v in enumerate(vehicles)
                if v.instance_id == instance_id), None)
    if idx is None:
        raise ValueError(f"No vehicle with id {instance_id!r}")
    return idx


def vehicle_load_cn(spec, vehicle: VehicleInstance, data: GameData) -> int:
    """Total weight in the vehicle: its cargo plus its mounted weapons (a
    catapult takes 10,000 cn of the ship's cargo allowance)."""
    from aose.engine.storage import location_load_cn
    from aose.models.storage import StorageLocation
    loc = StorageLocation(kind="vehicle", id=vehicle.instance_id)
    if slot_mode(spec):
        return (weapons_load_cn(vehicle, data)
                + carrier_slots(spec, loc, data) * data.game.slot_encumbrance.carrier_cn_per_slot)
    return weapons_load_cn(vehicle, data) + location_load_cn(spec, loc, data)


# ── Ship weaponry (PB p113) ────────────────────────────────────────────────

def _plural(kind: str, n: int) -> str:
    return f"{n} {kind}" + ("" if n == 1 else "s")


def mounted_weapons(vehicle: VehicleInstance, data: GameData
                    ) -> list[tuple[ShipWeapon, bool]]:
    """Every weapon on the vessel: built-ins (``True``) first, then the
    removable ones in ``vehicle.weapons`` order (``False``)."""
    catalog = catalog_item(vehicle, data)
    built = catalog.built_in_weapons if isinstance(catalog, Vehicle) else []
    out = []
    for wid, built_in in ([(w, True) for w in built]
                          + [(w, False) for w in vehicle.weapons]):
        weapon = data.items.get(wid)
        if isinstance(weapon, ShipWeapon):
            out.append((weapon, built_in))
    return out


def weapon_slots_used(vehicle: VehicleInstance, data: GameData) -> dict[str, int]:
    used: dict[str, int] = {}
    for weapon, _ in mounted_weapons(vehicle, data):
        used[weapon.weapon_kind] = used.get(weapon.weapon_kind, 0) + 1
    return used


def weapons_load_cn(vehicle: VehicleInstance, data: GameData) -> int:
    """Cargo taken by the vessel's mounted weapons."""
    from aose.engine.items import item_weight_cn
    return sum(item_weight_cn(w) for w, _ in mounted_weapons(vehicle, data))


def can_mount(vehicle: VehicleInstance, weapon: ShipWeapon, data: GameData) -> bool:
    """Whether ``weapon`` fits this vessel and a slot of its kind is free."""
    catalog = catalog_item(vehicle, data)
    if not isinstance(catalog, Vehicle) or catalog.id not in weapon.fits:
        return False
    cap = catalog.weapon_slots.get(weapon.weapon_kind, 0)
    return weapon_slots_used(vehicle, data).get(weapon.weapon_kind, 0) < cap


def mount_weapon(spec: CharacterSpec, vehicle_id: str, item_instance_id: str,
                 data: GameData) -> None:
    """Mount one of the ship weapon ``item_instance_id`` (in the character's
    pack or this vessel's hold) on the vessel. Checks fit and the vessel's
    slots for its kind. Its weight joins the vessel's load: like any cargo,
    past capacity the vessel is over capacity and cannot move (soft cap)."""
    idx = _find_vehicle(spec.vehicles, vehicle_id)
    vehicle = spec.vehicles[idx]
    catalog = catalog_item(vehicle, data)
    hold = _SL(kind="vehicle", id=vehicle_id)
    inst = next((i for i in spec.items if i.instance_id == item_instance_id), None)
    if inst is None or inst.location not in (_SL(kind="carried"), hold):
        raise ValueError("That weapon is not in your pack or this ship's hold.")
    weapon = catalog_item(inst, data)
    if not isinstance(weapon, ShipWeapon):
        raise ValueError(f"{getattr(weapon, 'name', inst.catalog_id)} is not ship weaponry.")
    ship = vehicle.name or catalog.name
    if catalog.id not in weapon.fits:
        raise ValueError(f"{weapon.name} does not fit {catalog.name}.")
    cap = catalog.weapon_slots.get(weapon.weapon_kind, 0)
    if weapon_slots_used(vehicle, data).get(weapon.weapon_kind, 0) >= cap:
        raise ValueError(f"{ship} takes at most {_plural(weapon.weapon_kind, cap)}.")
    if inst.count > 1:
        inst.count -= 1
    else:
        spec.items.remove(inst)
    spec.vehicles[idx] = vehicle.model_copy(update={"weapons": [*vehicle.weapons, weapon.id]})


def weapon_row_id(vehicle_id: str, index: int, weapon_id: str) -> str:
    """The sheet's id for the ``index``-th removable weapon on a vessel. It names
    the weapon too, so a page gone stale can't take off a different one."""
    return f"{vehicle_id}_w{index}_{weapon_id}"


def parse_weapon_row_id(vehicle_id: str, row_id: str) -> tuple[int, str]:
    """(index, weapon id) from :func:`weapon_row_id`; ``ValueError`` otherwise."""
    prefix = f"{vehicle_id}_w"
    index, _, weapon_id = row_id[len(prefix):].partition("_")
    if not row_id.startswith(prefix) or not index.isdigit() or not weapon_id:
        raise ValueError("No such weapon on this vessel.")
    return int(index), weapon_id


def unmount_weapon(spec: CharacterSpec, vehicle_id: str, index: int,
                   data: GameData, expected: str | None = None) -> None:
    """Take the ``index``-th removable weapon off the vessel into its hold
    (built-in weapons are not indexable: they stay with the vessel). With
    ``expected``, refuse unless that is the weapon at ``index``."""
    from aose.engine.storage import add_item
    idx = _find_vehicle(spec.vehicles, vehicle_id)
    vehicle = spec.vehicles[idx]
    if not 0 <= index < len(vehicle.weapons):
        raise ValueError("No such removable weapon on this vessel.")
    if expected is not None and vehicle.weapons[index] != expected:
        raise ValueError("That weapon has already changed — showing the ship as it is now.")
    weapons = list(vehicle.weapons)
    wid = weapons.pop(index)
    spec.vehicles[idx] = vehicle.model_copy(update={"weapons": weapons})
    add_item(spec, wid, 1, _SL(kind="vehicle", id=vehicle_id), data)


def set_sections(spec: CharacterSpec, vehicle_id: str, sections: int,
                 data: GameData) -> int:
    """Resize a raft to ``sections`` 10' x 10' sections; returns the gp paid.
    Growing pays the per-section price for each added section (from carried
    coins); shrinking refunds nothing. Shrinking below the cargo aboard leaves
    the raft over capacity (it cannot move), as any overloaded carrier."""
    from aose.engine import shop
    from aose.engine.items import unit_price_cp
    idx = _find_vehicle(spec.vehicles, vehicle_id)
    vehicle = spec.vehicles[idx]
    catalog = catalog_item(vehicle, data)
    if not catalog.per_section:
        raise ValueError(f"{catalog.name} is not built in sections.")
    top = catalog.max_sections or sections
    if not 1 <= sections <= top:
        raise ValueError(f"{catalog.name} has 1 to {top} sections.")
    resized = vehicle.model_copy(update={"sections": sections})
    added = sections - vehicle.sections
    paid_cp = 0
    if added > 0:
        paid_cp = unit_price_cp(catalog.id, None, data, spec.ruleset) * added
        if paid_cp:
            shop.spend_cp(spec, paid_cp)
    hull_max = resolve_hull_max(catalog.hull_points) * sections
    spec.vehicles[idx] = resized.model_copy(update={
        "hull_max": hull_max, "hull_damage": min(vehicle.hull_damage, hull_max)})
    return paid_cp // 100


# ── Container-on-carrier ───────────────────────────────────────────────────

def _set_container_location(spec: CharacterSpec, container_id: str,
                            new_location) -> None:
    from aose.models.storage import StorageLocation
    for i, c in enumerate(spec.containers):
        if c.instance_id == container_id:
            if not isinstance(new_location, StorageLocation):
                new_location = StorageLocation.model_validate(new_location)
            spec.containers[i] = c.model_copy(update={"location": new_location})
            return
    raise ValueError(f"No container with id {container_id!r}")


def move_container_to_animal(spec: CharacterSpec, container_id: str,
                             animal_id: str, data: GameData) -> None:
    from aose.models.storage import StorageLocation
    _find_animal(spec.animals, animal_id)
    _set_container_location(spec, container_id,
                            StorageLocation(kind="animal", id=animal_id))


def move_container_to_vehicle(spec: CharacterSpec, container_id: str,
                              vehicle_id: str, data: GameData) -> None:
    from aose.models.storage import StorageLocation
    _find_vehicle(spec.vehicles, vehicle_id)
    _set_container_location(spec, container_id,
                            StorageLocation(kind="vehicle", id=vehicle_id))


def move_container_to_person(spec: CharacterSpec, container_id: str) -> None:
    from aose.models.storage import StorageLocation
    _set_container_location(spec, container_id, StorageLocation(kind="carried"))


# ── Draft teams and carrier status ─────────────────────────────────────────
#
# Over capacity is a soft cap for every animal and vehicle: loading is never
# refused for weight, but a carrier past its limit cannot move (like a
# character past their maximum load). A land vehicle moves only with at least
# its minimum team hitched (OSE *Required Animals*); double that team lifts
# its load to the extra figure. Nothing between the two tiers, nothing above.

CarrierState = Literal["ready", "encumbered", "over_capacity", "unhitched",
                       "under_teamed", "hitched"]


class CarrierSlots(BaseModel):
    """A carrier's load in items (slot mode): capacity is coin capacity / 100."""
    load: int
    capacity: int | None             # the most it can carry and still move
    unencumbered: int | None = None  # animals only
    over_by: int = 0


def _carrier_slots_view(spec, data, load_cn, capacity_cn, unencumbered_cn, over_by_cn):
    per = data.game.slot_encumbrance.carrier_cn_per_slot
    return CarrierSlots(
        load=math.ceil(load_cn / per),
        capacity=None if capacity_cn is None else capacity_cn // per,
        unencumbered=None if unencumbered_cn is None else unencumbered_cn // per,
        over_by=math.ceil(over_by_cn / per))


class AnimalStatus(OmitWhen):
    omit_when = {"slots": None}
    state: CarrierState = "ready"
    can_move: bool = True
    load_cn: int = 0
    capacity_cn: int | None = None   # most it can carry and still move
    over_by_cn: int = 0
    movement: str | None = None      # for its current band
    miles_per_day: int | str | None = None
    hitched_to: str | None = None    # the vehicle instance id, when hitched
    slots: CarrierSlots | None = None  # slot mode only; left out of dumps while None


class VehicleStatus(OmitWhen):
    omit_when = {"slots": None}
    state: CarrierState = "ready"
    can_move: bool = True
    load_cn: int = 0
    capacity_cn: int | None = None   # None while it cannot be pulled
    over_by_cn: int = 0
    movement: str | None = None
    miles_per_day: int | str | None = None
    has_team: bool = False           # a land vehicle pulled by draft animals
    units: int = 0                   # fit team, in half-draft-horses
    min_units: int = 0
    max_units: int = 0
    slots: CarrierSlots | None = None  # slot mode only; left out of dumps while None


def _stopped(status):
    """A carrier that cannot move: 0 movement, 0 miles a day."""
    status.can_move, status.movement, status.miles_per_day = False, "0'", 0
    return status


class HitchError(ValueError):
    pass


def draft_units(animal: AnimalInstance, data: GameData) -> int | None:
    catalog = catalog_item(animal, data)
    return getattr(catalog, "draft_units", None)


def animal_down(animal: AnimalInstance, data: GameData) -> bool:
    catalog = catalog_item(animal, data)
    return catalog is not None and catalog.hp - animal.hp_damage <= 0


def team_of(spec, vehicle: VehicleInstance) -> list[AnimalInstance]:
    return [a for a in spec.animals if a.hitched_to == vehicle.instance_id]


def hitched_vehicle(spec, animal: AnimalInstance) -> VehicleInstance | None:
    """The vehicle ``animal`` pulls; a dangling reference reads as unhitched."""
    if not animal.hitched_to:
        return None
    return next((v for v in spec.vehicles
                 if v.instance_id == animal.hitched_to), None)


def team_units(spec, vehicle: VehicleInstance, data: GameData,
               *, fit_only: bool = True) -> int:
    """Pulling strength hitched to ``vehicle``. A downed animal stays hitched
    but pulls nothing (``fit_only``)."""
    return sum(draft_units(a, data) or 0 for a in team_of(spec, vehicle)
               if not (fit_only and animal_down(a, data)))


def vehicle_status(spec, vehicle: VehicleInstance, data: GameData) -> VehicleStatus:
    catalog = catalog_item(vehicle, data)
    load = vehicle_load_cn(spec, vehicle, data)
    out = VehicleStatus(load_cn=load, movement=catalog.movement,
                        miles_per_day=catalog.miles_per_day)
    if slot_mode(spec):
        out.slots = _carrier_slots_view(spec, data, load, None, None, 0)
    team = catalog.team
    if team is None:
        capacity = catalog.cargo_capacity_cn * (vehicle.sections if catalog.per_section else 1)
    else:
        units = team_units(spec, vehicle, data)
        out.has_team = True
        out.units, out.min_units, out.max_units = units, team.min_units, team.max_units
        if units < team.min_units:
            out.state = "unhitched" if units == 0 else "under_teamed"
            return _stopped(out)
        capacity = (team.double_capacity_cn if units >= team.max_units
                    else catalog.cargo_capacity_cn)
    out.capacity_cn = capacity
    if load > capacity:
        out.state, out.over_by_cn = "over_capacity", load - capacity
        _stopped(out)
    if out.slots is not None:
        out.slots = _carrier_slots_view(spec, data, load, capacity, None, out.over_by_cn)
    return out


def vehicle_capacity(spec, vehicle: VehicleInstance, data: GameData) -> int | None:
    """The load ``vehicle`` can move with its current team (None: it cannot be
    pulled at all). A soft cap: cargo past it is allowed, the vehicle stops."""
    return vehicle_status(spec, vehicle, data).capacity_cn


def animal_status(spec, animal: AnimalInstance, data: GameData) -> AnimalStatus:
    catalog = catalog_item(animal, data)
    vehicle = hitched_vehicle(spec, animal)
    if vehicle is not None:
        vs = vehicle_status(spec, vehicle, data)
        return AnimalStatus(state="hitched", can_move=vs.can_move,
                            load_cn=animal_load_cn(spec, animal, data),
                            movement=vs.movement, miles_per_day=vs.miles_per_day,
                            hitched_to=vehicle.instance_id)
    load = animal_load_cn(spec, animal, data)
    out = AnimalStatus(load_cn=load, movement=catalog.movement,
                       miles_per_day=catalog.miles_per_day,
                       capacity_cn=catalog.max_load_encumbered_cn)
    slotted = slot_mode(spec)

    def finish():
        if slotted:
            out.slots = _carrier_slots_view(spec, data, load, catalog.max_load_encumbered_cn,
                                            catalog.max_load_unencumbered_cn, out.over_by_cn)
        return out
    if catalog.max_load_encumbered_cn is None:
        return finish()                # not a beast of burden: carries nothing
    if load > catalog.max_load_encumbered_cn:
        out.state, out.over_by_cn = "over_capacity", load - catalog.max_load_encumbered_cn
        _stopped(out)
    elif (catalog.max_load_unencumbered_cn is not None
          and load > catalog.max_load_unencumbered_cn):
        out.state = "encumbered"
        out.movement = catalog.movement_encumbered or catalog.movement
        out.miles_per_day = (catalog.miles_per_day_encumbered
                             if catalog.miles_per_day_encumbered is not None
                             else catalog.miles_per_day)
    return finish()


def hitch(spec, animal_id: str, vehicle_id: str, data: GameData) -> None:
    """Hitch an owned animal to an owned land vehicle (mutates ``spec``).
    Hitching an animal already on another team moves it."""
    from aose.engine.storage import holdings_count
    idx = _find_animal(spec.animals, animal_id)
    animal = spec.animals[idx]
    vehicle = spec.vehicles[_find_vehicle(spec.vehicles, vehicle_id)]
    a_cat, v_cat = catalog_item(animal, data), catalog_item(vehicle, data)
    name = animal.name or a_cat.name
    if getattr(a_cat, "draft_units", None) is None:
        raise HitchError(f"{name} cannot pull a vehicle: only draft horses and mules can")
    if v_cat.team is None:
        raise HitchError(f"{vehicle.name or v_cat.name} is not pulled by animals")
    if animal.hitched_to == vehicle_id:
        return
    if animal.armor_id:
        raise HitchError(f"Remove {name}'s barding first: a barded animal cannot be hitched")
    if holdings_count(spec, _SL(kind="animal", id=animal_id)):
        raise HitchError(f"Unload {name}'s pack first: a hitched animal carries no pack load")
    hitched = team_units(spec, vehicle, data, fit_only=False)
    if hitched + a_cat.draft_units > v_cat.team.max_units:
        raise HitchError(f"{vehicle.name or v_cat.name} already has its full team")
    spec.animals[idx] = animal.model_copy(update={"hitched_to": vehicle_id})


def unhitch(spec, animal_id: str) -> None:
    idx = _find_animal(spec.animals, animal_id)
    spec.animals[idx] = spec.animals[idx].model_copy(update={"hitched_to": None})


def unhitch_team(animals: list[AnimalInstance], vehicle_id: str) -> list[AnimalInstance]:
    """Every animal hitched to ``vehicle_id`` set free (the vehicle is going)."""
    return [a.model_copy(update={"hitched_to": None}) if a.hitched_to == vehicle_id else a
            for a in animals]
