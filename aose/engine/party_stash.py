"""Party stash movement: move owned things whole between a character and their
campaign's shared ``PartyStash``.

``deposit`` takes a thing out of the character's own world (never a retainer's)
and lands it at the stash's top level; ``withdraw`` takes a thing out of the
stash and lands it at one of the character's own locations, through the usual
capacity checks.  Things travel as themselves — identification, appearance,
charges and notes go with them — so an unidentified item stays unidentified
wherever it is.  Stacks split by count and merge on the movement engine's key
(catalog + enchantment + identification + appearance), so an unidentified stack
never fuses with a known twin.  A container carries everything pointing at it.

Every check runs before either side is mutated, so a refused move leaves both
records untouched.  Persistence and locking live in
``aose/campaigns/party_stash.py``; this module is pure.
"""
from __future__ import annotations

import uuid

from aose.engine.items import catalog_item, effective_item, item_weight_cn, separate_stack
from aose.engine.storage import (
    StorageError, _carrier, _check_capacity, _check_slot_capacity, _instance_weight, _merge_target,
    check_free_hand)
from aose.models import (
    CharacterSpec, ClassEntry, CoinStack, GemStack, ItemInstance, PartyStash, RuleSet,
)
from aose.models.ruleset import fixed_race_method
from aose.models.storage import StorageLocation

TOP = StorageLocation(kind="stashed")
COLLECTIONS = ("items", "magic_items", "containers", "coins", "gems", "jewellery", "spell_sources")
DENOMS = ("pp", "gp", "ep", "sp", "cp")


class PartyStashError(StorageError):
    """A refused party-stash move (routes map to HTTP 400/409)."""


class GoneError(PartyStashError):
    """The thing is no longer where the request expected it — someone else
    moved it first.  Routes map this to HTTP 409."""


# ---------------------------------------------------------------------------
# Scratch world (for presentation/identify reuse)
# ---------------------------------------------------------------------------

def stash_world(stash: PartyStash, *, ruleset: RuleSet | None = None) -> CharacterSpec:
    """A throwaway ``CharacterSpec`` carrying the stash's lists, so sheet
    builders and ``identify`` can treat the stash like any other record.
    ``ruleset`` is the campaign's: the stand-in plays by its campaign's game
    and rules (a default, OSE-shaped ruleset breaks another game's sheet
    builders, such as its languages)."""
    ruleset = ruleset.model_copy(deep=True) if ruleset is not None else RuleSet()
    return CharacterSpec(
        name="Party stash", race_id="human", alignment="neutral", ruleset=ruleset,
        # a ruleset offering both race methods leaves the choice to a player;
        # the stand-in has none, and a human plays the same either way
        race_method=None if fixed_race_method(ruleset) else "race_and_class",
        abilities={a: 10 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[1])],
        other_possessions=list(stash.other_possessions),
        **{name: [x.model_copy(deep=True) for x in getattr(stash, name)] for name in COLLECTIONS})


def stash_from_world(world: CharacterSpec) -> PartyStash:
    return PartyStash(other_possessions=list(world.other_possessions),
                      **{name: [x.model_copy(deep=True) for x in getattr(world, name)]
                         for name in COLLECTIONS})


# ---------------------------------------------------------------------------
# Names (for the activity log; always the disguised name when unidentified)
# ---------------------------------------------------------------------------

def _name(inst, data) -> str:
    from aose.engine.identify import disguised_name, is_unidentified
    if is_unidentified(inst):
        return disguised_name(inst, data)
    return _true_name(inst, data)


def _true_name(inst, data) -> str:
    """An item instance through the front door ("Silver Dagger", "Sword +1");
    anything else (magic items, containers) by its catalog name."""
    if isinstance(inst, ItemInstance):
        resolved = effective_item(inst, data)
        if resolved is not None:
            return resolved.name
    item = catalog_item(inst, data)
    return item.name if item is not None else inst.catalog_id


def _counted(name: str, n: int) -> str:
    return f"{n} × {name}" if n != 1 else name


# ---------------------------------------------------------------------------
# Location checks
# ---------------------------------------------------------------------------

