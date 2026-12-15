"""A second pack on disk with ids of its own (``tests/fixtures/packs/``).

The twin (``tests/twin.py``) shares OSE's catalogues, so a route that reads the
wrong pack still finds every id. The fixture pack's race, class and items have
``fx_`` ids that no OSE file uses, so here a leak between packs shows up as a
foreign id on a page (or a missing one, as a 4xx or 500).
"""
import json
import re

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_draft, save_draft
from aose.characters.storage import load_character, new_character_id, save_character
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR, FIXTURE_PACK, TWIN_ID, fixture_games

SPA = {"X-AOSE-SPA": "1"}
FX_ITEMS = {"fx_knife", "fx_hide", "fx_lantern"}
# The shop also sells the blank book research rewrites into (too dear to buy
# on starting gold, so the wizard flow above leaves it out).
FX_SHOP = FX_ITEMS | {"fx_blank_book"}
FX_ID = re.compile(r"\bfx_[a-z_]+")


@pytest.fixture(scope="module")
def packs(tmp_path_factory):
    """One copy of both packs for the module (``fixture_games`` reuses it)."""
    return tmp_path_factory.mktemp("packs")


@pytest.fixture
def client(tmp_path, packs):
    """A local app holding OSE and the fixture pack, with ``thorin`` (OSE)
    saved as ``client.ose_id``."""
    games = fixture_games(packs)
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    client = TestClient(app, follow_redirects=False)
    client.characters = tmp_path / "characters"
    client.drafts = tmp_path / "drafts"
    client.ose_id = new_character_id()
    save_character(client.ose_id, load_character("thorin", EXAMPLES_DIR), client.characters)
    return client


def _ose_ids(client):
    """OSE's race, class and item ids: none may reach a fixture page."""
    ose = client.app.state.games.get("ose")
    return set(ose.races) | set(ose.classes) | set(ose.items)


def _strings(value):
    """Every string (keys included) in a JSON payload."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield key
            yield from _strings(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _strings(inner)
    elif isinstance(value, str):
        yield value


def _shop_ids(payload):
    return {item["id"] for shelf in payload["data"]["acquisition"]["shop"] for item in shelf["items"]}


def _new_draft(client, game=None):
    r = client.get("/wizard/new" + (f"?game={game}" if game else ""))
    assert r.status_code == 303, r.text
    return r.headers["location"].strip("/").split("/")[1]


def _fixture_character(client):
    """A Fixture Kin Fixture Warden made through the wizard, carrying one of
    each fixture item; its character id."""
    draft_id = _new_draft(client, TWIN_ID)
    draft = load_draft(draft_id, client.drafts)
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, client.drafts)
    for step, form in (("abilities", {}), ("race", {"race_id": "fx_kin"}),
                       ("class", {"class_id": "fx_warden"}), ("adjust", {}), ("hp/roll", None),
                       ("hp", None), ("identity", {"name": "Wren", "alignment": "law"}),
                       ("equipment/roll-gold", None)):
        r = client.post(f"/wizard/{draft_id}/{step}", data=form)
        assert r.status_code == 303, (step, r.text)
    for item in sorted(FX_ITEMS):
        line = json.dumps({"kind": "catalog", "catalog_id": item, "count": 1})
        r = client.post(f"/wizard/{draft_id}/acquire", data={"line": line, "mode": "buy"})
        assert r.status_code == 303, (item, r.text)
    r = client.post(f"/wizard/{draft_id}/finalize")
    assert r.status_code == 303, r.text
    return r.headers["location"].rsplit("/", 1)[1]


def test_wizard_makes_a_fixture_character_from_its_own_pack(client):
    character_id = _fixture_character(client)
    spec = load_character(character_id, client.characters)
    assert spec.ruleset.game == TWIN_ID
    assert spec.race_id == "fx_kin" and [e.class_id for e in spec.classes] == ["fx_warden"]
    assert {i.catalog_id for i in spec.items} == FX_ITEMS

    payload = client.get(f"/character/{character_id}", headers=SPA).json()
    assert payload["game"]["id"] == TWIN_ID
    sheet = payload["data"]["sheet"]
    assert sheet["class_summary"].startswith("Fixture Warden") and sheet["race_name"] == "Fixture Kin"
    assert [s["label"] for s in sheet["saves"]][:2] == ["Doom", "Ray"]
    # Its sheet and inventory hold only fixture content: no OSE race, class
    # or item id anywhere in the payload, and every fx_ id is the pack's own.
    strings = set(_strings(payload))
    assert not strings & _ose_ids(client)
    pack_ids = {i for p in FIXTURE_PACK.rglob("*.yaml")
                for i in FX_ID.findall(p.read_text(encoding="utf-8"))}
    assert {i for s in strings for i in FX_ID.findall(s)} <= pack_ids


def test_ose_pages_show_no_fixture_id(client):
    draft_id = _new_draft(client)
    for url in (f"/character/{client.ose_id}", "/settings", f"/wizard/{draft_id}/preset",
                f"/wizard/{draft_id}/abilities"):
        r = client.get(url)
        assert r.status_code == 200, url
        assert not FX_ID.search(r.text), url


def test_each_shop_lists_only_its_own_packs_items(client):
    fixture_shop = _shop_ids(client.get(f"/character/{_fixture_character(client)}",
                                        headers=SPA).json())
    assert fixture_shop == FX_SHOP
    ose_shop = _shop_ids(client.get(f"/character/{client.ose_id}", headers=SPA).json())
    assert ose_shop and ose_shop <= _ose_ids(client)
    assert not any(FX_ID.match(i) for i in ose_shop)


def test_character_list_names_each_class_from_its_own_pack(client):
    fixture_id = _fixture_character(client)
    cards = {c["id"]: c for c in client.get("/", headers=SPA).json()["data"]["characters"]}
    assert cards[fixture_id]["class_name"] == "Fixture Warden"
    assert cards[fixture_id]["game_label"] == "Fixture Pack (test)"
    assert cards[client.ose_id]["class_name"] == "Fighter"
    assert cards[client.ose_id]["game_label"] == "Old-School Essentials"


def test_fixture_character_shows_general_skills_as_targets(client):
    character_id = _fixture_character(client)
    payload = client.get(f"/character/{character_id}", headers=SPA).json()
    assert payload["game"]["skills"]["display"] == "target"
    rows = payload["data"]["sheet"]["skills"]
    assert [(r["id"], r["display"]) for r in rows] == [
        ("fx_listen", "Target 4"), ("fx_search", "Target 6"), ("fx_survival", "Target 6")]


def _prowler(client, *, expertise=True, level=2):
    """A Fixture Kin Fixture Prowler saved straight to disk; its character id.
    ``variable_weapon_damage`` stands in for Phase 2's ``skill_expertise``."""
    from aose.models import CharacterSpec, ClassEntry, RuleSet
    data = client.app.state.games.get(TWIN_ID)
    rules = RuleSet(game=TWIN_ID, **{**data.game.pinned_rules, "variable_weapon_damage": expertise})
    spec = CharacterSpec(name="Wren", race_id="fx_kin", alignment="neutral", ruleset=rules,
                         abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 14, "CON": 10, "CHA": 10},
                         classes=[ClassEntry(class_id="fx_prowler", level=level, hp_rolls=[3] * level)])
    character_id = new_character_id()
    save_character(character_id, spec, client.characters)
    return character_id


