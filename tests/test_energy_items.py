"""Energy weapons: built-in bonus, set-to-stun text, no enchantments or
materials (spec §3, §4, §11)."""
import pytest

from aose.engine import materials
from aose.engine.attacks import attack_profiles
from aose.engine.detail import StatLine, item_card
from aose.engine.enchant import is_compatible
from aose.engine.items import unit_price_cp
from aose.models import RuleSet
from tests.energy_helpers import ENERGY, game_data, inst, spec

VARIANT_RULES = RuleSet(weaker_materials=True, enhanced_materials=True,
                        energy_weapons=True, content_sources=["carcass_crawler_5"])


@pytest.mark.parametrize("cid", ["ion_sword", "laser_pistol", "electric_cell"])
def test_no_enchantment_fits(cid):
    data = game_data()
    assert not [e.id for e in data.enchantments.values() if is_compatible(data.items[cid], e)]


@pytest.mark.parametrize("cid", ["laser_dagger", "plasma_rifle", "fusion_cell"])
def test_no_material_fits(cid):
    data = game_data()
    assert not [m for m in data.materials.values()
                if materials.fits(data.items[cid], m, VARIANT_RULES)]


def test_price_ignores_dominant_material():
    rules = RuleSet(weaker_materials=True, dominant_material="bronze", energy_weapons=True,
                    content_sources=["carcass_crawler_5"])
    assert unit_price_cp("ion_sword", None, game_data(), rules) == 3500


def test_card_bonus_line():
    card = item_card(game_data().items["plasma_pistol"])
    assert StatLine(label="Plasma", value="+2") in card.stats
    assert not [s for s in card.stats if s.label == "Magic"]


def test_card_stun_text():
    data = game_data()
    on = RuleSet(energy_weapons=True, set_to_stun=True)
    assert "save versus paralysis" in item_card(data.items["ion_pistol"], ruleset=on).description
    assert "save versus paralysis" not in item_card(data.items["ion_pistol"], ruleset=ENERGY).description
    assert "save versus paralysis" not in item_card(data.items["ion_pistol"]).description
    assert "save versus paralysis" not in item_card(data.items["ion_dagger"], ruleset=on).description


def test_attack_row_bonus():
    cell = inst("electric_cell", count=15)
    sword = inst("laser_sword", equip="main_hand", loaded_ammo_id=cell.instance_id)
    rows = attack_profiles(spec(items=[sword, cell]), game_data())
    row = next(r for r in rows if r.weapon_id == "laser_sword")
    unarmed = next(r for r in rows if r.unarmed)
    assert row.to_hit_ascending == unarmed.to_hit_ascending + 3
    assert row.damage == "1d6+3"
