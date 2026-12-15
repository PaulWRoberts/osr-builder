"""Weapon condition: bend/break/destroy, repair, destroyed (CC5 p16; spec §6)."""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.loader import GameData
from aose.engine import equip as equip_engine
from aose.engine import items, shop
from aose.engine.attacks import attack_profiles
from aose.engine.currency import RATES
from aose.models import (CharacterSpec, ClassEntry, CoinStack, ItemInstance,
                         Retainer, RuleSet)
from aose.web.app import create_app
from tests.content_helpers import ALL_SOURCES
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
RULES = RuleSet(weaker_materials=True, dominant_material="bronze",
                content_sources=ALL_SOURCES)
STEEL_WEAKER = RuleSet(weaker_materials=True, content_sources=ALL_SOURCES)


@pytest.fixture(scope="module")
def game_data():
    return GameData.load(DATA_DIR)


def _inst(cid, **kw):
    return ItemInstance(instance_id=uuid4().hex, catalog_id=cid, **kw)


def _spec(items=(), ruleset=None, coins=None):
    return CharacterSpec(
        name="Hero", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10,
                                "CON": 10, "CHA": 10}, race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral", items=list(items), ruleset=ruleset or RuleSet(),
        coins=coins if coins is not None else [CoinStack(denom="gp", count=100)])


def _cp(spec):
    return sum(c.count * RATES[c.denom] for c in spec.coins if c.location.kind == "carried")


def test_bronze_sword_bends_breaks_is_destroyed(game_data):
    sword = _inst("sword", material_id="bronze", equip="main_hand")
    spec = _spec([sword], RULES)
    assert items.breakage_track(sword, game_data) == ["intact", "bent", "broken", "destroyed"]
    seen = []
    for _ in range(3):
        items.damage_weapon(spec, sword.instance_id, game_data)
        seen.append(sword.condition)
    assert seen == ["bent", "broken", "destroyed"]
    assert sword.equip is None
    with pytest.raises(ValueError):
        items.damage_weapon(spec, sword.instance_id, game_data)


def test_bone_spear_breaks_then_destroyed(game_data):
    spear = _inst("spear", material_id="bone")
    spec = _spec([spear], STEEL_WEAKER)
    items.damage_weapon(spec, spear.instance_id, game_data)
    assert spear.condition == "broken"
    items.damage_weapon(spec, spear.instance_id, game_data)
    assert spear.condition == "destroyed"


def test_steel_sword_cannot_be_damaged_and_row_has_no_action(game_data):
    from aose.sheet.view import _instance_row
    sword = _inst("sword")
    spec = _spec([sword])
    assert items.breakage_track(sword, game_data) == []
    with pytest.raises(ValueError):
        items.damage_weapon(spec, sword.instance_id, game_data)
    row = _instance_row(sword, game_data, ruleset=RuleSet())
    assert row.damage_action is None and row.damage_tip == ""


def test_row_damage_action_is_the_next_verb(game_data):
    from aose.sheet.view import _instance_row
    expect = [("sword", "bronze", "intact", "bend"), ("sword", "bronze", "bent", "break"),
              ("sword", "bronze", "broken", "destroy"), ("spear", "bone", "intact", "break"),
              ("spear", "bone", "broken", "destroy"), ("sword", "bronze", "destroyed", None)]
    for cid, mat, cond, verb in expect:
        row = _instance_row(_inst(cid, material_id=mat, condition=cond), game_data,
                            ruleset=RULES)
        assert row.damage_action == verb, (cid, mat, cond)
        assert (row.damage_tip != "") == (verb is not None)
    row = _instance_row(_inst("sword", material_id="bronze"), game_data, ruleset=RULES)
    assert row.damage_tip == ("Weaker material: on a natural 1 attack roll this weapon "
                              "bends (\u22121 attack and damage).")
    assert row.material_id == "bronze" and row.condition == "intact"


def test_repair_bent_spends_third_and_sets_intact(game_data):
    sword = _inst("sword", material_id="bronze", condition="bent")
    spec = _spec([sword], STEEL_WEAKER)   # bronze sword 10 gp x 3/4 = 7.5 gp
    before = _cp(spec)
    items.repair_weapon(spec, sword.instance_id, game_data, STEEL_WEAKER)
    assert sword.condition == "intact" and before - _cp(spec) == 250


def test_repair_broken_spends_half(game_data):
    sword = _inst("sword", material_id="bronze", condition="broken")
    spec = _spec([sword], STEEL_WEAKER)
    before = _cp(spec)
    items.repair_weapon(spec, sword.instance_id, game_data, STEEL_WEAKER)
    assert sword.condition == "intact" and before - _cp(spec) == 375


def test_repair_uses_current_rules_and_row_shows_cost(game_data):
    from aose.sheet.view import _instance_row
    sword = _inst("sword", material_id="bronze", condition="bent")
    row = _instance_row(sword, game_data, ruleset=RULES)       # bronze world: 10 gp
    assert row.repair_cost_gp == pytest.approx(10 / 3, abs=0.01)
    assert _instance_row(_inst("sword", material_id="bronze"), game_data,
                         ruleset=RULES).repair_cost_gp is None


def test_repair_refuses_intact_and_destroyed(game_data):
    for cond in ("intact", "destroyed"):
        sword = _inst("sword", material_id="bronze", condition=cond)
        spec = _spec([sword], RULES)
        with pytest.raises(ValueError):
            items.repair_weapon(spec, sword.instance_id, game_data, RULES)


