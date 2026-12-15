"""Tests for the Secondary Skills optional rule — skill section lives on identity page."""
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from aose.characters import load_character, load_draft
from tests.settings_helpers import use_ruleset
from aose.data.loader import GameData, _load_secondary_skills
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.web.app import create_app
from tests.conftest import set_strict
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


@pytest.fixture
def client(tmp_path, monkeypatch):
    characters_dir = tmp_path / "characters"
    drafts_dir = tmp_path / "drafts"
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir()
    settings_path = tmp_path / "settings.json"
    # Enable the rule by default for these tests, under Strict Mode (a
    # campaign restriction, pinned here; see tests/conftest.py:set_strict).
    use_ruleset(settings_path, RuleSet(secondary_skills=True))
    set_strict(monkeypatch, True)
    app = create_app(
        data_dir=DATA_DIR,
        characters_dir=characters_dir,
        drafts_dir=drafts_dir,
        examples_dir=examples_dir,
        settings_path=settings_path,
    )
    client = TestClient(app, follow_redirects=False)
    client._settings_path = settings_path
    client._monkeypatch = monkeypatch
    client._drafts_dir = drafts_dir
    client._characters_dir = characters_dir
    return client


# ── Loader ─────────────────────────────────────────────────────────────────

def test_loader_reads_real_skills_file():
    skills = _load_secondary_skills(DATA_DIR)
    names = [e.name for e in skills]
    assert "Blacksmith" in names
    assert "Farmer" in names
    assert sum(e.weight for e in skills) == 100
    assert sum(1 for e in skills if e.roll_twice) == 1


def test_loader_returns_empty_when_file_missing(tmp_path):
    assert _load_secondary_skills(tmp_path) == []


def test_loader_dedupes_by_name(tmp_path):
    (tmp_path / "secondary_skills.yaml").write_text(
        yaml.safe_dump([
            {"name": "Healer", "weight": 50},
            {"name": "Healer", "weight": 10},  # dropped (dup name)
            {"name": "Mason", "weight": 48},
            {"name": "Roll for two skills", "weight": 2, "roll_twice": True},
        ]),
        encoding="utf-8",
    )
    skills = _load_secondary_skills(tmp_path)
    assert [e.name for e in skills] == ["Healer", "Mason", "Roll for two skills"]


def test_loader_rejects_non_list(tmp_path):
    (tmp_path / "secondary_skills.yaml").write_text("foo: bar", encoding="utf-8")
    with pytest.raises(ValueError):
        _load_secondary_skills(tmp_path)


