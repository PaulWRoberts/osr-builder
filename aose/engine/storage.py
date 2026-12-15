"""The single movement vocabulary for the inventory: move items, containers,
coins, and treasure between StorageLocations, and convert coins per-stack.
All functions mutate ``spec`` in place.

Items are now ``ItemInstance`` objects in the flat ``spec.items`` list; each
carries its own ``location``.  ``move_item`` is instance-based (by
``instance_id``), stacks merge automatically.  Ammo and enchanted gear are
plain ``ItemInstance``s — move them the same way.  ``MagicItemInstance`` still
uses ``move_instance``.  Coins/gems/jewellery/containers/spell-sources keep
their own helper functions.

Imports only models + currency. Nothing imports it back into the magic/feature
DAG, so no cycle risk.
"""
from __future__ import annotations

import uuid

from pydantic import BaseModel

from aose.engine.items import catalog_item, effective_item, item_weight_cn, separate_stack, stack_key
from aose.engine.currency import convert_amount
from aose.engine.slots import container_slots, slot_mode
from aose.models import (
    Ammunition, Animal, AnimalArmor, Armor, CharacterSpec, CoinStack, Container, GemStack,
    ItemInstance, MagicItem, Vehicle, Weapon,
)
from aose.models.storage import StorageLocation


class StorageError(ValueError):
    """Movement validation errors (routes map to HTTP 400)."""


# ---------------------------------------------------------------------------
# Location policy descriptor
# ---------------------------------------------------------------------------

class LocationPolicy(BaseModel):
    """Uniform per-location policy descriptor. Differences between location
    kinds are these parameters, never code branches: capacity, equip-allowed,
    and the class-eligibility source for equipping here."""
    model_config = {"arbitrary_types_allowed": True}
    capacity_cn: int | None = None       # hard cap; None = uncapped
    # Animals and vehicles: the most they can carry and still move. Never
    # refused past it — the carrier is over capacity and cannot move.
    soft_capacity_cn: int | None = None
    equip_allowed: bool = False          # may instances here be equipped
    equips_on_spec: object = None        # the spec whose class gates eligibility


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _carrier(spec: CharacterSpec, kind: str, id_: str):
    coll = spec.animals if kind == "animal" else spec.vehicles
    for inst in coll:
        if inst.instance_id == id_:
            return inst
    raise StorageError(f"no {kind} with id {id_!r}")


def _retainer(spec: CharacterSpec, id_: str):
    for r in spec.retainers:
        if r.id == id_:
            return r
    raise StorageError(f"no retainer with id {id_!r}")


def _container_owner(spec: CharacterSpec, id_: str):
    """Return (owning_spec, ContainerInstance) for a container in the PC world or
    any retainer world. Container contents live in their owner's world."""
    for c in spec.containers:
        if c.instance_id == id_:
            return spec, c
    for r in spec.retainers:
        for c in r.spec.containers:
            if c.instance_id == id_:
                return r.spec, c
    raise StorageError(f"no container with id {id_!r}")


def _container(spec: CharacterSpec, id_: str):
    """The ContainerInstance for ``id_`` in any world (back-compat shim)."""
    return _container_owner(spec, id_)[1]


def _owning_spec_for(spec: CharacterSpec, loc: StorageLocation) -> CharacterSpec:
    """The spec whose world ``loc`` belongs to (PC, or a retainer's spec)."""
    if loc.kind == "retainer":
        return _retainer(spec, loc.id).spec
    if loc.kind == "container":
        return _container_owner(spec, loc.id)[0]
    return spec


def world_location(spec: CharacterSpec,
                   loc: StorageLocation) -> tuple[CharacterSpec, StorageLocation]:
    """(whose record, where in it) for a PC-scoped location. A retainer's own
    things live in ``retainer.spec`` at ``carried``; a container's contents in
    its owner's spec at the container location; everything else is the PC's."""
    if loc.kind == "retainer":
        return _retainer(spec, loc.id).spec, StorageLocation(kind="carried")
    return _owning_spec_for(spec, loc), loc


def containers_collection(spec: CharacterSpec, owner: StorageLocation) -> list:
    """The ContainerInstance list that owns containers *at* ``owner``.

    Retainers keep self-contained storage (``retainer.spec.containers``); every
    other owner shares ``spec.containers`` (each entry's own ``location`` selects
    the bucket)."""
    if owner.kind == "retainer":
        return _retainer(spec, owner.id).spec.containers
    return spec.containers


# ---------------------------------------------------------------------------
# Location policy
# ---------------------------------------------------------------------------

def location_policy(spec: CharacterSpec, loc: StorageLocation, data) -> LocationPolicy:
    """Return the uniform policy descriptor for ``loc``."""
    if loc.kind == "carried":
        return LocationPolicy(capacity_cn=None, equip_allowed=True, equips_on_spec=spec)
    if loc.kind == "retainer":
        return LocationPolicy(capacity_cn=None, equip_allowed=True,
                              equips_on_spec=_retainer(spec, loc.id).spec)
    if loc.kind == "stashed":
        return LocationPolicy(capacity_cn=None, equip_allowed=False)
    if loc.kind == "container":
        cat = catalog_item(_container(spec, loc.id), data) if data else None
        capacity_cn = getattr(cat, "capacity_cn", None)
        if slot_mode(_owning_spec_for(spec, loc)):
            capacity_cn = None          # slot mode: slot_capacity alone caps it (Call 14)
        return LocationPolicy(capacity_cn=capacity_cn, equip_allowed=False)
    if loc.kind == "animal":
        from aose.engine.companions import animal_capacity
        animal = _carrier(spec, "animal", loc.id)
        cap = animal_capacity(animal, data) if data else None
        return LocationPolicy(soft_capacity_cn=cap, equip_allowed=False)
    if loc.kind == "vehicle":
        from aose.engine.companions import vehicle_capacity
        cap = (vehicle_capacity(spec, _carrier(spec, "vehicle", loc.id), data)
               if data else None)
        return LocationPolicy(soft_capacity_cn=cap, equip_allowed=False)
    return LocationPolicy()


