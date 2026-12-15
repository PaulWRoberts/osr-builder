"""Dolmenwood's horses, hounds, tack, vehicles, special metals and coins
(DW p119-123 / PDF 121-125; plan 2b Task 5).

Animal stat blocks print their own saves and attack bonus, and the pack has no
monster tables, so the Companions tab reads the catalogue's values."""
import json
from fractions import Fraction

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.games import Games, pinned_spec
from aose.data.loader import _load_materials, _validate_animal_stats
from aose.engine import companions
from aose.engine.items import unit_price_cp
from aose.engine.shop import spend_cp
from aose.models import (AnimalInstance, CharacterSpec, ClassEntry, CoinStack,
                         ItemInstance, RuleSet)
from aose.paths import DATA_ROOT
from aose.sheet.companions_view import companions_block
from aose.sheet.view import build_sheet
from aose.web.app import create_app

SPA = {"X-AOSE-SPA": "1"}
DOOM_12 = {"death": 12, "wands": 13, "paralysis": 14, "breath": 15, "spells": 16}
DOOM_11 = {"death": 11, "wands": 12, "paralysis": 13, "breath": 14, "spells": 15}


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


def dw_character(dw, *, class_id="fighter", coins=None, **kw) -> CharacterSpec:
    spec = CharacterSpec(
        name="Wren",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id=class_id, level=1, hp_rolls=[6])],
        alignment="neutral",
        ruleset=RuleSet(game="dolmenwood", **kw.pop("rules", {})),
        coins=[CoinStack(denom=d, count=n) for d, n in (coins or {}).items()],
        **kw,
    )
    return pinned_spec(spec, dw)


# --- the catalogue (DW p120-123) --------------------------------------------

def test_horses_carry_coins_and_slots(dw):
    prancer = dw.items["prigwort_prancer"]
    assert prancer.cost_gp == 75 and prancer.movement == "240' (80')"
    # Load 3,000 at normal Speed; double at half Speed (p120).
    assert prancer.max_load_unencumbered_cn == 3000
    assert prancer.max_load_encumbered_cn == 6000
    assert prancer.movement_encumbered == "120' (40')"
    assert dw.items["dapple_doff"].draft_units == 2 and dw.items["mule"].draft_units == 1
    assert dw.items["charger"].draft_units is None

    spec = dw_character(dw, rules={"encumbrance": "slots"},
                        animals=[AnimalInstance(instance_id="h1", catalog_id="prigwort_prancer")])
    slots = companions.animal_status(spec, spec.animals[0], dw).slots
    assert slots.capacity == 6000 // 100 and slots.unencumbered == 3000 // 100


def test_every_animal_prints_its_own_saves_and_attack(dw):
    animals = [i for i in dw.items.values() if i.item_type == "animal"]
    assert len(animals) == 14
    assert all(a.saves is not None and a.attack_bonus is not None for a in animals)
    assert dw.monster_saves == {} and dw.monster_attack_matrix == {}


def test_vehicles(dw):
    cart, barge, raft = dw.items["cart"], dw.items["barge"], dw.items["raft"]
    assert (cart.ac, cart.cargo_capacity_cn, cart.team.double_capacity_cn) == (9, 10000, 20000)
    assert cart.movement == "90' (30')" and cart.team.min_units == 2
    assert dw.items["wagon"].team.double_capacity_cn == 40000
    assert (barge.ac, barge.hull_points, barge.cargo_capacity_cn) == (8, "1d20+20", 160000)
    assert raft.per_section and raft.cost_gp == 100 and raft.cargo_capacity_cn == 50000


# --- the Companions tab -----------------------------------------------------

@pytest.fixture
def dw_client(tmp_path, games):
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=tmp_path / "examples", seed_from_examples=False)
    client = TestClient(app, follow_redirects=False)
    client.characters = tmp_path / "characters"
    return client


def _acquire(client, cid, catalog_id, mode):
    line = {"kind": "catalog", "catalog_id": catalog_id, "count": 1}
    return client.post(f"/character/{cid}/acquire",
                       data={"line": json.dumps(line), "mode": mode})


