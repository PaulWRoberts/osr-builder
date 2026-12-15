"""The equipment step's kit-or-buy choice and the kit (1b Task 8)."""
from fastapi.testclient import TestClient

from aose.characters import load_character
from aose.characters.drafts import load_draft, save_draft
from aose.engine import quick_equipment as qe
from aose.models import RuleSet
from aose.web.app import create_app
from aose.web.wizard import _apply_rule_changes
from aose.web.wizard_kit import EQUIPMENT_KEYS, gear_method, gear_offered, gear_view
from tests.acquire_helpers import acquire_item
from tests.settings_helpers import ose_data
from tests.test_campaign_wizard import _start, campaign_setup  # noqa: F401
from tests.twin import EXAMPLES_DIR, TWIN_ID, fixture_games
from tests.wizard_helpers import drive_wizard_to_equipment, wizard_client

SPA = {"X-AOSE-SPA": "1"}
TO_EQUIPMENT = (("abilities", {}), ("race", {"race_id": "human"}), ("class", {"class_id": "fighter"}),
                ("adjust", {}), ("hp/roll", None), ("hp", None),
                ("identity", {"name": "Archer", "alignment": "law"}))


def _post(client, draft_id, path, **form):
    return client.post(f"/wizard/{draft_id}/{path}", data=form)


def _payload(client, draft_id):
    return client.get(f"/wizard/{draft_id}/equipment", headers=SPA).json()["data"]


def _rule_on_draft(tmp_path):
    """A human fighter at the equipment step, Quick equipment on, nothing rolled or chosen."""
    client = wizard_client(tmp_path)
    draft_id = drive_wizard_to_equipment(client, tmp_path)
    draft = load_draft(draft_id, tmp_path / "drafts")
    draft["ruleset"]["quick_equipment"] = True
    for key in ("gold", "gold_locked", "change"):
        draft.pop(key, None)
    save_draft(draft_id, draft, tmp_path / "drafts")
    return client, draft_id


def _kit_draft(tmp_path):
    client, draft_id = _rule_on_draft(tmp_path)
    assert _post(client, draft_id, "gear-method", method="kit").status_code == 303
    return client, draft_id


def _part(kit, key):
    return next(p for p in kit["parts"] if p["key"] == key)


def _roll_every_part(client, draft_id):
    for part in _payload(client, draft_id)["kit"]["parts"]:
        if part["can_roll"] and not part["rolled"]:
            r = _post(client, draft_id, "kit/roll", part=part["key"])
            assert r.status_code == 303, (part["key"], r.text)


def _change_class(client, draft_id, class_id):
    for step, form in (("class", {"class_id": class_id}), ("adjust", {}), ("hp/roll", None),
                       ("hp", None), ("identity", {"name": "Archer", "alignment": "law"})):
        r = client.post(f"/wizard/{draft_id}/{step}", data=form)
        assert r.status_code == 303, (step, r.text)


def _with_every_book(tmp_path, draft_id):
    """Turn every non-core source on, so a class with no CC2 row (the demon
    hunter) is offered; with core content alone every class has a row."""
    data = ose_data()
    drafts = tmp_path / "drafts"
    draft = load_draft(draft_id, drafts)
    draft["ruleset"]["content_sources"] = sorted(s for s, src in data.sources.items() if not src.core)
    save_draft(draft_id, draft, drafts)
    assert qe.class_kit(data, "demon_hunter") is None


def _fixture_draft(tmp_path):
    """A fixture-pack (DW-shaped) fx_kin warden at the equipment step; the pack pins the rule on."""
    app = create_app(games=fixture_games(tmp_path / "packs"), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    client = TestClient(app, follow_redirects=False)
    draft_id = client.get(f"/wizard/new?game={TWIN_ID}").headers["location"].strip("/").split("/")[1]
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert draft["ruleset"]["quick_equipment"] is True               # pinned by the pack
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, tmp_path / "drafts")
    for step, form in (("abilities", {}), ("race", {"race_id": "fx_kin"}), ("class", {"class_id": "fx_warden"}),
                       ("adjust", {}), ("hp/roll", None), ("hp", None),
                       ("identity", {"name": "Wren", "alignment": "law"})):
        assert client.post(f"/wizard/{draft_id}/{step}", data=form).status_code == 303, step
    return client, draft_id


