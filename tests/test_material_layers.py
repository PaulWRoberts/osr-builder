"""Material + condition layers of the item front door (CC5 p16-17)."""

import pytest

from aose.data.loader import GameData
from aose.engine.identify import disguise
from aose.engine.items import effective_item, stack_key
from aose.engine.proficiency import base_armor_id, base_weapon_id
from aose.models import CharacterSpec, ClassEntry, ItemInstance
from aose.paths import game_dir


@pytest.fixture(scope="module")
def game_data():
    return GameData.load(game_dir("ose"))


def test_silver_dagger_counts_as_dagger(game_data):
    w = effective_item(ItemInstance(instance_id="a", catalog_id="dagger", material_id="silver"), game_data)
    assert w.name == "Silver Dagger" and base_weapon_id(w) == "dagger" and w.notes


def test_mithral_chain_is_light_and_half_weight(game_data):
    a = effective_item(ItemInstance(instance_id="a", catalog_id="chain_mail", material_id="mithral"), game_data)
    assert a.movement_impact == "leather" and a.weight_multiplier == 0.5
    assert a.name == "Mithral Chain Mail" and base_armor_id(a) == "chain_mail"
    assert a.material_id == "mithral"


def test_adamantine_plate_ac_and_shield(game_data):
    plate = effective_item(ItemInstance(instance_id="a", catalog_id="plate_mail", material_id="adamantine"), game_data)
    shield = effective_item(ItemInstance(instance_id="b", catalog_id="shield", material_id="adamantine"), game_data)
    assert plate.ac_descending == 2 and shield.ac_bonus == 2


def test_adamantine_weapon_attack_and_note(game_data):
    w = effective_item(ItemInstance(instance_id="a", catalog_id="sword", material_id="adamantine"), game_data)
    assert w.attack_adjust == 1 and w.damage_adjust == 0 and not w.magic and w.notes


def test_bone_sword_damage(game_data):
    w = effective_item(ItemInstance(instance_id="a", catalog_id="sword", material_id="bone"), game_data)
    assert w.damage_adjust == -1 and w.name == "Bone Sword"


def test_material_ammunition_is_single_unit(game_data):
    a = effective_item(ItemInstance(instance_id="a", catalog_id="arrow", material_id="silver"), game_data)
    assert a.name == "Silver Arrow" and a.bundle_count == 1 and a.notes
    assert a.material_id == "silver"
    adam = effective_item(ItemInstance(instance_id="b", catalog_id="arrow", material_id="adamantine"), game_data)
    assert adam.attack_adjust == 1


def test_plain_and_unknown_material_are_untouched(game_data):
    plain = ItemInstance(instance_id="a", catalog_id="sword")
    assert effective_item(plain, game_data) is game_data.items["sword"]
    unknown = ItemInstance(instance_id="a", catalog_id="sword", material_id="unobtainium")
    assert effective_item(unknown, game_data) is game_data.items["sword"]


def test_enchanted_mithral_chain_half_not_quarter(game_data):
    a = effective_item(ItemInstance(instance_id="a", catalog_id="chain_mail", material_id="mithral",
                                    enchantment_id="armour_plus_1"), game_data)
    assert a.weight_multiplier == 0.5 and a.movement_impact == "leather"
    assert a.name == "Mithral Chain Mail +1" and a.magic_bonus == 1
    assert a.material_id == "mithral" and base_armor_id(a) == "chain_mail"


def test_enchanted_plain_armour_still_half_weight(game_data):
    a = effective_item(ItemInstance(instance_id="a", catalog_id="chain_mail",
                                    enchantment_id="armour_plus_1"), game_data)
    assert a.weight_multiplier == 0.5


def test_enchanted_adamantine_plate_keeps_material_ac(game_data):
    a = effective_item(ItemInstance(instance_id="a", catalog_id="plate_mail", material_id="adamantine",
                                    enchantment_id="armour_plus_1"), game_data)
    assert a.ac_descending == 2 and a.magic_bonus == 1


def test_enchanted_full_plate_keeps_tailoring(game_data):
    a = effective_item(ItemInstance(instance_id="a", catalog_id="full_plate",
                                    enchantment_id="armour_plus_1"), game_data)
    assert a.tailorable and a.untailored_ac_descending == 3 and a.ac_descending == 2


def test_bronze_sword_bent_and_broken(game_data):
    bent = effective_item(ItemInstance(instance_id="a", catalog_id="sword", material_id="bronze", condition="bent"), game_data)
    assert (bent.attack_adjust, bent.damage_adjust, bent.name) == (-1, -1, "Bronze Sword (bent)")
    broken = effective_item(ItemInstance(instance_id="a", catalog_id="sword", material_id="bronze", condition="broken"), game_data)
    assert broken.attack_adjust == -1 and broken.halve_damage
    assert broken.name == "Bronze Sword (broken)"


