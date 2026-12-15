"""Tests for the per-character /rules step in the wizard.

Confirms that:
  * /rules is reached through Customise on the preset step
  * /rules renders the full toggle/radio matrix
  * POST /rules applies the new ruleset and cascades into downstream clears
    when a structurally-meaningful rule changes
  * Idempotent re-posts leave the draft alone
"""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_draft, save_draft
from tests.settings_helpers import start_draft, use_ruleset
from aose.models import RuleSet
from aose.web.app import create_app
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")


def _make_client(tmp_path, ruleset):
    characters_dir = tmp_path / "characters"
    drafts_dir = tmp_path / "drafts"
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir(parents=True)
    settings_path = tmp_path / "settings.json"
    use_ruleset(settings_path, ruleset)
    app = create_app(
        data_dir=DATA_DIR,
        characters_dir=characters_dir,
        drafts_dir=drafts_dir,
        examples_dir=examples_dir,
        settings_path=settings_path,
    )
    client = TestClient(app, follow_redirects=False)
    client._drafts_dir = drafts_dir
    client._settings_path = settings_path
    return client


@pytest.fixture
def client(tmp_path):
    return _make_client(tmp_path, RuleSet())


def _start(client):
    return start_draft(client, customise=True)


def _rules_form(**overrides):
    """Build form data for POST /wizard/{id}/rules matching RuleSet() defaults.
    Pass ``rule="on"`` to enable a bool, a value to pick a choice (e.g.
    ``demihumans="demihuman_classes"``), ``rule=None`` to drop a field."""
    data = {
        "ac_system": "descending_thac0",
        "demihumans": "race_and_class",
        "encumbrance": "basic",
    }
    for k, v in overrides.items():
        if v is None:
            data.pop(k, None)
        else:
            data[k] = v
    return data


# ── /new opens the preset step; Customise adds /rules after it ─────────────

def test_new_redirects_to_abilities(client):
    r = client.get("/wizard/new")
    assert r.status_code == 303
    assert r.headers["location"].endswith("/abilities")


def test_rules_follows_preset_in_breadcrumb(client):
    draft_id = _start(client)
    r = client.get(f"/wizard/{draft_id}/rules")
    start = r.text.index('wizard-steps')
    end = r.text.index('</ol>', start)
    breadcrumb = r.text[start:end]
    # Rules (the preset step, a back link) → Customise → Abilities
    assert f'href="/wizard/{draft_id}/preset"' in breadcrumb
    assert breadcrumb.index("Rules") < breadcrumb.index("Customise") < breadcrumb.index("Abilities")



def test_breadcrumb_numbers_start_at_abilities(client):
    """Rules (and Customise) are set-up steps with no number; Abilities is I."""
    draft_id = _start(client)
    r = client.get(f"/wizard/{draft_id}/abilities")
    start = r.text.index('wizard-steps')
    breadcrumb = r.text[start:r.text.index('</ol>', start)]
    nums = re.findall(r'class="step-num[^"]*"[^>]*>([^<]+)</span>\s*<span class="step-label">([^<]+)<',
                      breadcrumb)
    by_label = dict((label, num) for num, label in nums)
    assert by_label["Rules"] == "§" and by_label["Customise"] == "§"
    labels = [label for _num, label in nums]
    after = labels[labels.index("Abilities"):]
    assert [by_label[label] for label in after[:3]] == ["I", "II", "III"]

# ── GET /rules renders the matrix ─────────────────────────────────────────

def test_get_rules_renders_every_bool_toggle(client):
    draft_id = _start(client)
    r = client.get(f"/wizard/{draft_id}/rules")
    for field in ("weapon_proficiency",
                  "secondary_skills", "multiclassing", "lift_demihuman_restrictions"):
        assert f'name="{field}"' in r.text, f"missing toggle for {field}"
    # The AC system and demihuman method are choose-one radios.
    for field, value in (("ac_system", "ascending"), ("demihumans", "both")):
        assert re.search(rf'name="{field}"[^>]*value="{value}"', r.text)


def test_get_rules_renders_choice_radios(client):
    draft_id = _start(client)
    r = client.get(f"/wizard/{draft_id}/rules")
    assert 'name="encumbrance"' in r.text
    assert 'value="detailed"' in r.text


