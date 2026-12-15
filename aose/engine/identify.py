"""Unidentified magic items — referee-awarded magic a player has not identified.

The character spec always keeps the truth (catalog id, enchantment, charges);
``ItemInstance.identified`` / ``MagicItemInstance.identified`` mark what the
player has not identified yet.  Derived stats use the real item, so bonuses
apply exactly as when identified.  Only presentation is disguised:

``disguise(spec, data)`` returns a presentation copy of the spec plus an
overlay ``GameData`` in which every unidentified instance points at a
synthetic per-instance entry (``unid:<instance_id>``) carrying the *same*
modifiers / bonuses under a disguised name and a generic description, with no
charges.  ``build_sheet`` applies it by default, so no sheet surface can leak
the real identity.  Cycle-free: imports only models and the loader.
"""
from __future__ import annotations

import dataclasses

from aose.engine.items import catalog_item, effective_item, separate_stack, stack_key
from aose.data.loader import GameData
from aose.models import CharacterSpec, Container, Grimoire, ItemInstance, MagicItem

GENERIC_DESCRIPTION = "An unidentified magic item. Ask your referee to identify it."
PREFIX = "unid:"

_CATEGORY_NOUN = {"magic_potions": "potion", "magic_rings": "ring", "scrolls": "scroll"}
_ROD_STAFF_WAND = {"rod", "staff", "wand"}


def is_disguised_id(value: str | None) -> bool:
    """Whether an id is a synthetic overlay entry made by ``disguise``."""
    return PREFIX in (value or "")


def _overlay_key(catalog, instance_id: str) -> str:
    """``unid:<instance_id>``, keeping a rod_/staff_/wand_ lead where the
    catalog id has one: treasure encumbrance weighs those by id prefix
    (``encumbrance.treasure_item_weight``), and the noun is no secret —
    the weight itself shows it."""
    lead = (getattr(catalog, "id", "") or "").split("_")[0]
    return (lead + "_" if lead in _ROD_STAFF_WAND else "") + PREFIX + instance_id


def is_unidentified(inst) -> bool:
    return not getattr(inst, "identified", True)


def is_identifiable_catalog(item) -> bool:
    """A catalog item that can arrive unidentified: magic, but not a container
    (the Bag of Holding is awarded as a container and stays identified) nor a
    grimoire (it lands as a named spell book)."""
    return (isinstance(item, MagicItem) or bool(getattr(item, "magic", False))) \
        and not isinstance(item, (Container, Grimoire))


def _noun(inst, data: GameData) -> str:
    base = catalog_item(inst, data)
    if getattr(inst, "enchantment_id", None):
        # Material and condition are physically visible: name the composed
        # base without its enchantment ("Silver Sword (bent)"), matching the
        # sheet overlay's "Unidentified {base}".
        # Any holder works (award lines pass a namespace), so build the
        # unenchanted instance from its visible attributes.
        plain = effective_item(ItemInstance(
            instance_id=getattr(inst, "instance_id", "") or "",
            catalog_id=inst.catalog_id,
            material_id=getattr(inst, "material_id", None) or None,
            condition=getattr(inst, "condition", "intact")), data)
        if plain is not None:
            return plain.name
        return base.name if base is not None else "item"
    if base is None:
        return "magic item"
    if base.category in _CATEGORY_NOUN:
        return _CATEGORY_NOUN[base.category]
    if base.category == "magic_rods_staves_wands":
        first = base.name.split()[0].lower() if base.name else ""
        return first if first in _ROD_STAFF_WAND else "rod, staff or wand"
    return "magic item"


def disguised_name(inst, data: GameData) -> str:
    if inst.appearance:
        return f"{inst.appearance} (unidentified)"
    return f"Unidentified {_noun(inst, data)}"


def _worlds(spec: CharacterSpec):
    yield "", spec
    for retainer in spec.retainers:
        yield retainer.spec.name, retainer.spec


