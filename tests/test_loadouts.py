"""Weapon loadouts (sets I and II): engine, routes, sheet view, campaign privacy."""

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.loader import GameData
from aose.engine import loadouts
from aose.engine.equip import WieldError
from aose.models import CharacterSpec, ClassEntry, ItemInstance, Loadout
from aose.models.storage import StorageLocation
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
DATA = GameData.load(DATA_DIR)
STASHED = StorageLocation(kind="stashed")


def _spec(class_id="fighter", items=(), **kw):
    return CharacterSpec(
        name="Hild", race_id="human", alignment="neutral",
        abilities={"STR": 12, "INT": 10, "WIS": 10, "DEX": 12, "CON": 10, "CHA": 10},
        classes=[ClassEntry(class_id=class_id, level=1, hp_rolls=[6])],
        items=list(items), **kw)


def _armed():
    """Sword and shield in hand, a crossbow carried, mail worn."""
    return _spec(items=[
        ItemInstance(instance_id="sword", catalog_id="sword", equip="main_hand"),
        ItemInstance(instance_id="shield", catalog_id="shield", equip="off_hand"),
        ItemInstance(instance_id="xbow", catalog_id="crossbow"),
        ItemInstance(instance_id="mail", catalog_id="chain_mail", equip="armor"),
    ])


def _hands(spec):
    return {i.equip: i.instance_id for i in spec.items if i.equip}


# --- model -----------------------------------------------------------------

def test_every_character_has_two_empty_sets():
    spec = _spec()
    assert spec.loadouts == [Loadout(), Loadout()]
    assert all(loadouts.is_empty(lo) for lo in spec.loadouts)


def test_exactly_two_sets():
    with pytest.raises(ValueError):
        _spec(loadouts=[Loadout()])


# --- engine ----------------------------------------------------------------

def test_save_records_the_hands_by_instance_id():
    spec = _armed()
    loadouts.save(spec, 1)
    assert spec.loadouts[0] == Loadout(main_hand="sword", off_hand="shield")
    assert spec.loadouts[1] == Loadout()


def test_saving_empty_hands_empties_the_set():
    spec = _armed()
    loadouts.save(spec, 2)
    for i in spec.items:
        if i.equip in ("main_hand", "off_hand"):
            i.equip = None
    loadouts.save(spec, 2)
    assert loadouts.is_empty(spec.loadouts[1])


def test_apply_switches_hands_and_leaves_armour_alone():
    spec = _armed()
    loadouts.save(spec, 1)
    spec.loadouts[1] = Loadout(main_hand="xbow")
    loadouts.apply(spec, DATA, 2)
    assert _hands(spec) == {"main_hand": "xbow", "armor": "mail"}
    loadouts.apply(spec, DATA, 1)
    assert _hands(spec) == {"main_hand": "sword", "off_hand": "shield", "armor": "mail"}


def test_matches_only_the_set_in_hand():
    spec = _armed()
    loadouts.save(spec, 1)
    spec.loadouts[1] = Loadout(main_hand="xbow")
    assert loadouts.matches(spec, spec.loadouts[0])
    assert not loadouts.matches(spec, spec.loadouts[1])


def test_an_empty_set_never_matches_and_applying_it_does_nothing():
    spec = _spec(items=[ItemInstance(instance_id="sword", catalog_id="sword")])
    assert not loadouts.matches(spec, spec.loadouts[0])      # empty hands too
    before = spec.model_copy(deep=True)
    loadouts.apply(spec, DATA, 1)
    assert spec == before


def test_ammo_stays_loaded_through_a_switch():
    spec = _armed()
    spec.items.append(ItemInstance(instance_id="bolts", catalog_id="crossbow_bolt", count=10))
    loadouts.save(spec, 1)
    spec.loadouts[1] = Loadout(main_hand="xbow")
    loadouts.apply(spec, DATA, 2)
    next(i for i in spec.items if i.instance_id == "xbow").loaded_ammo_id = "bolts"
    loadouts.apply(spec, DATA, 1)
    loadouts.apply(spec, DATA, 2)
    assert next(i for i in spec.items if i.instance_id == "xbow").loaded_ammo_id == "bolts"


def test_a_failed_apply_changes_nothing():
    spec = _armed()
    loadouts.save(spec, 1)
    spec.loadouts[1] = Loadout(main_hand="xbow", off_hand="shield")   # both hands full
    before = spec.model_copy(deep=True)
    with pytest.raises(WieldError):
        loadouts.apply(spec, DATA, 2)
    assert spec == before


def test_a_stashed_item_refuses_with_the_equip_error():
    spec = _armed()
    spec.loadouts[1] = Loadout(main_hand="xbow")
    next(i for i in spec.items if i.instance_id == "xbow").location = STASHED
    with pytest.raises(ValueError, match="Only carried items can be equipped"):
        loadouts.apply(spec, DATA, 2)
    assert _hands(spec)["main_hand"] == "sword"


