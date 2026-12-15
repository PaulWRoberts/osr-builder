"""Attacking with two weapons in Dolmenwood (DPB p168: "The secondary weapon
must be of Small size"), on OSE's two-weapon rule (PB p240), A85."""
import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.games import Games, pinned_spec
from aose.engine.attacks import attack_profiles
from aose.engine.equip import off_hand_eligible
from aose.models import CharacterSpec, ClassEntry, ItemInstance, RuleSet
from aose.paths import DATA_ROOT
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR

GAMES = Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw():
    return GAMES.get("dolmenwood")


@pytest.fixture(scope="module")
def ose():
    return GAMES.get("ose")


@pytest.fixture
def client_dw(tmp_path):
    app = create_app(games=GAMES, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.characters_dir = tmp_path / "characters"
    return c


def test_small_weapons_go_in_the_off_hand(dw):
    assert off_hand_eligible(dw.items["dagger"]) and off_hand_eligible(dw.items["hand_axe"])
    assert not off_hand_eligible(dw.items["shortsword"])        # Medium
    assert not off_hand_eligible(dw.items["club"])


def test_ose_off_hand_still_by_weight(ose):
    assert ose.items["short_sword"].size is None
    assert off_hand_eligible(ose.items["short_sword"])          # unsized, <= 30cn
    assert off_hand_eligible(ose.items["dagger"])
    assert not off_hand_eligible(ose.items["sword"])


def test_dw_catalogue_binds_two_weapons(dw):
    assert "two_weapon_fighting" not in dw.game.pinned_rules
    group = next(g for g in dw.optional_rules.groups if g.id == "dw_combat")
    row = next(r for r in group.rules if r.id == "dw_two_weapons")
    assert row.setting == "two_weapon_fighting"


def _fighter(dw, on=True):
    spec = CharacterSpec(
        name="Wendel", race_id="human", alignment="neutral",
        abilities={"STR": 13, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        ruleset=RuleSet(game="dolmenwood", two_weapon_fighting=on),
        items=[ItemInstance(instance_id="i_sword", catalog_id="longsword", equip="main_hand"),
               ItemInstance(instance_id="i_dagger", catalog_id="dagger"),
               ItemInstance(instance_id="i_short", catalog_id="shortsword")])
    return pinned_spec(spec, dw)


def test_dw_fighter_wields_two_weapons(client_dw, dw):
    save_character("wendel", _fighter(dw), client_dw.characters_dir)
    solo = {p.name: p for p in attack_profiles(load_character("wendel", client_dw.characters_dir), dw)}
    r = client_dw.post("/character/wendel/inventory/equip",
                       data={"category": "item", "instance_id": "i_short", "slot": "off_hand"})
    assert r.status_code == 400                                  # Medium: not in the off hand
    r = client_dw.post("/character/wendel/inventory/equip",
                       data={"category": "item", "instance_id": "i_dagger", "slot": "off_hand"})
    assert r.status_code == 303
    spec = load_character("wendel", client_dw.characters_dir)
    assert next(i for i in spec.items if i.instance_id == "i_dagger").equip == "off_hand"
    rows = {p.name: p for p in attack_profiles(spec, dw)}
    sword = next(p for p in rows.values() if p.weapon_id == "longsword")
    dagger = next(p for p in rows.values() if p.weapon_id == "dagger")
    sword_solo = next(p for p in solo.values() if p.weapon_id == "longsword")
    assert (sword.hand, dagger.hand) == ("main", "off")
    assert sword.to_hit_ascending == sword_solo.to_hit_ascending - 2
    assert dagger.to_hit_ascending == sword_solo.to_hit_ascending - 4
