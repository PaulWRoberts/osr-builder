"""Energy weapons rule: its supplement tree and rule-gated items (spec §1)."""
import pytest
from pydantic import ValidationError

from aose.engine.sources import content_available
from aose.models import RuleSet, Weapon
from aose.models.optional_rules import SUPPLEMENT_RULES, supplement_rule_nodes
from tests.settings_helpers import parse_form
from tests.energy_helpers import ENERGY, game_data


def _weapon(**kw) -> Weapon:
    return Weapon.model_validate({
        "id": "test_blaster", "item_type": "weapon", "name": "Test Blaster",
        "category": "weapons", "cost_gp": 1, **kw})


def test_rule_gated_item_ignores_source():
    w = _weapon(source="carcass_crawler_2", rule="energy_weapons")
    assert not content_available(w, RuleSet())
    assert content_available(w, ENERGY)
    assert not content_available(w, RuleSet(content_sources=["carcass_crawler_2"]))


@pytest.mark.parametrize("field", ["dominant_material", "nope"])
def test_item_rule_must_name_bool_field(field):
    with pytest.raises(ValidationError):
        _weapon(rule=field)
    with pytest.raises(ValidationError):
        _weapon(rule_text={field: "x"})


def test_availability_must_name_availability_choice():
    assert _weapon(availability="energy_weapon_availability").availability
    with pytest.raises(ValidationError):
        _weapon(availability="dominant_material")


def test_text_under():
    w = _weapon(description="A", rule_text={"set_to_stun": "B"})
    assert w.text_under(lambda r: True) == "A\n\nB"
    assert w.text_under(lambda r: False) == "A"
    assert _weapon().text_under(lambda r: True) is None


def test_cc2_tree_binds_new_fields():
    fields = [n["field"] for n in supplement_rule_nodes(SUPPLEMENT_RULES["carcass_crawler_2"])]
    assert fields == ["energy_weapons", "energy_weapon_availability",
                      "energy_guns_for_clerics", "set_to_stun", "quick_equipment"]
    game_data()   # GameData.load runs validate_catalogue


def test_rules_form_round_trip():
    rs = parse_form({"energy_weapons": "on",
                                  "energy_weapon_availability": "exceptional",
                                  "set_to_stun": "on"})
    assert rs.energy_weapons and rs.set_to_stun
    assert rs.energy_weapon_availability == "exceptional"
    assert not rs.energy_guns_for_clerics
    off = parse_form({"energy_weapon_availability": "exceptional",
                                   "set_to_stun": "on", "energy_guns_for_clerics": "on"})
    assert not off.energy_weapons and not off.set_to_stun and not off.energy_guns_for_clerics
    assert off.energy_weapon_availability == "commonplace"
