"""Companion UX rework: carrier removal guard, barding on sale, hire alignment,
and the view-model fields the companion cards / retainer sheet read."""

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.loader import GameData
from aose.engine import retainers as retainers_engine
from aose.engine.storage import holdings_count
from aose.models import (AnimalInstance, CharacterSpec, ClassEntry, CoinStack,
                         ItemInstance, VehicleInstance)
from aose.models.storage import StorageLocation
from aose.sheet.view import _RETAINER_SHEET_EXCLUDE, build_sheet
from aose.web.app import create_app
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
MULE = StorageLocation(kind="animal", id="a1")
CART = StorageLocation(kind="vehicle", id="v1")


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


@pytest.fixture
def client(tmp_path):
    examples = tmp_path / "examples"
    examples.mkdir()
    app = create_app(
        data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
        drafts_dir=tmp_path / "drafts", examples_dir=examples,
        settings_path=tmp_path / "settings.json",
    )
    c = TestClient(app, follow_redirects=False)
    c._dir = tmp_path / "characters"
    return c


def _spec(**kw) -> CharacterSpec:
    base = dict(
        name="Finn",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 13},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=3, hp_rolls=[8, 5, 5])],
        alignment="neutral",
        coins=[CoinStack(denom="gp", count=0)],
    )
    base.update(kw)
    return CharacterSpec(**base)


def _gp(spec):
    return next((s.count for s in spec.coins
                 if s.denom == "gp" and s.location.kind == "carried"), 0)


# ── holdings_count ─────────────────────────────────────────────────────────

def test_holdings_count_counts_cargo_not_worn_tack_or_empty_coin_stacks():
    spec = _spec(
        animals=[AnimalInstance(instance_id="a1", catalog_id="mule")],
        items=[ItemInstance(instance_id="i1", catalog_id="torch", location=MULE),
               ItemInstance(instance_id="i2", catalog_id="torch", location=MULE, equip="armor")],
        coins=[CoinStack(denom="gp", count=5, location=MULE),
               CoinStack(denom="sp", count=0, location=MULE)],
    )
    assert holdings_count(spec, MULE) == 2      # the loose torch + the gp stack
    assert holdings_count(spec, CART) == 0


# ── selling / releasing a carrier ──────────────────────────────────────────

def test_selling_a_loaded_animal_is_refused_and_keeps_it(client):
    save_character("finn", _spec(
        animals=[AnimalInstance(instance_id="a1", catalog_id="mule", name="Biscuit")],
        items=[ItemInstance(instance_id="i1", catalog_id="rope_50ft", location=MULE)],
    ), client._dir)
    r = client.post("/character/finn/animal/remove", data={"instance_id": "a1", "mode": "sell"})
    assert r.status_code == 400
    assert "Biscuit still carries 1 thing" in r.json()["detail"]
    spec = load_character("finn", client._dir)
    assert [a.instance_id for a in spec.animals] == ["a1"]
    assert spec.items[0].location == MULE


def test_selling_a_barded_horse_returns_the_barding(client):
    save_character("finn", _spec(
        animals=[AnimalInstance(instance_id="a1", catalog_id="war_horse",
                                armor_id="horse_barding")],
    ), client._dir)
    r = client.post("/character/finn/animal/remove", data={"instance_id": "a1", "mode": "sell"})
    assert r.status_code == 303
    spec = load_character("finn", client._dir)
    assert spec.animals == []
    assert [(i.catalog_id, i.location.kind) for i in spec.items] == [("horse_barding", "carried")]
    assert _gp(spec) > 0


def test_releasing_a_loaded_vehicle_is_refused_empty_one_goes(client):
    save_character("finn", _spec(
        vehicles=[VehicleInstance(instance_id="v1", catalog_id="cart", hull_max=4)],
        coins=[CoinStack(denom="gp", count=0), CoinStack(denom="sp", count=30, location=CART)],
    ), client._dir)
    r = client.post("/character/finn/vehicle/remove", data={"instance_id": "v1", "mode": "drop"})
    assert r.status_code == 400
    spec = load_character("finn", client._dir)
    spec.coins = [c for c in spec.coins if c.location != CART]
    save_character("finn", spec, client._dir)
    r = client.post("/character/finn/vehicle/remove", data={"instance_id": "v1", "mode": "drop"})
    assert r.status_code == 303
    assert load_character("finn", client._dir).vehicles == []


