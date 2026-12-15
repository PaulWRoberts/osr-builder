"""The wizard's first step: pick a rules preset, or Customise."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters import (
    UserPreset,
    UserSettings,
    default_preset_id,
    load_draft,
    load_user_settings,
    resolve_preset,
    save_draft,
    save_user_settings,
)
from aose.data.loader import GameData
from aose.models import RuleSet
from aose.web.app import create_app
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")
SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}
ABILITIES = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


@pytest.fixture
def client(tmp_path):
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir()
    app = create_app(data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=examples_dir,
                     settings_path=tmp_path / "settings.json")
    client = TestClient(app, follow_redirects=False)
    client._drafts_dir = tmp_path / "drafts"  # noqa: SLF001 — test convenience
    client._settings_path = tmp_path / "settings.json"  # noqa: SLF001
    return client


def _start(client):
    r = client.get("/wizard/new")
    return r.headers["location"].split("/")[2]


def _draft(client, draft_id):
    return load_draft(draft_id, client._drafts_dir)


def _builtin(data, preset_id):
    return resolve_preset(data, UserSettings(), preset_id).ruleset


def _with_abilities(client, draft_id):
    draft = _draft(client, draft_id)
    draft.update(abilities=dict(ABILITIES), abilities_confirmed=True)
    save_draft(draft_id, draft, client._drafts_dir)


# ── starting a character ────────────────────────────────────────────────────

def test_new_character_starts_on_abilities_with_the_default(client, data):
    """The default preset is already applied, so a new character opens on the
    abilities roll; the rules tab stays one back."""
    r = client.get("/wizard/new", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"].endswith("/abilities")
    draft = _draft(client, r.headers["location"].split("/")[2])
    assert draft["preset_id"] == "beginner"
    assert draft["customised"] is False
    assert draft["ruleset"] == _builtin(data, "beginner").model_dump()


def test_new_character_preselects_the_default(client):
    save_user_settings(client._settings_path, UserSettings(default_preset="adnd_hybrid"))
    draft_id = _start(client)
    assert _draft(client, draft_id)["preset_id"] == "adnd_hybrid"
    payload = client.get(f"/wizard/{draft_id}/preset", headers=SPA).json()["data"]
    assert [p["id"] for p in payload["presets"] if p["selected"]] == ["adnd_hybrid"]


# ── the picker page ─────────────────────────────────────────────────────────

def test_preset_payload_lists_builtins_then_mine(client):
    rs = RuleSet(ac_system="ascending")
    save_user_settings(client._settings_path, UserSettings(
        presets=[UserPreset(id="mine1", name="My table", ruleset=rs)]))
    draft_id = _start(client)
    payload = client.get(f"/wizard/{draft_id}/preset", headers=SPA).json()["data"]
    presets = payload["presets"]
    assert [p["id"] for p in presets] == ["beginner", "pure_bx", "adnd_hybrid", "mine1"]
    assert presets[-1] == {"id": "mine1", "name": "My table", "builtin": False,
                           "selected": False, "default": False,
                           "summary": presets[-1]["summary"]}
    assert presets[0]["builtin"] is True and presets[0]["selected"] is True
    assert presets[0]["default"] is True
    assert presets[0]["summary"].startswith("All core content · Ascending AC")
    assert presets[1]["summary"].startswith("B/X content only")
    assert payload["customise"] == {"id": "custom", "selected": False}
    assert payload["current_step"] == "preset"


def test_preset_page_shows_no_tags(client):
    draft_id = _start(client)
    r = client.get(f"/wizard/{draft_id}/preset")
    assert r.status_code == 200
    text = r.text
    assert "Pure B/X" in text   # preset names are fine
    # Tags never reach the page. (The fixed preset id `adnd_hybrid` is the one
    # place "adnd" may appear: it is the radio value, not a tag.)
    shown = text.replace("adnd_hybrid", "")
    assert "adnd" not in shown and "†" not in shown
    assert re.search(r'<input[^>]*name="preset_id"[^>]*value="beginner"[^>]*checked', text)
    assert re.search(r'<input[^>]*name="preset_id"[^>]*value="custom"', text)
    assert f'action="/wizard/{draft_id}/preset"' in text


def test_preset_is_first_in_breadcrumb_and_rules_hidden(client):
    draft_id = _start(client)
    steps = client.get(f"/wizard/{draft_id}/preset", headers=SPA).json()["data"]["wizard_steps"]
    assert steps[:2] == ["preset", "abilities"]
    assert "rules" not in steps


# ── picking a preset ────────────────────────────────────────────────────────

def test_picking_preset_skips_rules_and_keeps_the_default(client, data):
    draft_id = _start(client)
    r = client.post(f"/wizard/{draft_id}/preset", data={"preset_id": "pure_bx"})
    assert r.status_code == 303
    assert r.headers["location"] == f"/wizard/{draft_id}/abilities"
    draft = _draft(client, draft_id)
    assert draft["ruleset"] == _builtin(data, "pure_bx").model_dump()
    assert draft["preset_id"] == "pure_bx" and draft["customised"] is False
    # Picking for one character never changes the default (Settings does).
    assert default_preset_id(data, load_user_settings(client._settings_path)) == "beginner"


def test_picking_a_user_preset_snapshots_it(client):
    rs = RuleSet(ac_system="ascending", encumbrance="detailed", secondary_skills=True)
    save_user_settings(client._settings_path, UserSettings(
        presets=[UserPreset(id="mine1", name="My table", ruleset=rs)]))
    draft_id = _start(client)
    client.post(f"/wizard/{draft_id}/preset", data={"preset_id": "mine1"})
    assert _draft(client, draft_id)["ruleset"] == rs.model_dump()


def test_unknown_preset_is_400(client):
    draft_id = _start(client)
    assert client.post(f"/wizard/{draft_id}/preset", data={"preset_id": "nope"}).status_code == 400
    assert client.post(f"/wizard/{draft_id}/preset", data={}).status_code == 400


def test_preset_change_after_picks_clears(client):   # Review Focus 3
    draft_id = _start(client)
    client.post(f"/wizard/{draft_id}/preset", data={"preset_id": "beginner"})
    _with_abilities(client, draft_id)
    assert client.post(f"/wizard/{draft_id}/race", data={"race_id": "elf"}).status_code == 303
    assert client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"}).status_code == 303
    draft = _draft(client, draft_id)
    assert draft["race_id"] == "elf" and draft["class_id"] == "fighter"

    r = client.post(f"/wizard/{draft_id}/preset", data={"preset_id": "pure_bx"})
    draft = _draft(client, draft_id)
    assert "race_id" not in draft and "class_id" not in draft
    assert draft["abilities"] == ABILITIES       # rolled scores survive
    assert r.headers["location"] == f"/wizard/{draft_id}/class"


def test_reposting_the_same_preset_keeps_picks(client):
    draft_id = _start(client)
    _with_abilities(client, draft_id)
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "elf"})
    client.post(f"/wizard/{draft_id}/preset", data={"preset_id": "beginner"})
    assert _draft(client, draft_id)["race_id"] == "elf"


# ── Customise ───────────────────────────────────────────────────────────────

def test_rules_redirects_to_preset_until_customised(client):
    draft_id = _start(client)
    r = client.get(f"/wizard/{draft_id}/rules")
    assert r.status_code == 303
    assert r.headers["location"] == f"/wizard/{draft_id}/preset"


def test_customise_opens_rules_seeded_from_selection(client, data):
    save_user_settings(client._settings_path, UserSettings(default_preset="pure_bx"))
    draft_id = _start(client)
    r = client.post(f"/wizard/{draft_id}/preset", data={"preset_id": "custom"})
    assert r.status_code == 303
    assert r.headers["location"] == f"/wizard/{draft_id}/rules"
    draft = _draft(client, draft_id)
    assert draft["customised"] is True and draft["preset_id"] == "custom"
    assert draft["ruleset"] == _builtin(data, "pure_bx").model_dump()
    # The default names a preset, never "custom".
    assert load_user_settings(client._settings_path).default_presets == {"ose": "pure_bx"}

    payload = client.get(f"/wizard/{draft_id}/rules", headers=SPA).json()["data"]
    assert payload["wizard_steps"][:3] == ["preset", "rules", "abilities"]
    assert payload["ruleset"]["encumbrance"] == "none"
    assert payload["ruleset"]["ac_system"] == "descending_matrix"
    picker = client.get(f"/wizard/{draft_id}/preset", headers=SPA).json()["data"]
    assert picker["customise"]["selected"] is True
    assert not any(p["selected"] for p in picker["presets"])


def test_customise_seeds_from_the_preset_picked_last(client, data):
    """Picking Pure B/X on the page then Customise posts seed=pure_bx."""
    draft_id = _start(client)
    _with_abilities(client, draft_id)
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "elf"})
    r = client.post(f"/wizard/{draft_id}/preset",
                    data={"preset_id": "custom", "seed": "pure_bx"})
    assert r.headers["location"] == f"/wizard/{draft_id}/rules"
    draft = _draft(client, draft_id)
    assert draft["ruleset"] == _builtin(data, "pure_bx").model_dump()
    assert "race_id" not in draft                  # targeted clears ran
    assert default_preset_id(data, load_user_settings(client._settings_path)) == "beginner"


def test_customise_again_without_seed_keeps_custom_rules(client):
    draft_id = _start(client)
    client.post(f"/wizard/{draft_id}/preset", data={"preset_id": "custom"})
    client.post(f"/wizard/{draft_id}/rules", data={"ac_system": "ascending",
                                                   "demihumans": "both",
                                                   "encumbrance": "detailed"})
    client.post(f"/wizard/{draft_id}/preset", data={"preset_id": "custom", "seed": ""})
    rs = _draft(client, draft_id)["ruleset"]
    assert rs["demihumans"] == "both" and rs["encumbrance"] == "detailed"


def test_rules_post_bypassing_the_picker_is_customised(client):
    """Posting the rule form directly (no Customise) still records it as custom."""
    draft_id = _start(client)
    client.post(f"/wizard/{draft_id}/rules", data={"ac_system": "ascending",
                                                   "demihumans": "race_and_class",
                                                   "encumbrance": "none"})
    draft = _draft(client, draft_id)
    assert draft["customised"] is True and draft["preset_id"] == "custom"


def test_customised_rules_post_goes_on_to_abilities(client):
    draft_id = _start(client)
    client.post(f"/wizard/{draft_id}/preset", data={"preset_id": "custom"})
    r = client.post(f"/wizard/{draft_id}/rules", data={"ac_system": "ascending",
                                                       "demihumans": "race_and_class",
                                                       "encumbrance": "none"})
    assert r.headers["location"] == f"/wizard/{draft_id}/abilities"
    assert _draft(client, draft_id)["ruleset"]["ac_system"] == "ascending"


def test_picking_a_preset_after_customising_drops_rules_step(client, data):
    draft_id = _start(client)
    client.post(f"/wizard/{draft_id}/preset", data={"preset_id": "custom"})
    client.post(f"/wizard/{draft_id}/preset", data={"preset_id": "adnd_hybrid"})
    draft = _draft(client, draft_id)
    assert draft["customised"] is False and draft["preset_id"] == "adnd_hybrid"
    assert draft["ruleset"] == _builtin(data, "adnd_hybrid").model_dump()
    assert client.get(f"/wizard/{draft_id}/rules").headers["location"].endswith("/preset")


# ── after deleting the default preset (Review Focus 2) ──────────────────────

def test_picker_after_default_deleted_falls_back_to_beginner(client):
    save_user_settings(client._settings_path, UserSettings(default_preset="gone"))
    draft_id = _start(client)
    payload = client.get(f"/wizard/{draft_id}/preset", headers=SPA).json()["data"]
    assert [p["id"] for p in payload["presets"] if p["selected"]] == ["beginner"]


def test_picker_when_the_drafts_preset_was_deleted_selects_nothing(client):
    rs = RuleSet(ac_system="ascending")
    save_user_settings(client._settings_path, UserSettings(
        presets=[UserPreset(id="mine1", name="Mine", ruleset=rs)], default_preset="mine1"))
    draft_id = _start(client)
    save_user_settings(client._settings_path, UserSettings())   # preset deleted
    r = client.get(f"/wizard/{draft_id}/preset", headers=SPA)
    assert r.status_code == 200
    assert not any(p["selected"] for p in r.json()["data"]["presets"])


def test_finalised_ruleset_is_the_snapshot(client):
    """Editing a user preset after picking it never changes the draft."""
    save_user_settings(client._settings_path, UserSettings(
        presets=[UserPreset(id="mine1", name="Mine", ruleset=RuleSet(ac_system="ascending"))]))
    draft_id = _start(client)
    client.post(f"/wizard/{draft_id}/preset", data={"preset_id": "mine1"})
    save_user_settings(client._settings_path, UserSettings(
        presets=[UserPreset(id="mine1", name="Mine", ruleset=RuleSet())], default_preset="mine1"))
    assert _draft(client, draft_id)["ruleset"]["ac_system"] == "ascending"