# ---------------------------------------------------------------------------
# Items-by-location
# ---------------------------------------------------------------------------

def items_at(spec: CharacterSpec, loc: StorageLocation) -> list:
    """Every ItemInstance located exactly at ``loc`` in ``spec.items``.
    The caller is responsible for passing the right spec (e.g. for retainer
    items, pass ``retainer.spec`` with ``StorageLocation(kind='carried')``)."""
    return [i for i in spec.items if i.location == loc]


def holdings_count(spec: CharacterSpec, loc: StorageLocation) -> int:
    """How many owned things sit directly at ``loc`` (items, containers, magic
    items, spell sources, coin stacks, gems, jewellery). Worn tack is not
    counted: it is the carrier's own equipment, not cargo. Used to refuse
    selling or releasing a carrier that still holds something, which would
    otherwise strand those things at a location that no longer exists."""
    return (
        sum(1 for i in spec.items if i.location == loc and i.equip is None)
        + sum(1 for c in spec.containers if c.location == loc)
        + sum(1 for m in spec.magic_items if m.location == loc)
        + sum(1 for s in spec.spell_sources if s.location == loc)
        + sum(1 for c in spec.coins if c.location == loc and c.count > 0)
        + sum(1 for g in spec.gems if g.location == loc)
        + sum(1 for j in spec.jewellery if j.location == loc)
        # removable weapons mounted on a vessel (built-ins go with it)
        + _mounted_count(spec, loc)
    )


def _mounted_count(spec: CharacterSpec, loc: StorageLocation) -> int:
    if loc.kind != "vehicle":
        return 0
    vehicle = next((v for v in spec.vehicles if v.instance_id == loc.id), None)
    return len(vehicle.weapons) if vehicle else 0


def unload_to_carried(spec: CharacterSpec, loc: StorageLocation, data=None) -> None:
    """Bring everything :func:`holdings_count` counts at ``loc`` back to Carried
    (stackables merge as any move does). The wizard's companion sell-back
    uses it so a sold carrier's load is not stranded."""
    carried = StorageLocation(kind="carried")
    if loc.kind == "vehicle":
        from aose.engine.companions import unmount_weapon
        while _carrier(spec, "vehicle", loc.id).weapons:
            unmount_weapon(spec, loc.id, 0, data)
    for i in [i for i in spec.items if i.location == loc and i.equip is None]:
        move_item(spec, i.instance_id, carried, data=data)
    for c in [c for c in spec.containers if c.location == loc]:
        move_container(spec, c.instance_id, carried, data)
    for m in [m for m in spec.magic_items if m.location == loc]:
        move_instance(spec, "magic", m.instance_id, carried, data)
    for s in [s for s in spec.spell_sources if s.location == loc]:
        move_spell_source(spec, s.instance_id, carried, data)
    for c in [c for c in spec.coins if c.location == loc and c.count > 0]:
        move_coins(spec, c.denom, loc, carried, c.count, data)
    for v in [v for v in [*spec.gems, *spec.jewellery] if v.location == loc]:
        move_valuable(spec, v.instance_id, carried, data=data)


# ---------------------------------------------------------------------------
# Encumbrance at a location
# ---------------------------------------------------------------------------

def location_load_cn(spec: CharacterSpec, loc: StorageLocation, data) -> int:
    """Raw encumbrance weight of everything stored *at* ``loc``.

    Items (plain or enchanted) by ``item_weight_cn * count`` (so a mithral
    item weighs the same here as carried); coins 1 cn each;
    gems 1 cn each; jewellery 10 cn each; magic items by
    treasure-weight-or-own-weight; spell sources by :func:`spell_source_weight_cn`.
    Does NOT include an animal's worn barding. For retainer locations, uses the
    retainer's carried bucket (coins, gems, etc. from the retainer's own spec).
    At an animal or vehicle, containers stowed there count by
    :func:`container_weight_cn` (their own weight plus scaled contents); the
    Carried bucket leaves its containers to ``encumbrance``.
    """
    from aose.engine.encumbrance import treasure_item_weight

    if loc.kind == "retainer":
        owner = _retainer(spec, loc.id).spec
        inner_loc = StorageLocation(kind="carried")
    elif loc.kind == "container":
        owner = _container_owner(spec, loc.id)[0]   # contents live in the owner's world
        inner_loc = loc
    else:
        owner = spec
        inner_loc = loc

    total = 0
    for inst in owner.items:
        if inst.location != inner_loc:
            continue
        item = effective_item(inst, data)
        if item is not None:
            total += item_weight_cn(item) * inst.count

    total += sum(s.count for s in owner.coins if s.location == inner_loc)
    total += sum(g.count for g in owner.gems if g.location == inner_loc)
    total += 10 * sum(1 for j in owner.jewellery if j.location == inner_loc)
    for mi in owner.magic_items:
        if mi.location == inner_loc:
            item = catalog_item(mi, data)
            if item is not None:
                total += treasure_item_weight(item) or item.weight_cn
    total += sum(spell_source_weight_cn(s, data) for s in owner.spell_sources
                 if s.location == inner_loc)
    if loc.kind in ("animal", "vehicle"):
        total += sum(container_weight_cn(owner, c, data)
                     for c in owner.containers if c.location == loc)
    return total


def spell_source_weight_cn(source, data) -> int:
    """A spell source's weight in coins: a scroll 1 (treasure), a spell book
    the game's ``spell_books.weight_cn`` (0 without game data)."""
    if source.kind == "scroll":
        return 1
    return data.game.spell_books.weight_cn if data is not None else 0