# ── hiring ─────────────────────────────────────────────────────────────────

def test_hire_class_options_carry_allowed_alignments(data):
    sheet = build_sheet(_spec(), data)
    opts = {o["id"]: o for o in sheet.retainer_class_options}
    assert opts["fighter"]["alignments"] == ["law", "neutral", "chaos"]
    assert opts["assassin"]["alignments"] == ["neutral", "chaos"]


def test_hire_refuses_an_alignment_the_class_forbids(client):
    save_character("finn", _spec(), client._dir)
    r = client.post("/character/finn/retainer/add", data={
        "name": "Vex", "class_id": "assassin", "level": 1, "alignment": "law"})
    assert r.status_code == 400
    r = client.post("/character/finn/retainer/add", data={
        "name": "Vex", "class_id": "assassin", "level": 1, "alignment": "chaos"})
    assert r.status_code == 303
    assert load_character("finn", client._dir).retainers[0].spec.alignment == "chaos"


# ── the retainer sheet's payload ───────────────────────────────────────────

def _with_retainer(data):
    spec = _spec()
    ret = retainers_engine.generate_retainer(
        name="Aldric", class_ids=["fighter"], level=2, race_id="human",
        alignment="law", hiring_spec=spec, data=data)
    spec.retainers.append(ret)
    return spec, ret


def test_retainer_card_carries_its_own_trimmed_sheet(data):
    spec, ret = _with_retainer(data)
    card = build_sheet(spec, data).companions.retainers[0]
    assert card.sheet["name"] == "Aldric"
    assert card.sheet["advancement"][0]["current_level"] == 2
    assert {"abilities", "saves", "attacks", "movement_base"} <= card.sheet.keys()
    assert not (_RETAINER_SHEET_EXCLUDE & card.sheet.keys())


def test_retainer_gear_is_listed_once_and_worn_rows_name_the_instance(data):
    spec, ret = _with_retainer(data)
    worn_ids = {i.instance_id for i in ret.spec.items if i.equip is not None}
    assert worn_ids, "the fighter kit equips something"
    group = next(g for g in build_sheet(spec, data).inventory_groups if g.kind == "retainer")
    assert not worn_ids & {r.instance_id for r in group.loose}
    assert group.equipped_worn                     # fighter kits always wear armour
    for row in group.equipped_worn:
        assert row.item_id in worn_ids and row.catalog_id


# ── retainer treasure (their own) ──────────────────────────────────────────

def _hosted_retainer(client, data, **kw):
    spec, ret = _with_retainer(data)
    for k, v in kw.items():
        setattr(spec, k, v)
    save_character("finn", spec, client._dir)
    return ret.id


def test_coins_and_gems_handed_to_a_retainer_land_in_their_carried_and_come_back(client, data):
    from aose.models import GemStack
    rid = _hosted_retainer(client, data, coins=[CoinStack(denom="gp", count=50)],
                           gems=[GemStack(instance_id="g1", value=100, count=2)])
    move = lambda **f: client.post("/character/finn/inventory/move", data=f)
    assert move(category="coin", denom="gp", src_kind="carried", dest_kind="retainer",
                dest_id=rid, count=10).status_code == 303
    assert move(category="gem", item_id="g1", dest_kind="retainer", dest_id=rid,
                count=1).status_code == 303
    spec = load_character("finn", client._dir)
    ret = spec.retainers[0].spec
    assert {c.location.kind for c in ret.coins} == {"carried"}
    assert [(g.count, g.location.kind) for g in ret.gems] == [(1, "carried")]
    group = next(g for g in build_sheet(spec, data).inventory_groups if g.kind == "retainer")
    assert [g.count for g in group.treasure_gems] == [1]
    # …and back out, from their side
    assert move(category="coin", denom="gp", src_kind="retainer", src_id=rid,
                dest_kind="carried", count=10).status_code == 303
    assert move(category="gem", item_id=ret.gems[0].instance_id, dest_kind="stashed").status_code == 303
    spec = load_character("finn", client._dir)
    assert _gp(spec) == 40 + 10
    assert spec.retainers[0].spec.gems == []
    assert any(g.location.kind == "stashed" for g in spec.gems)


