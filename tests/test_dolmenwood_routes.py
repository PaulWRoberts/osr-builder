"""Dolmenwood characters through the real routes (the Phase 2a fix wave): the
Weapon specialist talent names a real weapon (I1), and a retainer equips under
the player character's gates (I2). Rules from the Dolmenwood Player's Book
(DPB; book page)."""
import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.games import Games, pinned_spec
from aose.engine import retainers as retainers_engine
from aose.models import CharacterSpec, ClassEntry, ItemInstance, RuleSet
from aose.paths import DATA_ROOT
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR

SPA = {"X-AOSE-SPA": "1"}
ABILITIES = {"STR": 13, "INT": 10, "WIS": 10, "DEX": 13, "CON": 10, "CHA": 10}


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


@pytest.fixture
def client(tmp_path, games):
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.characters_dir = tmp_path / "characters"
    return c


def _pc(dw, *, race="human", class_id="fighter", level=6, items=()):
    spec = CharacterSpec(
        name="Wren", abilities=dict(ABILITIES), race_id=race, alignment="neutral",
        classes=[ClassEntry(class_id=class_id, level=level, hp_rolls=[8] + [5] * (level - 1))],
        ruleset=RuleSet(game="dolmenwood"),
        items=[ItemInstance(instance_id=f"i_{cid}", catalog_id=cid, equip=slot)
               for cid, slot in items])
    return pinned_spec(spec, dw)


def _talent(client, cid, param):
    return client.post(f"/character/{cid}/talent/add", data={
        "group_id": "combat_talents", "option_id": "weapon_specialist", "param": param})


# --- I1: the Weapon specialist talent --------------------------------------

def test_specialist_resolves_a_weapon_name(client, dw):
    """DPB p64: Weapon specialist, +1 Attack and Damage with the chosen weapon,
    and may be chosen again for another weapon."""
    save_character("pc", _pc(dw, items=[("longsword", "main_hand")]), client.characters_dir)
    assert _talent(client, "pc", "Longsword").status_code == 303
    spec = load_character("pc", client.characters_dir)
    assert spec.weapon_specialisations == ["longsword"]
    row = next(a for a in build_sheet(spec, dw).attacks if a.weapon_id == "longsword")
    # Level 6 attack +4 (DPB p65), STR 13 +1, specialist +1; damage 1d8 + 1 + 1.
    assert row.specialised and row.to_hit_ascending == 6
    assert row.damage == "1d8+2"


def test_specialist_repeat_is_case_insensitive_and_spends_nothing(client, dw):
    save_character("pc", _pc(dw, items=[("longsword", "main_hand")]), client.characters_dir)
    assert _talent(client, "pc", "longsword").status_code == 303
    r = _talent(client, "pc", "LONGSWORD")
    assert r.status_code == 400 and "already taken for that weapon" in r.text
    spec = load_character("pc", client.characters_dir)
    assert spec.weapon_specialisations == ["longsword"]
    assert spec.feature_choices["combat_talents"] == ["weapon_specialist"]


def test_specialist_refuses_what_is_not_a_usable_weapon(client, dw):
    """Free text, a gear id and a Large weapon on a Small kindred (DPB p41)
    are refused; the talent isn't spent."""
    save_character("pc", _pc(dw, race="grimalkin", level=2), client.characters_dir)
    for param in ("my trusty blade", "torches", "longbow"):
        r = _talent(client, "pc", param)
        assert r.status_code == 400 and "choose a weapon" in r.text, param
    spec = load_character("pc", client.characters_dir)
    assert spec.weapon_specialisations == [] and not spec.feature_choices.get("combat_talents")
    assert _talent(client, "pc", "Shortbow").status_code == 303
    assert load_character("pc", client.characters_dir).weapon_specialisations == ["shortbow"]


def test_talent_options_list_the_weapons_by_name(client, dw):
    save_character("pc", _pc(dw, race="grimalkin", level=2), client.characters_dir)
    opts = client.get("/character/pc", headers=SPA).json()["data"]["sheet"]["talent_options"]
    spec_opt = next(o for o in opts["combat_talents"] if o["id"] == "weapon_specialist")
    names = {w["name"] for w in spec_opt["weapons"]}
    assert "Shortbow" in names and "Longbow" not in names        # Small: no Large weapons
    slayer = next(o for o in opts["combat_talents"] if o["id"] == "slayer")
    assert "weapons" not in slayer and slayer["param"]["label"] == "Enemy type"


# --- I2: retainers obey the player character's gates -----------------------

def _with_retainer(client, dw, *, race, class_id, items):
    pc = _pc(dw, level=1)
    ret = retainers_engine.generate_retainer(
        name="Tib", class_ids=[class_id], level=1, race_id=race,
        alignment="neutral", hiring_spec=pc, data=dw)
    ret.spec.items = [ItemInstance(instance_id=f"r_{c}", catalog_id=c) for c in items]
    pc.retainers = [ret]
    save_character("pc", pc, client.characters_dir)
    return ret.id


def test_retainer_kindred_and_class_gates(client, dw):
    """A grimalkin can't use Large weapons (DPB p41); a thief wears light
    armour only (DPB p74)."""
    rid = _with_retainer(client, dw, race="grimalkin", class_id="thief",
                         items=["longbow", "plate_mail", "shortsword", "leather_armour"])
    def equip(iid):
        return client.post(f"/character/pc/retainer/{rid}/equip",
                           data={"category": "item", "instance_id": iid})
    r = equip("r_longbow")
    assert r.status_code == 400 and "Large" in r.text
    assert equip("r_plate_mail").status_code == 400
    assert equip("r_shortsword").status_code == 303
    assert equip("r_leather_armour").status_code == 303
    held = {i.catalog_id: i.equip
            for i in load_character("pc", client.characters_dir).retainers[0].spec.items}
    assert held == {"longbow": None, "plate_mail": None,
                    "shortsword": "main_hand", "leather_armour": "armor"}


# --- 3b fix wave I3: a race-as-class PC's hire takes its race from the class --

@pytest.mark.parametrize("class_id", ["cleric", "fighter"])
@pytest.mark.parametrize("posted_race", ["elf", "grimalkin"])
def test_kindred_class_pc_hires_take_the_race_from_the_class(client, dw, class_id, posted_race):
    """An elf kindred-class PC hires by kindred-class rules, so a hireling's
    kindred comes from its class: an elf can't be a cleric (DPB p37), and a
    fighter hired so is a human with no grimalkin traits, whatever race is posted."""
    pc = _pc(dw, race="elf", class_id="elf", level=3).model_copy(update={"race_method": "demihuman_class"})
    save_character("pc", pc, client.characters_dir)
    r = client.post("/character/pc/retainer/add", data={
        "name": "Tib", "class_id": class_id, "level": "1",
        "race_id": posted_race, "alignment": "neutral"})
    assert r.status_code == 303, r.text
    hired = load_character("pc", client.characters_dir).retainers[0].spec
    assert (hired.race_id, hired.classes[0].class_id) == ("human", class_id)
    kindred_traits = ({f.name for f in dw.races[posted_race].features}
                      - {f.name for f in dw.races["human"].features})
    sheet = build_sheet(hired, dw)
    assert not kindred_traits & {f.name for f in sheet.race_features + sheet.class_features}