def test_destroyed_weapon_marked(game_data):
    w = effective_item(ItemInstance(instance_id="a", catalog_id="sword", material_id="stone",
                                    condition="destroyed"), game_data)
    assert w.condition == "destroyed" and w.name == "Stone Sword (destroyed)"
    assert w.attack_adjust == 0 and not w.halve_damage


def test_condition_suffix_after_enchantment(game_data):
    w = effective_item(ItemInstance(instance_id="a", catalog_id="sword", material_id="bronze",
                                    condition="bent", enchantment_id="sword_plus_1"), game_data)
    assert w.name == "Bronze Sword +1 (bent)"
    assert (w.attack_adjust, w.damage_adjust, w.magic_bonus) == (-1, -1, 1)
    assert w.condition == "bent" and w.material_id == "bronze"


def test_enchanted_material_name(game_data):
    w = effective_item(ItemInstance(instance_id="a", catalog_id="sword", material_id="silver",
                                    enchantment_id="sword_plus_1"), game_data)
    assert w.name == "Silver Sword +1" and base_weapon_id(w) == "sword"
    assert w.notes and w.material_id == "silver" and w.magic_bonus == 1


def test_enchanted_adamantine_sword_carries_attack_adjust(game_data):
    w = effective_item(ItemInstance(instance_id="a", catalog_id="sword", material_id="adamantine",
                                    enchantment_id="sword_plus_1"), game_data)
    assert w.attack_adjust == 1 and w.magic_bonus == 1 and w.weight_multiplier == 1.0


def test_enchanted_mithral_sword_half_weight(game_data):
    w = effective_item(ItemInstance(instance_id="a", catalog_id="sword", material_id="mithral",
                                    enchantment_id="sword_plus_1"), game_data)
    assert w.weight_multiplier == 0.5


def test_enchanted_material_ammunition_name(game_data):
    a = effective_item(ItemInstance(instance_id="a", catalog_id="arrow", material_id="silver",
                                    enchantment_id="arrows_plus_1"), game_data)
    assert a.name == "Silver Arrow +1" and a.material_id == "silver" and a.notes
    assert a.bundle_count == 1


def test_unidentified_enchanted_silver_sword_shows_material(game_data):
    spec = CharacterSpec(
        name="Ada", race_id="human", alignment="neutral",
        abilities={"STR": 12, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        classes=[ClassEntry(class_id="fighter", hp_rolls=[8])],
        items=[ItemInstance(instance_id="sw1", catalog_id="sword", material_id="silver",
                            enchantment_id="sword_plus_1", identified=False)])
    shown, overlay = disguise(spec, game_data)
    assert effective_item(shown.items[0], overlay).name == "Unidentified Silver Sword"


def test_stack_key_separates_material():
    plain = ItemInstance(instance_id="a", catalog_id="arrow", count=20)
    silver = ItemInstance(instance_id="b", catalog_id="arrow", material_id="silver")
    assert stack_key(plain) != stack_key(silver)
    assert stack_key(silver) == stack_key(silver.model_copy(update={"instance_id": "c"}))


def test_stack_key_separates_condition():
    intact = ItemInstance(instance_id="a", catalog_id="sword", material_id="bronze")
    bent = intact.model_copy(update={"condition": "bent"})
    assert stack_key(intact) != stack_key(bent)
    assert stack_key(intact)[-1] == ("carried", None)


def _unid_sword(**kw):
    return ItemInstance(instance_id="sw1", catalog_id="sword", enchantment_id="sword_plus_1",
                        identified=False, **kw)


def test_disguised_name_shows_material_and_condition(game_data):
    from aose.engine.identify import disguised_name
    assert disguised_name(_unid_sword(material_id="silver"), game_data) == "Unidentified Silver Sword"
    assert disguised_name(_unid_sword(), game_data) == "Unidentified Sword"
    assert disguised_name(_unid_sword(material_id="bronze", condition="bent"), game_data) == \
        "Unidentified Bronze Sword (bent)"


def test_party_stash_row_shows_material_when_unidentified(game_data):
    from aose.engine import party_stash
    from aose.models import PartyStash
    stash = PartyStash(items=[_unid_sword(material_id="silver")])
    row = party_stash.listing(stash, game_data)[0]
    assert row["unidentified"] and row["name"] == "Unidentified Silver Sword"
    revealed = party_stash.listing(stash, game_data, reveal=True)[0]
    assert revealed["name"] == "Silver Sword +1"
    assert revealed["disguise"] == "Unidentified Silver Sword"