def _sacks(draft):
    """The sacks the stored adventuring-gear roll gave (CC2 p17 rows 9-10): each is a container."""
    grants = draft["kit"]["parts"]["pack.gear"]["grants"]
    return [g["id"] for g in grants if (g.get("id") or "").startswith("sack_")]


def test_the_choice_needs_the_rule_and_a_defined_kit_for_the_first_class():
    data = ose_data()
    on = RuleSet(quick_equipment=True)
    assert gear_offered(on, data, ["fighter"])
    assert not gear_offered(RuleSet(), data, ["fighter"])
    assert qe.class_kit(data, "kineticist") is None          # no CC2 row: retainers' heuristic only
    assert not gear_offered(on, data, ["kineticist"])
    assert gear_offered(on, data, ["fighter", "kineticist"])
    assert not gear_offered(on, data, ["kineticist", "fighter"])
    assert not gear_offered(on, data, [])
    draft = {"ruleset": on.model_dump(), "class_id": "kineticist", "gear_method": "kit"}
    assert gear_view(draft, data, ["kineticist"], strict=False) is None
    assert gear_method(draft, data, ["kineticist"]) == "buy"


def test_old_drafts_and_drafts_without_the_choice_are_unchanged(tmp_path):
    client = wizard_client(tmp_path)
    draft_id = drive_wizard_to_equipment(client, tmp_path)
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert not {"gear_method", "kit"} & set(draft) and "quick_equipment" not in draft["ruleset"]
    assert 30 <= draft["gold"] <= 180
    payload = _payload(client, draft_id)
    assert payload["gear"] is None and payload["kit"] is None
    assert _post(client, draft_id, "gear-method", method="kit").status_code == 400
    assert _post(client, draft_id, "kit/roll", part="pack.gold").status_code == 400
    assert acquire_item(client, f"/wizard/{draft_id}", "torch", mode="buy").status_code == 303
    assert client.post(f"/wizard/{draft_id}/equipment").status_code == 303
    on, on_id = _rule_on_draft(tmp_path / "on")           # rule on, nothing chosen: buy
    gear = _payload(on, on_id)["gear"]
    assert (gear["method"], gear["chosen"], gear["must_choose"], gear["locked"]) == ("buy", False, False, False)
    assert [o["id"] for o in gear["options"]] == ["buy", "kit"]
    assert _payload(on, on_id)["kit"] is None
    assert _post(on, on_id, "equipment/roll-gold").status_code == 303
    assert 30 <= load_draft(on_id, tmp_path / "on" / "drafts")["gold"] <= 180


def test_choosing_the_kit_rolling_every_part_and_applying(tmp_path):
    client, draft_id = _kit_draft(tmp_path)
    kit = _payload(client, draft_id)["kit"]
    assert [p["key"] for p in kit["parts"]] == ["pack.basic", "pack.gold", "class.fighter.armour",
                                                "class.fighter.weapons", "pack.gear"]
    assert not kit["ready"] and not kit["applied"]
    _roll_every_part(client, draft_id)
    kit = _payload(client, draft_id)["kit"]
    assert kit["ready"]
    gold = _part(kit, "pack.gold")["gold"]
    assert 3 <= gold <= 18
    grants = load_draft(draft_id, tmp_path / "drafts")["kit"]["parts"]["pack.basic"]["grants"]
    torches = next(g["n"] for g in grants if g["id"] == "torch")
    assert _post(client, draft_id, "kit/apply").status_code == 303
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert draft["kit"]["applied"] is True and draft["gold_locked"] is True and draft["gold"] == gold
    containers = [c["catalog_id"] for c in draft["containers"]]      # a rolled sack follows (CC2 p17)
    assert containers[0] == "backpack" and sorted(containers) == sorted(["backpack", *_sacks(draft)])
    assert sum(i["count"] for i in draft["items"] if i["catalog_id"] == "torch") == torches
    assert {"tinder_box", "waterskin", "iron_rations"} <= {i["catalog_id"] for i in draft["items"]}
    assert any(i["equip"] == "main_hand" for i in draft["items"])
    r = client.post(f"/wizard/{draft_id}/equipment")
    assert r.status_code == 303 and r.headers["location"].endswith("/review")
    r = client.post(f"/wizard/{draft_id}/finalize")
    assert r.status_code == 303
    spec = load_character(r.headers["location"].rsplit("/", 1)[1], client._characters_dir)
    assert [(c.denom, c.count) for c in spec.coins if c.count] == [("gp", gold)]