def disguise(spec: CharacterSpec, data: GameData) -> tuple[CharacterSpec, GameData]:
    """Presentation copy of ``spec`` + overlay data; see module docstring.
    Returns ``(spec, data)`` unchanged when nothing is unidentified."""
    if not any(is_unidentified(i) for _, w in _worlds(spec)
               for i in [*w.items, *w.magic_items]):
        return spec, data
    shown = spec.model_copy(deep=True)
    items: dict = {}
    enchantments: dict = {}
    for _, world in _worlds(shown):
        for inst in world.magic_items:
            if not is_unidentified(inst):
                continue
            catalog = catalog_item(inst, data)
            key = _overlay_key(catalog, inst.instance_id)
            if catalog is not None:
                items[key] = catalog.model_copy(update={
                    "id": key, "name": disguised_name(inst, data),
                    "description": GENERIC_DESCRIPTION, "max_charges": None,
                    "charge_dice": None, "rolled_modifiers": []})
            inst.catalog_id = key
            inst.charges_max = inst.charges_remaining = None
            inst.identified, inst.appearance = True, ""
        for inst in world.items:
            if not is_unidentified(inst):
                continue
            key = _overlay_key(catalog_item(inst, data), inst.instance_id)
            if inst.enchantment_id:
                key = PREFIX + inst.instance_id
                ench = data.enchantments.get(inst.enchantment_id)
                if ench is not None:
                    # The referee's text is literal: escape format braces.
                    escaped = inst.appearance.replace("{", "{{").replace("}", "}}")
                    template = (f"{escaped} (unidentified)" if inst.appearance
                                else "Unidentified {base}")
                    enchantments[key] = ench.model_copy(update={
                        "id": key, "name_template": template,
                        "description": GENERIC_DESCRIPTION,
                        "max_charges": None, "charge_dice": None})
                inst.enchantment_id = key
            else:
                catalog = catalog_item(inst, data)
                if catalog is not None:
                    items[key] = catalog.model_copy(update={
                        "id": key, "name": disguised_name(inst, data),
                        "description": GENERIC_DESCRIPTION})
                inst.catalog_id = key
            inst.charges_max = inst.charges_remaining = None
            inst.identified, inst.appearance = True, ""
    overlay = dataclasses.replace(
        data, items={**data.items, **items},
        enchantments={**data.enchantments, **enchantments})
    return shown, overlay


def identify(spec: CharacterSpec, instance_id: str, data: GameData | None = None) -> None:
    """Mark one unidentified instance (PC or retainer world) identified and
    drop its appearance.  With ``data``, an identified stackable then folds
    into a matching stack at the same location, as if it had arrived known."""
    for _, world in _worlds(spec):
        for inst in [*world.items, *world.magic_items]:
            if inst.instance_id == instance_id:
                if not is_unidentified(inst):
                    raise ValueError("This item is already identified.")
                inst.identified, inst.appearance = True, ""
                if data is not None and inst in world.items:
                    _fold_into_twin(world, inst, data)
                return
    raise ValueError("No such unidentified item.")


def _fold_into_twin(world: CharacterSpec, inst, data: GameData) -> None:
    from aose.engine.equip import is_stackable
    if (inst.equip is not None or not is_stackable(catalog_item(inst, data))
            or separate_stack(inst, data)):
        return
    want = stack_key(inst.model_copy(update={"identified": True, "appearance": ""}))
    twin = next((i for i in world.items if i is not inst
                 and stack_key(i) == want), None)
    if twin is None:
        return
    twin.count += inst.count
    world.items.remove(inst)
    for launcher in world.items:   # loaded ammo follows the merged stack
        if launcher.loaded_ammo_id == inst.instance_id:
            launcher.loaded_ammo_id = twin.instance_id


def unidentified_entries(spec: CharacterSpec, data: GameData) -> list[dict]:
    """Referee-facing list of every unidentified instance with its true name."""
    out = []
    for owner, world in _worlds(spec):
        for inst in [*world.items, *world.magic_items]:
            if not is_unidentified(inst):
                continue
            resolved = effective_item(inst, data) if isinstance(inst, ItemInstance) else None
            if resolved is not None:
                name = resolved.name
            elif getattr(inst, "enchantment_id", None):
                name = inst.enchantment_id
            else:
                catalog = catalog_item(inst, data)
                name = catalog.name if catalog is not None else inst.catalog_id
            out.append({"instance_id": inst.instance_id, "name": name,
                        "disguise": disguised_name(inst, data), "appearance": inst.appearance,
                        "count": getattr(inst, "count", 1), "location": inst.location.kind,
                        "owner": owner})
    return out


def export_spec(spec: CharacterSpec, data: GameData) -> CharacterSpec:
    """A copy safe to hand the player: unidentified enchanted gear becomes its
    plain base item; other unidentified magic becomes ``other_possessions``
    lines with the disguised name.  (Imported characters cannot join
    campaigns, so the hidden truth would be of no use there anyway.)"""
    out = spec.model_copy(deep=True)
    for _, world in _worlds(out):
        kept_items = []
        for inst in world.items:
            if not is_unidentified(inst):
                kept_items.append(inst)
            elif inst.enchantment_id:
                kept_items.append(inst.model_copy(update={
                    "enchantment_id": None, "identified": True, "appearance": "",
                    "charges_max": None, "charges_remaining": None, "extra_modifiers": []}))
            else:
                world.other_possessions.extend([disguised_name(inst, data)] * inst.count)
        world.items = kept_items
        kept_magic = []
        for inst in world.magic_items:
            if is_unidentified(inst):
                world.other_possessions.append(disguised_name(inst, data))
            else:
                kept_magic.append(inst)
        world.magic_items = kept_magic
    return out
