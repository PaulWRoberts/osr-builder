"""Switchable feature states (aose/engine/states.py): the sheet's on/off
toggles for Drunken Fighting (CC6 Dwarf Brewmaster), knight Mounted Combat and
Light Sensitivity. While on, a stated feature's grants fold into the real
numbers; while off they are situational lines. Bonus hit points are rolled on,
soak damage first and drop off; a clears-on-rest state ends at a night's rest."""
import random
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.loader import GameData
from aose.engine import death, hp, states
from aose.engine.armor_class import armor_class
from aose.engine.attacks import attack_modifiers_detail, attack_profiles
from aose.engine.saves import saving_throws
from aose.models import CharacterSpec, ClassEntry, FeatureState, RuleSet
from aose.models.character import ItemInstance
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from tests.conftest import set_strict
from tests.settings_helpers import use_ruleset
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
CC6 = RuleSet(demihumans="demihuman_classes", content_sources=["carcass_crawler_6"])


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def brewer(level=4, **kw) -> CharacterSpec:
    return CharacterSpec(
        name="Brew",
        abilities={"STR": 13, "INT": 10, "WIS": 10, "DEX": 10, "CON": 12, "CHA": 9},
        race_id="dwarf",
        classes=[ClassEntry(class_id="dwarf_brewmaster", level=level, hp_rolls=[5] * level)],
        alignment="neutral", ruleset=CC6,
        items=[ItemInstance(instance_id="axe", catalog_id="battle_axe", equip="main_hand")],
        **kw,
    )


def _plus(damage: str) -> int:
    """The flat bonus on a damage string: "1d6+3" -> 3, "1d6" -> 0."""
    _, _, tail = damage.partition("+")
    return int(tail or 0)


def _axe(spec, data):
    return next(a for a in attack_profiles(spec, data) if a.weapon_id == "battle_axe")


# ── model ──────────────────────────────────────────────────────────────────

def test_bonus_hp_must_be_dice():
    with pytest.raises(ValueError):
        FeatureState(id="x", name="X", bonus_hp={1: "lots"})


# ── modifiers ──────────────────────────────────────────────────────────────

def test_drunk_off_is_situational(data):
    spec = brewer()
    assert [o.state.id for o in states.offered_states(spec, data)] == ["drunk"]
    sober_axe = _axe(spec, data)
    assert saving_throws(spec, data)["death"] == 6
    notes = {l.note: l.bonus for l in attack_modifiers_detail(spec, data).lines if l.conditional}
    assert notes == {"while drunk": -1}
    assert _plus(sober_axe.damage) == 1                          # STR 13 only


def test_drunk_on_applies_to_real_numbers(data):
    spec = brewer(level=4)
    sober = _axe(spec, data)
    states.set_state(spec, data, "drunk", True, rng=random.Random(1))
    drunk = _axe(spec, data)
    assert drunk.to_hit_thac0 == sober.to_hit_thac0 + 1        # −1 to hit
    assert _plus(drunk.damage) == _plus(sober.damage) + 2        # +2 melee at 4th
    assert saving_throws(spec, data)["death"] == 7               # −1 to saves
    assert not any(l.conditional for l in attack_modifiers_detail(spec, data).lines)


def test_drunk_damage_at_8th(data):
    spec = brewer(level=8)
    sober = _plus(_axe(spec, data).damage)
    states.set_state(spec, data, "drunk", True, rng=random.Random(1))
    assert _plus(_axe(spec, data).damage) == sober + 3


def test_unknown_state_is_refused(data):
    with pytest.raises(states.StateError):
        states.set_state(brewer(), data, "mounted", True)


# ── bonus hit points ───────────────────────────────────────────────────────

@pytest.mark.parametrize("level,dice", [(1, "1d4"), (4, "2d4"), (8, "3d4")])
def test_bonus_hp_dice_by_level(data, level, dice):
    assert states.offered_states(brewer(level), data)[0].bonus_hp_dice == dice


def test_bonus_hp_soak_damage_first_and_drop_off(data):
    spec = brewer(level=4)
    base = hp.current_hp(spec, data)
    rolled = states.set_state(spec, data, "drunk", True, rng=random.Random(3))
    assert 2 <= rolled <= 8
    assert hp.current_hp(spec, data) == base + rolled              # above max
    death.take_damage(spec, data, 1)
    assert spec.damage_taken == 0 and states.bonus_hp(spec) == rolled - 1
    death.take_damage(spec, data, rolled + 1)                      # spills over
    assert spec.damage_taken == 2 and states.bonus_hp(spec) == 0
    states.set_state(spec, data, "drunk", False)
    assert spec.active_states == [] and spec.state_hp == {}
    assert hp.current_hp(spec, data) == base - 2