def container_weight_cn(world: CharacterSpec, container, data) -> int:
    """A container's full weight where it stands: its own listed weight plus
    its contents scaled by ``weight_multiplier`` (a bag of holding's 0.06).
    ``world`` is the spec whose lists hold its contents."""
    from aose.models import Container
    cat = catalog_item(container, data)
    if not isinstance(cat, Container):
        return 0
    inside = location_load_cn(world, StorageLocation(kind="container",
                                                     id=container.instance_id), data)
    return cat.weight_cn + int(cat.weight_multiplier * inside)


# ---------------------------------------------------------------------------
# Capacity check (reads policy descriptor)
# ---------------------------------------------------------------------------

def _check_capacity(spec: CharacterSpec, dest: StorageLocation,
                    added_cn: int, data) -> None:
    """Reject a move that would push a hard-capped destination (a container)
    over its cap. Animals and vehicles are soft-capped: weight never refuses
    them (past their limit they are over capacity and cannot move). An animal
    still refuses all cargo when it is not a beast of burden (dogs) or is
    hitched to a vehicle."""
    if dest.kind == "animal":
        animal = _carrier(spec, "animal", dest.id)
        if animal.hitched_to and any(v.instance_id == animal.hitched_to
                                     for v in spec.vehicles):
            raise StorageError("a hitched animal carries no pack load: unhitch it first")
        if data is not None:
            from aose.engine.companions import animal_capacity
            if animal_capacity(animal, data) is None:
                raise StorageError("this animal cannot carry cargo")
    if data is None:
        return
    pol = location_policy(spec, dest, data)
    if pol.capacity_cn is None:
        return
    current = location_load_cn(spec, dest, data)
    if current + added_cn > pol.capacity_cn:
        raise StorageError(f"destination full: {current}/{pol.capacity_cn} cn, "
                           f"move adds {added_cn} cn")


# ---------------------------------------------------------------------------
# use_as_container (promotes a loose Container item to a ContainerInstance)
# ---------------------------------------------------------------------------

def held_container_lands_loose(spec: CharacterSpec, catalog_id: str, data) -> bool:
    """True when a ``held`` container would need a hand the character lacks: the
    hand rule applies (slot mode and the pack's parameter) and no hand is free."""
    from aose.engine.equip import free_hands
    item = data.items.get(catalog_id)
    if not isinstance(item, Container) or not item.held:
        return False
    if not slot_mode(spec) or not data.game.slot_encumbrance.held_containers_fill_hand:
        return False
    return free_hands(spec, data) < 1


def loose_container_location(spec: CharacterSpec, catalog_id: str, data) -> StorageLocation:
    """Where a held container that can't take a hand lands: packed away like
    any other new gear, the first stowing container with room first (spec §6a;
    DPB p149: a container counts as an item when not in use), else carried."""
    return _stow(spec, data, lambda world, at: add_item(world, catalog_id, 1, at, data))


def check_free_hand(world: CharacterSpec, catalog_id: str, data) -> None:
    """Refuse to bring a ``held`` container into use at ``world``'s Carried
    (the PC's or a retainer's) when no hand is free there."""
    if held_container_lands_loose(world, catalog_id, data):
        raise StorageError(f"No free hand to hold the {data.items[catalog_id].name}: "
                           "put something away first")


def use_as_container(spec: CharacterSpec, owner: StorageLocation,
                     item_id: str, data) -> None:
    """Promote one unit of a Container item at ``owner`` into a real
    ContainerInstance at that owner. No nesting (owner may not be a container).
    A carried ``held`` container needs a free hand when the pack says so."""
    from aose.engine.shop import new_container_instance
    from aose.models import Container
    if owner.kind == "container":
        raise StorageError("take the item out of the container first")
    item = data.items.get(item_id)
    if not isinstance(item, Container):
        raise StorageError(f"{item_id!r} is not a container")
    if owner.kind in ("carried", "retainer"):
        check_free_hand(_owning_spec_for(spec, owner), item_id, data)
    if owner.kind == "retainer":
        owner_spec = _retainer(spec, owner.id).spec
        search_loc = StorageLocation(kind="carried")
    else:
        owner_spec = spec
        search_loc = owner
    found = next((i for i in owner_spec.items
                  if i.catalog_id == item_id and i.location == search_loc), None)
    if found is None:
        raise StorageError(f"{item_id!r} not at {owner.kind}")
    coll = containers_collection(spec, owner)
    loc = StorageLocation(kind="carried") if owner.kind == "retainer" else owner
    if found.count > 1:
        found.count -= 1
    else:
        owner_spec.items.remove(found)
    coll.append(new_container_instance(item_id, data, location=loc))


# ---------------------------------------------------------------------------
# Instance-based item movement
# ---------------------------------------------------------------------------

def _merge_target(spec: CharacterSpec, proto, dest: StorageLocation, data=None):
    """Resident stackable ItemInstance at ``dest`` with proto's
    :func:`~aose.engine.items.stack_key` (as if moved there), or None.  The key
    keeps +1 or silver arrows from fusing with plain ones and unidentified
    potions apart from known ones. A separate stack (``data`` given) never
    merges."""
    if separate_stack(proto, data):
        return None
    want = stack_key(proto.model_copy(update={"location": dest}))
    for i in spec.items:
        if stack_key(i) == want:
            return i
    return None


def _clear_equip_state(inst) -> None:
    inst.equip = None
    inst.loaded_ammo_id = None


def _clear_weapon_loads(spec, ammo_iid: str) -> None:
    """Clear loaded_ammo_id on any weapon whose ammo instance was removed/moved away."""
    for i in spec.items:
        if i.loaded_ammo_id == ammo_iid:
            i.loaded_ammo_id = None


def _find_world(pc: CharacterSpec, inst) -> CharacterSpec:
    """The spec (the PC's, or a retainer's) whose items hold ``inst``."""
    for r in pc.retainers:
        if any(i is inst for i in r.spec.items):
            return r.spec
    return pc


def _kept_id(pc: CharacterSpec, instance_id: str) -> str:
    """Keep a moving item's id unless the PC or a retainer already uses it."""
    worlds = [pc, *(r.spec for r in pc.retainers)]
    taken = any(i.instance_id == instance_id for w in worlds for i in w.items)
    return uuid.uuid4().hex if taken else instance_id