def test_switching_method_outside_strict_clears_the_other_methods_state(tmp_path):
    client, draft_id = _rule_on_draft(tmp_path)
    drafts = tmp_path / "drafts"
    assert _post(client, draft_id, "equipment/roll-gold").status_code == 303
    assert acquire_item(client, f"/wizard/{draft_id}", "torch", mode="buy").status_code == 303
    earlier = {k: load_draft(draft_id, drafts)[k] for k in ("abilities", "hp_roll", "name", "class_id")}
    assert _post(client, draft_id, "gear-method", method="kit").status_code == 303
    draft = load_draft(draft_id, drafts)
    assert draft["gear_method"] == "kit" and not set(EQUIPMENT_KEYS) & set(draft)
    assert {k: draft[k] for k in earlier} == earlier
    assert _post(client, draft_id, "kit/roll", part="pack.gold").status_code == 303
    assert _post(client, draft_id, "gear-method", method="buy").status_code == 303
    draft = load_draft(draft_id, drafts)
    assert draft["gear_method"] == "buy" and "kit" not in draft and "gold" not in draft
    assert _post(client, draft_id, "equipment/roll-gold").status_code == 303


def test_turning_the_rule_off_clears_a_kit_and_keeps_bought_gold(tmp_path):
    data = ose_data()
    client, draft_id = _kit_draft(tmp_path)
    _roll_every_part(client, draft_id)
    assert _post(client, draft_id, "kit/apply").status_code == 303
    draft = load_draft(draft_id, tmp_path / "drafts")
    earlier = {k: draft[k] for k in ("abilities", "hp_roll", "name", "class_id")}
    _apply_rule_changes(draft, RuleSet(quick_equipment=True), RuleSet(), data)
    assert not (set(EQUIPMENT_KEYS) | {"gear_method"}) & set(draft)
    assert {k: draft[k] for k in earlier} == earlier
    bought = load_draft(drive_wizard_to_equipment(wizard_client(tmp_path / "b"), tmp_path / "b"),
                        tmp_path / "b" / "drafts")
    bought["gear_method"] = "buy"
    on = RuleSet(quick_equipment=True)
    _apply_rule_changes(bought, on, on.model_copy(update={"variable_weapon_damage": True}), data)
    assert bought["gear_method"] == "buy" and "gold" in bought      # an unrelated rule keeps both
    _apply_rule_changes(bought, on, RuleSet(), data)
    assert "gold" in bought and "gear_method" not in bought
    _apply_rule_changes(bought, RuleSet(), on, data)
    assert "gold" in bought                                          # turning it on clears nothing


