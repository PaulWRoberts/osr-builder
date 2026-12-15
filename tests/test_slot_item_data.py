"""Slot data on items (CC2 pp28-29) and the armour weight class."""
from dataclasses import replace

import pytest
from pydantic import ValidationError

from aose.data.loader import GameData
from aose.engine.encumbrance import armor_movement_class, effective_movement
from aose.models import AdventuringGear, CharacterSpec, ClassEntry, Container, ItemInstance, RuleSet
from aose.paths import game_dir

STAVES = ["staff_commanding", "staff_dispelling", "staff_healing", "staff_power",
          "staff_snakes", "staff_striking", "staff_swarming_insects", "staff_of_the_healer",
          "staff_withering", "staff_wizardry", "staff_of_the_woodlands",
          "staff_demonic_power", "staff_hellfire", "staff_rot"]


@pytest.fixture(scope="module")
def data():
    return GameData.load(game_dir("ose"))


def test_cc2_exceptions_are_in_the_data(data):
    i = data.items
    assert i["garlic"].tiny and i["holy_symbol"].tiny
    assert i["holy_symbol_gold"].tiny and i["holy_symbol_wooden"].tiny
    assert i["sprig_of_mistletoe"].tiny
    assert i["ladder_10ft"].slots == 2 and i["barrel"].slots == i["tent"].slots == 3
    assert i["pole_10ft"].slots == 2 and i["stakes_and_mallet"].slots == 2
    assert i["iron_spike"].slot_bundle == 12
    assert (i["candles"].slot_bundle, i["chalk"].slot_bundle, i["paper"].slot_bundle) == (10, 10, 2)
    assert all(i[s].slots == 2 for s in STAVES)
    assert i["backpack"].stow_priority == 1 and not i["backpack"].held
    assert i["sack_small"].held and i["sack_large"].held
    assert i["sack_small"].stow_priority == i["sack_large"].stow_priority == 2
    assert i["belt_pouch"].stow_priority is None and i["chest_wooden_large"].stow_priority is None
    assert all(c.slot_capacity is None for c in i.values() if isinstance(c, Container))


# Call 27 (Ruling A48): CC2 p28 calls necklaces and rings tiny, so small worn
# magic pieces, magic gems and ioun stones are tiny like magic rings (Call 5).
TINY_MAGIC = [
    "amulet_of_protection_against_possession", "amulet_of_protection_against_scrying",
    "necklace_demons", "necklace_of_adaptation", "necklace_of_fireballs",
    "necklace_of_strangulation", "medallion_of_esp_30", "medallion_of_esp_90",
    "medallion_of_thought_projection", "periapt_of_foul_rotting", "periapt_of_health",
    "periapt_of_proof_against_poison", "periapt_of_wound_closure", "scarab_of_chaos",
    "scarab_of_protection", "scarab_of_rage", "torc_demonic_speech",
    "brooch_of_shielding", "scarab_of_death",
    "demon_talisman_lesser", "demon_talisman_greater", "demon_talisman_demon_lord",
    "gem_of_brightness", "gem_of_monster_attraction", "gem_of_pristine_faceting",
    "gem_of_seeing", "pearl_of_power", "pearl_of_wisdom", "ioun_stones",
]


def test_small_worn_magic_pieces_and_magic_gems_are_tiny(data):
    from aose.engine.slots import unit_slots
    rules = data.game.slot_encumbrance
    assert all(data.items[i].tiny and unit_slots(data.items[i], rules) == 0 for i in TINY_MAGIC)
    # not small worn pieces: a loop and handle, a stone, a robe, a helm
    for item_id in ("talisman_of_the_sphere", "luckstone", "robe_of_eyes", "helm_of_telepathy"):
        assert unit_slots(data.items[item_id], rules) == 1


def test_weight_class(data):
    assert data.items["leather_armor"].weight_class == "light"
    assert data.items["chain_mail"].weight_class == "heavy"
    assert data.items["plate_mail"].weight_class == "heavy"
    assert data.items["shield"].weight_class is None
    medium = data.items["banded_mail"].model_copy(update={"movement_impact": "medium"})
    assert medium.weight_class == "medium"


def test_basic_encumbrance_treats_medium_as_heavy(data):
    medium = data.items["banded_mail"].model_copy(update={"movement_impact": "medium"})
    d = replace(data, items={**data.items, "banded_mail": medium})
    spec = CharacterSpec(
        name="M", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral", ruleset=RuleSet(encumbrance="basic"),
        items=[ItemInstance(instance_id="a", catalog_id="banded_mail", equip="armor")])
    assert armor_movement_class(spec, d) == "metal"
    assert effective_movement(spec, d) == 60


def test_tiny_items_take_no_explicit_slots():
    with pytest.raises(ValidationError, match="tiny"):
        AdventuringGear(item_type="gear", id="x", name="X", category="adventuring_gear",
                        cost_gp=1, tiny=True, slots=1)