def _move_cross_world(pc: CharacterSpec, dest_spec: CharacterSpec, inst,
                      dest: StorageLocation, count, data, item=None) -> None:
    """Move an item between two worlds (PC↔retainer). Lands at ``dest`` in the
    destination world (``dest`` is ``carried`` for a retainer target, or the
    container location for a retainer-owned container) and merges into a resident
    stack there.  A whole item keeps its instance id (so weapon loadouts
    survive lending gear to a retainer and taking it back) unless that id is
    already in use; a split-off part gets a new one."""
    from aose.engine.equip import is_equippable
    if item is None and data is not None:
        item = effective_item(inst, data)
    n = inst.count if count is None else count
    equippable = item is not None and is_equippable(item)
    land = StorageLocation(kind="carried") if dest.kind == "retainer" else dest
    src_spec = _find_world(pc, inst)
    if equippable or n >= inst.count:
        src_spec.items.remove(inst)
        _clear_equip_state(inst)
        _clear_weapon_loads(src_spec, inst.instance_id)
        resident = None if equippable else _merge_target(dest_spec, inst, land, data)
        if resident is not None:
            resident.count += n
        else:
            dest_spec.items.append(inst.model_copy(update={
                "instance_id": _kept_id(pc, inst.instance_id), "count": n,
                "location": land, "equip": None, "loaded_ammo_id": None}))
    else:
        inst.count -= n
        resident = _merge_target(dest_spec, inst, land, data)
        if resident is not None:
            resident.count += n
        else:
            dest_spec.items.append(inst.model_copy(update={
                "instance_id": uuid.uuid4().hex, "count": n,
                "location": land, "equip": None, "loaded_ammo_id": None}))


def move_item(spec: CharacterSpec, instance_id: str, dest: StorageLocation,
              *, count: int | None = None, data=None) -> None:
    """Move an ItemInstance (whole, or ``count`` split off a stack) to ``dest``.
    Stackables merge into a resident stack at ``dest`` (one stack per
    catalog+enchantment+location). Equippables re-point whole and clear equip/
    loaded state when they leave ``carried``. Cross-world (PC↔retainer) is a
    list-to-list move landing carried in the destination world."""
    from aose.engine.equip import is_equippable
    src_inst = next((i for i in spec.items if i.instance_id == instance_id), None)
    if src_inst is None:
        for r in spec.retainers:
            cand = next((i for i in r.spec.items if i.instance_id == instance_id), None)
            if cand is not None:
                if separate_stack(cand, data):
                    count = None
                if data is not None:
                    item = effective_item(cand, data)
                    n = cand.count if count is None else count
                    added = (item_weight_cn(item) * n) if item is not None else 0
                    _check_capacity(spec, dest, added, data)
                dest_spec = _owning_spec_for(spec, dest)
                _move_cross_world(spec, dest_spec, cand, dest, count, data)
                return
        raise StorageError(f"no item instance {instance_id!r}")

    if separate_stack(src_inst, data):
        count = None   # a power cell moves whole
    item = effective_item(src_inst, data) if data else None
    n = src_inst.count if count is None else count
    if n <= 0 or n > src_inst.count:
        raise StorageError(f"cannot move {n} of {src_inst.count}")
    equippable = item is not None and is_equippable(item)
    if equippable and n != 1:
        raise StorageError("equippable items are per-instance (count 1)")

    if data is not None:
        added = (item_weight_cn(item) * n) if item is not None else 0
        _check_capacity(spec, dest, added, data)

    dest_spec = _owning_spec_for(spec, dest)
    if dest_spec is not spec:
        _move_cross_world(spec, dest_spec, src_inst, dest, count, data, item=item)
        return

    # Same world. Stackable partial → split/merge; else re-point whole.
    if not equippable and n < src_inst.count:
        src_inst.count -= n
        resident = _merge_target(spec, src_inst, dest, data)
        if resident is not None:
            resident.count += n
        else:
            spec.items.append(src_inst.model_copy(update={
                "instance_id": uuid.uuid4().hex, "count": n, "location": dest,
                "equip": None, "loaded_ammo_id": None}))
        return
    # Whole move
    resident = None if equippable else _merge_target(spec, src_inst, dest, data)
    if resident is not None:
        resident.count += src_inst.count
        spec.items.remove(src_inst)
        _clear_weapon_loads(spec, src_inst.instance_id)
    else:
        if dest.kind != "carried":
            _clear_equip_state(src_inst)
            _clear_weapon_loads(spec, src_inst.instance_id)
        src_inst.location = dest


# ---------------------------------------------------------------------------
# Item add (the single stackable-aware add front door)
# ---------------------------------------------------------------------------

def add_item(spec: CharacterSpec, catalog_id: str, count: int,
             loc: StorageLocation, data, *, identified: bool = True,
             appearance: str = "", material_id: str | None = None) -> None:
    """Add ``count`` of ``catalog_id`` (made of ``material_id``; None = steel)
    at ``loc``. Stackables merge into a resident stack with the same
    :func:`~aose.engine.items.stack_key` (so silver arrows stay apart from plain
    ones); equippables are appended as distinct count-1 instances. The single
    add front door — buy/grant/kit paths compose this so merge behaviour can
    never diverge again."""
    from aose.engine.equip import is_stackable
    item = data.items.get(catalog_id)
    if is_stackable(item) and getattr(item, "separate_stacks", False):
        bundle = max(1, getattr(item, "bundle_count", 1))
        while count > 0:
            spec.items.append(ItemInstance(
                instance_id=uuid.uuid4().hex, catalog_id=catalog_id,
                count=min(bundle, count), location=loc, identified=identified,
                appearance=appearance, material_id=material_id))
            count -= bundle
        return
    if is_stackable(item):
        new = ItemInstance(instance_id=uuid.uuid4().hex,
                           catalog_id=catalog_id, count=count,
                           location=loc, identified=identified,
                           appearance=appearance, material_id=material_id)
        resident = next((i for i in spec.items
                         if stack_key(i) == stack_key(new)), None)
        if resident is not None:
            resident.count += count
            return
        spec.items.append(new)
        return
    for _ in range(count):
        spec.items.append(ItemInstance(instance_id=uuid.uuid4().hex,
                                       catalog_id=catalog_id, count=1, location=loc,
                                       identified=identified, appearance=appearance,
                                       material_id=material_id))