def test_a_class_change_before_apply_drops_only_the_class_parts(tmp_path):
    client, draft_id = _kit_draft(tmp_path)
    _roll_every_part(client, draft_id)
    gold = _part(_payload(client, draft_id)["kit"], "pack.gold")["gold"]
    _change_class(client, draft_id, "thief")
    kit = _payload(client, draft_id)["kit"]
    assert [p["key"] for p in kit["parts"]] == ["pack.basic", "pack.gold", "class.thief.armour",
                                                "class.thief.weapons", "class.thief.extras", "pack.gear"]
    assert _part(kit, "pack.gold")["gold"] == gold
    assert _part(kit, "class.thief.armour")["rolled"] and not _part(kit, "class.thief.weapons")["rolled"]
    _roll_every_part(client, draft_id)
    assert _post(client, draft_id, "kit/apply").status_code == 303
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert not any(k.startswith("class.fighter") for k in draft["kit"]["parts"])
    assert [i["catalog_id"] for i in draft["items"] if i["equip"] == "armor"] == ["leather_armor"]
    assert "thieves_tools" in {i["catalog_id"] for i in draft["items"]}
    assert "shield" not in {i["catalog_id"] for i in draft["items"]}


def test_strict_makes_you_choose_first_and_locks_the_choice_once_rolled(tmp_path, strict):
    client, draft_id = _rule_on_draft(tmp_path)
    drafts = tmp_path / "drafts"
    assert _payload(client, draft_id)["gear"]["must_choose"] is True
    r = _post(client, draft_id, "equipment/roll-gold")
    assert r.status_code == 400 and "Choose" in r.text
    assert _post(client, draft_id, "gear-method", method="buy").status_code == 303
    assert _post(client, draft_id, "equipment/roll-gold").status_code == 303
    before = load_draft(draft_id, drafts)
    r = _post(client, draft_id, "gear-method", method="kit")
    assert r.status_code == 400 and "locked in Strict Mode" in r.text
    assert _payload(client, draft_id)["gear"]["locked"] is True
    assert load_draft(draft_id, drafts) == before
    kit, kit_id = _kit_draft(tmp_path / "kit")
    assert _post(kit, kit_id, "gear-method", method="buy").status_code == 303    # nothing rolled yet
    assert _post(kit, kit_id, "gear-method", method="kit").status_code == 303
    assert _post(kit, kit_id, "kit/roll", part="pack.gold").status_code == 303
    assert _post(kit, kit_id, "gear-method", method="buy").status_code == 400
    assert _post(kit, kit_id, "equipment/roll-gold").status_code == 400


def test_strict_locks_each_rolled_part_and_the_kit_gates_the_rest(tmp_path, strict):
    client, draft_id = _kit_draft(tmp_path)
    roll = lambda key: _post(client, draft_id, "kit/roll", part=key)
    assert roll("pack.gold").status_code == 303
    gold = _part(_payload(client, draft_id)["kit"], "pack.gold")["gold"]
    r = roll("pack.gold")
    assert r.status_code == 400 and "locked in Strict Mode" in r.text
    assert _part(_payload(client, draft_id)["kit"], "pack.gold")["locked"] is True
    assert _post(client, draft_id, "equipment/roll-gold").status_code == 400
    assert acquire_item(client, f"/wizard/{draft_id}", "torch", mode="buy").status_code == 400
    assert client.post(f"/wizard/{draft_id}/equipment").status_code == 400
    assert _post(client, draft_id, "kit/apply").status_code == 400
    _roll_every_part(client, draft_id)
    assert _post(client, draft_id, "kit/apply").status_code == 303
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert draft["gold"] == gold
    assert roll("pack.gear").status_code == 400
    assert _post(client, draft_id, "kit/apply").status_code == 400
    torch = next(i for i in draft["items"] if i["catalog_id"] == "torch")
    r = _post(client, draft_id, "inventory/sell", category="item", instance_id=torch["instance_id"],
              mode="refund")
    assert r.status_code == 400
    assert load_draft(draft_id, tmp_path / "drafts") == draft


def test_parts_reroll_freely_before_apply_when_not_strict(tmp_path):
    client, draft_id = _kit_draft(tmp_path)
    for _ in range(2):
        assert _post(client, draft_id, "kit/roll", part="pack.gold").status_code == 303
    assert _part(_payload(client, draft_id)["kit"], "pack.gold")["locked"] is False
    assert _post(client, draft_id, "kit/roll", part="nope").status_code == 400