def _check_pc_location(spec: CharacterSpec, loc: StorageLocation) -> None:
    """``loc`` must be one of the character's own locations (not a retainer's)."""
    if loc.kind in ("carried", "stashed"):
        return
    if loc.kind in ("animal", "vehicle"):
        _carrier(spec, loc.kind, loc.id or "")
        return
    if loc.kind == "container":
        if not any(c.instance_id == loc.id for c in spec.containers):
            raise PartyStashError("Choose one of your own locations — a retainer's gear stays theirs.")
        return
    raise PartyStashError("Choose one of your own locations — a retainer's gear stays theirs.")


def _check_stash_location(stash: PartyStash, loc: StorageLocation) -> None:
    if loc == TOP:
        return
    if loc.kind == "container" and any(c.instance_id == loc.id for c in stash.containers):
        return
    raise GoneError("That is no longer in the party stash.")


def _fresh_id(world, collection: str, instance_id: str) -> str:
    """Keep a thing's id unless the destination already uses it."""
    taken = any(getattr(x, "instance_id", None) == instance_id for x in getattr(world, collection))
    return uuid.uuid4().hex if taken else instance_id


# ---------------------------------------------------------------------------
# One symmetric transfer
# ---------------------------------------------------------------------------

def _weight(category: str, thing, n: int, data) -> int:
    if category == "item":
        item = effective_item(thing, data)
        return (item_weight_cn(item) * n) if item is not None else 0
    if category == "magic":
        return _instance_weight(thing, data)
    if category == "source":
        from aose.engine.storage import spell_source_weight_cn
        return spell_source_weight_cn(thing, data)
    if category == "gem":
        return n
    if category == "jewellery":
        return 10
    if category == "container":
        item = catalog_item(thing, data)
        return item.weight_cn if item is not None else 0
    return n   # coins


def _find(world, collection: str, ref_id: str, missing: type[PartyStashError], what: str):
    thing = next((x for x in getattr(world, collection) if x.instance_id == ref_id), None)
    if thing is None:
        raise missing(what)
    return thing


