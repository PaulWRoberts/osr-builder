"""Every catalog lookup off an instance goes through aose.engine.items."""
from __future__ import annotations

import re
from pathlib import Path
from aose.paths import game_dir

# A catalog lookup off an instance must go through aose.engine.items:
# ``effective_item`` / ``catalog_item`` for the item itself, ``item_weight_cn``
# for its weight (the raw ``weight_cn`` misses ``weight_multiplier``, e.g.
# mithral) and ``instance_price_cp`` / ``unit_price_cp`` for its price (the raw
# ``cost_gp`` misses the material).  This regex only sees a direct
# ``items[x.catalog_id]`` / ``items.get(x.catalog_id)``; a lookup through a local
# variable (``cid = inst.catalog_id; data.items[cid]``) slips past it, so
# review those by hand.
PATTERN = re.compile(r"items(?:\.get\(|\[)\s*[\w.]+\.catalog_id")


def test_no_direct_catalog_lookups_outside_front_door():
    offenders = [f"{p}:{n}" for p in Path("aose").rglob("*.py")
                 if p.as_posix() != "aose/engine/items.py"
                 for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
                 if PATTERN.search(line)]
    assert offenders == []


ABIL = {a: 10 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")}


def test_sheet_survives_stale_enchanted_instances():
    """An enchanted instance whose enchantment is gone must not crash the sheet."""
    from aose.data.loader import GameData
    from aose.models import CharacterSpec, ClassEntry, ItemInstance, Retainer
    from aose.sheet.view import build_sheet

    data = GameData.load(game_dir("ose"))

    def stale(equip=None):
        return ItemInstance(instance_id="x" + (equip or "c"), catalog_id="sword",
                            enchantment_id="gone", equip=equip)

    def make(items):
        return CharacterSpec(name="A", abilities=ABIL, race_id="human",
                             classes=[ClassEntry(class_id="fighter")], alignment="law",
                             items=items)

    for items in ([stale()], [stale("main_hand")]):
        build_sheet(make(items), data)
    ret = Retainer(id="r1", loyalty=7, role="porter", spec=make([stale("main_hand"), stale("armor"), stale()]))
    spec = make([])
    spec.retainers.append(ret)
    build_sheet(spec, data)


def test_merge_sites_compare_stack_key():
    from aose.data.loader import GameData
    from aose.engine.storage import add_item
    from aose.models import CharacterSpec, ClassEntry, StorageLocation

    data = GameData.load(game_dir("ose"))
    spec = CharacterSpec(name="A", abilities={}, race_id="human",
                         classes=[ClassEntry(class_id="fighter")], alignment="law")
    carried = StorageLocation(kind="carried")
    add_item(spec, "torch", 3, carried, data)
    add_item(spec, "torch", 2, carried, data)
    assert [i.count for i in spec.items] == [5]
    add_item(spec, "torch", 1, carried, data, identified=False, appearance="odd")
    add_item(spec, "torch", 1, StorageLocation(kind="stashed"), data)
    assert sorted(i.count for i in spec.items) == [1, 1, 5]
