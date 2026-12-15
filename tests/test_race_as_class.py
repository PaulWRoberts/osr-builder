"""Tests for demihuman classes (race-as-class: `demihumans` = "demihuman_classes")."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, load_draft, save_draft
from tests.settings_helpers import use_ruleset
from aose.data.loader import GameData
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.engine.features import feature_modifiers
from aose.sheet.view import _is_race_as_class, _race_features, build_sheet
from aose.web.app import create_app
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")


@pytest.fixture
def split_client(tmp_path):
    """Default mode: separate race & class (the rule's 'on' state)."""
    return _make_client(tmp_path, RuleSet(demihumans="race_and_class"))


@pytest.fixture
def rac_client(tmp_path):
    """Race-as-class mode (the rule turned off)."""
    return _make_client(tmp_path, RuleSet(demihumans="demihuman_classes"))


def _make_client(tmp_path, ruleset):
    characters_dir = tmp_path / "characters"
    drafts_dir = tmp_path / "drafts"
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir()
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
    client._settings_path = settings_path
    client._drafts_dir = drafts_dir
    client._characters_dir = characters_dir
    return client


# ── Data ───────────────────────────────────────────────────────────────────

def test_dwarf_loads_with_race_locked():
    data = GameData.load(DATA_DIR)
    cls = data.classes["dwarf"]
    assert cls.name == "Dwarf"
    assert cls.race_locked == "dwarf"
    assert cls.max_level == 12


def test_human_race_loads():
    data = GameData.load(DATA_DIR)
    human = data.races["human"]
    assert human.name == "Human"
    assert human.allowed_classes == []  # any class
    assert human.class_level_caps == {}


# ── Step list / navigation ────────────────────────────────────────────────

def _start(client):
    r = client.get("/wizard/new")
    draft_id = r.headers["location"].split("/")[2]
    draft = load_draft(draft_id, client._drafts_dir)
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, client._drafts_dir)
    return draft_id


def test_split_mode_abilities_post_goes_to_race(split_client):
    draft_id = _start(split_client)
    r = split_client.post(f"/wizard/{draft_id}/abilities", data={})
    assert r.headers["location"].endswith("/race")


def test_rac_mode_abilities_post_skips_race(rac_client):
    draft_id = _start(rac_client)
    r = rac_client.post(f"/wizard/{draft_id}/abilities", data={})
    assert r.headers["location"].endswith("/class")


def test_rac_mode_breadcrumb_omits_race(rac_client):
    draft_id = _start(rac_client)
    rac_client.post(f"/wizard/{draft_id}/abilities", data={"name": "X"})
    r = rac_client.get(f"/wizard/{draft_id}/class")
    # The breadcrumb is the <ol class="wizard-steps">...</ol> block.
    start = r.text.index('wizard-steps')
    end = r.text.index('</ol>', start)
    breadcrumb = r.text[start:end]
    assert "Race" not in breadcrumb
    assert "Class" in breadcrumb


# ── Class step display ────────────────────────────────────────────────────

def test_split_mode_class_step_hides_race_locked_entries(split_client):
    draft_id = _start(split_client)
    split_client.post(f"/wizard/{draft_id}/abilities", data={"name": "X"})
    split_client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    r = split_client.get(f"/wizard/{draft_id}/class")
    # Dwarf-as-class entry must not appear as a pickable class
    assert 'value="dwarf"' not in r.text
    # But the regular fighter class is present
    assert 'value="fighter"' in r.text


def test_rac_mode_class_step_shows_all_classes(rac_client):
    draft_id = _start(rac_client)
    rac_client.post(f"/wizard/{draft_id}/abilities", data={"name": "X"})
    r = rac_client.get(f"/wizard/{draft_id}/class")
    assert 'value="dwarf"' in r.text
    assert 'value="fighter"' in r.text


def test_rac_mode_class_step_shows_demihuman_badge(rac_client):
    draft_id = _start(rac_client)
    rac_client.post(f"/wizard/{draft_id}/abilities", data={"name": "X"})
    r = rac_client.get(f"/wizard/{draft_id}/class")
    assert "demihuman" in r.text  # the badge text on race-locked cards


# ── Class POST behaviour ──────────────────────────────────────────────────

def test_rac_mode_picking_race_locked_assigns_race(rac_client):
    draft_id = _start(rac_client)
    rac_client.post(f"/wizard/{draft_id}/abilities", data={})
    r = rac_client.post(f"/wizard/{draft_id}/class", data={"class_id": "dwarf"})
    assert r.status_code == 303
    draft = load_draft(draft_id, rac_client._drafts_dir)
    assert draft["race_id"] == "dwarf"
    assert draft["class_id"] == "dwarf"


def test_rac_mode_picking_human_class_defaults_to_human_race(rac_client):
    draft_id = _start(rac_client)
    rac_client.post(f"/wizard/{draft_id}/abilities", data={})
    r = rac_client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    assert r.status_code == 303
    draft = load_draft(draft_id, rac_client._drafts_dir)
    assert draft["race_id"] == "human"


