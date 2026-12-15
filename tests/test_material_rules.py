
import pytest

from aose.campaigns.projection import RULE_FIELDS
from aose.models import RuleSet
from aose.models.optional_rules import (
    SUPPLEMENT_RULES, supplement_bool_nodes, supplement_rule_nodes, validate_catalogue)
from aose.web.settings_routes import (
    ruleset_summary_view, shelves_payload)
from tests.settings_helpers import ose_data, parse_form

@pytest.fixture(scope="module")
def data():
    return ose_data()


SRC = {"source_carcass_crawler_5": "on"}


def test_catalogue_validates_with_choice_node():
    validate_catalogue(ose_data().optional_rules, pinned=ose_data().game.pinned_rules,
                       sources=set(SUPPLEMENT_RULES))
    node = next(n for n in supplement_rule_nodes() if n["field"] == "dominant_material")
    assert node["kind"] == "choice"
    assert [o.id for o in node["options"]] == ["bone", "stone", "bronze", "steel"]
    assert "dominant_material" not in [n["field"] for n in supplement_bool_nodes()]


def test_choice_is_child_of_weaker_materials():
    parent = next(n for n in SUPPLEMENT_RULES["carcass_crawler_5"] if n["field"] == "weaker_materials")
    assert [c["field"] for c in parent["children"]] == ["dominant_material"]


def test_parse_reads_dominant_material():
    rs = parse_form(
        {"weaker_materials": "on", "dominant_material": "bronze", **SRC})
    assert rs.weaker_materials is True and rs.dominant_material == "bronze"


def test_dominant_ignored_when_weaker_off():
    rs = parse_form({"dominant_material": "bronze", **SRC})
    assert rs.weaker_materials is False and rs.dominant_material == "steel"


def test_unknown_dominant_value_keeps_default():
    rs = parse_form({"weaker_materials": "on", "dominant_material": "wood"})
    assert rs.dominant_material == "steel"


def test_enhanced_materials_parses():
    assert parse_form({"enhanced_materials": "on"}).enhanced_materials is True


def test_shelves_payload_has_choice_child(data):
    book = next(b for s in shelves_payload(data) for b in s["books"] if b["id"] == "carcass_crawler_5")
    weaker = next(r for r in book["rules"] if r["setting"] == "weaker_materials")
    (choice,) = weaker["children"]
    assert choice["kind"] == "choice" and choice["setting"] == "dominant_material"
    assert [o["id"] for o in choice["options"]] == ["bone", "stone", "bronze", "steel"]


def test_summary_shows_dominant_material(data):
    rs = RuleSet(weaker_materials=True, dominant_material="bronze",
                 content_sources=["carcass_crawler_5"])
    groups = ruleset_summary_view(rs, data)
    items = [i for g in groups for i in g["items"]]
    assert "Weaker materials" in items and "Dominant material: Bronze" in items
    off = ruleset_summary_view(RuleSet(content_sources=["carcass_crawler_5"]), data)
    assert not any("Dominant" in i for g in off for i in g["items"])


def test_projection_includes_fields():
    for f in ("weaker_materials", "dominant_material", "enhanced_materials"):
        assert f in RULE_FIELDS