def test_loader_rejects_bad_weight_sum(tmp_path):
    (tmp_path / "secondary_skills.yaml").write_text(
        yaml.safe_dump([
            {"name": "Healer", "weight": 50},
            {"name": "Roll for two skills", "weight": 2, "roll_twice": True},
        ]),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        _load_secondary_skills(tmp_path)


def test_loader_rejects_no_roll_twice(tmp_path):
    (tmp_path / "secondary_skills.yaml").write_text(
        yaml.safe_dump([{"name": "Healer", "weight": 100}]),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        _load_secondary_skills(tmp_path)


def test_game_data_exposes_skills():
    data = GameData.load(DATA_DIR)
    assert "Blacksmith" in [e.name for e in data.secondary_skills]


# ── CharacterSpec model unit tests ─────────────────────────────────────────


def _minimal_spec_kwargs(**over):
    base = dict(
        name="X",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="dwarf",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        alignment="law",
    )
    base.update(over)
    return base


def test_spec_secondary_skills_defaults_empty():
    spec = CharacterSpec(**_minimal_spec_kwargs())
    assert spec.secondary_skills == []


def test_spec_accepts_list_of_skills():
    spec = CharacterSpec(**_minimal_spec_kwargs(secondary_skills=["Farmer", "Mason"]))
    assert spec.secondary_skills == ["Farmer", "Mason"]


# ── Wizard flow helpers ─────────────────────────────────────────────────────

def _draft_id_from(redirect_response) -> str:
    return redirect_response.headers["location"].split("/")[2]


def _drive_to_identity(client, abilities=None):
    """New draft, walk through abilities/race/class/adjust/class_setup to land on identity."""
    from aose.characters import save_draft
    abilities = abilities or {
        "STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10
    }
    r = client.get("/wizard/new")
    draft_id = _draft_id_from(r)
    draft = load_draft(draft_id, client._drafts_dir)
    draft["abilities"] = abilities
    save_draft(draft_id, draft, client._drafts_dir)
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    client.post(f"/wizard/{draft_id}/hp/roll")
    client.post(f"/wizard/{draft_id}/hp")
    return draft_id


# ── Identity page shows skill section when rule is active ──────────────────

def test_skill_section_shown_in_identity_breadcrumb_when_rule_active(client):
    draft_id = _drive_to_identity(client)
    r = client.get(f"/wizard/{draft_id}/identity")
    assert "Secondary Skill" in r.text


def test_skill_section_hidden_in_identity_when_rule_inactive(client, tmp_path):
    use_ruleset(client._settings_path, RuleSet(secondary_skills=False))
    draft_id = _drive_to_identity(client)
    r = client.get(f"/wizard/{draft_id}/identity")
    assert "Secondary Skill" not in r.text


# ── Helpers ────────────────────────────────────────────────────────────────

def _disable_strict(client):
    set_strict(client._monkeypatch, False)


# ── Roll-first on /identity/skill-roll ────────────────────────────────────

def test_identity_get_does_not_autoroll_skill(client):
    draft_id = _drive_to_identity(client)
    draft = load_draft(draft_id, client._drafts_dir)
    assert "secondary_skill" not in draft

    r = client.get(f"/wizard/{draft_id}/identity")
    assert r.status_code == 200

    draft = load_draft(draft_id, client._drafts_dir)
    assert "secondary_skill" not in draft  # no auto-roll after GET
    assert "identity/skill-roll" in r.text


def test_identity_get_does_not_replace_existing_skill(client):
    draft_id = _drive_to_identity(client)
    _roll_skill_through(client, draft_id)
    first = load_draft(draft_id, client._drafts_dir)["secondary_skill"]
    client.get(f"/wizard/{draft_id}/identity")
    second = load_draft(draft_id, client._drafts_dir)["secondary_skill"]
    assert first == second


# ── Re-roll via /identity/skill-roll ──────────────────────────────────────

def test_skill_reroll_changes_skill_when_not_strict(client):
    _disable_strict(client)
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


def test_skill_reroll_redirects_to_identity_when_not_strict(client):
    _disable_strict(client)
    draft_id = _drive_to_identity(client)
    r = client.post(f"/wizard/{draft_id}/identity/skill-roll")
    assert r.status_code == 303
    assert r.headers["location"] == f"/wizard/{draft_id}/identity"


def test_skill_reroll_rejected_when_strict(client):
    draft_id = _drive_to_identity(client)
    _roll_skill_through(client, draft_id)  # first roll OK
    r = client.post(f"/wizard/{draft_id}/identity/skill-roll")  # second rejected
    assert r.status_code == 400


def test_identity_get_hides_controls_when_strict(client):
    draft_id = _drive_to_identity(client)
    r = client.get(f"/wizard/{draft_id}/identity")
    assert "Re-roll skill" not in r.text


def test_identity_get_shows_controls_when_not_strict(client):
    _disable_strict(client)
    draft_id = _drive_to_identity(client)
    _roll_skill_through(client, draft_id)
    r = client.get(f"/wizard/{draft_id}/identity")
    assert "Re-roll skill" in r.text


# ── POST /identity with skill ──────────────────────────────────────────────

def test_post_identity_manual_pick_collapses_to_one_when_not_strict(client):
    _disable_strict(client)
    draft_id = _drive_to_identity(client)
    _roll_skill_through(client, draft_id)
    r = client.post(
        f"/wizard/{draft_id}/identity",
        data={"name": "Gloin", "alignment": "law", "secondary_skill": "Mason"},
    )
    assert r.status_code == 303
    assert r.headers["location"] == f"/wizard/{draft_id}/equipment"
    assert load_draft(draft_id, client._drafts_dir)["secondary_skill"] == ["Mason"]


def test_post_identity_strict_ignores_submitted_skill(client):
    draft_id = _drive_to_identity(client)
    _roll_skill_through(client, draft_id)
    locked = load_draft(draft_id, client._drafts_dir)["secondary_skill"]
    client.post(
        f"/wizard/{draft_id}/identity",
        data={"name": "Gloin", "alignment": "law", "secondary_skill": "Mason"},
    )
    assert load_draft(draft_id, client._drafts_dir)["secondary_skill"] == locked


def test_post_identity_rejects_unknown_skill_when_not_strict(client):
    _disable_strict(client)
    draft_id = _drive_to_identity(client)
    _roll_skill_through(client, draft_id)
    r = client.post(
        f"/wizard/{draft_id}/identity",
        data={"name": "X", "alignment": "law", "secondary_skill": "Astronaut"},
    )
    assert r.status_code == 400


# ── End-to-end: skill flows into character ─────────────────────────────────

def _finish_wizard(client, draft_id):
    client.get(f"/wizard/{draft_id}/equipment")
    client.post(f"/wizard/{draft_id}/equipment")
    r = client.post(f"/wizard/{draft_id}/finalize")
    return r.headers["location"].split("/")[-1]


def test_two_skill_result_persists_and_renders(client):
    _disable_strict(client)
    draft_id = _drive_to_identity(client)
    # Force a known two-skill result directly into the draft.
    from aose.characters import save_draft
    draft = load_draft(draft_id, client._drafts_dir)
    draft["secondary_skill"] = ["Farmer", "Mason"]
    save_draft(draft_id, draft, client._drafts_dir)
    # POST with no skill field -> keep the two-skill list
    client.post(
        f"/wizard/{draft_id}/identity",
        data={"name": "Gloin", "alignment": "law"},
    )
    char_id = _finish_wizard(client, draft_id)

    spec = load_character(char_id, client._characters_dir)
    assert spec.secondary_skills == ["Farmer", "Mason"]

    r = client.get(f"/character/{char_id}")
    assert "Secondary skill" in r.text
    assert "Farmer, Mason" in r.text


def test_skill_appears_on_print_page(client):
    _disable_strict(client)
    draft_id = _drive_to_identity(client)
    _roll_skill_through(client, draft_id)
    client.post(
        f"/wizard/{draft_id}/identity",
        data={"name": "Gloin", "alignment": "law", "secondary_skill": "Mason"},
    )
    char_id = _finish_wizard(client, draft_id)
    r = client.get(f"/character/{char_id}/print")
    assert "Secondary Skill" in r.text
    assert "Mason" in r.text


def test_skill_does_not_render_when_absent(client):
    """If a character was built without the rule, the sheet doesn't show the section."""
    use_ruleset(client._settings_path, RuleSet(secondary_skills=False))
    draft_id = _drive_to_identity(client)
    client.post(
        f"/wizard/{draft_id}/identity",
        data={"name": "Gloin", "alignment": "law"},
    )
    char_id = _finish_wizard(client, draft_id)
    r = client.get(f"/character/{char_id}")
    assert "Secondary Skill" not in r.text


# ── Review page shows the skill ────────────────────────────────────────────

def test_review_page_includes_skill(client):
    _disable_strict(client)
    draft_id = _drive_to_identity(client)
    _roll_skill_through(client, draft_id)
    client.post(
        f"/wizard/{draft_id}/identity",
        data={"name": "Gloin", "alignment": "law", "secondary_skill": "Mason"},
    )
    client.post(f"/wizard/{draft_id}/equipment/roll-gold")
    client.post(f"/wizard/{draft_id}/equipment")
    r = client.get(f"/wizard/{draft_id}/review")
    assert "Mason" in r.text


# ── A press at a time: roll for two skills is rolled out by the player ─────

@pytest.fixture
def d100_seq(monkeypatch):
    import aose.engine.secondary_skills as ss
    seq: list[int] = []
    monkeypatch.setattr(ss, "roll_die", lambda sides, rng=None: seq.pop(0))
    return seq


def test_roll_step_two_skills_rerolls_repeats_and_roll_twice(d100_seq):
    from aose.engine.secondary_skills import resolved, roll_step
    entries = GameData.load(DATA_DIR).secondary_skills
    # 99 roll twice → 36 Farmer → 40 Farmer again → 100 roll twice → 1 Animal Trainer
    d100_seq[:] = [99, 36, 40, 100, 1]
    history: list[dict] = []
    for _ in range(5):
        assert resolved(history) is None
        history.append(roll_step(entries, history))
    assert [h["status"] for h in history] == [
        "roll_twice", "kept", "reroll", "reroll", "kept"]
    assert [h["value"] for h in history] == [99, 36, 40, 100, 1]
    assert resolved(history) == ["Farmer", "Animal Trainer"]


def test_roll_step_single_result_settles_at_once(d100_seq):
    from aose.engine.secondary_skills import SecondarySkillError, resolved, roll_step
    entries = GameData.load(DATA_DIR).secondary_skills
    d100_seq[:] = [36]
    history = [roll_step(entries, [])]
    assert resolved(history) == ["Farmer"]
    with pytest.raises(SecondarySkillError):
        roll_step(entries, history)


def test_wizard_rolls_two_skills_one_press_at_a_time(client, d100_seq):
    draft_id = _drive_to_identity(client)
    d100_seq[:] = [99, 36, 36, 60]
    client.post(f"/wizard/{draft_id}/identity/skill-roll")
    draft = load_draft(draft_id, client._drafts_dir)
    assert "secondary_skill" not in draft
    assert [r["status"] for r in draft["skill_rolls"]] == ["roll_twice"]
    page = client.get(f"/wizard/{draft_id}/identity")
    assert "Roll first skill" in page.text
    # Next stays closed until the skills settle.
    assert client.post(f"/wizard/{draft_id}/identity",
                       data={"name": "G", "alignment": "law"}).status_code == 400
    client.post(f"/wizard/{draft_id}/identity/skill-roll")
    assert "Roll second skill" in client.get(f"/wizard/{draft_id}/identity").text
    client.post(f"/wizard/{draft_id}/identity/skill-roll")       # Farmer again
    assert "secondary_skill" not in load_draft(draft_id, client._drafts_dir)
    client.post(f"/wizard/{draft_id}/identity/skill-roll")       # strict: still allowed
    draft = load_draft(draft_id, client._drafts_dir)
    assert draft["secondary_skill"] == ["Farmer", "Lapidary / Jeweller"]
    assert client.post(f"/wizard/{draft_id}/identity/skill-roll").status_code == 400


def test_spa_skill_roll_reports_the_d100(client):
    draft_id = _drive_to_identity(client)
    r = client.post(f"/wizard/{draft_id}/identity/skill-roll",
                    headers={"X-AOSE-SPA": "1", "Accept": "application/json"})
    dice = r.json()["dice"]
    rolled = load_draft(draft_id, client._drafts_dir)["skill_rolls"][0]["value"]
    assert dice == [{"sides": 100, "value": rolled}]