def _transfer(frm, to, category: str, ref_id: str, land: StorageLocation, *,
              count: int | None, src: StorageLocation | None, data,
              missing: type[PartyStashError], gone: str, capacity=None) -> str:
    """Move one thing from ``frm`` to ``to`` landing at ``land``.  ``capacity``
    is called with the moving weight (cn) before anything is mutated."""
    from aose.engine.equip import is_equippable
    if category in ("ammo", "enchanted"):
        category = "item"

    if category == "item":
        inst = _find(frm, "items", ref_id, missing, gone)
        item = effective_item(inst, data)
        n = inst.count if count is None or separate_stack(inst, data) else count
        if n <= 0 or n > inst.count:
            raise missing(f"Only {inst.count} there; cannot move {n}.")
        equippable = item is not None and is_equippable(item)
        if equippable and n != inst.count:
            raise PartyStashError("Equippable items move one at a time.")
        if inst.equip is not None and inst.location.kind != "carried":
            raise PartyStashError("Take it off first.")
        if capacity:
            capacity(_weight("item", inst, n, data))
        name = _name(inst, data)
        moved = inst.model_copy(deep=True, update={
            "count": n, "location": land, "equip": None, "loaded_ammo_id": None})
        if n == inst.count:
            frm.items.remove(inst)
        else:
            inst.count -= n
            moved.instance_id = uuid.uuid4().hex
        resident = None if equippable else _merge_target(to, moved, land, data)
        if resident is not None:
            resident.count += n
        else:
            moved.instance_id = _fresh_id(to, "items", moved.instance_id)
            to.items.append(moved)
        return _counted(name, n)

    if category in ("magic", "source", "jewellery"):
        collection = {"magic": "magic_items", "source": "spell_sources",
                      "jewellery": "jewellery"}[category]
        thing = _find(frm, collection, ref_id, missing, gone)
        if capacity:
            capacity(_weight(category, thing, 1, data))
        getattr(frm, collection).remove(thing)
        update: dict = {"location": land}
        if category == "magic":
            update["equipped"] = False
        moved = thing.model_copy(deep=True, update=update)
        moved.instance_id = _fresh_id(to, collection, moved.instance_id)
        getattr(to, collection).append(moved)
        if category == "magic":
            return _name(thing, data)
        if category == "source":
            return thing.name or ("Spell book" if thing.kind == "spellbook" else "Scroll")
        return thing.label or "Jewellery"

    if category == "gem":
        gem = _find(frm, "gems", ref_id, missing, gone)
        n = gem.count if count is None else count
        if n <= 0 or n > gem.count:
            raise missing(f"Only {gem.count} there; cannot move {n}.")
        if capacity:
            capacity(n)
        gem.count -= n
        if gem.count == 0:
            frm.gems.remove(gem)
        target = next((g for g in to.gems if g.value == gem.value and g.label == gem.label
                       and g.location == land), None)
        if target is not None:
            target.count += n
        else:
            to.gems.append(GemStack(instance_id=uuid.uuid4().hex, value=gem.value,
                                    count=n, label=gem.label, location=land))
        return _counted(gem.label or f"{gem.value} gp gem", n)

    if category == "coin":
        if ref_id not in DENOMS:
            raise PartyStashError(f"Unknown coin {ref_id!r}.")
        at = src or TOP
        stack = next((c for c in frm.coins if c.denom == ref_id and c.location == at), None)
        n = count if count is not None else (stack.count if stack else 0)
        if n <= 0:
            raise PartyStashError("Move at least one coin.")
        if stack is None or stack.count < n:
            raise missing(f"Only {stack.count if stack else 0} {ref_id} there; cannot move {n}.")
        if capacity:
            capacity(n)
        stack.count -= n
        if stack.count == 0:
            frm.coins.remove(stack)
        target = next((c for c in to.coins if c.denom == ref_id and c.location == land), None)
        if target is not None:
            target.count += n
        else:
            to.coins.append(CoinStack(denom=ref_id, count=n, location=land))
        return f"{n} {ref_id}"

    if category == "container":
        if land.kind == "container":
            raise PartyStashError("A container cannot go inside another container.")
        box = _find(frm, "containers", ref_id, missing, gone)
        if capacity:
            capacity(_weight("container", box, 1, data))
        inside = StorageLocation(kind="container", id=box.instance_id)
        new_id = _fresh_id(to, "containers", box.instance_id)
        arrived = StorageLocation(kind="container", id=new_id)
        frm.containers.remove(box)
        to.containers.append(box.model_copy(deep=True, update={"location": land,
                                                               "instance_id": new_id}))
        contents = 0
        for collection in ("items", "magic_items", "coins", "gems", "jewellery", "spell_sources"):
            source = getattr(frm, collection)
            here = [x for x in source if x.location == inside]
            for thing in here:
                source.remove(thing)
                moved = thing.model_copy(deep=True, update={"location": arrived})
                if collection == "items":
                    moved.equip, moved.loaded_ammo_id = None, None
                if collection == "magic_items":
                    moved.equipped = False
                if collection != "coins":
                    moved.instance_id = _fresh_id(to, collection, moved.instance_id)
                getattr(to, collection).append(moved)
            contents += len(here)
        item = catalog_item(box, data)
        name = item.name if item is not None else box.catalog_id
        return f"{name} (with {contents} thing{'s' if contents != 1 else ''} inside)" if contents else name

    raise PartyStashError(f"Unknown category {category!r}.")


def _move_possession(frm: list[str], to: list[str], ref_id: str, text: str | None,
                     gone: str) -> str:
    """Move one possession line, named by index and confirmed by its text so a
    list that shifted under the request is refused rather than mis-moved."""
    if not ref_id.isdecimal() or int(ref_id) >= len(frm) or text is None or frm[int(ref_id)] != text:
        raise GoneError(gone)
    to.append(frm.pop(int(ref_id)))
    return text


def _clear_dangling_loads(spec: CharacterSpec) -> None:
    """A launcher whose loaded ammo left the character is unloaded."""
    ids = {i.instance_id for i in spec.items}
    for inst in spec.items:
        if inst.loaded_ammo_id and inst.loaded_ammo_id not in ids:
            inst.loaded_ammo_id = None


# ---------------------------------------------------------------------------
# Front doors
# ---------------------------------------------------------------------------

def deposit(spec: CharacterSpec, stash: PartyStash, category: str, ref_id: str, *,
            count: int | None = None, src: StorageLocation | None = None, data,
            text: str | None = None) -> str:
    """Move a thing from the character's own world into the party stash.
    Returns a short description of what moved (disguised if unidentified)."""
    if category == "possession":
        return _move_possession(spec.other_possessions, stash.other_possessions, ref_id, text,
                                "That possession is no longer there.")
    if category == "coin":
        src = src or StorageLocation(kind="carried")
        _check_pc_location(spec, src)
    summary = _transfer(spec, stash, category, ref_id, TOP, count=count, src=src, data=data,
                        missing=PartyStashError,
                        gone="Only your character's own things go in the party stash — "
                             "a retainer's gear stays theirs.")
    _clear_dangling_loads(spec)
    return summary


