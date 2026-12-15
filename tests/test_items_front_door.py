
from aose.data.loader import GameData
from aose.engine import enchant
from aose.engine.items import catalog_item, effective_item, stack_key
from aose.models import ContainerInstance, ItemInstance
from aose.models import StorageLocation
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))


def test_effective_item_plain_is_catalog():
    inst = ItemInstance(instance_id="a", catalog_id="sword")
    assert effective_item(inst, DATA) is DATA.items["sword"]


def test_effective_item_enchanted_matches_old_resolve():
    inst = enchant.new_enchanted_instance("sword", "sword_plus_1", DATA)
    got = effective_item(inst, DATA)
    assert got.name == "Sword +1" and got.magic_bonus == 1 and got.base_weapon == "sword"
    assert got.magic


def test_effective_item_missing_catalog_is_none():
    assert effective_item(ItemInstance(instance_id="a", catalog_id="nope"), DATA) is None
    bad = ItemInstance(instance_id="b", catalog_id="sword", enchantment_id="nope")
    assert effective_item(bad, DATA) is None


def test_apply_enchantment_composes_on_passed_item_keeps_catalog_base():
    inst = enchant.new_enchanted_instance("sword", "sword_plus_1", DATA)
    base = DATA.items["sword"].model_copy(update={"id": "synthetic:x", "name": "Fine Sword"})
    got = enchant.apply_enchantment(base, inst, DATA)
    assert got.name == "Fine Sword +1"
    assert got.base_weapon == "sword"


def test_catalog_item_any_holder():
    c = ContainerInstance(instance_id="c", catalog_id="backpack")
    assert catalog_item(c, DATA).id == "backpack"
    assert catalog_item(ContainerInstance(instance_id="c", catalog_id="zzz"), DATA) is None


def test_stack_key_separates_enchantment_and_location():
    a = ItemInstance(instance_id="a", catalog_id="sword")
    b = ItemInstance(instance_id="b", catalog_id="sword")
    assert stack_key(a) == stack_key(b)
    assert stack_key(a) != stack_key(b.model_copy(update={"enchantment_id": "sword_plus_1"}))
    assert stack_key(a) != stack_key(
        b.model_copy(update={"location": StorageLocation(kind="stashed")}))
    assert stack_key(a) != stack_key(b.model_copy(update={"identified": False}))