def test_the_fixture_kit_through_the_wizard(tmp_path):
    client, draft_id = _fixture_draft(tmp_path)
    post = lambda path, **form: _post(client, draft_id, path, **form)
    assert post("gear-method", method="kit").status_code == 303
    for key in ("pack.gold", "class.fx_warden.armour", "class.fx_warden.weapons", "race.fx_kin.trinket"):
        assert post("kit/roll", part=key).status_code == 303, key
    assert post("kit/choose", part="class.fx_warden.class_items", row=2).status_code == 303
    assert post("kit/choose", part="pack.adventuring", row=1).status_code == 303
    assert post("kit/roll", part="pack.adventuring").status_code == 303
    assert post("kit/unpick", part="pack.adventuring", index=1).status_code == 303
    assert post("kit/note", part="race.fx_kin.trinket", text="A carved owl").status_code == 303
    assert post("kit/apply").status_code == 303
    assert client.post(f"/wizard/{draft_id}/equipment").status_code == 303
    r = client.post(f"/wizard/{draft_id}/finalize")
    assert r.status_code == 303
    spec = load_character(r.headers["location"].rsplit("/", 1)[1], tmp_path / "characters")
    assert {i.catalog_id for i in spec.items} <= {"fx_knife", "fx_hide", "fx_lantern"}
    [trinket] = spec.other_possessions
    assert trinket.startswith("Trinket ") and trinket.endswith("(FX p34): A carved owl")


def test_a_campaign_gm_turns_it_on_and_the_player_chooses(campaign_setup, tmp_path):
    _app, client, service, campaign_id, _rules, _owner = campaign_setup
    service.update_rules(campaign_id, "uid-alice", RuleSet(ac_system="ascending", quick_equipment=True))
    draft_id = _start(client, campaign_id)
    drafts = tmp_path / "users/uid-alice/drafts"
    draft = load_draft(draft_id, drafts)
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, drafts)
    for step, form in TO_EQUIPMENT:
        r = client.post(f"/wizard/{draft_id}/{step}", data=form, follow_redirects=False)
        assert r.status_code == 303, (step, r.text)
    gear = client.get(f"/wizard/{draft_id}/equipment", headers=SPA).json()["data"]["gear"]
    assert gear["method"] == "buy" and gear["chosen"] is False
    r = client.post(f"/wizard/{draft_id}/gear-method", data={"method": "kit"}, follow_redirects=False)
    assert r.status_code == 303
    assert load_draft(draft_id, drafts)["gear_method"] == "kit"
    assert client.post(f"/wizard/{draft_id}/rules", data={}, follow_redirects=False).status_code == 403


def test_buying_under_a_class_with_no_kit_drops_the_kit_choice(tmp_path):
    """Kit chosen, class changed to one with no kit, gold rolled and spent:
    the buy route records buy, so changing back can't add the kit on top."""
    client, draft_id = _kit_draft(tmp_path)
    drafts = tmp_path / "drafts"
    _with_every_book(tmp_path, draft_id)
    _change_class(client, draft_id, "demon_hunter")
    payload = _payload(client, draft_id)
    assert payload["gear"] is None and payload["kit"] is None
    assert _post(client, draft_id, "equipment/roll-gold").status_code == 303
    assert acquire_item(client, f"/wizard/{draft_id}", "torch", mode="buy").status_code == 303
    bought = load_draft(draft_id, drafts)
    assert not {"gear_method", "kit"} & set(bought)
    _change_class(client, draft_id, "fighter")
    payload = _payload(client, draft_id)
    assert payload["gear"]["method"] == "buy" and payload["kit"] is None
    assert _post(client, draft_id, "kit/roll", part="pack.gold").status_code == 400
    assert _post(client, draft_id, "kit/apply").status_code == 400
    assert client.post(f"/wizard/{draft_id}/equipment").status_code == 303
    final = load_draft(draft_id, drafts)
    assert final["gold"] == bought["gold"]
    assert sorted((i["catalog_id"], i["count"]) for i in final["items"]) == [("torch", 6)]
    assert "kit" not in final


