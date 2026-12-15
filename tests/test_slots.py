import pytest

from aose.engine.slots import SlotLoad, carried_load, stack_slots, unit_slots
from aose.models import CoinStack, MagicItemInstance, SpellSource
from aose.models.storage import StorageLocation
from tests.slot_helpers import CARRIED, dw, hero, inside, item, morgan, ose, pack

CC2_GEAR = [  # CC2 p29, each as bought: (id, units, items)
    ("backpack", 1, 1), ("crowbar", 1, 1), ("garlic", 1, 0), ("grappling_hook", 1, 1),
    ("hammer_small", 1, 1), ("holy_symbol", 1, 0), ("holy_water_vial", 1, 1),
    ("iron_spike", 12, 1), ("lantern", 1, 1), ("mirror_small", 1, 1), ("flask_of_oil", 1, 1),
    ("pole_10ft", 1, 2), ("iron_rations", 7, 3), ("standard_rations", 7, 3), ("rope_50ft", 1, 1),
    ("sack_large", 1, 1), ("sack_small", 1, 1), ("stakes_and_mallet", 1, 2),
    ("thieves_tools", 1, 1), ("tinder_box", 1, 1), ("torch", 6, 2), ("waterskin", 1, 1),
    ("wine_pint", 2, 1), ("wolfsbane", 1, 1),
]


@pytest.mark.parametrize("item_id, count, expected", CC2_GEAR)
def test_cc2_gear_table(item_id, count, expected):
    data = ose()
    assert stack_slots(data.items[item_id], count, data.game.slot_encumbrance) == expected


@pytest.mark.parametrize("item_id, on_ose, on_dw", [
    ("sword", 1, 1), ("two_handed_sword", 2, 2), ("short_bow", 2, 2), ("arrow", 0, 0),
    ("shield", 1, 1), ("leather_armor", 1, 1), ("chain_mail", 2, 3), ("plate_mail", 2, 3),
    ("staff_healing", 2, 2), ("potion_healing", 1, 1), ("ring_protection_plus_1", 0, 0),
])
def test_unit_slots_on_both_packs(item_id, on_ose, on_dw):
    for data, expected in ((ose(), on_ose), (dw(), on_dw)):
        assert unit_slots(data.items[item_id], data.game.slot_encumbrance) == expected


def test_dw_bundles_count_as_bought_and_medium_armour_is_2():
    data, rules = dw(), dw().game.slot_encumbrance
    assert stack_slots(data.items["iron_rations"], 7, rules) == 1
    assert stack_slots(data.items["torch"], 6, rules) == 1
    assert unit_slots(data.items["banded_mail"], rules) == 2


def test_mithral_mail_is_light():
    data = ose()
    spec = hero(data, items=[item("chain_mail", equip="armor", material_id="mithral")])
    assert carried_load(spec, data).equipped == 1


@pytest.mark.parametrize("which, equipped", [("ose", 6), ("dw", 7)])
def test_morgan(which, equipped):          # CC2 p29; DW-like heavy armour is 3
    data = ose() if which == "ose" else dw()
    assert carried_load(morgan(data), data) == SlotLoad(
        equipped=equipped, packed=4, containers={"morgan-pack": 4})


def test_partial_and_split_bundles():      # Review Focus 3
    data, rules = ose(), ose().game.slot_encumbrance
    assert [stack_slots(data.items["torch"], n, rules) for n in (1, 3, 4, 6)] == [1, 1, 2, 2]
    spec = hero(data, containers=[pack("backpack", "bp"), pack("sack_small", "sk")],
                items=[item("iron_rations", 3, at=inside("bp")), item("iron_rations", 4, at=inside("sk"))])
    assert carried_load(spec, data) == SlotLoad(equipped=0, packed=3, containers={"bp": 1, "sk": 2})


def test_treasure():
    data = ose()
    spec = hero(data, coins=250, gems=30, jewellery=2, containers=[pack("backpack", "bp")])
    spec.coins.append(CoinStack(denom="sp", count=100, location=inside("bp")))
    load = carried_load(spec, data)
    assert (load.equipped, load.packed) == (3, 1)   # 280 coins and gems pooled; jewellery 0


def test_containers_in_use_cost_nothing_and_loose_ones_cost_one():
    data = ose()
    spec = hero(data, items=[item("sack_small")], containers=[pack("backpack", "bp")])
    assert (carried_load(spec, data).equipped, carried_load(spec, data).packed) == (1, 0)


def test_only_carried_things_count():
    data, stash = ose(), StorageLocation(kind="stashed")
    spec = hero(data, items=[item("crowbar", at=stash), item("lantern"), item("rope_50ft", at=inside("st"))],
                containers=[pack("backpack", "st", at=stash)])
    assert carried_load(spec, data) == SlotLoad(equipped=1, packed=0, containers={})


def test_magic_items_and_spell_sources():
    data = ose()
    spec = hero(data, items=[item("staff_healing")], magic=[
        MagicItemInstance(instance_id="r", catalog_id="ring_protection_plus_1", equipped=True),
        MagicItemInstance(instance_id="w", catalog_id="rod_absorption")])
    spec.spell_sources.append(SpellSource(instance_id="sb", kind="spellbook", caster_type="arcane"))
    assert carried_load(spec, data).equipped == 2 + 0 + 1 + 1


def test_bag_of_holding_scales_its_contents():      # Call 25
    data = ose()
    spec = hero(data, containers=[pack("bag_of_holding", "boh")],
                items=[item("crowbar", 16, at=inside("boh"))])
    assert carried_load(spec, data).packed == 1
