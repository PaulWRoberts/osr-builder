from aose.campaigns.projection import RULE_FIELDS
from aose.characters import UserPreset, UserSettings, load_user_settings, save_user_settings
from aose.engine.presets import builtin_presets
from aose.models import RuleSet
from aose.models.optional_rules import SUPPLEMENT_RULES, supplement_rule_nodes, validate_catalogue
from aose.web.settings_routes import SOURCE_RULES, flatten_rule_fields, ruleset_summary_view
from tests.settings_helpers import ose_data, parse_form
from tests.test_settings import _Form
from tests.twin import TWIN_ID, fixture_games, twin_games


def test_rule_sits_on_the_cc1_shelf():
    node = next(n for n in supplement_rule_nodes(SUPPLEMENT_RULES["carcass_crawler_1"])
                if n["field"] == "d6_thief_skills")
    assert node["name"] == "D6 thief skills" and "p29" in node["description"]
    assert "d6_thief_skills" in flatten_rule_fields(SOURCE_RULES["carcass_crawler_1"])


def test_form_and_summary():
    assert parse_form(_Form({"d6_thief_skills": "on"})).d6_thief_skills is True
    assert parse_form(_Form({})).d6_thief_skills is False
    rows = ruleset_summary_view(RuleSet(d6_thief_skills=True), ose_data())
    assert "D6 thief skills" in [i for g in rows for i in g["items"]]


def test_rule_left_out_of_dumps_while_off():
    assert "d6_thief_skills" not in RuleSet().model_dump()
    assert "d6_thief_skills" not in RuleSet().model_dump_json()
    on = RuleSet(d6_thief_skills=True)
    assert on.model_dump()["d6_thief_skills"] is True
    assert RuleSet.model_validate_json(on.model_dump_json()) == on
    assert RuleSet().model_dump(include={"game"}) == {}


def test_user_preset_round_trips(tmp_path):
    preset = UserPreset(id="cc1", name="CC1", ruleset=RuleSet(d6_thief_skills=True))
    save_user_settings(tmp_path / "s.json", UserSettings(presets=[preset]))
    assert load_user_settings(tmp_path / "s.json").presets[0].ruleset.d6_thief_skills is True


def test_built_in_presets_leave_it_off():
    assert not any(p.ruleset.d6_thief_skills for p in builtin_presets(ose_data()))


def test_projection_carries_the_rule():
    assert "d6_thief_skills" in RULE_FIELDS


def test_every_pack_offers_or_pins_it(tmp_path):
    for data in (ose_data(), twin_games().get(TWIN_ID)):
        validate_catalogue(data.optional_rules, pinned=data.game.pinned_rules,
                           sources=set(data.sources))
        assert "d6_thief_skills" not in data.game.pinned_rules
    fx = fixture_games(tmp_path).get(TWIN_ID)
    assert fx.game.pinned_rules["d6_thief_skills"] is False