def test_a_missing_item_names_the_set():
    spec = _armed()
    spec.loadouts[1] = Loadout(main_hand="gone")
    with pytest.raises(ValueError, match="weapon set II"):
        loadouts.apply(spec, DATA, 2)
    assert _hands(spec)["main_hand"] == "sword"


def test_class_gates_apply():
    spec = _spec("magic_user", items=[
        ItemInstance(instance_id="dagger", catalog_id="dagger", equip="main_hand"),
        ItemInstance(instance_id="sword", catalog_id="sword")])
    spec.loadouts[1] = Loadout(main_hand="sword")
    with pytest.raises(ValueError, match="cannot use"):
        loadouts.apply(spec, DATA, 2)
    assert _hands(spec) == {"main_hand": "dagger"}


def test_an_unidentified_item_is_named_the_disguised_way():
    spec = _spec("magic_user", items=[
        ItemInstance(instance_id="blade", catalog_id="sword", enchantment_id="sword_plus_1",
                     identified=False)])
    spec.loadouts[0] = Loadout(main_hand="blade")
    with pytest.raises(ValueError) as caught:
        loadouts.apply(spec, DATA, 1)
    assert "+1" not in str(caught.value)


def test_off_hand_weapon_goes_in_after_the_main_hand():
    spec = _spec(items=[
        ItemInstance(instance_id="a", catalog_id="sword"),
        ItemInstance(instance_id="b", catalog_id="dagger")])
    spec.ruleset.two_weapon_fighting = True
    spec.loadouts[0] = Loadout(main_hand="a", off_hand="b")
    loadouts.apply(spec, DATA, 1)
    assert _hands(spec) == {"main_hand": "a", "off_hand": "b"}


def test_there_is_no_third_set():
    with pytest.raises(ValueError):
        loadouts.save(_spec(), 3)


# --- sheet view ------------------------------------------------------------

def test_sheet_lights_the_set_in_hand_and_dims_an_empty_one():
    spec = _armed()
    loadouts.save(spec, 1)
    sets = build_sheet(spec, DATA).weapon_sets
    assert [(s.numeral, s.empty, s.active) for s in sets] == [
        ("I", False, True), ("II", True, False)]


# --- campaign privacy ------------------------------------------------------

def test_loadouts_are_left_out_of_the_campaign_projection():
    from aose.campaigns.projection import CHARACTER_FIELDS, campaign_spec
    assert "loadouts" not in CHARACTER_FIELDS
    spec = _armed()
    loadouts.save(spec, 1)
    assert campaign_spec(spec).loadouts == [Loadout(), Loadout()]


# --- routes ----------------------------------------------------------------

@pytest.fixture
def client(tmp_path):
    (tmp_path / "examples").mkdir()
    app = create_app(
        data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
        drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
        settings_path=tmp_path / "settings.json")
    c = TestClient(app, follow_redirects=False)
    c._characters_dir = tmp_path / "characters"
    return c


def test_routes_save_then_apply(client):
    save_character("hild", _armed(), client._characters_dir)
    r = client.post("/character/hild/loadout/1/save")
    assert r.status_code == 303 and r.headers["location"] == "/character/hild"
    spec = load_character("hild", client._characters_dir)
    spec.loadouts[1] = Loadout(main_hand="xbow")
    save_character("hild", spec, client._characters_dir)

    assert client.post("/character/hild/loadout/2/apply").status_code == 303
    assert _hands(load_character("hild", client._characters_dir))["main_hand"] == "xbow"
    assert client.post("/character/hild/loadout/1/apply").status_code == 303
    assert _hands(load_character("hild", client._characters_dir)) == {
        "main_hand": "sword", "off_hand": "shield", "armor": "mail"}


def test_route_refusal_is_a_400_and_saves_nothing(client):
    spec = _armed()
    spec.loadouts[1] = Loadout(main_hand="xbow", off_hand="shield")
    save_character("hild", spec, client._characters_dir)
    r = client.post("/character/hild/loadout/2/apply")
    assert r.status_code == 400
    assert _hands(load_character("hild", client._characters_dir))["main_hand"] == "sword"


def test_route_rejects_a_third_set(client):
    save_character("hild", _armed(), client._characters_dir)
    assert client.post("/character/hild/loadout/3/save").status_code == 404
    assert client.post("/character/hild/loadout/0/apply").status_code == 404


def test_sheet_markup_offers_the_switch_and_the_save_popover(client):
    save_character("hild", _armed(), client._characters_dir)
    client.post("/character/hild/loadout/1/save")
    html = client.get("/character/hild").text
    assert 'action="/character/hild/loadout/1/apply"' in html
    assert 'formaction="/character/hild/loadout/1/apply"' in html
    assert 'formaction="/character/hild/loadout/2/apply"' not in html   # II is empty
    assert 'aria-disabled="true"' in html and 'aria-pressed="true"' in html
    assert 'id="pop-weapon-sets"' in html
    assert 'action="/character/hild/loadout/1/save"' in html
    assert 'formaction="/character/hild/loadout/2/save"' in html
    assert "Weapon sets" in html                   # on screen it is never a "loadout"
