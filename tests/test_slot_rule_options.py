from aose.campaigns.projection import RULE_FIELDS
from aose.characters import UserPreset, UserSettings, load_user_settings, save_user_settings
from aose.models import RuleSet
from aose.models.optional_rules import validate_catalogue
from aose.web.settings_routes import ruleset_summary_view
from tests.settings_helpers import ose_data, parse_form
from tests.test_settings import _Form
from tests.twin import TWIN_ID, fixture_games, twin_games


def test_form_keeps_the_str_option_only_under_slots():
    on = parse_form(_Form({"encumbrance": "slots", "slot_str_modifier": "on"}))
    assert on.encumbrance == "slots" and on.slot_str_modifier is True
    assert parse_form(_Form({"encumbrance": "detailed", "slot_str_modifier": "on"})).slot_str_modifier is False


def test_summary_names_slots_and_the_str_option():
    rows = ruleset_summary_view(RuleSet(encumbrance="slots", slot_str_modifier=True), ose_data())
    items = [i for g in rows for i in g["items"]]
    assert "Encumbrance (slots)" in items and "STR modifier to packed items" in items


def test_str_option_left_out_of_dumps_while_off():
    assert "slot_str_modifier" not in RuleSet().model_dump()
    assert "slot_str_modifier" not in RuleSet().model_dump_json()
    rules = RuleSet(encumbrance="slots", slot_str_modifier=True)
    assert rules.model_dump()["slot_str_modifier"] is True
    assert RuleSet.model_validate_json(rules.model_dump_json()) == rules


def test_user_preset_round_trips(tmp_path):
    preset = UserPreset(id="slots", name="Slots",
                        ruleset=RuleSet(encumbrance="slots", slot_str_modifier=True))
    save_user_settings(tmp_path / "s.json", UserSettings(presets=[preset]))
    assert load_user_settings(tmp_path / "s.json").presets[0].ruleset == preset.ruleset


def test_projection_carries_the_str_option():
    assert "slot_str_modifier" in RULE_FIELDS


def test_both_packs_offer_slots(tmp_path):
    for data in (ose_data(), twin_games().get(TWIN_ID)):
        validate_catalogue(data.optional_rules, pinned=data.game.pinned_rules, sources=set(data.sources))
        adventuring = next(g for g in data.optional_rules.groups if g.id == "adventuring")
        assert "slot_str_modifier" in [r.setting for r in adventuring.rules]
    fx = fixture_games(tmp_path).get(TWIN_ID)          # pins both; offers neither
    assert fx.game.pinned_rules["encumbrance"] == "basic"
    assert fx.game.pinned_rules["slot_str_modifier"] is False
