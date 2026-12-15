from aose.models.optional_rules import supplement_rule_nodes
from aose.web.settings_routes import SOURCE_RULES, flatten_rule_fields
from tests.settings_helpers import parse_form


def test_cantrip_rules_named_and_described():
    nodes = {n["field"]: n for n in supplement_rule_nodes()}
    for field in ("cantrips", "read_magic_cantrip"):
        assert nodes[field]["name"]
        assert nodes[field]["description"]


def test_cantrip_rules_attached_to_carcass_crawler_5():
    fields = flatten_rule_fields(SOURCE_RULES["carcass_crawler_5"])
    assert "cantrips" in fields
    assert "read_magic_cantrip" in fields


def test_read_magic_cantrip_forced_off_when_cantrips_off():
    # read_magic_cantrip checked but its parent cantrips unchecked -> forced off
    form = {"read_magic_cantrip": "on"}
    rs = parse_form(form)
    assert rs.cantrips is False
    assert rs.read_magic_cantrip is False


def test_read_magic_cantrip_kept_when_cantrips_on():
    form = {"cantrips": "on", "read_magic_cantrip": "on"}
    rs = parse_form(form)
    assert rs.cantrips is True
    assert rs.read_magic_cantrip is True
