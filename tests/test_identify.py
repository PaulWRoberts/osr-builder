"""Unidentified magic items: flag, disguise engine, stack keys, export."""

import pytest

from aose.data.loader import GameData
from aose.models import CharacterSpec, ClassEntry
from aose.models.character import ItemInstance, MagicItemInstance, Retainer
from aose.models.storage import StorageLocation
from aose.paths import game_dir

CARRIED = StorageLocation(kind="carried")
STASHED = StorageLocation(kind="stashed")


@pytest.fixture(scope="module")
def data():
    return GameData.load(game_dir("ose"))


def make_spec(**kw):
    return CharacterSpec(
        name="Ada", race_id="human", alignment="neutral",
        abilities={"STR": 12, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        classes=[ClassEntry(class_id="fighter", hp_rolls=[8])], **kw)


def ring(identified=False, appearance="", equipped=False):
    return MagicItemInstance(instance_id="ring1", catalog_id="ring_protection_plus_1",
                             identified=identified, appearance=appearance, equipped=equipped)


def wand(identified=False):
    return MagicItemInstance(instance_id="wand1", catalog_id="wand_cold", identified=identified,
                             charges_max=10, charges_remaining=10)


def sword(identified=False, ench="sword_plus_1"):
    return ItemInstance(instance_id="sw1", catalog_id="sword", enchantment_id=ench,
                        identified=identified)


def test_defaults_identified():
    inst = ItemInstance(instance_id="a", catalog_id="sword")
    assert inst.identified is True and inst.appearance == ""
    assert MagicItemInstance(instance_id="b", catalog_id="wand_cold").identified is True


def test_disguised_names(data):
    from aose.engine.identify import disguised_name
    assert disguised_name(ring(), data) == "Unidentified ring"
    assert disguised_name(wand(), data) == "Unidentified wand"
    potion = ItemInstance(instance_id="p", catalog_id="potion_clairaudience", identified=False)
    assert disguised_name(potion, data) == "Unidentified potion"
    assert disguised_name(sword(), data) == "Unidentified Sword"
    assert disguised_name(ring(appearance="a tarnished silver amulet"), data) == \
        "a tarnished silver amulet (unidentified)"


def test_disguise_hides_and_keeps_modifiers(data):
    from aose.engine.identify import disguise
    spec = make_spec(magic_items=[ring(equipped=True), wand()])
    shown, overlay = disguise(spec, data)
    r = next(m for m in shown.magic_items if m.instance_id == "ring1")
    assert r.catalog_id == "unid:ring1"
    item = overlay.items["unid:ring1"]
    assert item.name == "Unidentified ring"
    assert item.description == "An unidentified magic item. Ask your referee to identify it."
    assert item.modifiers == data.items["ring_protection_plus_1"].modifiers
    assert item.max_charges is None
    w = next(m for m in shown.magic_items if m.instance_id == "wand1")
    assert w.charges_max is None and w.charges_remaining is None
    assert "Cold" not in overlay.items[w.catalog_id].name
    # the original spec is untouched
    assert spec.magic_items[0].catalog_id == "ring_protection_plus_1"


def test_disguise_enchanted_keeps_bonus(data):
    from aose.engine.identify import disguise
    spec = make_spec(items=[sword(ench="sword_plus_1_vs_undead")])
    shown, overlay = disguise(spec, data)
    inst = shown.items[0]
    assert inst.catalog_id == "sword"
    ench = overlay.enchantments[inst.enchantment_id]
    real = data.enchantments["sword_plus_1_vs_undead"]
    assert inst.enchantment_id == "unid:sw1"
    assert ench.magic_bonus == real.magic_bonus
    assert ench.conditional_bonus == real.conditional_bonus
    assert ench.name_template == "Unidentified {base}"


def test_disguise_noop_returns_same_data(data):
    from aose.engine.identify import disguise
    spec = make_spec(magic_items=[ring(identified=True)])
    shown, overlay = disguise(spec, data)
    assert overlay is data
    assert shown.magic_items[0].catalog_id == "ring_protection_plus_1"


def test_disguise_reaches_retainers(data):
    from aose.engine.identify import disguise
    npc = make_spec(magic_items=[ring()])
    spec = make_spec(retainers=[Retainer(id="r1", spec=npc, loyalty=7)])
    shown, overlay = disguise(spec, data)
    assert shown.retainers[0].spec.magic_items[0].catalog_id == "unid:ring1"


def test_identify_flips_flag_and_in_retainer(data):
    from aose.engine.identify import identify
    npc = make_spec(items=[sword()])
    spec = make_spec(magic_items=[ring()], retainers=[Retainer(id="r1", spec=npc, loyalty=7)])
    identify(spec, "ring1")
    assert spec.magic_items[0].identified is True
    identify(spec, "sw1")
    assert spec.retainers[0].spec.items[0].identified is True
    with pytest.raises(ValueError):
        identify(spec, "ring1")
    with pytest.raises(ValueError):
        identify(spec, "nope")


def test_unidentified_stacks_do_not_merge(data):
    from aose.engine import storage
    spec = make_spec()
    storage.add_item(spec, "potion_clairaudience", 2, CARRIED, data, identified=False)
    storage.add_item(spec, "potion_clairaudience", 1, CARRIED, data)
    storage.add_item(spec, "potion_clairaudience", 1, CARRIED, data, identified=False)
    assert sorted((i.identified, i.count) for i in spec.items) == [(False, 3), (True, 1)]
    unid = next(i for i in spec.items if not i.identified)
    ident = next(i for i in spec.items if i.identified)
    storage.move_item(spec, unid.instance_id, STASHED, count=1, data=data)
    storage.move_item(spec, ident.instance_id, STASHED, data=data)
    stashed = [i for i in spec.items if i.location == STASHED]
    assert sorted((i.identified, i.count) for i in stashed) == [(False, 1), (True, 1)]


def test_charge_use_refused_when_unidentified(data):
    from aose.engine.inventory_actions import InventoryActionError, use_charge_thing, reset_charges_thing
    spec = make_spec(magic_items=[wand()])
    with pytest.raises(InventoryActionError):
        use_charge_thing(spec, "magic", "wand1")
    with pytest.raises(InventoryActionError):
        reset_charges_thing(spec, "magic", "wand1")
    assert spec.magic_items[0].charges_remaining == 10


def test_export_spec(data):
    from aose.engine.identify import export_spec
    plain = ItemInstance(instance_id="d", catalog_id="dagger")
    potion = ItemInstance(instance_id="p", catalog_id="potion_clairaudience", count=2, identified=False)
    spec = make_spec(items=[sword(), plain, potion], magic_items=[ring(), ring(identified=True).model_copy(
        update={"instance_id": "ring2"})])
    out = export_spec(spec, data)
    s = next(i for i in out.items if i.instance_id == "sw1")
    assert s.catalog_id == "sword" and s.enchantment_id is None and s.identified is True
    assert [m.instance_id for m in out.magic_items] == ["ring2"]
    assert all(i.instance_id != "p" for i in out.items)
    assert out.other_possessions.count("Unidentified ring") == 1
    assert out.other_possessions.count("Unidentified potion") == 2
    assert "sword_plus_1" not in out.model_dump_json()
    assert spec.magic_items[0].catalog_id == "ring_protection_plus_1"


def test_catalog_scrolls_are_unidentified_scrolls(data):
    from aose.engine.identify import disguised_name
    scroll = ItemInstance(instance_id="s", catalog_id="scroll_of_protection_from_undead", identified=False)
    assert disguised_name(scroll, data) == "Unidentified scroll"


def test_identify_clears_appearance_and_merges_into_twin_stack(data):
    from aose.engine.identify import identify
    twin = ItemInstance(instance_id="known", catalog_id="potion_clairaudience", count=1)
    away = ItemInstance(instance_id="away", catalog_id="potion_clairaudience", count=4, location=STASHED)
    unid = ItemInstance(instance_id="unid", catalog_id="potion_clairaudience", count=2,
                        identified=False, appearance="a fizzing vial")
    spec = make_spec(items=[twin, away, unid], magic_items=[ring(appearance="a plain iron band")])
    identify(spec, "unid", data)
    assert [(i.instance_id, i.count, i.location.kind) for i in spec.items] == \
        [("known", 3, "carried"), ("away", 4, "stashed")]
    identify(spec, "ring1")
    assert spec.magic_items[0].identified and spec.magic_items[0].appearance == ""


def test_identify_without_twin_keeps_the_stack(data):
    from aose.engine.identify import identify
    unid = ItemInstance(instance_id="unid", catalog_id="potion_clairaudience", count=2,
                        identified=False, appearance="a fizzing vial")
    spec = make_spec(items=[unid])
    identify(spec, "unid", data)
    assert [(i.instance_id, i.count, i.identified, i.appearance) for i in spec.items] == \
        [("unid", 2, True, "")]


def test_identified_equippables_never_merge(data):
    from aose.engine.identify import identify
    known = ItemInstance(instance_id="a", catalog_id="sword", enchantment_id="sword_plus_1")
    spec = make_spec(items=[known, sword()])
    identify(spec, "sw1", data)
    assert [(i.instance_id, i.count) for i in spec.items] == [("a", 1), ("sw1", 1)]