def auto_stows(item) -> bool:
    """Whether new gear of this kind is stowed in a container automatically (slot
    mode). Worn or wielded kinds (barding included), containers and companions
    stay carried, as does gear that costs no slot by its own count (``slots:
    0``, DPB p149: clothing is worn)."""
    if isinstance(item, (Weapon, Armor, AnimalArmor, Ammunition, Container, Animal, Vehicle)):
        return False
    if getattr(item, "slots", None) == 0:
        return False
    if isinstance(item, MagicItem) and item.equippable:
        return False
    return True


def landing_location(spec: CharacterSpec, catalog_id: str, count: int, data, *,
                     material_id: str | None = None) -> StorageLocation:
    """Where ``count`` newly acquired ``catalog_id`` land: the first carried
    container with a ``stow_priority`` and room (slot mode), else carried. A
    bulky item the pack won't stow stays carried."""
    item = data.items.get(catalog_id)
    if item is None or not auto_stows(item) or _unstowable(spec, item, data):
        return StorageLocation(kind="carried")
    return _stow(spec, data, lambda world, at: add_item(
        world, catalog_id, count, at, data, material_id=material_id))


def landing_location_for(spec: CharacterSpec, collection: str, thing, data) -> StorageLocation:
    """:func:`landing_location` for a thing made before it lands, by the list it
    joins (``"spell_sources"``: a spell book, scroll or grimoire). Gear, so it is
    stowed like any other in slot mode (spec §6a)."""
    return _stow(spec, data, lambda world, at: getattr(world, collection).append(
        thing.model_copy(update={"location": at})))


def _stow(spec: CharacterSpec, data, place) -> StorageLocation:
    """The first carried container with a ``stow_priority`` that has room for
    what ``place(world, at)`` adds, else carried (always carried outside slot
    mode). Room is judged by a trial ``place`` on a copy, so a stack that tops
    up a partial bundle fits where a fresh one would not."""
    carried = StorageLocation(kind="carried")
    if not slot_mode(spec):
        return carried
    candidates = []
    for index, inst in enumerate(spec.containers):
        if inst.location != carried:
            continue
        cat = catalog_item(inst, data)
        priority = getattr(cat, "stow_priority", None)
        if priority is not None:
            candidates.append((priority, index, inst, cat))
    for _, _, inst, cat in sorted(candidates, key=lambda c: (c[0], c[1])):
        at = StorageLocation(kind="container", id=inst.instance_id)
        if cat.slot_capacity is None:
            return at
        trial = spec.model_copy(deep=True)
        place(trial, at)
        if container_slots(trial, inst, data) <= cat.slot_capacity:
            return at
    return carried


def consume_item(spec: CharacterSpec, instance_id: str, count: int = 1,
                 *, data=None) -> None:
    """Remove ``count`` units (default one, clamped to the stack) from a
    stacking item the user 'uses' (torch, ration, arrow, a power cell's
    charges). Searches the PC world and every retainer world. Drops the
    stack at zero, clearing any weapon's loaded-ammo pointer to it. Raises
    ``StorageError`` if no such instance exists in any world, or (``data``
    given) for ammunition that is never spent (a void cell)."""
    for world in [spec, *(r.spec for r in spec.retainers)]:
        inst = next((i for i in world.items if i.instance_id == instance_id), None)
        if inst is None:
            continue
        if data is not None and getattr(catalog_item(inst, data), "unlimited", False):
            raise StorageError("This never runs out.")
        n = max(1, count)
        if inst.count <= n:
            _clear_weapon_loads(world, inst.instance_id)
            world.items.remove(inst)
        else:
            inst.count -= n
        return
    raise StorageError(f"no item instance {instance_id!r}")


# ---------------------------------------------------------------------------
# Container movement
# ---------------------------------------------------------------------------

def _find_container_anywhere(spec: CharacterSpec, container_id: str):
    """Return (collection_list, index) for a container in spec.containers or any
    retainer.spec.containers."""
    for i, c in enumerate(spec.containers):
        if c.instance_id == container_id:
            return spec.containers, i
    for r in spec.retainers:
        for i, c in enumerate(r.spec.containers):
            if c.instance_id == container_id:
                return r.spec.containers, i
    raise StorageError(f"no container with id {container_id!r}")


_CONTENT_LISTS = ("items", "coins", "gems", "jewellery", "magic_items", "spell_sources")


def take_container_contents(world: CharacterSpec, container_id: str) -> dict[str, list]:
    """Remove everything inside container ``container_id`` from ``world`` (the
    spec that holds the container) and return it by list name. A weapon in
    ``world`` loaded from ammo that leaves is unloaded."""
    at = StorageLocation(kind="container", id=container_id)
    taken: dict[str, list] = {}
    for name in _CONTENT_LISTS:
        entries = getattr(world, name)
        taken[name] = [e for e in entries if e.location == at]
        entries[:] = [e for e in entries if e.location != at]
    for inst in taken["items"]:
        _clear_weapon_loads(world, inst.instance_id)
    return taken


