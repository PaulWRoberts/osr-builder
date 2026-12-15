"""Single front door for per-item actions across the three inventory
substrates, composing the existing engines by ``category``.  Mirrors
``storage.move_thing``: differences between substrates live here as dispatch,
never as duplicated routes/templates.

  category == "item"      → plain ItemInstance   (spec.items, slot equip)
  category == "enchanted" → enchanted ItemInstance (spec.items, slot equip)
  category == "magic"     → MagicItemInstance    (spec.magic_items, toggle equip)

``owner`` selects the world the action runs in.  None / a "carried"/"stashed"
location means the PC itself; a ``retainer`` location runs against that
retainer's nested spec.  (Animal/vehicle "owners" never *equip* regular items —
that path is barding, handled by companions_engine — so they are not accepted
here.)
"""
from __future__ import annotations

import re

from aose.engine.items import catalog_item, effective_item
from aose.data.loader import GameData
from aose.engine import equip as _equip_eng
from aose.engine import enchant as _enchant
from aose.engine import magic as _magic
from aose.engine import shop as _shop
from aose.models import CoinStack
from aose.models.storage import StorageLocation as _SL

ITEM_CATEGORIES = ("item", "enchanted")        # both are ItemInstance
ALL_CATEGORIES = ("item", "enchanted", "magic")


class InventoryActionError(ValueError):
    """Unknown category or illegal action (routes map to HTTP 400)."""


def _owning_spec(spec, owner):
    """The spec an action runs against: the PC, or a retainer's nested spec."""
    if owner is not None and getattr(owner, "kind", None) == "retainer":
        ret = next((r for r in spec.retainers if r.id == owner.id), None)
        if ret is None:
            raise InventoryActionError(f"no retainer {owner.id!r}")
        return ret.spec
    return spec


def _carried_gp(spec) -> int:
    return next((s.count for s in spec.coins
                 if s.denom == "gp" and s.location.kind == "carried"), 0)


def _set_carried_gp(spec, amount: int) -> None:
    carried = _SL(kind="carried")
    spec.coins = [s for s in spec.coins
                  if not (s.denom == "gp" and s.location == carried)]
    if amount > 0:
        spec.coins.append(CoinStack(denom="gp", count=amount))


def equip_thing(spec, category, instance_id, *, data: GameData, owner=None,
                slot=None, two_weapon=False, eligible=False,
                gargantua_1h_2h=False, allowed_weapons=None,
                allowed_armor="all", allow_shields=True) -> None:
    target = _owning_spec(spec, owner)
    try:
        if category in ITEM_CATEGORIES:
            _equip_eng.equip(
                target, instance_id, data=data, slot=slot,
                two_weapon=two_weapon, eligible=eligible,
                gargantua_1h_2h=gargantua_1h_2h, allowed_weapons=allowed_weapons,
                allowed_armor=allowed_armor, allow_shields=allow_shields)
        elif category == "magic":
            target.magic_items = _magic.equip_magic(target.magic_items, instance_id, data)
        else:
            raise InventoryActionError(f"unknown category {category!r}")
    except ValueError as error:
        raise _disguise_error(error, target, instance_id, data) from None


def _disguise_error(error, target, instance_id, data):
    """Equip errors name the item; for an unidentified one, name its disguise."""
    from aose.engine import identify as _identify
    inst = next((i for i in [*target.items, *target.magic_items]
                 if i.instance_id == instance_id), None)
    if inst is None or not _identify.is_unidentified(inst):
        return error
    if getattr(inst, "enchantment_id", None):   # the base item is no secret
        resolved = effective_item(inst, data)
        secrets = [inst.enchantment_id, getattr(resolved, "name", "")]
    else:
        secrets = [inst.catalog_id, getattr(catalog_item(inst, data), "name", "")]
    secrets = sorted(filter(None, secrets), key=len, reverse=True)
    if not secrets:
        return error
    pattern = "|".join(re.escape(secret) for secret in secrets)
    return type(error)(re.sub(pattern, _identify.disguised_name(inst, data), str(error)))


def unequip_thing(spec, category, instance_id, *, owner=None) -> None:
    target = _owning_spec(spec, owner)
    if category in ITEM_CATEGORIES:
        _equip_eng.unequip(target, instance_id)
    elif category == "magic":
        target.magic_items = _magic.unequip_magic(target.magic_items, instance_id)
    else:
        raise InventoryActionError(f"unknown category {category!r}")


def sell_thing(spec, category, instance_id, mode: str, data: GameData,
               *, owner=None, count: int | None = None) -> None:
    target = _owning_spec(spec, owner)
    if category == "item":
        _shop.sell_instance(target, instance_id, mode, data, count=count)
    elif category == "enchanted":
        # Enchanted items have no resale price; every mode is a drop.
        target.items = _enchant.remove(target.items, instance_id)
    elif category == "magic":
        gold = _carried_gp(target)
        target.magic_items, new_gold = _magic.remove_magic(
            target.magic_items, gold, instance_id, mode, data)
        _set_carried_gp(target, new_gold)
    else:
        raise InventoryActionError(f"unknown category {category!r}")


def _refuse_unidentified(target, category, instance_id) -> None:
    """Charges are an action the item grants: hidden until identified."""
    pool = target.items if category == "enchanted" else target.magic_items
    inst = next((i for i in pool if i.instance_id == instance_id), None)
    if inst is not None and not inst.identified:
        raise InventoryActionError("This item has not been identified.")


def use_charge_thing(spec, category, instance_id, *, owner=None) -> None:
    target = _owning_spec(spec, owner)
    _refuse_unidentified(target, category, instance_id)
    if category == "enchanted":
        target.items = _enchant.use_charge(target.items, instance_id)
    elif category == "magic":
        target.magic_items = _magic.use_charge(target.magic_items, instance_id)
    else:
        raise InventoryActionError(f"{category!r} has no charges")


def reset_charges_thing(spec, category, instance_id, *, owner=None) -> None:
    target = _owning_spec(spec, owner)
    _refuse_unidentified(target, category, instance_id)
    if category == "enchanted":
        target.items = _enchant.reset_charges(target.items, instance_id)
    elif category == "magic":
        target.magic_items = _magic.reset_charges(target.magic_items, instance_id)
    else:
        raise InventoryActionError(f"{category!r} has no charges")


def set_note_thing(spec, category, instance_id, note: str, *, owner=None) -> None:
    target = _owning_spec(spec, owner)
    if category == "enchanted":
        target.items = _enchant.set_note(target.items, instance_id, note)
    elif category == "magic":
        target.magic_items = _magic.set_magic_note(target.magic_items, instance_id, note)
    else:
        raise InventoryActionError(f"{category!r} has no note")
