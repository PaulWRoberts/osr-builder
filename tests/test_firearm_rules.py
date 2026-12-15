"""Black powder firearms rule and the generic weapon fields it adds (spec §1, §3-§6)."""
import pytest
from pydantic import ValidationError

from aose.campaigns.projection import RULE_FIELDS
from aose.data.loader import _validate_weapon_qualities
from aose.models import Weapon
from aose.models.item import Breakage
from aose.models.optional_rules import SUPPLEMENT_RULES, supplement_rule_nodes
from aose.models.weapon_quality import WeaponQuality
from tests.settings_helpers import parse_form
from tests.firearm_helpers import game_data

NEW_FIELDS = ("black_powder_firearms", "firearms_for_clerics", "firearm_armour_penetration")


def _weapon(**kw) -> Weapon:
    return Weapon.model_validate({
        "id": "test_gun", "item_type": "weapon", "name": "Test Gun",
        "category": "weapons", "cost_gp": 1, **kw})


def test_cc1_tree_binds_new_fields():
    fields = [n["field"] for n in supplement_rule_nodes(SUPPLEMENT_RULES["carcass_crawler_1"])]
    assert fields == ["combat_talents", *NEW_FIELDS, "d6_thief_skills"]
    game_data()   # GameData.load runs validate_catalogue


def test_rules_form_round_trip():
    rs = parse_form({"black_powder_firearms": "on",
                                  "firearm_armour_penetration": "on"})
    assert rs.black_powder_firearms and rs.firearm_armour_penetration
    assert not rs.firearms_for_clerics
    off = parse_form({"firearms_for_clerics": "on",
                                   "firearm_armour_penetration": "on"})
    assert not off.black_powder_firearms
    assert not off.firearms_for_clerics and not off.firearm_armour_penetration


def test_projection_lists_rule_fields():
    assert set(NEW_FIELDS) <= set(RULE_FIELDS)


@pytest.mark.parametrize("field", ["dominant_material", "nope"])
def test_weapon_rule_fields_validated(field):
    with pytest.raises(ValidationError):
        _weapon(doctrine_rule=field)
    with pytest.raises(ValidationError):
        _weapon(rule_notes={field: "x"})
    w = _weapon(doctrine_rule="firearms_for_clerics",
                rule_notes={"firearm_armour_penetration": "x"})
    assert w.doctrine_rule == "firearms_for_clerics"


def test_breakage_repair_exclusive():
    with pytest.raises(ValidationError):
        Breakage(track="break", repair_gp=20, repair_by="gunsmith")
    assert Breakage(track="break", repair_gp=20).repair_by is None
    assert Breakage(track="break", repair_by="gunsmith").repair_gp is None


def _wq():
    return {"misfire": WeaponQuality(id="misfire", name="Misfire", description="x",
                                     param="misfire")}


def test_misfire_param_validated():
    w = _weapon(qualities=[{"misfire": [3, 6]}])
    assert w.misfire == (3, 6)
    assert _weapon().misfire is None
    _validate_weapon_qualities({"w": w}, _wq())   # no raise
    for bad in ([6, 3], [0, 2], [3], "3", [3, 21]):
        with pytest.raises(ValueError, match="misfire"):
            _validate_weapon_qualities({"w": _weapon(qualities=[{"misfire": bad}])}, _wq())