def test_hunter_adds_a_hound_companion(dw_client, dw):
    save_character("wren", dw_character(dw, class_id="hunter", coins={"gp": 300}),
                   dw_client.characters)
    assert _acquire(dw_client, "wren", "bloodhound", "add").status_code == 303
    assert _acquire(dw_client, "wren", "charger", "buy").status_code == 303

    spec = load_character("wren", dw_client.characters)
    assert [a.catalog_id for a in spec.animals] == ["bloodhound", "charger"]
    assert sum(c.count for c in spec.coins if c.denom == "gp") == 50   # 300 - 250 (p120)

    r = dw_client.get("/character/wren", headers=SPA)
    assert r.status_code == 200, r.text
    hound, charger = r.json()["data"]["sheet"]["companions"]["animals"]
    # Bloodhound: Level 2 AC 13 Saves D12 R13 H14 B15 S16 Att Bite (+1, 1d6) (p122).
    assert hound["ac_ascending"] == 13 and hound["hp_max"] == 9
    assert hound["saves"] == DOOM_12
    assert (hound["attack_bonus"], hound["thac0"]) == (1, 18)
    assert hound["movement"] == "150' (50')"
    # Charger: Level 3 Saves D11 R12 H13 B14 S15 Att 2 hooves (+2, 1d6) (p120).
    assert charger["saves"] == DOOM_11 and charger["attack_bonus"] == 2


def test_every_horse_notes_the_rider_weight(dw):
    """Review M5: DPB p120 counts a Small rider as 1,200 coins and a Medium one
    as 1,700. The load isn't modelled, so each horse's traits say so."""
    horses = ("charger", "dapple_doff", "hop_clopper", "mule", "prigwort_prancer", "yellow_flank")
    for horse in horses:
        rider = dw.items[horse].traits[0]
        assert rider.startswith("Rider weight:") and "1,200" in rider and "1,700" in rider, horse


def test_companion_sheet_shows_dolmenwood_ac_and_speed(dw_client, dw):
    """Review I7: Dolmenwood prints one AC and Speed (DPB p120: a charger is
    AC 12, Speed 40), so the companion card shows "12" and "Speed 40", not
    OSE's "7 [12]" and "120' (40')"."""
    import re
    save_character("wren", dw_character(dw, coins={"gp": 300}), dw_client.characters)
    assert _acquire(dw_client, "wren", "charger", "buy").status_code == 303
    charger = load_character("wren", dw_client.characters).animals[0]
    html = dw_client.get("/character/wren").text
    card = html.split(f'id="modal-companion-{charger.instance_id}"', 1)[1].split('id="modal-', 1)[0]
    stats = dict(re.findall(r'<span class="cap">([^<]+)</span><span class="num">([^<]*)', card))
    assert stats["AC"] == "12" and stats["Move"] == "Speed 40"
    assert "7 [12]" not in card and "120' (40')" not in card
    glance = re.search(r'Charger.*?<span class="cap">AC</span> <span class="num">([^<]*)', html, re.S)
    assert glance.group(1) == "12"


def test_dog_armour_and_barding_add_two_to_ac(dw):
    spec = dw_character(dw, animals=[
        AnimalInstance(instance_id="d1", catalog_id="pisker", armor_id="dog_armour"),
        AnimalInstance(instance_id="h1", catalog_id="mule", armor_id="horse_barding")])
    dog, mule = companions_block(spec, dw).animals
    assert dog.ac_ascending == 11 + 2 and mule.ac_ascending == 12 + 2   # +2 AC (p120, p123)


# --- cold iron and silver (DW p119) -----------------------------------------

def test_cold_iron_and_silver_prices(dw):
    rules = RuleSet(game="dolmenwood")
    base = lambda i: unit_price_cp(i, None, dw, rules)
    assert unit_price_cp("longsword", "cold_iron", dw, rules) == 2 * base("longsword")
    assert unit_price_cp("dagger", "silver", dw, rules) == 10 * base("dagger")


def test_cold_iron_shortsword_does_one_less_damage(dw):
    spec = dw_character(dw, items=[ItemInstance(instance_id="s1", catalog_id="shortsword",
                                                material_id="cold_iron", equip="main_hand")])
    sword = next(a for a in build_sheet(spec, dw).attacks if a.weapon_id == "shortsword")
    assert sword.damage == "1d6-1"   # against all but fairies and demi-fey (p119)
    assert any("fairies" in n for n in sword.notes)