def test_repair_without_money_raises_and_keeps_condition(game_data):
    sword = _inst("sword", material_id="bronze", condition="broken")
    spec = _spec([sword], RULES, coins=[])
    with pytest.raises(shop.InsufficientFunds):
        items.repair_weapon(spec, sword.instance_id, game_data, RULES)
    assert sword.condition == "broken"


@pytest.mark.parametrize("slot", ["main_hand", "off_hand"])
def test_destroyed_equipped_weapon(game_data, slot):
    from aose.sheet.view import _instance_row
    rules = RULES.model_copy(update={"two_weapon_fighting": True})
    main = _inst("sword", material_id="bronze", equip="main_hand", condition="broken")
    off = _inst("dagger", material_id="bronze", equip="off_hand", condition="broken")
    spec = _spec([main, off], rules)
    victim = main if slot == "main_hand" else off
    items.damage_weapon(spec, victim.instance_id, game_data)
    assert victim.condition == "destroyed" and victim.equip is None
    profiles = attack_profiles(spec, game_data)
    names = [p.name for p in profiles]
    assert not any("destroyed" in n for n in names)
    with pytest.raises(ValueError, match="destroyed weapon cannot be equipped"):
        equip_engine.equip(spec, victim.instance_id, data=game_data, slot=slot,
                           two_weapon=True, eligible=True)
    row = _instance_row(victim, game_data, ruleset=rules)
    assert row.destroyed and not row.equippable
    assert row.cost_gp == 0 and row.sell_gp == 0 and row.damage_action is None
    assert row.repair_cost_gp is None and "(destroyed)" in row.name
    before = _cp(spec)
    shop.sell_instance(spec, victim.instance_id, "sell", game_data)
    assert _cp(spec) == before and victim not in spec.items


# ── pricing carried over from Task 7 ────────────────────────────────────────

def test_enhanced_material_multiplies_local_plain_price(game_data):
    r = RuleSet(weaker_materials=True, dominant_material="bronze",
                enhanced_materials=True, content_sources=ALL_SOURCES)
    # a plain shield (10 gp) is not material-capable: x100, not x5 x100
    assert items.unit_price_cp("shield", "adamantine", game_data, r) == 100000
    assert items.unit_price_cp("shield", "mithral", game_data, r) == 50000
    # a material-capable sword still goes through the local steel price (x5)
    assert items.unit_price_cp("sword", "adamantine", game_data, r) == 500000
    # arrows are not material-capable: unit price is not scaled by table steel
    assert items.unit_price_cp("arrow", "adamantine", game_data, r) == 5000
    assert items.unit_price_cp("arrow", "silver", game_data, r) == 500


def test_build_row_requires_a_ruleset(game_data):
    with pytest.raises(TypeError):
        shop._build_row("sword", 1, game_data)


# ── route ───────────────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path):
    characters_dir = tmp_path / "characters"
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir()
    app = create_app(
        data_dir=DATA_DIR, characters_dir=characters_dir, drafts_dir=tmp_path / "drafts",
        examples_dir=examples_dir, settings_path=tmp_path / "settings.json",
    )
    c = TestClient(app, follow_redirects=False)
    c._characters_dir = characters_dir
    return c


def test_route_damage_then_repair(client):
    sword = _inst("sword", material_id="bronze")
    save_character("hero", _spec([sword], STEEL_WEAKER), client._characters_dir)
    url = "/character/hero/inventory/condition"
    r = client.post(url, data={"instance_id": sword.instance_id, "op": "damage"})
    assert r.status_code == 303 and r.headers["location"] == "/character/hero"
    spec = load_character("hero", client._characters_dir)
    assert spec.items[0].condition == "bent"
    r = client.post(url, data={"instance_id": sword.instance_id, "op": "repair"})
    assert r.status_code == 303
    spec = load_character("hero", client._characters_dir)
    assert spec.items[0].condition == "intact" and _cp(spec) == 10000 - 250


def test_route_errors_are_400(client):
    sword = _inst("sword", material_id="bronze", condition="broken")
    steel = _inst("sword")
    save_character("hero", _spec([sword, steel], STEEL_WEAKER, coins=[]),
                   client._characters_dir)
    url = "/character/hero/inventory/condition"
    assert client.post(url, data={"instance_id": sword.instance_id, "op": "repair"}
                       ).status_code == 400
    assert client.post(url, data={"instance_id": steel.instance_id, "op": "damage"}
                       ).status_code == 400
    assert client.post(url, data={"instance_id": sword.instance_id, "op": "nope"}
                       ).status_code == 400


def test_retainer_route_acts_on_the_retainer(client):
    sword = _inst("sword", material_id="bronze")
    ret_spec = _spec([sword], STEEL_WEAKER)
    pc = _spec([], STEEL_WEAKER)
    pc.retainers = [Retainer(id="r1", spec=ret_spec, loyalty=7)]
    save_character("hero", pc, client._characters_dir)
    r = client.post("/character/hero/retainer/r1/inventory/condition",
                    data={"instance_id": sword.instance_id, "op": "damage"})
    assert r.status_code == 303 and r.headers["location"] == "/character/hero"
    spec = load_character("hero", client._characters_dir)
    assert spec.retainers[0].spec.items[0].condition == "bent"
    r = client.post("/character/hero/retainer/nope/inventory/condition",
                    data={"instance_id": sword.instance_id, "op": "damage"})
    assert r.status_code == 404