def _land_contents(pc: CharacterSpec, world: CharacterSpec,
                   taken: dict[str, list], data=None) -> None:
    """Put contents taken by :func:`take_container_contents` into ``world`` at
    the same location, merging coins, gems and stackables into any stack
    already there."""
    from aose.engine.equip import is_equippable
    for inst in taken["items"]:
        item = effective_item(inst, data) if data is not None else None
        resident = (None if item is None or is_equippable(item)
                    else _merge_target(world, inst, inst.location, data))
        if resident is not None:
            resident.count += inst.count
        else:
            world.items.append(inst.model_copy(update={
                "instance_id": _kept_id(pc, inst.instance_id)}))
    for stack in taken["coins"]:
        _add_coins(world, stack.denom, stack.count, stack.location)
    for gem in taken["gems"]:
        resident = next((g for g in world.gems if g.value == gem.value
                         and g.label == gem.label and g.location == gem.location), None)
        if resident is not None:
            resident.count += gem.count
        else:
            world.gems.append(gem)
    world.jewellery.extend(taken["jewellery"])
    world.magic_items.extend(taken["magic_items"])
    world.spell_sources.extend(taken["spell_sources"])


def move_container(spec: CharacterSpec, container_id: str,
                   dest: StorageLocation, data=None) -> None:
    """Re-home a container. ``dest`` may not be a container (no nesting).
    A move between the PC's and a retainer's spec takes the container and
    everything inside it across; all other moves only update the instance
    ``location``."""
    if dest.kind == "container":
        raise StorageError("a container cannot go inside another container")
    src_coll, idx = _find_container_anywhere(spec, container_id)
    c = src_coll[idx]
    if dest.kind in ("animal", "vehicle") and data is not None:
        _carrier(spec, dest.kind, dest.id)            # validate existence
    world = _container_owner(spec, container_id)[0]
    if dest.kind in ("carried", "retainer") and data is not None:
        # Coming into someone's Carried (the PC's or a retainer's, either way
        # across): a held container needs a free hand there.
        dest_world = _owning_spec_for(spec, dest)
        if dest_world is not world or c.location != StorageLocation(kind="carried"):
            check_free_hand(dest_world, c.catalog_id, data)
    added = container_weight_cn(world, c, data) if data is not None else 0
    _check_capacity(spec, dest, added, data)
    dest_coll = containers_collection(spec, dest)
    new_loc = StorageLocation(kind="carried") if dest.kind == "retainer" else dest
    if dest_coll is src_coll:
        c.location = new_loc
    else:
        # Contents live in the container's owner's spec: they change spec with it.
        dest_world = _owning_spec_for(spec, dest)
        src_coll.pop(idx)
        dest_coll.append(c.model_copy(update={"location": new_loc}))
        _land_contents(spec, dest_world, take_container_contents(world, container_id),
                       data)


# ---------------------------------------------------------------------------
# Coin movement
# ---------------------------------------------------------------------------

def _find_coin(spec: CharacterSpec, denom: str, loc: StorageLocation) -> CoinStack | None:
    for s in spec.coins:
        if s.denom == denom and s.location == loc:
            return s
    return None


def _add_coins(spec: CharacterSpec, denom: str, count: int, loc: StorageLocation) -> None:
    if count <= 0:
        return
    existing = _find_coin(spec, denom, loc)
    if existing is not None:
        existing.count += count
    else:
        spec.coins.append(CoinStack(denom=denom, count=count, location=loc))


def _take_coins(spec: CharacterSpec, denom: str, count: int, loc: StorageLocation) -> None:
    s = _find_coin(spec, denom, loc)
    if s is None or s.count < count:
        have = s.count if s else 0
        raise StorageError(f"only {have} {denom} at {loc.kind}, need {count}")
    s.count -= count
    if s.count == 0:
        spec.coins.remove(s)


def move_coins(spec: CharacterSpec, denom: str,
               src: StorageLocation, dest: StorageLocation, count: int,
               data=None) -> None:
    if count <= 0:
        raise StorageError("move count must be positive")
    _check_capacity(spec, dest, count, data)
    src_world, src_at = world_location(spec, src)
    dest_world, dest_at = world_location(spec, dest)
    _take_coins(src_world, denom, count, src_at)
    _add_coins(dest_world, denom, count, dest_at)


def add_coins(spec: CharacterSpec, denom: str, count: int,
              loc: StorageLocation) -> None:
    """GM grant of coins into a location's stack."""
    if count <= 0:
        raise StorageError("grant count must be positive")
    world, at = world_location(spec, loc)
    _add_coins(world, denom, count, at)


def drop_coins(spec: CharacterSpec, denom: str, count: int,
               loc: StorageLocation) -> int:
    """Remove up to ``count`` coins of ``denom`` at ``loc`` (clamped at what is
    there). Returns how many were removed."""
    world, at = world_location(spec, loc)
    s = _find_coin(world, denom, at)
    n = min(count, s.count if s else 0)
    if n > 0:
        _take_coins(world, denom, n, at)
    return n


def convert_coins(spec: CharacterSpec, loc: StorageLocation,
                  frm: str, to: str, count: int) -> None:
    """Convert ``count`` ``frm`` coins into ``to`` coins, in place at ``loc``.
    Raises CurrencyError on a non-whole-coin result (no implicit rounding)."""
    world, at = world_location(spec, loc)
    gained = convert_amount(frm, to, count)   # raises CurrencyError
    _take_coins(world, frm, count, at)        # raises StorageError if short
    _add_coins(world, to, gained, at)


# ---------------------------------------------------------------------------
# Gem / jewellery movement
# ---------------------------------------------------------------------------

def treasure_world(spec: CharacterSpec, instance_id: str) -> CharacterSpec:
    """Whose record holds the gem stack / jewellery piece ``instance_id``: the
    PC's, or a retainer's (their treasure is theirs)."""
    for world in (spec, *(r.spec for r in spec.retainers)):
        if any(g.instance_id == instance_id for g in world.gems) or \
                any(j.instance_id == instance_id for j in world.jewellery):
            return world
    raise StorageError(f"no gem/jewellery with id {instance_id!r}")


