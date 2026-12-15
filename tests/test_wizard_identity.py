"""Tests for the consolidated Identity & Background step + new flow order."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_draft, save_draft
from tests.settings_helpers import use_ruleset
from aose.models import RuleSet
from aose.web.app import create_app
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")


def _roll_skill_through(client, draft_id, presses=40):
    """Press Roll skill until it settles (a "roll for two skills" result needs
    more presses, re-rolling repeats and further roll-twice results)."""
    for _ in range(presses):
        draft = load_draft(draft_id, client._drafts_dir)
        if "secondary_skill" in draft:
            return draft["secondary_skill"]
        assert client.post(f"/wizard/{draft_id}/identity/skill-roll").status_code == 303
    raise AssertionError("skill never settled")


def _make_client(tmp_path, ruleset=None):
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir()
    settings_path = tmp_path / "settings.json"
    use_ruleset(settings_path, ruleset or RuleSet())
    app = create_app(
        data_dir=DATA_DIR,
        characters_dir=tmp_path / "characters",
        drafts_dir=tmp_path / "drafts",
        examples_dir=examples_dir,
        settings_path=settings_path,
    )
    client = TestClient(app, follow_redirects=False)
    client._drafts_dir = tmp_path / "drafts"
    client._characters_dir = tmp_path / "characters"
    client._settings_path = settings_path
    return client


def _drive_to_identity(client, abilities=None, race="human", cls="fighter"):
    """New draft walked through to the Identity step (abilities/race/class/
    adjust/class_setup all done)."""
    abilities = abilities or {
        "STR": 13, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 13
    }
    r = client.get("/wizard/new")
    draft_id = r.headers["location"].split("/")[2]
    draft = load_draft(draft_id, client._drafts_dir)
    draft["abilities"] = abilities
    save_draft(draft_id, draft, client._drafts_dir)
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": race})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": cls})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    client.post(f"/wizard/{draft_id}/hp/roll")
    client.post(f"/wizard/{draft_id}/hp")
    return draft_id


# ── abilities no longer collects name ──────────────────────────────────────

def test_abilities_completes_without_name(tmp_path):
    client = _make_client(tmp_path)
    r = client.get("/wizard/new")
    draft_id = r.headers["location"].split("/")[2]
    draft = load_draft(draft_id, client._drafts_dir)
    draft["abilities"] = {"STR": 13, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 13}
    save_draft(draft_id, draft, client._drafts_dir)
    r = client.post(f"/wizard/{draft_id}/abilities", data={})
    assert r.status_code == 303
    draft = load_draft(draft_id, client._drafts_dir)
    assert draft.get("abilities_confirmed") is True
    assert "name" not in draft


def test_abilities_page_has_no_name_field(tmp_path):
    client = _make_client(tmp_path)
    r = client.get("/wizard/new")
    draft_id = r.headers["location"].split("/")[2]
    r = client.get(f"/wizard/{draft_id}/abilities")
    assert 'name="name"' not in r.text


# ── flow order: identity after class_setup; old steps gone ─────────────────

def test_identity_step_sits_after_class_setup(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _drive_to_identity(client)
    r = client.get(f"/wizard/{draft_id}/identity")
    assert r.status_code == 200
    # Breadcrumb order: HP & Skills precedes Identity precedes Equipment.
    body = r.text
    assert body.index("HP &amp; Skills") < body.index("Identity")
    assert body.index("Identity") < body.index("Equipment")


def test_standalone_alignment_and_skill_steps_are_gone(tmp_path):
    client = _make_client(tmp_path, RuleSet(secondary_skills=True))
    draft_id = _drive_to_identity(client)
    # The old routes no longer exist.
    assert client.post(f"/wizard/{draft_id}/alignment", data={"alignment": "law"}).status_code in (404, 405)
    assert client.get(f"/wizard/{draft_id}/skill").status_code in (404, 405)


def test_adjust_redirects_to_class_setup_not_alignment(tmp_path):
    client = _make_client(tmp_path)
    r = client.get("/wizard/new")
    draft_id = r.headers["location"].split("/")[2]
    draft = load_draft(draft_id, client._drafts_dir)
    draft["abilities"] = {"STR": 13, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 13}
    save_draft(draft_id, draft, client._drafts_dir)
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    r = client.post(f"/wizard/{draft_id}/adjust", data={})
    assert r.headers["location"] == f"/wizard/{draft_id}/class_setup"


# ── identity page content + validation ─────────────────────────────────────

def test_identity_requires_name(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _drive_to_identity(client)
    r = client.post(f"/wizard/{draft_id}/identity", data={"name": "", "alignment": "law"})
    assert r.status_code == 400


def test_identity_persists_name_and_alignment_then_advances(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _drive_to_identity(client)
    r = client.post(
        f"/wizard/{draft_id}/identity", data={"name": "Aragorn", "alignment": "law"}
    )
    assert r.status_code == 303
    assert r.headers["location"] == f"/wizard/{draft_id}/equipment"
    draft = load_draft(draft_id, client._drafts_dir)
    assert draft["name"] == "Aragorn"
    assert draft["alignment"] == "law"


def test_identity_filters_alignment_options_to_class_intersection(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _drive_to_identity(client, cls="paladin",
                                  abilities={"STR": 13, "INT": 11, "WIS": 13,
                                             "DEX": 13, "CON": 14, "CHA": 13})
    r = client.get(f"/wizard/{draft_id}/identity")
    assert r.status_code == 200
    assert 'value="law"' in r.text
    assert 'value="chaos"' not in r.text
    assert 'value="neutral"' not in r.text


def test_identity_rejects_out_of_set_alignment(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _drive_to_identity(client, cls="paladin",
                                  abilities={"STR": 13, "INT": 11, "WIS": 13,
                                             "DEX": 13, "CON": 14, "CHA": 13})
    r = client.post(
        f"/wizard/{draft_id}/identity", data={"name": "Bad", "alignment": "chaos"}
    )
    assert r.status_code == 400


# ── secondary skill section gating ─────────────────────────────────────────

def test_identity_hides_skill_section_when_rule_off(tmp_path):
    client = _make_client(tmp_path, RuleSet(secondary_skills=False))
    draft_id = _drive_to_identity(client)
    r = client.get(f"/wizard/{draft_id}/identity")
    assert "Secondary Skill" not in r.text


def test_identity_shows_roll_button_and_does_not_autoroll(tmp_path):
    client = _make_client(tmp_path, RuleSet(secondary_skills=True))
    draft_id = _drive_to_identity(client)
    r = client.get(f"/wizard/{draft_id}/identity")
    assert "Secondary Skill" in r.text
    assert "identity/skill-roll" in r.text
    draft = load_draft(draft_id, client._drafts_dir)
    assert "secondary_skill" not in draft  # nothing rolled until pressed


def test_identity_skill_roll_populates(tmp_path):
    from aose.data.loader import GameData
    from aose.engine.secondary_skills import selectable_names
    client = _make_client(tmp_path, RuleSet(secondary_skills=True))
    draft_id = _drive_to_identity(client)
    r = client.post(f"/wizard/{draft_id}/identity/skill-roll")
    assert r.status_code in (200, 303)
    _roll_skill_through(client, draft_id)
    rolled = load_draft(draft_id, client._drafts_dir)["secondary_skill"]
    valid = selectable_names(GameData.load(DATA_DIR).secondary_skills)
    assert isinstance(rolled, list) and all(s in valid for s in rolled)


def test_identity_skill_strict_locks_after_roll(tmp_path, strict):
    client = _make_client(tmp_path, RuleSet(secondary_skills=True))
    draft_id = _drive_to_identity(client)
    _roll_skill_through(client, draft_id)
    locked = load_draft(draft_id, client._drafts_dir)["secondary_skill"]
    r = client.post(f"/wizard/{draft_id}/identity/skill-roll")
    assert r.status_code == 400
    assert load_draft(draft_id, client._drafts_dir)["secondary_skill"] == locked


def test_identity_advance_requires_rolled_skill(tmp_path):
    client = _make_client(tmp_path, RuleSet(secondary_skills=True))
    draft_id = _drive_to_identity(client)
    r = client.post(f"/wizard/{draft_id}/identity",
                    data={"name": "X", "alignment": "law"})
    assert r.status_code == 400  # skill not rolled yet


def test_identity_skill_reroll_changes_value(tmp_path):
    client = _make_client(tmp_path, RuleSet(secondary_skills=True))
    draft_id = _drive_to_identity(client)
    _roll_skill_through(client, draft_id)  # first roll
    before = load_draft(draft_id, client._drafts_dir)["secondary_skill"]
    for _ in range(20):
        client.post(f"/wizard/{draft_id}/identity/skill-roll")
        _roll_skill_through(client, draft_id)
        after = load_draft(draft_id, client._drafts_dir)["secondary_skill"]
        if after != before:
            return
    pytest.fail("Re-roll never changed the skill after 20 tries")


def test_identity_requires_skill_when_rule_on(tmp_path):
    # Non-strict: an invalid submitted skill is rejected.
    client = _make_client(tmp_path, RuleSet(secondary_skills=True))
    draft_id = _drive_to_identity(client)
    _roll_skill_through(client, draft_id)
    r = client.post(
        f"/wizard/{draft_id}/identity",
        data={"name": "X", "alignment": "law", "secondary_skill": "Astronaut"},
    )
    assert r.status_code == 400


# ── class change clears alignment but keeps name + secondary_skill ─────────

def test_class_change_clears_alignment_keeps_name_and_skill(tmp_path):
    client = _make_client(tmp_path, RuleSet(secondary_skills=True))
    draft_id = _drive_to_identity(client)
    _roll_skill_through(client, draft_id)  # explicit roll
    client.post(
        f"/wizard/{draft_id}/identity",
        data={"name": "Keeper", "alignment": "law"},
    )
    # Go back and change the class.
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "thief"})
    draft = load_draft(draft_id, client._drafts_dir)
    assert "alignment" not in draft
    assert draft["name"] == "Keeper"
    assert "secondary_skill" in draft