def withdraw(spec: CharacterSpec, stash: PartyStash, category: str, ref_id: str,
             dest: StorageLocation, *, count: int | None = None,
             src: StorageLocation | None = None, data, text: str | None = None) -> str:
    """Move a thing from the party stash to one of the character's own
    locations.  A thing already gone (someone else took it) raises ``GoneError``."""
    if category == "possession":
        return _move_possession(stash.other_possessions, spec.other_possessions, ref_id, text,
                                "That is no longer in the party stash — someone took it first.")
    _check_pc_location(spec, dest)
    if category == "coin":
        src = src or TOP
        _check_stash_location(stash, src)
    gone = "That is no longer in the party stash — someone took it first."
    if category == "container" and dest.kind == "carried":
        box = next((c for c in stash.containers if c.instance_id == ref_id), None)
        if box is not None:
            check_free_hand(spec, box.catalog_id, data)
    # Slot capacity: the same trial every move into a container runs.
    _check_slot_capacity(spec, dest, data, lambda trial: _transfer(
        stash.model_copy(deep=True), trial, category, ref_id, dest, count=count, src=src,
        data=data, missing=GoneError, gone=gone))

    def capacity(added_cn: int) -> None:
        _check_capacity(spec, dest, added_cn, data)

    return _transfer(stash, spec, category, ref_id, dest, count=count, src=src, data=data,
                     missing=GoneError, capacity=capacity, gone=gone)


# ---------------------------------------------------------------------------
# Flat listing (campaign page)
# ---------------------------------------------------------------------------

def listing(stash: PartyStash, data, *, reveal: bool = False) -> list[dict]:
    """Every thing in the stash as a flat row for the campaign page.  Names are
    disguised for unidentified things unless ``reveal`` (the referee), who
    also gets the disguised name to compare."""
    from aose.engine.identify import disguised_name, is_unidentified

    def true_name(inst) -> str:
        return _true_name(inst, data)

    boxes = {c.instance_id: c for c in stash.containers}

    def where(loc) -> str:
        if loc.kind == "container" and loc.id in boxes:
            item = catalog_item(boxes[loc.id], data)
            return item.name if item is not None else "container"
        return ""

    rows: list[dict] = []
    for inst in [*stash.items, *stash.magic_items]:
        unidentified = is_unidentified(inst)
        row = {"category": "magic" if inst in stash.magic_items else "item",
               "instance_id": inst.instance_id, "count": getattr(inst, "count", 1),
               "inside": where(inst.location), "unidentified": unidentified,
               "name": (true_name(inst) if reveal or not unidentified
                        else disguised_name(inst, data))}
        if reveal and unidentified:
            row["disguise"] = disguised_name(inst, data)
        rows.append(row)
    for c in stash.containers:
        item = catalog_item(c, data)
        rows.append({"category": "container", "instance_id": c.instance_id, "count": 1,
                     "inside": "", "unidentified": False,
                     "name": item.name if item is not None else c.catalog_id})
    for c in stash.coins:
        rows.append({"category": "coin", "instance_id": f"{c.denom}:{c.location.id or ''}",
                     "count": c.count, "inside": where(c.location), "unidentified": False,
                     "name": c.denom})
    for g in stash.gems:
        rows.append({"category": "gem", "instance_id": g.instance_id, "count": g.count,
                     "inside": where(g.location), "unidentified": False,
                     "name": g.label or f"{g.value} gp gem"})
    for j in stash.jewellery:
        rows.append({"category": "jewellery", "instance_id": j.instance_id, "count": 1,
                     "inside": where(j.location), "unidentified": False,
                     "name": j.label or "Jewellery"})
    for s in stash.spell_sources:
        rows.append({"category": "source", "instance_id": s.instance_id, "count": 1,
                     "inside": where(s.location), "unidentified": False,
                     "name": s.name or ("Spell book" if s.kind == "spellbook" else "Scroll")})
    for i, text in enumerate(stash.other_possessions):
        rows.append({"category": "possession", "instance_id": str(i), "count": 1,
                     "inside": "", "unidentified": False, "name": text})
    return rows