def _skill_rows(client, character_id):
    payload = client.get(f"/character/{character_id}", headers=SPA).json()
    return {r["id"]: r for r in payload["data"]["sheet"]["skills"]}


def test_second_game_spends_a_skill_point_through_the_route(client):  # 1c review M10
    character_id = _prowler(client)
    assert _skill_rows(client, character_id)["fx_climb"]["display"] == "Target 6"
    r = client.post(f"/character/{character_id}/skills/spend",
                    data={"class_id": "fx_prowler", "skill_id": "fx_climb"})
    assert r.status_code == 303, r.text
    assert _skill_rows(client, character_id)["fx_climb"]["display"] == "Target 5"
    assert load_character(character_id, client.characters).expertise_points == {"fx_prowler": {"fx_climb": 1}}
    r = client.post(f"/character/{character_id}/skills/spend",
                    data={"class_id": "fx_prowler", "skill_id": "open_locks"})
    assert r.status_code == 400
    assert load_character(character_id, client.characters).expertise_points == {"fx_prowler": {"fx_climb": 1}}


def test_second_game_skill_lines_carry_every_modifier_kind(client):  # 1c review I1
    rows = _skill_rows(client, _prowler(client, expertise=False))
    assert [(l["source"], l["effect"], l["conditional"], l["note"]) for l in rows["fx_listen"]["lines"]] == [
        ("Keen Ears", "Target 4 or better", False, "")]
    assert [(l["effect"], l["note"]) for l in rows["fx_survival"]["lines"]] == [("Target 5 or better", "foraging")]
    assert rows["fx_survival"]["display"] == "Target 6"     # a conditional line never moves the headline


def test_second_game_print_sheet_spells_out_conditional_skills(client):  # 1c review M4
    html = client.get(f"/character/{_prowler(client)}/print").text
    section = html.split("<h2>Skills</h2>", 1)[1].split("</section>", 1)[0]
    assert "Search Target 6&dagger;" in section or "Search Target 6†" in section
    assert "Search: Target −1 — in woods (Keen Ears)" in section
    assert "Survival: Target 5 or better — foraging (Keen Ears)" in section


def test_no_bx_pack_hides_core_content(client):
    """A pack without the Basic/Expert split has no "Core content" choice (the
    settings page and its payload), while OSE keeps it."""
    assert "Core content" not in client.get(f"/settings?game={TWIN_ID}&new=1").text
    assert "Core content" in client.get("/settings?new=1").text
