"""Buying equipment as an optional rule, and a pack's preselected method
(two-games Phase 2b Task 2; DW p19: the kit is standard, buying optional)."""
import dataclasses
import shutil

from fastapi.testclient import TestClient

from aose.characters.drafts import load_draft, save_draft
from aose.data.games import Games
from aose.models import RuleSet
from aose.web.app import create_app
from aose.web.wizard import _apply_rule_changes
from aose.web.wizard_kit import EQUIPMENT_KEYS, gear_method, gear_methods, gear_view
from tests.settings_helpers import ose_data
from tests.twin import EXAMPLES_DIR, FIXTURE_PACK, TWIN_ID, fixture_games

SPA = {"X-AOSE-SPA": "1"}
FORM_TO_EQUIPMENT = (("abilities", {}), ("race", {"race_id": "fx_kin"}),
                     ("class", {"class_id": "fx_warden"}), ("adjust", {}), ("hp/roll", None),
                     ("hp", None), ("identity", {"name": "Wren", "alignment": "law"}))


def _ids(gear):
    return [o["id"] for o in gear["options"]]


def _offering_pack(root, *, default_method=None):
    """The fixture pack, offering ``buy_equipment`` instead of pinning it, under ``root``; optionally a ``default_method``."""
    pack = shutil.copytree(FIXTURE_PACK, root / TWIN_ID)
    game = pack / "game.yaml"
    text = game.read_text(encoding="utf-8")
    assert "  buy_equipment: true\n" in text
    game.write_text(text.replace("  buy_equipment: true\n", ""), encoding="utf-8")
    rules = pack / "optional_rules.yaml"
    rules.write_text(rules.read_text(encoding="utf-8").replace(
        "        setting: variable_weapon_damage\n",
        "        setting: variable_weapon_damage\n"
        "      - id: fx_buy_equipment\n"
        "        name: Buying equipment\n"
        "        setting: buy_equipment\n"), encoding="utf-8")
    if default_method:
        kit = pack / "quick_equipment.yaml"
        kit.write_text(kit.read_text(encoding="utf-8").replace(
            "page: FX p19\n", f"page: FX p19\ndefault_method: {default_method}\n"),
            encoding="utf-8")
    return fixture_games(root)


def _client(tmp_path, games: Games):
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    return TestClient(app, follow_redirects=False)


def _to_equipment(client, tmp_path, *, buy_equipment=None, class_id="fx_warden"):
    """A fixture-pack warden (or ``class_id``) at the equipment step."""
    draft_id = client.get(f"/wizard/new?game={TWIN_ID}").headers["location"].strip("/").split("/")[1]
    drafts = tmp_path / "drafts"
    draft = load_draft(draft_id, drafts)
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    if buy_equipment is not None:
        draft["ruleset"]["buy_equipment"] = buy_equipment
    save_draft(draft_id, draft, drafts)
    for step, form in FORM_TO_EQUIPMENT:
        if step == "class":
            form = {"class_id": class_id}
        assert client.post(f"/wizard/{draft_id}/{step}", data=form).status_code == 303, step
    return draft_id


def _gear(client, draft_id):
    return client.get(f"/wizard/{draft_id}/equipment", headers=SPA).json()["data"]["gear"]


def test_buying_off_offers_only_the_kit(tmp_path):
    client = _client(tmp_path, _offering_pack(tmp_path / "packs"))
    draft_id = _to_equipment(client, tmp_path, buy_equipment=False)
    gear = _gear(client, draft_id)
    assert _ids(gear) == ["kit"] and gear["method"] == "kit" and not gear["must_choose"]
    r = client.post(f"/wizard/{draft_id}/gear-method", data={"method": "buy"})
    assert r.status_code == 400 and "Buying equipment isn't used" in r.text
    assert client.post(f"/wizard/{draft_id}/equipment/roll-gold").status_code == 400
    assert client.post(f"/wizard/{draft_id}/gear-method", data={"method": "kit"}).status_code == 303


def test_default_method_kit_is_preselected(tmp_path):
    client = _client(tmp_path, _offering_pack(tmp_path / "packs", default_method="kit"))
    draft_id = _to_equipment(client, tmp_path, buy_equipment=True)
    assert load_draft(draft_id, tmp_path / "drafts")["ruleset"].get("buy_equipment", True)
    gear = _gear(client, draft_id)
    assert _ids(gear) == ["buy", "kit"]
    assert (gear["method"], gear["chosen"], gear["must_choose"]) == ("kit", False, False)
    payload = client.get(f"/wizard/{draft_id}/equipment", headers=SPA).json()["data"]
    assert payload["kit"] is not None                            # the kit panel shows at once
    # Choosing buy still works, and then rolls 3d6 x 10 gp.
    assert client.post(f"/wizard/{draft_id}/gear-method", data={"method": "buy"}).status_code == 303
    assert _gear(client, draft_id)["method"] == "buy"
    assert client.post(f"/wizard/{draft_id}/equipment/roll-gold").status_code == 303
    assert 30 <= load_draft(draft_id, tmp_path / "drafts")["gold"] <= 180