def move_valuable(spec: CharacterSpec, instance_id: str,
                  dest: StorageLocation, count: int | None = None,
                  data=None) -> None:
    """Move a gem stack or jewellery piece (by instance_id) to ``dest``, from
    any world (PC or a retainer's) into the destination's world.
    For a gem, ``count`` splits N off the source and merges into the matching
    (value, label, dest) stack; ``count=None`` moves the whole stack.
    Jewellery is per-piece; ``count`` is ignored."""
    if dest.kind == "container":
        _container(spec, dest.id)
    src_world = treasure_world(spec, instance_id)
    owner, at = world_location(spec, dest)
    for g in src_world.gems:
        if g.instance_id == instance_id:
            n = g.count if count is None else count
            if n <= 0 or n > g.count:
                raise StorageError(f"cannot move {n} of {g.count} gems")
            _check_capacity(spec, dest, n, data)
            target = next((o for o in owner.gems
                           if o is not g and o.value == g.value
                           and o.label == g.label and o.location == at), None)
            if target is not None:
                target.count += n
            else:
                owner.gems.append(GemStack(instance_id=uuid.uuid4().hex,
                                           value=g.value, count=n, label=g.label,
                                           location=at))
            g.count -= n
            if g.count == 0:
                src_world.gems.remove(g)
            return
    for j in src_world.jewellery:
        if j.instance_id == instance_id:
            _check_capacity(spec, dest, 10, data)
            if owner is src_world:
                j.location = at
            else:
                src_world.jewellery.remove(j)
                owner.jewellery.append(j.model_copy(update={"location": at}))
            return
    raise StorageError(f"no gem/jewellery with id {instance_id!r}")


# ---------------------------------------------------------------------------
# MagicItemInstance movement (enchanted weapons/armour are ItemInstances now)
# ---------------------------------------------------------------------------

def _instance_weight(inst, data) -> int:
    from aose.engine.encumbrance import treasure_item_weight
    item = catalog_item(inst, data)
    return (treasure_item_weight(item) or item_weight_cn(item)) if item else 0


def _find_magic_instance(spec: CharacterSpec, instance_id: str):
    """Return (owner_spec, list, inst) for a MagicItemInstance in PC or retainer world."""
    for x in spec.magic_items:
        if x.instance_id == instance_id:
            return spec, spec.magic_items, x
    for r in spec.retainers:
        for x in r.spec.magic_items:
            if x.instance_id == instance_id:
                return r.spec, r.spec.magic_items, x
    raise StorageError(f"no magic instance {instance_id!r}")


def move_instance(spec: CharacterSpec, kind: str, instance_id: str,
                  dest: StorageLocation, data=None) -> None:
    """Move a MagicItemInstance to ``dest`` from anywhere (PC or a retainer world).
    Auto-unequips first (clears the instance ``equipped`` bool). A move that
    crosses worlds (PC↔retainer) is a list-to-list move.

    Note: enchanted weapons/armour are now ``ItemInstance``s — move them via
    ``move_item``. Only ``MagicItemInstance`` (catalog magic items with a toggle
    ``equipped`` bool) comes through here."""
    if kind != "magic":
        raise StorageError(f"move_instance: bad kind {kind!r}; enchanted items use move_item")
    if dest.kind in ("animal", "vehicle"):
        _carrier(spec, dest.kind, dest.id)
    if dest.kind == "container":
        _container(spec, dest.id)
    owner_spec, src_list, inst = _find_magic_instance(spec, instance_id)
    if data is not None:
        added = _instance_weight(inst, data)
        _check_capacity(spec, dest, added, data)
    inst.equipped = False
    dest_world = _owning_spec_for(spec, dest)
    if dest_world is owner_spec:
        inst.location = dest
    else:
        src_list.remove(inst)
        new_loc = (StorageLocation(kind="carried")
                   if dest.kind == "retainer" else dest)
        dest_world.magic_items.append(inst.model_copy(update={"location": new_loc}))


# ---------------------------------------------------------------------------
# Spell source movement
# ---------------------------------------------------------------------------

def _find_spell_source(spec: CharacterSpec, instance_id: str):
    """Return (owner_spec, list, src) for a spell source in the PC world or any
    retainer world."""
    for s in spec.spell_sources:
        if s.instance_id == instance_id:
            return spec, spec.spell_sources, s
    for r in spec.retainers:
        for s in r.spec.spell_sources:
            if s.instance_id == instance_id:
                return r.spec, r.spec.spell_sources, s
    raise StorageError(f"no spell source {instance_id!r}")


def move_spell_source(spec: CharacterSpec, instance_id: str,
                      dest: StorageLocation, data) -> None:
    """Move a spell book / scroll to ``dest``. Same world → re-point location;
    cross world (PC↔retainer) → list-to-list into retainer.spec.spell_sources."""
    if dest.kind in ("animal", "vehicle"):
        _carrier(spec, dest.kind, dest.id)
    if dest.kind == "container":
        _container(spec, dest.id)
    owner_spec, src_list, src = _find_spell_source(spec, instance_id)
    added = spell_source_weight_cn(src, data)
    _check_capacity(spec, dest, added, data)
    dest_world = _owning_spec_for(spec, dest)
    if dest_world is owner_spec:
        src.location = dest
    else:
        src_list.remove(src)
        new_loc = (StorageLocation(kind="carried")
                   if dest.kind == "retainer" else dest)
        dest_world.spell_sources.append(src.model_copy(update={"location": new_loc}))


# ---------------------------------------------------------------------------
# Front door: move_thing dispatcher
# ---------------------------------------------------------------------------

def move_thing(spec: CharacterSpec, category: str, ref_id: str,
               dest: StorageLocation, *, count: int | None = None,
               src: StorageLocation | None = None, data=None) -> None:
    """Single movement front door. ``category`` selects the substrate.
    ``count`` applies to coins/gems/item-stacks. ``src`` is only needed for
    coins (denom-keyed). Ammo and enchanted gear are ``ItemInstance``s — use
    ``category="item"`` (or the legacy aliases "ammo"/"enchanted")."""
    if data is not None:
        _check_slot_capacity(spec, dest, data, lambda trial: _move_thing(
            trial, category, ref_id, dest, count=count, src=src, data=data))
    _move_thing(spec, category, ref_id, dest, count=count, src=src, data=data)