def test_split_mode_rejects_race_locked_class_via_post(split_client):
    """Defence-in-depth: a forged POST of dwarf in split mode must 400."""
    draft_id = _start(split_client)
    split_client.post(f"/wizard/{draft_id}/abilities", data={"name": "X"})
    split_client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    r = split_client.post(f"/wizard/{draft_id}/class", data={"class_id": "dwarf"})
    assert r.status_code == 400


def test_rac_mode_low_con_still_rejects_dwarf(rac_client):
    """Dwarf class requires CON 9 — abilities should still gate it."""
    r = rac_client.get("/wizard/new")
    draft_id = r.headers["location"].split("/")[2]
    draft = load_draft(draft_id, rac_client._drafts_dir)
    draft["abilities"] = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 5, "CHA": 10}
    save_draft(draft_id, draft, rac_client._drafts_dir)
    rac_client.post(f"/wizard/{draft_id}/abilities", data={})
    r = rac_client.post(f"/wizard/{draft_id}/class", data={"class_id": "dwarf"})
    assert r.status_code == 400


# ── Sheet rendering ───────────────────────────────────────────────────────

def _dwarf_spec() -> CharacterSpec:
    return CharacterSpec(
        name="Thorin",
        abilities={"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10},
        race_id="dwarf",
        classes=[ClassEntry(class_id="dwarf", level=1, hp_rolls=[8])],
        alignment="law",
        ruleset=RuleSet(demihumans="demihuman_classes"),
    )


def test_race_as_class_flag_true_for_dwarf_as_class():
    data = GameData.load(DATA_DIR)
    assert _is_race_as_class(_dwarf_spec(), data) is True


def test_race_as_class_flag_false_for_split_dwarf_fighter():
    data = GameData.load(DATA_DIR)
    spec = CharacterSpec(
        name="Thorin",
        abilities={"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10},
        race_id="dwarf",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="law",
        ruleset=RuleSet(),
    )
    assert _is_race_as_class(spec, data) is False


def test_sheet_class_summary_for_dwarf_as_class():
    data = GameData.load(DATA_DIR)
    sheet = build_sheet(_dwarf_spec(), data)
    assert sheet.class_summary == "Dwarf 1"
    assert sheet.race_name == "Dwarf"
    assert sheet.race_as_class is True


def test_sheet_subtitle_omits_race_for_race_as_class(rac_client):
    draft_id = _start(rac_client)
    rac_client.post(f"/wizard/{draft_id}/abilities", data={})
    rac_client.post(f"/wizard/{draft_id}/class", data={"class_id": "dwarf"})
    rac_client.post(f"/wizard/{draft_id}/hp/roll")
    rac_client.post(f"/wizard/{draft_id}/hp")
    rac_client.post(f"/wizard/{draft_id}/identity", data={"name": "Thorin", "alignment": "law"})
    rac_client.get(f"/wizard/{draft_id}/equipment")
    rac_client.post(f"/wizard/{draft_id}/equipment")
    r = rac_client.post(f"/wizard/{draft_id}/finalize")
    char_id = r.headers["location"].split("/")[-1]
    r = rac_client.get(f"/character/{char_id}")
    # Pills should show just "Dwarf 1 · Lawful" — not "Dwarf · Dwarf 1 · Lawful"
    # i.e. no double Dwarf when race_as_class is true.
    # In the new zine design the race pill is omitted when race_as_class is true.
    # Narrow to just the .tags div (not the full header — the XP track also shows adv.name).
    # The sheaf identity row (class / level / race / alignment) omits Race then.
    tags_start = r.text.index('class="f4"')
    tags_end = r.text.index('class="xprow"', tags_start)
    tags = r.text[tags_start:tags_end]
    assert tags.count("Dwarf") == 1


def test_sheet_subtitle_keeps_race_in_split_mode(split_client):
    draft_id = _start(split_client)
    split_client.post(f"/wizard/{draft_id}/abilities", data={})
    split_client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    split_client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    split_client.post(f"/wizard/{draft_id}/hp/roll")
    split_client.post(f"/wizard/{draft_id}/hp")
    split_client.post(f"/wizard/{draft_id}/identity", data={"name": "Thorin", "alignment": "law"})
    split_client.get(f"/wizard/{draft_id}/equipment")
    split_client.post(f"/wizard/{draft_id}/equipment")
    r = split_client.post(f"/wizard/{draft_id}/finalize")
    char_id = r.headers["location"].split("/")[-1]
    r = split_client.get(f"/character/{char_id}")
    # Subtitle should be "Dwarf · Fighter 1 · Lawful"
    assert "Dwarf" in r.text and "Fighter 1" in r.text


# ── Race / race-as-class features MUST NOT bleed ──────────────────────────
# A race-as-class CharClass is a self-contained stat block. The linked Race
# (same id) shares only its *name* — its features, feature-grants, and ability
# modifiers must NOT apply to the race-as-class character. They are separate
# entities: e.g. the Dwarf *race* has Resilience, the Dwarf *class* does not.

def _split_dwarf_fighter() -> CharacterSpec:
    return CharacterSpec(
        name="Thrain",
        abilities={"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10},
        race_id="dwarf",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="law",
        ruleset=RuleSet(demihumans="race_and_class"),
    )


def test_race_as_class_excludes_race_feature_grants():
    """The Dwarf race grants Resilience (CON-scaled save bonuses); the Dwarf
    class does not. A dwarf-as-class must get NO save grant from the race."""
    data = GameData.load(DATA_DIR)
    mods = feature_modifiers(_dwarf_spec(), data)
    assert not any(m.source == "Resilience" for m in mods)
    assert not any(m.target.startswith("save:") for m in mods)


def test_split_mode_race_keeps_resilience_grant():
    """Control: in split mode the Dwarf race DOES still grant Resilience."""
    data = GameData.load(DATA_DIR)
    mods = feature_modifiers(_split_dwarf_fighter(), data)
    assert any(m.source == "Resilience" for m in mods)
    assert any(m.target.startswith("save:") for m in mods)


def test_race_as_class_sheet_omits_race_features():
    """The sheet lists only the CLASS features for a race-as-class character —
    the linked Race's features (incl. its duplicate Combat/Infravision and the
    misleading 'Ability Modifiers' note) must not appear."""
    data = GameData.load(DATA_DIR)
    assert _race_features(_dwarf_spec(), data) == []


def test_split_mode_sheet_keeps_race_features():
    """Control: split-mode characters still list their race's features."""
    data = GameData.load(DATA_DIR)
    feats = _race_features(_split_dwarf_fighter(), data)
    assert any(f.name == "Resilience" for f in feats)


def test_race_as_class_goblin_no_double_defensive_bonus():
    """Goblin's Defensive Bonus grant is on BOTH the class and race feature.
    A goblin-as-class must apply it exactly once (from the class)."""
    data = GameData.load(DATA_DIR)
    spec = CharacterSpec(
        name="Grik",
        abilities={"STR": 12, "INT": 10, "WIS": 9, "DEX": 13, "CON": 12, "CHA": 8},
        race_id="goblin",
        classes=[ClassEntry(class_id="goblin", level=1, hp_rolls=[8])],
        alignment="chaos",
        ruleset=RuleSet(demihumans="demihuman_classes"),
    )
    defensive = [m for m in feature_modifiers(spec, data) if m.source == "Defensive Bonus"]
    assert len(defensive) == 1


def test_race_as_class_self_contained_grants_preserved():
    """The race-locked classes now carry their own grants (migrated off the
    race). A race-as-class character must still receive them — e.g. svirfneblin
    keeps Defensive Bonus + Light Sensitivity + Illusion Resistance; gnome keeps
    Defensive Bonus. (Their races still grant Resilience / Magic Resistance,
    which the classes do NOT list — those must stay excluded.)"""
    data = GameData.load(DATA_DIR)

    def grant_pairs(rid):
        spec = CharacterSpec(
            name="x",
            abilities={"STR": 12, "INT": 10, "WIS": 10, "DEX": 12, "CON": 13, "CHA": 9},
            race_id=rid,
            classes=[ClassEntry(class_id=rid, level=1, hp_rolls=[6])],
            alignment="neutral",
            ruleset=RuleSet(demihumans="demihuman_classes"),
        )
        return {(m.source, m.target) for m in feature_modifiers(spec, data)}

    svirf = grant_pairs("svirfneblin")
    assert ("Defensive Bonus", "ac") in svirf
    assert ("Light Sensitivity", "attack") in svirf
    assert ("Illusion Resistance", "save:vs:illusion") in svirf
    assert ("Defensive Bonus", "ac") in grant_pairs("gnome")


# ── End-to-end ────────────────────────────────────────────────────────────

def test_full_race_as_class_flow_creates_character(rac_client):
    draft_id = _start(rac_client)
    rac_client.post(f"/wizard/{draft_id}/abilities", data={})
    r = rac_client.post(f"/wizard/{draft_id}/class", data={"class_id": "dwarf"})
    assert r.status_code == 303
    rac_client.post(f"/wizard/{draft_id}/hp/roll")
    rac_client.post(f"/wizard/{draft_id}/hp")
    rac_client.post(f"/wizard/{draft_id}/identity", data={"name": "Thorin", "alignment": "law"})
    rac_client.get(f"/wizard/{draft_id}/equipment")
    rac_client.post(f"/wizard/{draft_id}/equipment")
    r = rac_client.post(f"/wizard/{draft_id}/finalize")
    char_id = r.headers["location"].split("/")[-1]
    spec = load_character(char_id, rac_client._characters_dir)
    assert spec.race_id == "dwarf"
    assert spec.classes[0].class_id == "dwarf"
    assert spec.ruleset.demihumans == "demihuman_classes"