def test_class_without_a_kit_buys_even_with_buying_off():
    data = ose_data()
    off = RuleSet(quick_equipment=True, buy_equipment=False)
    assert gear_methods(off, data, ["fighter"]) == ["kit"]
    assert gear_methods(off, data, ["kineticist"]) == ["buy"]      # no CC2 row: no kit
    draft = {"ruleset": off.model_dump(), "class_id": "kineticist"}
    assert gear_method(draft, data, ["kineticist"]) == "buy"
    assert gear_view(draft, data, ["kineticist"], strict=False) is None
    # Quick equipment off as well: buying is the only way to get gear.
    assert gear_methods(RuleSet(buy_equipment=False), data, ["fighter"]) == ["buy"]


def test_preselection_and_strict_choice_follow_the_pack_default():
    data = ose_data()
    on = RuleSet(quick_equipment=True).model_dump()
    assert gear_method({"ruleset": on}, data, ["fighter"]) == "buy"        # OSE: unchanged
    assert gear_view({"ruleset": on}, data, ["fighter"], strict=True)["must_choose"]
    kit_first = dataclasses.replace(
        data, quick_equipment=data.quick_equipment.model_copy(update={"default_method": "kit"}))
    assert gear_method({"ruleset": on}, kit_first, ["fighter"]) == "kit"
    view = gear_view({"ruleset": on}, kit_first, ["fighter"], strict=True)
    assert view["method"] == "kit" and not view["must_choose"]
    assert gear_method({"ruleset": on, "gear_method": "buy"}, kit_first, ["fighter"]) == "buy"


def test_turning_buying_off_clears_bought_gear(tmp_path):
    client = _client(tmp_path, _offering_pack(tmp_path / "packs"))
    draft_id = _to_equipment(client, tmp_path, buy_equipment=True)
    drafts = tmp_path / "drafts"
    assert client.post(f"/wizard/{draft_id}/gear-method", data={"method": "buy"}).status_code == 303
    assert client.post(f"/wizard/{draft_id}/equipment/roll-gold").status_code == 303
    draft = load_draft(draft_id, drafts)
    assert draft["gear_method"] == "buy" and "gold" in draft
    draft["customised"] = True
    save_draft(draft_id, draft, drafts)
    r = client.post(f"/wizard/{draft_id}/rules", data={"ac_system": "ascending"})
    assert r.status_code == 303, r.text
    draft = load_draft(draft_id, drafts)
    assert draft["ruleset"]["buy_equipment"] is False
    assert not ({"gear_method"} | set(EQUIPMENT_KEYS)) & set(draft)
    assert _gear(client, draft_id)["method"] == "kit"


def test_turning_buying_off_keeps_a_kit_and_a_kitless_class_gear():
    data = ose_data()
    on, off = RuleSet(quick_equipment=True), RuleSet(quick_equipment=True, buy_equipment=False)
    kit = {"ruleset": on.model_dump(), "class_id": "fighter", "gear_method": "kit",
           "gold": 9, "kit": {"parts": {}, "applied": True}}
    _apply_rule_changes(kit, on, off, data)
    assert kit["gear_method"] == "kit" and kit["gold"] == 9 and kit["kit"]["applied"]
    kitless = {"ruleset": on.model_dump(), "class_id": "kineticist", "gold": 120,
               "items": [{"catalog_id": "torch"}]}
    _apply_rule_changes(kitless, on, off, data)
    assert kitless["gold"] == 120 and kitless["items"]                  # still buys (Call 6)


def test_ose_dump_omits_buy_equipment():
    assert "buy_equipment" not in RuleSet().model_dump()
    assert "buy_equipment" not in RuleSet().model_dump(mode="json")
    assert RuleSet(buy_equipment=False).model_dump()["buy_equipment"] is False
    assert ose_data().game.pinned_rules["buy_equipment"] is True


def test_ose_quick_kits_golden_unchanged():
    from tests import test_quick_kit_golden as golden
    tests = [getattr(golden, n) for n in dir(golden) if n.startswith("test_")]
    assert tests
    for test in tests:
        test()