def test_wooden_weapons_take_no_special_metal(dw):
    from aose.engine.materials import available_materials
    rules = RuleSet(game="dolmenwood")
    assert available_materials(dw.items["club"], rules, dw) == []
    assert {m.id for m in available_materials(dw.items["spear"], rules, dw)} == {"cold_iron", "silver"}


def test_ammunition_takes_cold_iron_and_silver_but_launchers_do_not(dw):
    """Ruling A64 (user): arrows, quarrels and sling stones may be cold iron
    (x2) or silver (x10), priced from the singles (p118: an arrow 25cp, a
    quarrel 5sp; sling stones are free). Bows, crossbows and slings may not."""
    from aose.engine.materials import available_materials
    rules = RuleSet(game="dolmenwood")
    for ammo in ("arrows", "quarrels", "sling_stones"):
        assert {m.id for m in available_materials(dw.items[ammo], rules, dw)} == {
            "cold_iron", "silver"}, ammo
    for launcher in ("shortbow", "longbow", "crossbow", "sling"):
        assert available_materials(dw.items[launcher], rules, dw) == [], launcher
    prices = {(a, m): unit_price_cp(a, m, dw, rules)
              for a in ("arrows", "quarrels", "sling_stones") for m in ("cold_iron", "silver")}
    assert prices == {("arrows", "cold_iron"): 50, ("arrows", "silver"): 250,
                      ("quarrels", "cold_iron"): 100, ("quarrels", "silver"): 500,
                      ("sling_stones", "cold_iron"): 0, ("sling_stones", "silver"): 0}


def test_a_bow_loaded_with_cold_iron_arrows_does_one_less_damage(dw):
    spec = dw_character(dw, class_id="hunter", items=[
        ItemInstance(instance_id="b1", catalog_id="longbow", equip="main_hand",
                     loaded_ammo_id="a1"),
        ItemInstance(instance_id="a1", catalog_id="arrows", count=5, material_id="cold_iron")])
    bow = next(a for a in build_sheet(spec, dw).attacks if a.weapon_id == "longbow")
    assert bow.damage == "1d6-1"                                 # p119, as a cold iron sword
    assert any("fairies" in n for n in bow.notes)
    spec.items[1].material_id = "silver"
    bow = next(a for a in build_sheet(spec, dw).attacks if a.weapon_id == "longbow")
    assert bow.damage == "1d6" and any("silver" in n.lower() for n in bow.notes)


def test_a_steel_multiplier_pack_needs_no_price_table(tmp_path):
    (tmp_path / "materials.yaml").write_text(
        "materials:\n"
        "  - {id: silver, name: Silver, applies_to: {include: [any_weapon]},\n"
        "     effects: {weapon: {}}, price: {kind: steel_multiplier, multiplier: 10}}\n",
        encoding="utf-8")
    materials, table = _load_materials(tmp_path, {})
    assert set(materials) == {"silver"} and table == {"steel": {"steel": Fraction(1)}}


def test_a_weaker_material_still_needs_the_full_table(tmp_path):
    (tmp_path / "materials.yaml").write_text(
        "materials:\n"
        "  - {id: bone, name: Bone, applies_to: {include: [any_weapon]},\n"
        "     effects: {weapon: {}}, price: {kind: dominant_table}}\n",
        encoding="utf-8")
    with pytest.raises(ValueError, match="price_table"):
        _load_materials(tmp_path, {})


def test_an_animal_without_saves_needs_the_monster_tables(games):
    ose_mule = games.get("ose").items["mule"]
    with pytest.raises(ValueError, match="no saves"):
        _validate_animal_stats({"mule": ose_mule}, {}, {})
    _validate_animal_stats({"mule": ose_mule}, {"1-3": {}}, {"up_to_1": {}})


# --- coins (DW p116) ---------------------------------------------------------

def test_dolmenwood_purchase_never_makes_electrum(dw):
    spec = dw_character(dw, coins={"pp": 1})
    spend_cp(spec, 150)   # 1 pp for a 1.5 gp item
    assert {c.denom for c in spec.coins} <= {"pp", "gp", "sp", "cp"}
    assert sum(c.count * {"gp": 100, "sp": 10, "cp": 1}.get(c.denom, 0)
               for c in spec.coins) == 350