def test_kit_gear_is_never_refunded_even_after_a_class_change(tmp_path):
    client, draft_id = _kit_draft(tmp_path)
    drafts = tmp_path / "drafts"
    _with_every_book(tmp_path, draft_id)
    _roll_every_part(client, draft_id)
    assert _post(client, draft_id, "kit/apply").status_code == 303
    for class_id in ("fighter", "demon_hunter"):          # under kit, then a class with no kit
        if class_id != "fighter":
            _change_class(client, draft_id, class_id)
            assert _payload(client, draft_id)["gear"] is None
        assert _payload(client, draft_id)["remove_modes"] == ["drop", "sell"]
        draft = load_draft(draft_id, drafts)
        backpack = next(c for c in draft["containers"] if c["catalog_id"] == "backpack")
        r = _post(client, draft_id, "equipment/remove-container", instance_id=backpack["instance_id"],
                  mode="refund")
        assert r.status_code == 400 and "can't be refunded" in r.text
        torch = next(i for i in draft["items"] if i["catalog_id"] == "torch")
        r = _post(client, draft_id, "inventory/sell", category="item", instance_id=torch["instance_id"],
                  mode="refund")
        assert r.status_code == 400 and "can't be refunded" in r.text
        assert load_draft(draft_id, drafts) == draft


def test_an_applied_kit_keeps_showing_the_class_it_was_rolled_for(tmp_path):
    client, draft_id = _kit_draft(tmp_path)
    _roll_every_part(client, draft_id)
    applied = _payload(client, draft_id)["kit"]["parts"]
    assert _post(client, draft_id, "kit/apply").status_code == 303
    _change_class(client, draft_id, "thief")
    kit = _payload(client, draft_id)["kit"]
    assert kit["applied"] is True
    assert [(p["key"], p["lines"]) for p in kit["parts"]] == [(p["key"], p["lines"]) for p in applied]
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert "thieves_tools" not in {i["catalog_id"] for i in draft["items"]}
    assert sorted(draft["kit"]["parts"]) == sorted(p["key"] for p in applied)


def test_a_part_refuses_what_its_step_doesnt_take(tmp_path):
    client, draft_id = _kit_draft(tmp_path)
    assert _post(client, draft_id, "kit/roll", part="class.fighter.armour").status_code == 303
    before = load_draft(draft_id, tmp_path / "drafts")
    r = _post(client, draft_id, "kit/unpick", part="class.fighter.armour", index=0)
    assert r.status_code == 400 and "is not a choice." in r.text
    r = _post(client, draft_id, "kit/note", part="class.fighter.armour", text="x")
    assert r.status_code == 400 and "takes no note." in r.text
    assert load_draft(draft_id, tmp_path / "drafts") == before


def test_strict_locks_a_choice_pick_by_pick(tmp_path, strict):
    client, draft_id = _fixture_draft(tmp_path)
    drafts = tmp_path / "drafts"
    post = lambda path, **form: _post(client, draft_id, path, **form)
    view = lambda: _part(_payload(client, draft_id)["kit"], "pack.adventuring")
    assert post("gear-method", method="kit").status_code == 303
    assert post("kit/roll", part="pack.adventuring").status_code == 303
    part = view()
    assert part["locked"] is False and part["can_roll"] is True       # the part stays open
    assert [(p["rolled"], p["locked"]) for p in part["picks"]] == [(True, True)]
    before = load_draft(draft_id, drafts)
    r = post("kit/unpick", part="pack.adventuring", index=0)
    assert r.status_code == 400 and "locked in Strict Mode" in r.text
    assert load_draft(draft_id, drafts) == before
    assert post("kit/choose", part="pack.adventuring", row=2).status_code == 303
    assert [(p["rolled"], p["locked"]) for p in view()["picks"]] == [(True, True), (False, False)]
    assert post("kit/unpick", part="pack.adventuring", index=1).status_code == 303   # a chosen pick can go
    for _ in range(3):
        assert post("kit/roll", part="pack.adventuring").status_code == 303
    r = post("kit/roll", part="pack.adventuring")
    assert r.status_code == 400 and "already has 4 picks" in r.text
    part = view()
    assert len(part["picks"]) == 4 and part["can_roll"] is False
    assert post("kit/roll", part="race.fx_kin.trinket").status_code == 303
    assert post("kit/note", part="race.fx_kin.trinket", text="An owl").status_code == 303
    r = post("kit/roll", part="race.fx_kin.trinket")
    assert r.status_code == 400 and "locked in Strict Mode" in r.text