def _unstowable(world: CharacterSpec, item, data) -> bool:
    """A bulky item the pack refuses to stow, while ``world`` counts slots
    (DPB p149: bulky items "cannot be stowed")."""
    return (getattr(item, "bulky", False) and slot_mode(world)
            and not data.game.slot_encumbrance.bulky_stowable)


def _bulky_at(world: CharacterSpec, loc: StorageLocation, data) -> dict[str, int]:
    """Units of each bulky item (by name) at ``loc`` in ``world``."""
    out: dict[str, int] = {}
    for inst, count in ([(i, i.count) for i in world.items]
                        + [(m, 1) for m in world.magic_items]):
        if inst.location != loc:
            continue
        item = catalog_item(inst, data)
        if getattr(item, "bulky", False):
            out[item.name] = out.get(item.name, 0) + count
    return out


def _check_slot_capacity(spec: CharacterSpec, dest: StorageLocation, data, mutate) -> None:
    """In slot mode a container with a ``slot_capacity`` refuses a move that
    would overfill it. ``mutate(trial)`` makes the move on a deep copy of
    ``spec``; the move is refused only when it leaves the container over
    capacity *and* fuller than before, so a container already over (a data
    change) still takes what adds nothing. A pack whose bulky items can't be
    stowed also refuses a move that puts one in. Every path that lands things
    in a container (moves, party-stash withdrawals) runs this one check."""
    if dest.kind != "container" or not slot_mode(_owning_spec_for(spec, dest)):
        return
    cat = catalog_item(_container(spec, dest.id), data)
    cap = getattr(cat, "slot_capacity", None)
    bulky_check = not data.game.slot_encumbrance.bulky_stowable
    if cap is None and not bulky_check:
        return
    world = _owning_spec_for(spec, dest)
    before = container_slots(world, _container(spec, dest.id), data)
    bulky_before = _bulky_at(world, dest, data) if bulky_check else {}
    trial = spec.model_copy(deep=True)
    mutate(trial)
    if bulky_check:
        for name, n in _bulky_at(_owning_spec_for(trial, dest), dest, data).items():
            if n > bulky_before.get(name, 0):
                raise StorageError(f"A {name} is bulky: it can't be stowed in a container.")
    if cap is None:
        return
    used = container_slots(_owning_spec_for(trial, dest), _container(trial, dest.id), data)
    if used > cap and used > before:
        raise StorageError(f"{cat.name} is full ({used}/{cap} {data.game.terms.slots})")


def _move_thing(spec: CharacterSpec, category: str, ref_id: str,
                dest: StorageLocation, *, count: int | None = None,
                src: StorageLocation | None = None, data=None) -> None:
    if category in ("item", "ammo", "enchanted"):
        move_item(spec, ref_id, dest, count=count, data=data)
    elif category == "container":
        move_container(spec, ref_id, dest, data)
    elif category == "coin":
        move_coins(spec, ref_id, src or StorageLocation(kind="carried"), dest,
                   count if count is not None else 0, data)
    elif category in ("gem", "jewellery"):
        move_valuable(spec, ref_id, dest, count=count, data=data)
    elif category == "magic":
        move_instance(spec, category, ref_id, dest, data)
    elif category == "source":
        move_spell_source(spec, ref_id, dest, data)
    else:
        raise StorageError(f"unknown move category {category!r}")


# ---------------------------------------------------------------------------
# Move-target enumeration (for the shared Move control)
# ---------------------------------------------------------------------------

def _over_label(status, data) -> str:
    """" (over capacity by N cn)", or in items in slot mode."""
    if not status.over_by_cn:
        return ""
    if status.slots is not None:
        terms = data.game.terms
        n = status.slots.over_by
        return f" (over capacity by {n} {terms.slot if n == 1 else terms.slots})"
    return f" (over capacity by {status.over_by_cn} cn)"


def move_targets(spec: CharacterSpec, data) -> list[dict]:
    """Every top-level inventory + every container (PC and retainer) as
    {kind, id, label} dicts, for the shared Move control. A carrier already
    over capacity says so in its label (moving more onto it is still allowed)."""
    from aose.engine import companions
    out: list[dict] = [
        {"kind": "carried", "id": None, "label": spec.name or "Carried"},
        {"kind": "stashed", "id": None, "label": "Stashed"},
    ]
    for a in spec.animals:
        cat = catalog_item(a, data)
        # Not a place to put things: a dog (no load figures) or an animal
        # hitched to a vehicle (it carries no pack load).
        if getattr(cat, "max_load_encumbered_cn", None) is None or a.hitched_to:
            continue
        status = companions.animal_status(spec, a, data)
        over = status.over_by_cn
        out.append({"kind": "animal", "id": a.instance_id,
                    "label": (a.name or (cat.name if cat else a.catalog_id))
                    + _over_label(status, data),
                    "over_by_cn": over})
    for v in spec.vehicles:
        cat = catalog_item(v, data)
        status = companions.vehicle_status(spec, v, data) if cat else None
        over = status.over_by_cn if status else 0
        out.append({"kind": "vehicle", "id": v.instance_id,
                    "label": (v.name or (cat.name if cat else v.catalog_id))
                    + (_over_label(status, data) if status else ""),
                    "over_by_cn": over})
    for r in spec.retainers:
        out.append({"kind": "retainer", "id": r.id, "label": r.spec.name})
    for c in spec.containers:
        cat = catalog_item(c, data)
        out.append({"kind": "container", "id": c.instance_id,
                    "label": (cat.name if cat else c.catalog_id)})
    for r in spec.retainers:
        for c in r.spec.containers:
            cat = catalog_item(c, data)
            out.append({"kind": "container", "id": c.instance_id,
                        "label": f"{r.spec.name} ▸ {cat.name if cat else c.catalog_id}"})
    return out