def test_sobering_loses_unspent_bonus_hp(data):
    spec = brewer(level=1)
    spec.damage_taken = 3
    states.set_state(spec, data, "drunk", True, rng=random.Random(0))
    states.set_state(spec, data, "drunk", False)
    assert spec.damage_taken == 3 and hp.current_hp(spec, data) == hp.max_hp(spec, data) - 3


def test_switching_on_twice_does_not_reroll(data):
    spec = brewer()
    first = states.set_state(spec, data, "drunk", True, rng=random.Random(5))
    assert states.set_state(spec, data, "drunk", True) is None
    assert spec.state_hp == {"drunk": first}


def test_rest_sobers(data):
    spec = brewer()
    states.set_state(spec, data, "drunk", True, rng=random.Random(5))
    states.end_states_on_rest(spec, data)
    assert spec.active_states == [] and spec.state_hp == {}


# ── other stated features ──────────────────────────────────────────────────

def test_knight_mounted_toggle(data):
    spec = CharacterSpec(
        name="K", abilities={"STR": 13, "INT": 10, "WIS": 10, "DEX": 10, "CON": 13, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="knight", level=1, hp_rolls=[6])],
        alignment="law", ruleset=RuleSet(),
        items=[ItemInstance(instance_id="s", catalog_id="sword", equip="main_hand")])
    on_foot = attack_profiles(spec, data)[0].to_hit_thac0
    states.set_state(spec, data, "mounted", True)
    assert attack_profiles(spec, data)[0].to_hit_thac0 == on_foot - 1
    # Mounted doesn't clear on rest.
    states.end_states_on_rest(spec, data)
    assert spec.active_states == ["mounted"]


def test_light_sensitivity_toggle(data):
    spec = CharacterSpec(
        name="D", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="drow", classes=[ClassEntry(class_id="drow", level=1, hp_rolls=[4])],
        alignment="chaos", ruleset=RuleSet(demihumans="demihuman_classes"))
    dark = armor_class(spec, data)[0]
    states.set_state(spec, data, "bright_light", True)
    assert armor_class(spec, data)[0] == dark + 1                    # −1 AC (descending)


# ── sheet + route ──────────────────────────────────────────────────────────

def test_sheet_payload(data):
    spec = brewer(level=4)
    sheet = build_sheet(spec, data)
    (st,) = sheet.states
    assert (st.id, st.name, st.on, st.bonus_hp_dice) == ("drunk", "Drunk", False, "2d4")
    assert st.sources == ["Drunken Fighting"] and sheet.bonus_hp == 0
    spec.active_states, spec.state_hp = ["drunk"], {"drunk": 5}
    sheet = build_sheet(spec, data)
    assert sheet.states[0].on and sheet.states[0].bonus_hp_left == 5
    assert sheet.bonus_hp == 5 and sheet.current_hp == sheet.max_hp + 5


@pytest.fixture
def client(tmp_path, monkeypatch):
    set_strict(monkeypatch, False)
    settings_path = tmp_path / "settings.json"
    use_ruleset(settings_path, CC6)
    (tmp_path / "examples").mkdir(exist_ok=True)
    app = create_app(data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=settings_path)
    c = TestClient(app, follow_redirects=False)
    c.characters = tmp_path / "characters"
    return c


def test_toggle_route_and_rest(client):
    cid = uuid4().hex
    save_character(cid, brewer(), client.characters)
    r = client.post(f"/character/{cid}/state", data={"state_id": "drunk", "value": "true"})
    assert r.status_code == 303
    spec = load_character(cid, client.characters)
    assert spec.active_states == ["drunk"] and 2 <= spec.state_hp["drunk"] <= 8
    html = client.get(f"/character/{cid}").text
    assert "state-tog" in html and "Drunk" in html
    assert client.post(f"/character/{cid}/state",
                       data={"state_id": "nope", "value": "true"}).status_code == 400
    client.post(f"/character/{cid}/rest/night", data={"mode": "restore"})
    assert load_character(cid, client.characters).active_states == []
    client.post(f"/character/{cid}/state", data={"state_id": "drunk", "value": "true"})
    client.post(f"/character/{cid}/state", data={"state_id": "drunk", "value": "false"})
    spec = load_character(cid, client.characters)
    assert spec.active_states == [] and spec.state_hp == {}