def test_a_part_that_needs_no_roll_refuses_one(tmp_path, strict):
    client, draft_id = _fixture_draft(tmp_path)
    drafts = tmp_path / "drafts"
    assert _post(client, draft_id, "gear-method", method="kit").status_code == 303
    assert _part(_payload(client, draft_id)["kit"], "pack.general")["can_roll"] is False
    before = load_draft(draft_id, drafts)
    r = _post(client, draft_id, "kit/roll", part="pack.general")
    assert r.status_code == 400 and "needs no roll" in r.text
    assert load_draft(draft_id, drafts) == before
    assert _payload(client, draft_id)["gear"]["locked"] is False     # nothing rolled, nothing locked


def test_turning_the_rule_off_clears_a_preselected_kit(tmp_path):
    """Review M6: a pack whose default_method is the kit puts it in force with
    no stored choice; turning Quick equipment off still clears its parts."""
    import copy
    data = copy.copy(ose_data())
    data.quick_equipment = data.quick_equipment.model_copy(update={"default_method": "kit"})
    client, draft_id = _kit_draft(tmp_path)
    _roll_every_part(client, draft_id)
    draft = load_draft(draft_id, tmp_path / "drafts")
    draft.pop("gear_method")
    assert gear_method(draft, data, ["fighter"]) == "kit" and draft["kit"]["parts"]
    _apply_rule_changes(draft, RuleSet(quick_equipment=True), RuleSet(), data)
    assert not (set(EQUIPMENT_KEYS) | {"gear_method"}) & set(draft)


def test_kit_gear_is_never_on_the_receipt(tmp_path):
    """Kit gear was never bought, so it has no full-price Return: the receipt
    starts empty after the kit is applied, and holds only what is bought
    after it."""
    client, draft_id = _kit_draft(tmp_path)
    _roll_every_part(client, draft_id)
    assert _post(client, draft_id, "kit/apply").status_code == 303
    data = _payload(client, draft_id)
    assert data["receipt"] == [] and data["spent_gp"] == 0


def test_kit_then_buying_returns_only_what_was_bought(tmp_path):
    """Gear bought after the kit goes on the receipt; returning it takes back
    the bought units only, even where they merged into a kit stack."""
    import json
    client, draft_id = _kit_draft(tmp_path)
    _roll_every_part(client, draft_id)
    assert _post(client, draft_id, "kit/apply").status_code == 303
    draft = load_draft(draft_id, tmp_path / "drafts")
    draft["gold"] = draft.get("gold", 0) + 20
    save_draft(draft_id, draft, tmp_path / "drafts")
    torches = lambda: sum(i["count"] for i in load_draft(draft_id, tmp_path / "drafts")["items"]  # noqa: E731
                          if i["catalog_id"] == "torch")
    kit_torches = torches()
    line = {"kind": "catalog", "catalog_id": "torch", "count": 6, "material_id": ""}
    r = client.post(f"/wizard/{draft_id}/acquire", data={"line": json.dumps(line), "mode": "buy"})
    assert r.status_code == 303, r.text
    assert torches() == kit_torches + 6
    receipt = _payload(client, draft_id)["receipt"]
    assert [r["catalog_id"] for r in receipt] == ["torch"]
    assert _post(client, draft_id, "acquire/return", line_id=receipt[0]["id"]).status_code == 303
    assert torches() == kit_torches
    assert _payload(client, draft_id)["receipt"] == []
