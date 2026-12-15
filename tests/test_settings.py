"""Tests for the ruleset settings page and wizard integration."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_draft, load_character, load_user_settings
from aose.models import RuleSet
from aose.web.app import create_app
from tests.settings_helpers import TEST_PRESET_ID, use_ruleset
from tests.content_helpers import sources_except
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")


@pytest.fixture
def client(tmp_path):
    characters_dir = tmp_path / "characters"
    drafts_dir = tmp_path / "drafts"
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir()
    settings_path = tmp_path / "settings.json"
    app = create_app(
        data_dir=DATA_DIR,
        characters_dir=characters_dir,
        drafts_dir=drafts_dir,
        examples_dir=examples_dir,
        settings_path=settings_path,
    )
    client = TestClient(app, follow_redirects=False)
    client._settings_path = settings_path  # noqa: SLF001 — test convenience
    return client


# ── The preset editor renders the shared rule form ─────────────────────────

def test_preset_editor_renders(client):
    r = client.get("/settings?new=1")
    assert r.status_code == 200
    assert "Rules Presets" in r.text
    assert "Ascending AC" in r.text
    # Strict Mode is a campaign restriction, not a personal rule.
    assert "Strict Mode" not in r.text
    assert "Carcass Crawler Issue 3" in r.text  # a source panel header


def _radio(text, field, value):
    """The <input> tag of one radio in the rule form."""
    m = re.search(rf'<input[^>]*name="{field}"[^>]*value="{value}"[^>]*>', text)
    assert m, f"no {field}={value} radio"
    return m.group(0)


def test_new_preset_editor_starts_from_beginner(client):
    r = client.get("/settings?new=1")
    # Beginner uses ascending AC: that radio is checked, THAC0 isn't.
    assert "checked" in _radio(r.text, "ac_system", "ascending")
    assert "checked" not in _radio(r.text, "ac_system", "descending_thac0")


def test_preset_editor_reflects_saved_state(client):
    use_ruleset(client._settings_path, RuleSet(ac_system="descending_matrix"))
    r = client.get(f"/settings?edit={TEST_PRESET_ID}")
    assert "checked" in _radio(r.text, "ac_system", "descending_matrix")
    assert "checked" not in _radio(r.text, "ac_system", "ascending")


def test_settings_page_links_in_nav(client):
    r = client.get("/")
    assert 'href="/settings"' in r.text


def test_no_pending_badges(client):
    """Unbuilt rules are hidden (see test_optional_rules_catalogue), so the
    preset editor never renders a 'pending' badge."""
    for url in ("/settings", "/settings?new=1"):
        r = client.get(url)
        assert "rule-pending" not in r.text
        assert ">pending<" not in r.text


# ── Saving a preset parses the rule form ───────────────────────────────────

def _saved_ruleset(client):
    [preset] = load_user_settings(client._settings_path).presets
    return preset.ruleset


def test_post_preset_persists_to_disk(client):
    r = client.post("/settings/presets", data={
        "name": "Mine",
        "ac_system": "ascending",
        "reroll_1s_2s_hp_l1": "on",
        "encumbrance": "detailed",
    })
    assert r.status_code == 303
    assert r.headers["location"] == "/settings?saved=1"

    rs = _saved_ruleset(client)
    assert rs.ac_system == "ascending"
    assert rs.reroll_1s_2s_hp_l1 is True
    assert rs.encumbrance == "detailed"
    assert rs.weapon_proficiency is False


def test_post_preset_unchecking_clears_flag(client):
    use_ruleset(client._settings_path, RuleSet(ac_system="ascending", secondary_skills=True))
    client.post(f"/settings/presets/{TEST_PRESET_ID}",
                data={"name": "x", "ac_system": "descending_thac0"})  # no checkboxes ticked
    rs = _saved_ruleset(client)
    assert rs.ac_system == "descending_thac0"
    assert rs.secondary_skills is False


def test_post_preset_ignores_invalid_radio_choice(client):
    r = client.post("/settings/presets", data={"name": "x", "encumbrance": "made_up_mode"})
    assert r.status_code == 303
    # Falls back to the default since the choice was invalid.
    assert _saved_ruleset(client).encumbrance == "basic"


def test_get_settings_shows_flash_after_save(client):
    r = client.get("/settings?saved=1")
    assert "Preset saved" in r.text


# ── Wizard integration: settings flow into new characters ──────────────────

def _override_abilities(draft_id, drafts_dir, abilities):
    from aose.characters import load_draft, save_draft
    draft = load_draft(draft_id, drafts_dir)
    draft["abilities"] = abilities
    save_draft(draft_id, draft, drafts_dir)


def _run_wizard_to_completion(client, drafts_dir, name="Thorin"):
    r = client.get("/wizard/new")
    draft_id = r.headers["location"].split("/")[2]
    _override_abilities(draft_id, drafts_dir, {
        "STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10,
    })
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    for _ in range(30):                      # re-rolled 1s & 2s take more presses
        client.post(f"/wizard/{draft_id}/hp/roll")
        if "hp_roll" in load_draft(draft_id, drafts_dir):
            break
    client.post(f"/wizard/{draft_id}/hp")
    client.post(f"/wizard/{draft_id}/identity", data={"name": name, "alignment": "law"})
    r = client.post(f"/wizard/{draft_id}/finalize")
    char_id = r.headers["location"].split("/")[-1]
    return char_id


def test_new_character_inherits_active_ruleset(client, tmp_path):
    use_ruleset(client._settings_path, RuleSet(ac_system="ascending", reroll_1s_2s_hp_l1=True))
    char_id = _run_wizard_to_completion(client, tmp_path / "drafts")
    spec = load_character(char_id, tmp_path / "characters")
    assert spec.ruleset.ac_system == "ascending"
    assert spec.ruleset.reroll_1s_2s_hp_l1 is True


def test_changing_settings_does_not_alter_existing_character(client, tmp_path):
    # Build with a descending-AC preset
    use_ruleset(client._settings_path, RuleSet())
    char_id_default = _run_wizard_to_completion(client, tmp_path / "drafts", name="Default")
    # Change settings
    use_ruleset(client._settings_path, RuleSet(ac_system="ascending"))
    # Build a second character
    char_id_asc = _run_wizard_to_completion(client, tmp_path / "drafts", name="Ascending")
    # Old character still has descending AC
    spec_default = load_character(char_id_default, tmp_path / "characters")
    spec_asc = load_character(char_id_asc, tmp_path / "characters")
    assert spec_default.ruleset.ac_system == "descending_thac0"
    assert spec_asc.ruleset.ac_system == "ascending"


def test_ascending_ac_renders_on_sheet(client, tmp_path):
    """End-to-end: setting ascending AC should change what the sheet shows."""
    use_ruleset(client._settings_path, RuleSet(ac_system="ascending"))
    char_id = _run_wizard_to_completion(client, tmp_path / "drafts")
    r = client.get(f"/character/{char_id}")
    assert r.status_code == 200
    # Ascending AC sheets show "Attack Bonus", descending sheets show "THAC0"
    assert "Attack Bonus" in r.text
    # Check the combat tab label, not the whole page — item descriptions in the
    # shop expander may legitimately mention "THAC0".
    assert 'class="tab">THAC0' not in r.text


def _start_draft_with(client, drafts_dir):
    """Start a draft and walk it up to the HP step."""
    from aose.characters import load_draft, save_draft
    r = client.get("/wizard/new")
    draft_id = r.headers["location"].split("/")[2]
    draft = load_draft(draft_id, drafts_dir)
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, drafts_dir)
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    return draft_id


# ── Reroll 1s & 2s ─────────────────────────────────────────────────────────

def test_reroll_rule_shows_banner(client, tmp_path):
    use_ruleset(client._settings_path, RuleSet(reroll_1s_2s_hp_l1=True))
    draft_id = _start_draft_with(client, tmp_path / "drafts")
    r = client.get(f"/wizard/{draft_id}/class_setup")
    assert "Reroll 1s &amp; 2s at L1" in r.text


def test_reroll_rule_never_yields_1_or_2_after_many_rolls(client, tmp_path):
    """Statistical: with reroll active, hp_roll on a d8 must stay ≥ 3."""
    from aose.characters import load_draft
    use_ruleset(client._settings_path, RuleSet(reroll_1s_2s_hp_l1=True))
    # HP is locked once settled, so each iteration uses a fresh draft. A 1 or 2
    # is shown and must be re-rolled by further presses before HP settles.
    for _ in range(40):
        fresh = _start_draft_with(client, tmp_path / "drafts")
        for _press in range(30):
            client.post(f"/wizard/{fresh}/hp/roll")
            draft = load_draft(fresh, tmp_path / "drafts")
            if "hp_roll" in draft:
                break
            assert draft["hp_sets"][-1][0][-1] < 3     # only a low die holds it up
        assert draft["hp_roll"] >= 3, f"got {draft['hp_roll']} which should have been rerolled"


def test_reroll_rule_still_shows_roll_button(client, tmp_path):
    """Reroll rule keeps the user in control of clicking Roll."""
    use_ruleset(client._settings_path, RuleSet(reroll_1s_2s_hp_l1=True))
    draft_id = _start_draft_with(client, tmp_path / "drafts")
    r = client.get(f"/wizard/{draft_id}/class_setup")
    assert f'/wizard/{draft_id}/hp/roll' in r.text


# ── No-rule baseline (regression guard) ───────────────────────────────────

def test_default_ruleset_keeps_normal_hp_roll_flow(client, tmp_path):
    """With no HP rules, the user still clicks Roll and any 1-8 result is valid."""
    from aose.characters import load_draft
    draft_id = _start_draft_with(client, tmp_path / "drafts")
    r = client.get(f"/wizard/{draft_id}/class_setup")
    # No rule banner
    assert "Max HP at L1" not in r.text
    assert "Reroll 1s" not in r.text
    # hp_roll not auto-populated
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert "hp_roll" not in draft


# ── Parser: checkbox-driven rules ──────────────────────────────────────────

from tests.settings_helpers import parse_form


class _Form(dict):
    """Minimal stand-in for a Starlette FormData: supports `in` and `.get`.
    The parser only uses membership tests and `.get`, so a dict suffices."""


def test_parser_demihumans_radio():
    rs = parse_form(_Form({"demihumans": "demihuman_classes"}))
    assert rs.demihumans == "demihuman_classes"


def test_parser_demihumans_absent_keeps_default():
    rs = parse_form(_Form({}))
    assert rs.demihumans == "race_and_class"


def test_parser_demihuman_classes_forces_dependent_rules_off():
    """Lifting restrictions and multiple classes need separate race + class,
    and human racial abilities nest under lifting: all forced off."""
    rs = parse_form(_Form({
        "demihumans": "demihuman_classes",
        "multiclassing": "on",
        "lift_demihuman_restrictions": "on",
        "human_racial_abilities": "on",
    }))
    assert rs.demihumans == "demihuman_classes"
    assert rs.multiclassing is False
    assert rs.lift_demihuman_restrictions is False
    assert rs.human_racial_abilities is False


def test_parser_lift_off_forces_human_off():
    rs = parse_form(_Form({
        "demihumans": "race_and_class",
        "human_racial_abilities": "on",
    }))  # lift not checked
    assert rs.lift_demihuman_restrictions is False
    assert rs.human_racial_abilities is False


def test_parser_full_race_and_class_chain_kept():
    rs = parse_form(_Form({
        "demihumans": "race_and_class",
        "lift_demihuman_restrictions": "on",
        "human_racial_abilities": "on",
        "multiclassing": "on",
    }))
    assert rs.lift_demihuman_restrictions is True
    assert rs.human_racial_abilities is True
    assert rs.multiclassing is True


def test_parser_ignores_strict_mode():
    # Strict Mode is not a rule (it is a campaign restriction).
    assert parse_form(_Form({"strict_mode": "on"})) == parse_form(_Form({}))


def test_parser_reads_ticked_books_only():
    rs = parse_form(
        _Form({"source_carcass_crawler_3": "on"}))
    assert rs.content_sources == ["carcass_crawler_3"]


def test_parser_reads_core_content():
    assert parse_form(_Form({})).core_content == "all"
    assert parse_form(_Form({"core_content": "bx"})).core_content == "bx"
    # An unknown value keeps the default.
    assert parse_form(_Form({"core_content": "zz"})).core_content == "all"


# ── optional_staves rule ───────────────────────────────────────────────────


def test_optional_staves_toggle_rendered(client):
    r = client.get("/settings?new=1")
    assert r.status_code == 200
    assert "Arcane spell casters and staves" in r.text


def test_optional_staves_round_trips(client):
    # Post the settings form with the toggle on; reload and confirm it persisted.
    r = client.post("/settings/presets", data={"name": "Staves", "optional_staves": "on"})
    assert r.status_code == 303
    [preset] = load_user_settings(client._settings_path).presets
    r2 = client.get(f"/settings?edit={preset.id}")
    # Precise: the optional_staves checkbox itself is rendered checked. (A bare
    # `"checked" in text` would be always-true since other rules default on.)
    assert re.search(
        r'name="optional_staves"[^>]*\bchecked\b', r2.text, re.DOTALL
    )


def _new_draft_with_sources(client, drafts_dir, disabled):
    """Start a draft, confirm abilities, and switch on every book except
    `disabled` directly."""
    from aose.characters import load_draft, save_draft
    r = client.get("/wizard/new")
    draft_id = r.headers["location"].split("/")[2]
    draft = load_draft(draft_id, drafts_dir)
    draft["abilities"] = {"STR": 13, "INT": 13, "WIS": 13, "DEX": 13, "CON": 13, "CHA": 13}
    draft["abilities_confirmed"] = True
    draft["ruleset"]["content_sources"] = sources_except(*disabled)
    save_draft(draft_id, draft, drafts_dir)
    return draft_id


def test_race_step_shows_advanced_when_enabled(client, tmp_path):
    draft_id = _new_draft_with_sources(client, tmp_path / "drafts", [])
    r = client.get(f"/wizard/{draft_id}/race")
    assert 'value="elf"' in r.text


# Per-source content toggles, exercised with a supplement (core content is
# always on). Carcass Crawler 3 brings races (dragonborn) and classes (mutoid).

def test_race_step_hides_supplement_race_when_disabled(client, tmp_path):
    drafts = tmp_path / "drafts"
    enabled = _new_draft_with_sources(client, drafts, [])
    assert 'value="dragonborn"' in client.get(f"/wizard/{enabled}/race").text
    draft_id = _new_draft_with_sources(client, drafts, ["carcass_crawler_3"])
    r = client.get(f"/wizard/{draft_id}/race")
    assert 'value="human"' in r.text
    assert 'value="dragonborn"' not in r.text


def test_class_step_hides_supplement_class_when_disabled(client, tmp_path):
    from aose.characters import load_draft, save_draft
    drafts = tmp_path / "drafts"

    def class_page(disabled):
        # Demihuman classes so the class step renders without a race pick.
        draft_id = _new_draft_with_sources(client, drafts, disabled)
        draft = load_draft(draft_id, drafts)
        draft["ruleset"]["demihumans"] = "demihuman_classes"
        save_draft(draft_id, draft, drafts)
        return client.get(f"/wizard/{draft_id}/class").text

    assert 'value="mutoid"' in class_page([])
    text = class_page(["carcass_crawler_3"])
    assert 'value="fighter"' in text
    assert 'value="mutoid"' not in text


def test_disabling_content_clears_orphaned_race(client, tmp_path):
    from aose.characters import load_draft
    drafts = tmp_path / "drafts"
    draft_id = _new_draft_with_sources(client, drafts, [])
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "dragonborn"})
    assert load_draft(draft_id, drafts).get("race_id") == "dragonborn"
    data = {"demihumans": "race_and_class"}
    data.update({f"source_{s}": "on" for s in sources_except("carcass_crawler_3")})
    client.post(f"/wizard/{draft_id}/rules", data=data)
    assert "race_id" not in load_draft(draft_id, drafts)


def test_source_rules_attributes_rules_to_sources():
    from aose.web.settings_routes import SOURCE_RULES, flatten_rule_fields
    # Core rules come from the catalogue; only supplements keep a tree.
    assert "ose_core" not in SOURCE_RULES
    # CC1 contributes combat_talents; CC3 contributes nothing.
    cc1 = flatten_rule_fields(SOURCE_RULES.get("carcass_crawler_1", []))
    assert "combat_talents" in cc1
    assert SOURCE_RULES.get("carcass_crawler_3", []) == []
    # Strict Mode is a campaign restriction, never inside a source tree.
    for tree in SOURCE_RULES.values():
        assert "strict_mode" not in flatten_rule_fields(tree)


def test_every_supplement_rule_has_a_name_and_description():
    from aose.models.optional_rules import supplement_bool_nodes
    for node in supplement_bool_nodes():
        assert node["name"] and node["description"], node["field"]


def test_shelves_group_books_in_order():
    from aose.data.loader import GameData
    from aose.web.settings_routes import shelves_payload
    data = GameData.load(DATA_DIR)
    shelves = {s["id"]: s for s in shelves_payload(data)}
    assert list(shelves) == ["supplement", "carcass_crawler", "adventure"]
    assert [b["id"] for b in shelves["supplement"]["books"]] == ["ose_demonic_grimoire"]
    assert [b["name"] for b in shelves["carcass_crawler"]["books"]] == [
        f"Issue {n}" for n in range(1, 7)]
    # Adventures is a placeholder that says so.
    assert shelves["adventure"]["books"] == [] and shelves["adventure"]["empty"]
    cc1 = shelves["carcass_crawler"]["books"][0]
    assert cc1["field"] == "source_carcass_crawler_1"
    assert "combat_talents" in [r["setting"] for r in cc1["rules"]]


def test_source_adds_names_what_a_book_brings():
    from aose.data.loader import GameData
    from aose.web.settings_routes import source_adds
    data = GameData.load(DATA_DIR)
    adds = source_adds(data, "ose_demonic_grimoire")
    assert "Tiefling" in adds and "(Demonic Grimoire)" not in adds
    assert "Mutoid" in source_adds(data, "carcass_crawler_3")


def test_two_weapon_fighting_and_initiative_are_catalogued():
    from aose.models import RuleSet
    from tests.settings_helpers import ose_data
    rs = RuleSet()
    assert rs.two_weapon_fighting is False and rs.individual_initiative is False
    names = ose_data().optional_rules.setting_names()
    assert names["two_weapon_fighting"] == "Attacking with two weapons"
    assert names["individual_initiative"] == "Individual initiative"


def test_disabling_content_keeps_classic_race(client, tmp_path):
    from aose.characters import load_draft
    drafts = tmp_path / "drafts"
    draft_id = _new_draft_with_sources(client, drafts, [])
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    data = {"demihumans": "race_and_class"}
    data.update({f"source_{s}": "on" for s in sources_except("carcass_crawler_3")})
    client.post(f"/wizard/{draft_id}/rules", data=data)
    draft = load_draft(draft_id, drafts)
    assert draft.get("race_id") == "human"


def test_settings_renders_book_switches(client):
    r = client.get("/settings?new=1")
    assert 'name="source_carcass_crawler_3"' in r.text
    assert 'name="source_ose_demonic_grimoire"' in r.text
    assert 'name="core_content"' in r.text and 'value="bx"' in r.text
    # Core is always on: it has no book switch.
    assert 'name="source_ose_core"' not in r.text
    assert "No adventure content" in r.text


def test_post_preset_persists_books_and_core_content(client):
    client.post("/settings/presets", data={
        "name": "x", "core_content": "bx", "source_carcass_crawler_3": "on"})
    rs = _saved_ruleset(client)
    assert rs.core_content == "bx"
    assert rs.content_sources == ["carcass_crawler_3"]


