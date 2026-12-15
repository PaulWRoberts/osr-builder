"""CC2's Quick equipment rule (1b Task 7): a bool on Issue 2's shelf."""
import pytest

from aose.campaigns.projection import RULE_FIELDS
from aose.data.loader import _validate_quick_equipment
from aose.engine.presets import preset_summary
from aose.models import RuleSet
from aose.models.kit import KitData
from aose.models.optional_rules import SUPPLEMENT_RULES, supplement_bool_nodes_of, supplement_rule_nodes
from aose.web.settings_routes import ruleset_summary_view
from tests.settings_helpers import ose_data, parse_form
from tests.test_settings import _Form
from tests.twin import TWIN_ID, fixture_games, twin_games

DATA = ose_data()


def _offers(data) -> bool:
    trees = {s: t for s, t in SUPPLEMENT_RULES.items() if s in data.sources}
    return "quick_equipment" in {n["field"] for n in supplement_bool_nodes_of(trees)}


def test_it_is_off_by_default_and_left_out_of_dumps_while_off():
    assert RuleSet().quick_equipment is False
    assert "quick_equipment" not in RuleSet().model_dump()
    assert "quick_equipment" not in RuleSet().model_dump_json()
    on = RuleSet(quick_equipment=True)
    assert on.model_dump()["quick_equipment"] is True
    assert RuleSet.model_validate_json(on.model_dump_json()) == on


def test_it_sits_on_issue_2s_shelf():
    [node] = [n for n in supplement_rule_nodes(SUPPLEMENT_RULES["carcass_crawler_2"])
              if n["field"] == "quick_equipment"]
    assert node["name"] == "Quick equipment" and "Issue 2 p16" in node["description"]
    # Call 8: the CC4 arcane bard isn't in the issue, yet its kit row offers it.
    assert "Classes without a kit row buy as usual." in node["description"]
    assert "quick_equipment" not in DATA.optional_rules.bound_settings()


def test_the_rules_form_reads_it():
    assert parse_form(_Form({"quick_equipment": "on"})).quick_equipment is True
    assert parse_form(_Form({})).quick_equipment is False


def test_summaries_show_it_under_issue_2():
    base = preset_summary(RuleSet(), DATA)
    assert preset_summary(RuleSet(quick_equipment=True), DATA) == base + " · 1 more rule"
    groups = {g["group"]: g["items"] for g in ruleset_summary_view(RuleSet(quick_equipment=True), DATA)}
    assert groups["Carcass Crawler Issue 2"] == ["Quick equipment"]


def test_campaigns_carry_it():
    assert "quick_equipment" in RULE_FIELDS


def test_every_pack_offers_it_or_pins_it(tmp_path):
    fixture = fixture_games(tmp_path).get(TWIN_ID)
    assert _offers(DATA) and _offers(twin_games().get(TWIN_ID))
    assert not _offers(fixture) and fixture.game.pinned_rules["quick_equipment"] is True
    assert fixture.quick_equipment.steps


def test_a_pack_that_offers_it_needs_kit_steps():
    with pytest.raises(ValueError, match="quick_equipment"):
        _validate_quick_equipment(DATA.optional_rules, {}, set(DATA.sources), KitData())
    with pytest.raises(ValueError, match="quick_equipment"):
        _validate_quick_equipment(DATA.optional_rules, {"quick_equipment": True}, set(), KitData())
    _validate_quick_equipment(DATA.optional_rules, {}, set(DATA.sources), DATA.quick_equipment)
    _validate_quick_equipment(DATA.optional_rules, {}, {"ose_core"}, KitData())   # not offered
