from aose.models.optional_rules import supplement_rule_nodes
from aose.web.settings_routes import SOURCE_RULES, flatten_rule_fields


def test_combat_talents_named_and_described():
    node = next(n for n in supplement_rule_nodes() if n["field"] == "combat_talents")
    assert node["name"] == "Combat talents"
    assert node["description"]


def test_combat_talents_attached_to_carcass_crawler_1():
    fields = flatten_rule_fields(SOURCE_RULES["carcass_crawler_1"])
    assert "combat_talents" in fields