def test_get_rules_prefills_from_settings(tmp_path):
    """The settings.json defaults flow into a fresh draft."""
    client = _make_client(tmp_path, RuleSet(ac_system="ascending", multiclassing=True))
    draft_id = _start(client)
    r = client.get(f"/wizard/{draft_id}/rules")
    # the ascending AC radio and the multiclassing checkbox are 'checked'
    assert re.search(r'<input[^>]*name="ac_system"[^>]*value="ascending"[^>]*checked', r.text)
    assert re.search(r'<input[^>]*name="multiclassing"[^>]*checked', r.text)


# ── POST /rules: no-op preserves abilities ────────────────────────────────

def test_post_rules_does_not_seed_abilities(client):
    """Re-posting rules must never seed abilities — the player rolls on the abilities step."""
    draft_id = _start(client)
    assert "abilities" not in load_draft(draft_id, client._drafts_dir)
    r = client.post(f"/wizard/{draft_id}/rules", data=_rules_form())
    assert r.status_code == 303
    assert "abilities" not in load_draft(draft_id, client._drafts_dir)


def test_post_rules_advances_to_abilities(client):
    draft_id = _start(client)
    r = client.post(f"/wizard/{draft_id}/rules", data=_rules_form())
    assert r.headers["location"].endswith("/abilities")


# ── Cascading clears: demihumans choice ───────────────────────────────────

def test_changing_demihumans_clears_race_and_class(client):
    draft_id = _start(client)
    # Build up to a class (default mode is separate)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form())
    draft = load_draft(draft_id, client._drafts_dir)
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, client._drafts_dir)
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})

    # Switch to demihuman classes
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(demihumans="demihuman_classes"))
    draft = load_draft(draft_id, client._drafts_dir)
    assert "race_id" not in draft
    assert "class_id" not in draft


# ── Cascading clears: HP rule changes ─────────────────────────────────────

def test_toggling_reroll_hp_rule_clears_hp_only(client):
    draft_id = _start(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form())
    draft = load_draft(draft_id, client._drafts_dir)
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, client._drafts_dir)
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/identity", data={"name": "T", "alignment": "law"})
    client.post(f"/wizard/{draft_id}/hp/roll")
    assert "hp_roll" in load_draft(draft_id, client._drafts_dir)

    # Toggle reroll_1s_2s_hp_l1 on — only HP is cleared
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(reroll_1s_2s_hp_l1="on"))
    draft = load_draft(draft_id, client._drafts_dir)
    assert "hp_roll" not in draft  # cleared so HP step re-rolls under new rule
    assert draft.get("race_id") == "dwarf"
    assert draft.get("class_id") == "fighter"
    assert draft.get("alignment") == "law"


# ── Cascading clears: weapon_proficiency toggle ───────────────────────────

def test_toggling_weapon_proficiency_clears_only_proficiencies(client):
    draft_id = _start(client)
    # Start with weapon_proficiency ON so we can pick some
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(weapon_proficiency="on"))
    draft = load_draft(draft_id, client._drafts_dir)
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, client._drafts_dir)
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/proficiencies", data={
        "weapon": ["sword", "spear", "mace", "hand_axe"],
    })
    assert load_draft(draft_id, client._drafts_dir).get("proficiencies")

    # Turn weapon_proficiency OFF
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form())
    draft = load_draft(draft_id, client._drafts_dir)
    assert "proficiencies" not in draft
    assert draft.get("class_id") == "fighter"  # everything else survives


# ── Cascading clears: turning multiclassing off drops the combo ───────────

def test_turning_multiclassing_off_drops_combo(client):
    draft_id = _start(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(multiclassing="on"))
    draft = load_draft(draft_id, client._drafts_dir)
    draft["abilities"] = {"STR": 12, "INT": 14, "WIS": 11, "DEX": 14, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, client._drafts_dir)
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "elf"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter,magic_user"})
    assert "class_ids" in load_draft(draft_id, client._drafts_dir)

    client.post(f"/wizard/{draft_id}/rules", data=_rules_form())
    draft = load_draft(draft_id, client._drafts_dir)
    assert "class_ids" not in draft
    assert "class_id" not in draft  # combo cleared entirely


