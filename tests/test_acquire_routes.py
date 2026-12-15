"""HTTP tests for the sheet's single POST /character/{id}/acquire endpoint."""
import json

import pytest
from fastapi.testclient import TestClient

from tests.acquire_helpers import acquire
from aose.characters import load_character, save_character
from aose.models import CharacterSpec, ClassEntry, CoinStack
from aose.web.app import create_app
from tests.content_helpers import sources_except
from aose.paths import game_dir

DATA_DIR = game_dir("ose")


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


def _save_hero(client, coins=None):
    spec = CharacterSpec(
        name="Hero", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10,
                                "CON": 10, "CHA": 10}, race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral", coins=coins or [CoinStack(denom="gp", count=100)])
    save_character("hero", spec, client._characters_dir)


def _hero(client):
    return load_character("hero", client._characters_dir)


def _gp(spec):
    return sum(c.count for c in spec.coins if c.denom == "gp")


def test_sheet_add_arrows_gives_twenty(client):
    _save_hero(client)
    r = acquire(client, "/character/hero", kind="catalog", catalog_id="arrow", count=20)
    assert r.status_code == 303
    stacks = [i for i in _hero(client).items if i.catalog_id == "arrow"]
    assert sum(i.count for i in stacks) == 20
    assert _gp(_hero(client)) == 100  # add is free


def test_sheet_buy_charges_and_rejects_partial_bundle(client):
    _save_hero(client)
    r = acquire(client, "/character/hero", mode="buy", kind="catalog",
                catalog_id="arrow", count=7)
    assert r.status_code == 400
    assert not _hero(client).items
    r = acquire(client, "/character/hero", mode="buy", kind="catalog",
                catalog_id="arrow", count=20)
    assert r.status_code == 303
    spec = _hero(client)
    assert sum(i.count for i in spec.items if i.catalog_id == "arrow") == 20
    assert _gp(spec) < 100


def test_buy_companion_with_silver(client):
    _save_hero(client, coins=[CoinStack(denom="sp", count=300)])
    r = acquire(client, "/character/hero", mode="buy", kind="catalog", catalog_id="mule")
    assert r.status_code == 303
    spec = _hero(client)
    assert len(spec.animals) == 1
    assert sum(c.count for c in spec.coins if c.denom == "sp") < 300


def test_sheet_add_enchanted_gem_jewellery_scroll_possession(client):
    _save_hero(client)
    base = "/character/hero"
    lines = [
        dict(kind="enchanted", catalog_id="sword", enchantment_id="sword_plus_1"),
        dict(kind="gem", value=100, count=2, label="ruby"),
        dict(kind="jewellery", value=500, label="ring"),
        dict(kind="possession", text="A map"),
        dict(kind="spell_source", source_kind="scroll", caster_type="arcane",
             spell_ids=["magic_user_sleep"]),
    ]
    for line in lines:
        r = acquire(client, base, **line)
        assert r.status_code == 303, (line, r.text)
    spec = _hero(client)
    assert any(i.enchantment_id for i in spec.items)
    assert sum(g.count for g in spec.gems) == 2
    assert len(spec.jewellery) == 1
    assert len(spec.spell_sources) == 1
    assert spec.other_possessions == ["A map"]


def test_bad_line_json_is_400(client):
    _save_hero(client)
    r = client.post("/character/hero/acquire", data={"line": "{nope", "mode": "add"})
    assert r.status_code == 400
    r = client.post("/character/hero/acquire",
                    data={"line": json.dumps({"kind": "bogus"}), "mode": "add"})
    assert r.status_code == 400
    r = acquire(client, "/character/hero", kind="catalog", catalog_id="no_such_item")
    assert r.status_code == 400


def test_disabled_content_is_403(client):
    spec = CharacterSpec(
        name="Hero", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10,
                                "CON": 10, "CHA": 10}, race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral")
    spec.ruleset.content_sources=sources_except("ose_demonic_grimoire", "carcass_crawler_3")
    save_character("hero", spec, client._characters_dir)
    r = acquire(client, "/character/hero", kind="catalog", catalog_id="brazier_brass")
    assert r.status_code == 403
    # no GM involved: the refusal names the content rules
    assert r.json()["detail"] == "This item is disabled by the content rules."


def test_removed_routes_are_gone(client):
    _save_hero(client)
    for path in ("equipment/buy", "equipment/add", "equipment/add-enchanted", "ammo/add",
                 "spell-sources/add", "gems/add", "jewellery/add", "possessions/add"):
        assert client.post(f"/character/hero/{path}", data={}).status_code in (404, 405)


def test_sheet_payload_has_acquisition_catalog(client):
    _save_hero(client)
    r = client.get("/character/hero", headers={"X-AOSE-SPA": "1"})
    payload = r.json()
    props = payload["data"]
    assert props["acquisition"]["modes"] == ["buy", "add"]
    assert props["acquire_url"] == "/character/hero/acquire"


def test_sheet_payload_serialises_materials(client):
    _save_hero(client)
    payload = client.get("/character/hero", headers={"X-AOSE-SPA": "1"}).json()["data"]
    dagger = next(i for cat in payload["acquisition"]["shop"] for i in cat["items"]
                  if i["id"] == "dagger")
    assert dagger["materials"] == [
        {"id": "", "name": "Steel", "cost_gp": 3.0, "bundle_count": 1, "weight_cn": 10,
         "default": True, "wait": None},
        {"id": "silver", "name": "Silver", "cost_gp": 30.0, "bundle_count": 1, "weight_cn": 10,
         "default": False, "wait": None},
    ]
    bases = [b for e in payload["acquisition"]["enchant"] for b in e["bases"]]
    assert all("materials" in b for b in bases)
