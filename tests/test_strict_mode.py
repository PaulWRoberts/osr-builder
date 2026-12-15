from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters.drafts import load_draft, save_draft
from aose.web.app import create_app
from tests.conftest import set_strict
from tests.settings_helpers import start_draft
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A local wizard under Strict Mode. Strict Mode is a campaign's live
    restriction; these tests pin the lookup (tests/conftest.py:set_strict) to
    exercise what the locks do. tests/test_campaign_strict.py drives the
    real campaign lookup."""
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir()
    settings_path = tmp_path / "settings.json"
    set_strict(monkeypatch, True)
    app = create_app(
        data_dir=DATA_DIR,
        characters_dir=tmp_path / "characters",
        drafts_dir=tmp_path / "drafts",
        examples_dir=examples_dir,
        settings_path=settings_path,
    )
    c = TestClient(app, follow_redirects=False)
    c._drafts = tmp_path / "drafts"
    c._monkeypatch = monkeypatch
    return c


def test_settings_and_wizard_rules_never_offer_strict_mode(client):
    # Strict Mode is a campaign restriction, never a personal or per-character rule.
    assert 'name="strict_mode"' not in client.get("/settings").text
    assert 'name="strict_mode"' not in client.get("/settings?new=1").text
    draft_id = _new(client)
    assert 'name="strict_mode"' not in client.get(f"/wizard/{draft_id}/rules").text


def _new(client):
    # Customised, so the /rules step is in the breadcrumb for the lock tests.
    return start_draft(client, customise=True)


def _force(client, draft_id, abilities):
    d = load_draft(draft_id, client._drafts)
    d["abilities"] = abilities
    save_draft(draft_id, d, client._drafts)


def test_new_does_not_pre_roll_abilities(client):
    draft_id = _new(client)
    d = load_draft(draft_id, client._drafts)
    assert "abilities" not in d


def test_abilities_roll_route_sets_six_scores(client):
    draft_id = _new(client)
    for _ in range(6):
        r = client.post(f"/wizard/{draft_id}/abilities/roll")
        assert r.status_code == 303
    d = load_draft(draft_id, client._drafts)
    assert set(d["abilities"]) == {"STR", "INT", "WIS", "DEX", "CON", "CHA"}


def test_strict_locks_abilities_after_roll(client):
    draft_id = _new(client)
    # Non-hopeless scores so the lock applies.
    _force(client, draft_id, {"STR": 13, "INT": 12, "WIS": 11,
                              "DEX": 10, "CON": 14, "CHA": 9})
    r = client.post(f"/wizard/{draft_id}/abilities/reset")
    assert r.status_code == 400
    assert "Roll again" not in client.get(f"/wizard/{draft_id}/abilities").text


def test_hopeless_reroll_allowed_in_strict(client):
    draft_id = _new(client)
    # Two scores below 7 re-enable the roll even under Strict Mode.
    _force(client, draft_id, {"STR": 3, "INT": 12, "WIS": 11,
                              "DEX": 6, "CON": 14, "CHA": 9})
    r = client.post(f"/wizard/{draft_id}/abilities/reset")
    assert r.status_code == 303


def test_single_three_locked_in_strict(client):
    draft_id = _new(client)
    _force(client, draft_id, {"STR": 3, "INT": 12, "WIS": 11,
                              "DEX": 10, "CON": 14, "CHA": 9})
    r = client.post(f"/wizard/{draft_id}/abilities/reset")
    assert r.status_code == 400


def test_subpar_reroll_allowed_in_strict(client):
    draft_id = _new(client)
    _force(client, draft_id, {"STR": 8, "INT": 8, "WIS": 8,
                              "DEX": 8, "CON": 8, "CHA": 8})
    r = client.post(f"/wizard/{draft_id}/abilities/reset")
    assert r.status_code == 303


def test_non_strict_allows_ability_reroll(client):
    set_strict(client._monkeypatch, False)
    draft_id = _new(client)
    client.post(f"/wizard/{draft_id}/rules",
                data={"encumbrance": "basic", "creation_method": "advanced"})
    _force(client, draft_id, {"STR": 13, "INT": 12, "WIS": 11,
                              "DEX": 10, "CON": 14, "CHA": 9})
    r = client.post(f"/wizard/{draft_id}/abilities/reset")
    assert r.status_code == 303  # strict off -> free reroll


def _drive_to_equipment(client, draft_id, strict=True):
    set_strict(client._monkeypatch, strict)
    form = {"encumbrance": "basic", "creation_method": "advanced"}
    client.post(f"/wizard/{draft_id}/rules", data=form)
    _force(client, draft_id, {"STR": 13, "INT": 12, "WIS": 11,
                              "DEX": 13, "CON": 13, "CHA": 12})
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    client.post(f"/wizard/{draft_id}/hp/roll")
    client.post(f"/wizard/{draft_id}/identity",
                data={"name": "G", "alignment": "law"})


def test_strict_locks_rules_after_abilities(client):
    draft_id = _new(client)
    client.post(f"/wizard/{draft_id}/abilities/roll")
    r = client.get(f"/wizard/{draft_id}/rules")
    assert r.status_code == 303
    assert r.headers["location"].endswith("/abilities")  # bounced forward
    r2 = client.post(f"/wizard/{draft_id}/rules",
                     data={"encumbrance": "basic", "creation_method": "advanced"})
    assert r2.status_code == 303
    assert not r2.headers["location"].endswith("/rules")


def test_strict_locks_pre_hp_steps_after_hp(client):
    draft_id = _new(client)
    _drive_to_equipment(client, draft_id, strict=True)  # rolls HP
    for step in ("rules", "abilities", "race", "class", "adjust"):
        r = client.get(f"/wizard/{draft_id}/{step}")
        assert r.status_code == 303, step
    # The HP page itself stays reachable.
    r = client.get(f"/wizard/{draft_id}/class_setup")
    assert r.status_code == 200


def test_breadcrumb_locks_rules_link_after_abilities(client):
    draft_id = _new(client)
    client.post(f"/wizard/{draft_id}/abilities/roll")
    r = client.get(f"/wizard/{draft_id}/abilities")
    assert f'href="/wizard/{draft_id}/rules"' not in r.text
    assert f'href="/wizard/{draft_id}/preset"' not in r.text


def test_strict_locks_preset_after_abilities(client):
    draft_id = _new(client)
    client.post(f"/wizard/{draft_id}/abilities/roll")
    r = client.get(f"/wizard/{draft_id}/preset")
    assert r.status_code == 303 and r.headers["location"].endswith("/abilities")
    before = load_draft(draft_id, client._drafts)["ruleset"]
    r = client.post(f"/wizard/{draft_id}/preset", data={"preset_id": "pure_bx"})
    assert r.status_code == 303 and r.headers["location"].endswith("/abilities")
    assert load_draft(draft_id, client._drafts)["ruleset"] == before


def test_non_strict_allows_back_navigation(client):
    draft_id = _new(client)
    _drive_to_equipment(client, draft_id, strict=False)
    r = client.get(f"/wizard/{draft_id}/rules")
    assert r.status_code == 200
    r2 = client.get(f"/wizard/{draft_id}/abilities")
    assert r2.status_code == 200


def test_non_strict_allows_hp_reroll(client):
    draft_id = _new(client)
    _drive_to_equipment(client, draft_id, strict=False)
    # _drive_to_equipment already rolled HP once; a second roll must be allowed.
    r = client.post(f"/wizard/{draft_id}/hp/roll")
    assert r.status_code == 303


def test_non_strict_gold_reroll_until_purchase(client):
    draft_id = _new(client)
    _drive_to_equipment(client, draft_id, strict=False)
    client.post(f"/wizard/{draft_id}/equipment/roll-gold")
    d = load_draft(draft_id, client._drafts)
    assert d["gold_locked"] is False
    # Non-strict: re-roll allowed while unlocked.
    r = client.post(f"/wizard/{draft_id}/equipment/roll-gold")
    assert r.status_code == 303


def test_ability_reroll_clears_downstream_and_confirmation(client):
    set_strict(client._monkeypatch, False)
    draft_id = _new(client)
    client.post(f"/wizard/{draft_id}/rules",
                data={"encumbrance": "basic", "creation_method": "advanced"})
    _force(client, draft_id, {"STR": 13, "INT": 12, "WIS": 11,
                              "DEX": 10, "CON": 14, "CHA": 9})
    client.post(f"/wizard/{draft_id}/abilities", data={})  # confirm
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/abilities/reset")      # roll again
    d = load_draft(draft_id, client._drafts)
    assert "race_id" not in d
    assert not d.get("abilities_confirmed")