# ── Per-character ruleset persists into the final character ───────────────

def test_per_character_rules_persist_to_saved_character(tmp_path):
    """Setting one ruleset globally and a different one in the wizard:
    the character snapshot should reflect the wizard's choices."""
    from aose.characters import load_character
    client = _make_client(tmp_path, RuleSet())  # global default
    draft_id = _start(client)
    # Override at /rules: pick ascending AC
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(ac_system="ascending"))
    draft = load_draft(draft_id, client._drafts_dir)
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, client._drafts_dir)
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/hp/roll")
    client.post(f"/wizard/{draft_id}/hp")
    client.post(f"/wizard/{draft_id}/identity", data={"name": "Thorin", "alignment": "law"})
    r = client.post(f"/wizard/{draft_id}/finalize")
    char_id = r.headers["location"].split("/")[-1]
    spec = load_character(char_id, tmp_path / "characters")
    assert spec.ruleset.ac_system == "ascending"
    # The saved preset is unchanged
    from aose.characters import load_user_settings
    [preset] = load_user_settings(client._settings_path).presets
    assert preset.ruleset.ac_system == "descending_thac0"


def test_demihuman_classes_via_wizard_forces_race_and_class_rules_off(client):
    draft_id = _start(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(
        demihumans="demihuman_classes", multiclassing="on", lift_demihuman_restrictions="on",
    ))
    rs = load_draft(draft_id, client._drafts_dir)["ruleset"]
    assert rs["demihumans"] == "demihuman_classes"
    assert rs["multiclassing"] is False
    assert rs["lift_demihuman_restrictions"] is False


def test_turning_two_weapon_off_clears_off_hand_weapon(client):
    draft_id = _start(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(two_weapon_fighting="on"))
    draft = load_draft(draft_id, client._drafts_dir)
    draft["items"] = [
        {"instance_id": "t_sword", "catalog_id": "sword", "equip": "main_hand",
         "location": {"kind": "carried"}, "count": 1},
        {"instance_id": "t_dagger", "catalog_id": "dagger", "equip": "off_hand",
         "location": {"kind": "carried"}, "count": 1},
    ]
    save_draft(draft_id, draft, client._drafts_dir)

    client.post(f"/wizard/{draft_id}/rules", data=_rules_form())
    draft = load_draft(draft_id, client._drafts_dir)
    off_hand = next((i for i in draft.get("items", []) if i.get("equip") == "off_hand"), None)
    main_hand = next((i for i in draft.get("items", []) if i.get("equip") == "main_hand"), None)
    assert off_hand is None
    assert main_hand is not None and main_hand.get("catalog_id") == "sword"


def test_turning_two_weapon_off_leaves_off_hand_shield(client):
    draft_id = _start(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(two_weapon_fighting="on"))
    draft = load_draft(draft_id, client._drafts_dir)
    draft["items"] = [
        {"instance_id": "t_sword", "catalog_id": "sword", "equip": "main_hand",
         "location": {"kind": "carried"}, "count": 1},
        {"instance_id": "t_shield", "catalog_id": "shield", "equip": "off_hand",
         "location": {"kind": "carried"}, "count": 1},
    ]
    save_draft(draft_id, draft, client._drafts_dir)

    client.post(f"/wizard/{draft_id}/rules", data=_rules_form())
    draft = load_draft(draft_id, client._drafts_dir)
    off_hand = next((i for i in draft.get("items", []) if i.get("equip") == "off_hand"), None)
    assert off_hand is not None and off_hand.get("catalog_id") == "shield"


def test_changing_lift_demihuman_clears_class_and_downstream(client):
    draft_id = _start(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form())
    draft = load_draft(draft_id, client._drafts_dir)
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, client._drafts_dir)
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    assert "class_id" in load_draft(draft_id, client._drafts_dir)

    # Flip lift_demihuman_restrictions on — class + downstream must clear, race stays
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(lift_demihuman_restrictions="on"))
    draft = load_draft(draft_id, client._drafts_dir)
    assert "class_id" not in draft
    assert draft.get("race_id") == "dwarf"  # race survives (mirrors a race change clear)
