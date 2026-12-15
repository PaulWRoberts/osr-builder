"""Choice groups with a roll table, rolled at level-up and in the wizard (the
tiefling convention, A67: a Roll button beside the hand pick). Options already
chosen from a shared table, by the kindred or the class, are off the table for
both the roll and the hand pick. Proved on the fixture pack's ``fx_fey``
``fx_charmer`` (``fx_charms``: pick_by_level {1: 1, 2: 2, 3: 3}, d6)."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_draft, save_draft
from aose.characters.storage import load_character, new_character_id, save_character
from aose.data.loader import GameData
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import game_dir
from aose.web.app import create_app
from tests.conftest import set_strict
from tests.settings_helpers import use_ruleset
from tests.twin import EXAMPLES_DIR, FIXTURE_PACK, TWIN_ID, fixture_games

SPA = {"X-AOSE-SPA": "1"}
ABILITIES = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 13}


@pytest.fixture(scope="module")
def packs(tmp_path_factory):
    root = tmp_path_factory.mktemp("packs")
    fixture_games(root)
    return root


@pytest.fixture(scope="module")
def fx():
    return GameData.load(FIXTURE_PACK)


@pytest.fixture
def fx_client(tmp_path, packs):
    app = create_app(games=fixture_games(packs), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.characters = tmp_path / "characters"
    c.drafts = tmp_path / "drafts"
    return c


def fx_character(client, fx, *, level, choices):
    spec = CharacterSpec(
        name="Wisp", race_id="fx_fey", alignment="neutral", abilities=ABILITIES,
        ruleset=RuleSet(game=TWIN_ID, **fx.game.pinned_rules),
        classes=[ClassEntry(class_id="fx_charmer", level=level, hp_rolls=[3] * level)],
        feature_choices=choices,
    )
    cid = new_character_id()
    save_character(cid, spec, client.characters)
    return cid


def _roll(client, cid):
    return client.post(f"/character/{cid}/talent/roll", data={"group_id": "fx_charms"})


def _add(client, cid, option_id):
    return client.post(f"/character/{cid}/talent/add",
                       data={"group_id": "fx_charms", "option_id": option_id})


# --- level-up ----------------------------------------------------------------

def test_level_up_rolls_a_rolled_group(fx_client, fx):
    for _ in range(12):     # the kindred's Glow never comes up (1 in 4 a roll if it could)
        cid = fx_character(fx_client, fx, level=2,
                           choices={"fx_fey_charm": ["fx_glow"], "fx_charms": ["fx_wisp"]})
        assert _roll(fx_client, cid).status_code == 303
        got = load_character(cid, fx_client.characters).feature_choices["fx_charms"]
        assert len(got) == 2 and got[0] == "fx_wisp" and "fx_glow" not in got and len(set(got)) == 2


def test_level_up_roll_needs_a_pick_left(fx_client, fx):
    cid = fx_character(fx_client, fx, level=1, choices={"fx_charms": ["fx_wisp"]})
    r = _roll(fx_client, cid)
    assert r.status_code == 400 and "No talent selections remaining" in r.text


def test_level_up_roll_draws_only_what_is_left(fx_client, fx):
    for _ in range(8):
        cid = fx_character(fx_client, fx, level=3, choices={
            "fx_fey_charm": ["fx_chime"], "fx_charms": ["fx_wisp", "fx_ember"]})
        assert _roll(fx_client, cid).status_code == 303
        got = load_character(cid, fx_client.characters).feature_choices["fx_charms"]
        # never the kindred's Chime or the class's own Wisp; Ember is repeatable
        assert got[:2] == ["fx_wisp", "fx_ember"] and got[2] in {"fx_glow", "fx_hum", "fx_ember"}


def test_level_up_hand_pick_of_a_rolled_group_is_allowed(fx_client, fx):
    cid = fx_character(fx_client, fx, level=2,
                       choices={"fx_fey_charm": ["fx_glow"], "fx_charms": ["fx_wisp"]})
    assert _add(fx_client, cid, "fx_ember").status_code == 303
    assert load_character(cid, fx_client.characters).feature_choices["fx_charms"] == [
        "fx_wisp", "fx_ember"]


def test_level_up_hand_pick_of_the_kindreds_pick_is_refused(fx_client, fx):
    cid = fx_character(fx_client, fx, level=2,
                       choices={"fx_fey_charm": ["fx_glow"], "fx_charms": ["fx_wisp"]})
    r = _add(fx_client, cid, "fx_glow")
    assert r.status_code == 400 and "Glow is already known." in r.text


def test_strict_level_up_refuses_a_hand_pick_of_a_rolled_group(fx_client, fx, monkeypatch):
    set_strict(monkeypatch)
    cid = fx_character(fx_client, fx, level=2,
                       choices={"fx_fey_charm": ["fx_glow"], "fx_charms": ["fx_wisp"]})
    r = _add(fx_client, cid, "fx_ember")
    assert r.status_code == 400 and "Roll for Charms (Strict Mode)." in r.text
    assert _roll(fx_client, cid).status_code == 303          # the roll is the way in


def test_talent_rolls_payload(fx_client, fx):
    cid = fx_character(fx_client, fx, level=2,
                       choices={"fx_fey_charm": ["fx_glow"], "fx_charms": ["fx_wisp"]})
    sheet = fx_client.get(f"/character/{cid}", headers=SPA).json()["data"]["sheet"]
    assert sheet["talent_rolls"] == {"fx_charms": "d6"}
    assert [o["id"] for o in sheet["talent_options"]["fx_charms"]] == ["fx_ember", "fx_chime", "fx_hum"]
    assert _roll(fx_client, cid).status_code == 303          # no picks left: no key
    sheet = fx_client.get(f"/character/{cid}", headers=SPA).json()["data"]["sheet"]
    assert "talent_rolls" not in sheet


# --- wizard ------------------------------------------------------------------

def _draft(client, fx, choices=None):
    draft = {
        "ruleset": RuleSet(game=TWIN_ID, **fx.game.pinned_rules).model_dump(),
        "abilities": ABILITIES, "abilities_confirmed": True,
        "race_id": "fx_fey", "class_id": "fx_charmer",
        "ability_adjustments": {}, "hp_roll": 3,
        "feature_choices": choices or {},
    }
    save_draft("d1", draft, client.drafts)
    return "d1"


def test_wizard_roll_skips_the_kindred_pick(fx_client, fx):
    did = _draft(fx_client, fx, {"fx_fey_charm": ["fx_glow"]})
    for _ in range(15):
        r = fx_client.post(f"/wizard/{did}/feature-choices/roll", data={"group_id": "fx_charms"})
        assert r.status_code == 303
        got = load_draft(did, fx_client.drafts)["feature_choices"]
        assert got["fx_fey_charm"] == ["fx_glow"] and len(got["fx_charms"]) == 1
        assert got["fx_charms"] != ["fx_glow"]


def test_wizard_roll_draws_the_level_1_pick_by_level(fx_client, fx, monkeypatch):
    """3b fix wave M4: the wizard roll draws ``effective_pick(group, 1)``, not
    the bare ``pick``: a group with ``pick: 1, pick_by_level: {1: 2}`` rolls two."""
    import aose.web.wizard as wizard
    real = wizard._active_choice_groups

    def two_at_level_1(draft, data):
        return [g.model_copy(update={"pick": 1, "pick_by_level": {1: 2}}) if g.id == "fx_charms" else g
                for g in real(draft, data)]
    monkeypatch.setattr(wizard, "_active_choice_groups", two_at_level_1)
    did = _draft(fx_client, fx)
    r = fx_client.post(f"/wizard/{did}/feature-choices/roll", data={"group_id": "fx_charms"})
    assert r.status_code == 303
    got = load_draft(did, fx_client.drafts)["feature_choices"]["fx_charms"]
    assert len(got) == 2


def test_wizard_hand_pick_of_a_shared_option_is_refused(fx_client, fx):
    did = _draft(fx_client, fx)
    r = fx_client.post(f"/wizard/{did}/feature-choices",
                       data={"choice_fx_fey_charm": "fx_glow", "choice_fx_charms": "fx_glow"})
    assert r.status_code == 400 and "already taken" in r.text
    r = fx_client.post(f"/wizard/{did}/feature-choices",
                       data={"choice_fx_fey_charm": "fx_glow", "choice_fx_charms": "fx_hum"})
    assert r.status_code == 303
    assert load_draft(did, fx_client.drafts)["feature_choices"] == {
        "fx_fey_charm": ["fx_glow"], "fx_charms": ["fx_hum"]}


def test_wizard_hand_pick_may_swap_between_kindred_and_class(fx_client, fx):
    """Both groups posted together are checked against each other's new picks."""
    did = _draft(fx_client, fx, {"fx_fey_charm": ["fx_glow"], "fx_charms": ["fx_hum"]})
    r = fx_client.post(f"/wizard/{did}/feature-choices",
                       data={"choice_fx_fey_charm": "fx_hum", "choice_fx_charms": "fx_glow"})
    assert r.status_code == 303


# --- OSE unchanged -----------------------------------------------------------

@pytest.fixture
def ose_client(tmp_path):
    settings_path = tmp_path / "settings.json"
    use_ruleset(settings_path, RuleSet())
    app = create_app(data_dir=game_dir("ose"), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=settings_path, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.characters = tmp_path / "characters"
    return c


def test_ose_talent_picker_payload_is_unchanged(ose_client):
    spec = CharacterSpec(
        name="Tal", abilities={"STR": 13, "INT": 9, "WIS": 9, "DEX": 12, "CON": 12, "CHA": 9},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=5)],
        alignment="neutral", ruleset=RuleSet(combat_talents=True),
        feature_choices={"combat_talents": ["cleave"]},
    )
    cid = new_character_id()
    save_character(cid, spec, ose_client.characters)
    sheet = ose_client.get(f"/character/{cid}", headers=SPA).json()["data"]["sheet"]
    assert "talent_rolls" not in sheet
    assert "cleave" not in [o["id"] for o in sheet["talent_options"]["combat_talents"]]
    r = ose_client.post(f"/character/{cid}/talent/roll", data={"group_id": "combat_talents"})
    assert r.status_code == 400
