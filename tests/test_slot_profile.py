import pytest
from pydantic import ValidationError

from aose.data.loader import GameData, _validate_slot_rules
from aose.models.game import GameProfile, SlotRules
from aose.paths import game_dir
from tests.twin import TWIN_ID, twin_games


def test_ose_slot_rules_are_cc2():
    rules = GameData.load(game_dir("ose")).game.slot_encumbrance
    assert rules == SlotRules()
    assert rules.page == "CC2 p28-29"
    assert (rules.equipped_bands, rules.packed_bands, rules.movement) == (
        [3, 5, 7, 9], [10, 12, 14, 16], [120, 90, 60, 30])
    assert (rules.default, rules.two_handed, rules.shield) == (1, 2, 1)
    assert rules.armour == {"light": 1, "heavy": 2}
    assert (rules.bundle_size, rules.coins_per_slot, rules.jewellery) == (3, 100, 0)
    assert rules.category_slots == {"ammunition": 0, "magic_rings": 0}
    assert rules.carrier_cn_per_slot == 100 and rules.held_containers_fill_hand is False


def test_ose_slot_terms():
    terms = GameProfile().terms
    assert (terms.equipped, terms.packed, terms.slot, terms.slots) == ("Equipped", "Packed", "item", "items")
    assert GameProfile().payload()["terms"]["packed"] == "Packed"


@pytest.mark.parametrize("update, message", [
    ({"equipped_bands": [3, 3, 7, 9]}, "strictly increasing"),
    ({"packed_bands": [10, 12, 14]}, "same length"),
    ({"movement": [120, 90, 90, 30]}, "strictly decreasing"),
    ({"coins_per_slot": 0}, "greater than 0"),
    ({"armour": {"huge": 4}}, "huge"),
])
def test_slot_rules_reject_bad_tables(update, message):
    with pytest.raises(ValidationError, match=message):
        SlotRules(**update)


def test_loader_needs_a_slot_cost_for_every_armour_class():
    data = GameData.load(game_dir("ose"))
    with pytest.raises(ValueError, match="armour weight class 'heavy' has no slot cost"):
        _validate_slot_rules(data.items, data.materials, SlotRules(armour={"light": 1}))


def test_loader_rejects_an_unknown_slot_category():
    data = GameData.load(game_dir("ose"))
    with pytest.raises(ValueError, match="unknown item category 'ammo'"):
        _validate_slot_rules(data.items, data.materials, SlotRules(category_slots={"ammo": 0}))


def test_a_pack_without_the_block_loads(tmp_path):
    assert GameData.load(tmp_path).game.slot_encumbrance == SlotRules()


def test_dw_twin_slot_table():
    twin = twin_games(dw_slots=True).get(TWIN_ID)
    rules = twin.game.slot_encumbrance
    assert rules.equipped_bands == [3, 5, 7, 10] and rules.bundle_size is None
    assert rules.armour == {"light": 1, "medium": 2, "heavy": 3}
    assert rules.held_containers_fill_hand is True
    assert (twin.game.terms.packed, twin.game.terms.slots) == ("Stowed", "slots")
    assert twin.items["backpack"].slot_capacity == 10 and twin.items["sack_large"].slot_capacity == 10
    assert twin.items["banded_mail"].weight_class == "medium"
    assert twin_games().get(TWIN_ID).game.slot_encumbrance == SlotRules()   # opt-in only
    assert twin_games(dw_slots=True).get("ose").items["backpack"].slot_capacity is None