def test_selling_a_retainers_gem_pays_the_retainer(client, data):
    from aose.models import GemStack
    rid = _hosted_retainer(client, data)
    spec = load_character("finn", client._dir)
    spec.retainers[0].spec.gems.append(GemStack(instance_id="rg", value=100, count=1))
    before = _gp(spec.retainers[0].spec)
    save_character("finn", spec, client._dir)
    assert client.post("/character/finn/gems/sell", data={"instance_id": "rg"}).status_code == 303
    spec = load_character("finn", client._dir)
    assert _gp(spec) == 0
    assert _gp(spec.retainers[0].spec) == before + 100
    assert spec.retainers[0].spec.gems == []


def test_retainer_coin_drop_and_convert_use_their_purse(client, data):
    rid = _hosted_retainer(client, data)
    spec = load_character("finn", client._dir)
    spec.retainers[0].spec.coins = [CoinStack(denom="sp", count=30)]
    save_character("finn", spec, client._dir)
    r = client.post("/character/finn/coins/convert", data={
        "loc_kind": "retainer", "loc_id": rid, "frm": "sp", "to": "gp", "count": 20})
    assert r.status_code == 303
    r = client.post("/character/finn/coins/add", data={
        "denom": "sp", "loc_kind": "retainer", "loc_id": rid, "count": -99})
    assert r.status_code == 303
    coins = load_character("finn", client._dir).retainers[0].spec.coins
    assert [(c.denom, c.count) for c in coins] == [("gp", 2)]


def test_stranded_retainer_treasure_is_recovered_on_load():
    from aose.models import GemStack
    from aose.models.character import Retainer
    spec = _spec(coins=[CoinStack(denom="gp", count=7),
                        CoinStack(denom="gp", count=10, location=StorageLocation(kind="retainer", id="x"))],
                 gems=[GemStack(instance_id="g", value=10, count=1,
                                location=StorageLocation(kind="retainer", id="x"))])
    r = Retainer.model_validate({"id": "x", "spec": spec.model_dump(), "loyalty": 7})
    assert [(c.denom, c.count, c.location.kind) for c in r.spec.coins] == [("gp", 17, "carried")]
    assert r.spec.gems[0].location.kind == "carried"


# ── barding from the item ──────────────────────────────────────────────────

def test_worn_barding_row_is_keyed_to_its_modal(data):
    spec = _spec(animals=[AnimalInstance(instance_id="a1", catalog_id="war_horse",
                                         armor_id="horse_barding")])
    group = next(g for g in build_sheet(spec, data).inventory_groups if g.kind == "animal")
    (worn,) = group.equipped_worn
    assert worn.item_id == "a1_barding" == group.equipped[0].instance_id
    assert worn.catalog_id == "horse_barding"


def test_legacy_give_take_routes_are_gone(client, data):
    rid = _hosted_retainer(client, data)
    for verb in ("give", "take"):
        r = client.post(f"/character/finn/retainer/{rid}/{verb}", data={"item_id": "x"})
        assert r.status_code in (404, 405)


def test_retainer_full_sheet_disguises_unidentified_magic(data):
    import json
    from aose.models import MagicItemInstance
    spec, ret = _with_retainer(data)
    ret.spec.magic_items = [MagicItemInstance(instance_id="rr", catalog_id="ring_protection_plus_1",
                                              identified=False)]
    sheet = build_sheet(spec, data)
    blob = json.dumps([sheet.companions.retainers[0].sheet,
                       [g.model_dump() for g in sheet.inventory_groups if g.kind == "retainer"]],
                      default=str)
    real = data.items["ring_protection_plus_1"].name if "ring_protection_plus_1" in data.items \
        else data.magic_items["ring_protection_plus_1"].name
    assert real not in blob
    assert "ring_protection_plus_1" not in blob
