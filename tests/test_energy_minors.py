"""Energy weapons: the final review's deferred minors."""
import pytest

from aose.models import RuleSet
from tests.energy_helpers import game_data, make_client, spec

PROF_OFF = RuleSet(weapon_proficiency=True)
PROF_ON = RuleSet(weapon_proficiency=True, energy_weapons=True)


def test_proficiency_route_refuses_energy_weapon_when_rule_off(tmp_path):
    from aose.characters import save_character
    client = make_client(tmp_path)
    save_character("hero", spec(ruleset=PROF_OFF), client.characters_dir)
    r = client.post("/character/hero/proficiency/add", data={"weapon_id": "ion_pistol"})
    assert r.status_code == 400
    save_character("hero2", spec(ruleset=PROF_ON), client.characters_dir)
    assert client.post("/character/hero2/proficiency/add",
                       data={"weapon_id": "ion_pistol"}).status_code == 303


def test_wizard_proficiencies_refuse_energy_weapon_when_rule_off():
    from fastapi import HTTPException
    from starlette.datastructures import FormData
    from aose.web.wizard import _apply_proficiencies
    draft = {"class_id": "fighter", "ruleset": PROF_OFF.model_dump()}
    form = FormData([("weapon", "ion_pistol"), ("weapon", "sword"),
                     ("weapon", "dagger"), ("weapon", "mace")])
    with pytest.raises(HTTPException) as e:
        _apply_proficiencies(draft, form, game_data())
    assert "ion_pistol" in str(e.value.detail)


def test_campaign_refuses_new_energy_proficiency_when_rule_off():
    from aose.campaigns.content import CampaignContentError, validate_campaign_acquisitions
    before = spec(ruleset=PROF_OFF)
    after = before.model_copy(deep=True)
    after.weapon_proficiencies.append("ion_pistol")
    with pytest.raises(CampaignContentError):
        validate_campaign_acquisitions(before, after, PROF_OFF, game_data(),
                                       canonical_rules=PROF_OFF, grandfathered_items=[])


def test_trained_list_names_the_energy_type():
    from aose.sheet.view import build_sheet
    s = spec(ruleset=PROF_ON, weapon_proficiencies=["ion_pistol"])
    names = [w.name for w in build_sheet(s, game_data()).proficiencies.weapons]
    assert names == ["Energy pistol"]


def test_specialist_options_name_the_energy_type():
    from aose.web.wizard import _feature_choices_context
    ctx = _feature_choices_context({"class_id": "fighter", "ruleset": PROF_ON.model_dump()},
                                   game_data())
    opts = {o["id"]: o["name"] for o in ctx["feature_weapon_options"]}
    assert opts["ion_pistol"] == "Energy pistol"


def test_enchanted_copy_drops_rule_text():
    from aose.engine import enchant
    data = game_data()
    sword = data.items["sword"].model_copy(update={"rule_text": {"set_to_stun": "Stun!"}})
    ench = next(e for e in data.enchantments.values() if enchant.is_compatible(sword, e))
    assert not enchant.resolve_weapon(sword, ench, "x").rule_text


def test_issue_content_categories_skip_rule_gated_items():
    """'Use this issue's content' never brings energy weapons in, so they don't
    make Issue 2 an equipment source."""
    from aose.engine.sources import source_content_categories
    data = game_data()
    others = [i for i in data.items.values()
              if i.source == "carcass_crawler_2" and getattr(i, "rule", None) is None]
    assert not others
    assert "equipment" not in source_content_categories(data).get("carcass_crawler_2", [])
