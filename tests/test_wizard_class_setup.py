"""Slice 5 (Class Setup / P6): human_racial_abilities flag, Human optional
ability modifiers, Blessed + locked HP, and the consolidated class_setup step."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_draft, save_draft
from tests.settings_helpers import start_draft, use_ruleset
from tests.conftest import page_markup
from aose.data.loader import GameData
from aose.models import Ability, RuleSet
from aose.web.app import create_app
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def _make_client(tmp_path, ruleset=None):
    characters_dir = tmp_path / "characters"
    drafts_dir = tmp_path / "drafts"
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir(parents=True)
    settings_path = tmp_path / "settings.json"
    use_ruleset(settings_path, ruleset or RuleSet())
    app = create_app(
        data_dir=DATA_DIR,
        characters_dir=characters_dir,
        drafts_dir=drafts_dir,
        examples_dir=examples_dir,
        settings_path=settings_path,
    )
    client = TestClient(app, follow_redirects=False)
    client._drafts_dir = drafts_dir
    client._characters_dir = characters_dir
    client._settings_path = settings_path
    return client


def _new_draft(client):
    r = client.get("/wizard/new")
    return r.headers["location"].split("/")[2]


def _set_abilities(client, draft_id, abilities):
    draft = load_draft(draft_id, client._drafts_dir)
    draft["abilities"] = abilities
    save_draft(draft_id, draft, client._drafts_dir)


# Strong scores so any race/class passes requirements.
_GOOD = {"STR": 13, "INT": 13, "WIS": 13, "DEX": 13, "CON": 13, "CHA": 13}


def _rules_form(**overrides):
    """POST body for /rules matching RuleSet() defaults (race and class)."""
    data = {"encumbrance": "basic", "demihumans": "race_and_class"}
    for k, v in overrides.items():
        if v is None:
            data.pop(k, None)
        else:
            data[k] = v
    return data


# ── Task 1: flag gating ────────────────────────────────────────────────────

def test_flag_defaults_off():
    assert RuleSet().human_racial_abilities is False


def test_flag_forced_off_without_lift(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    # Advanced but lift NOT checked -> flag must be forced off.
    client.post(f"/wizard/{draft_id}/rules",
                data=_rules_form(human_racial_abilities="on"))
    rs = load_draft(draft_id, client._drafts_dir)["ruleset"]
    assert rs["human_racial_abilities"] is False


def test_flag_forced_off_in_basic(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(
        demihumans="demihuman_classes", lift_demihuman_restrictions="on",
        human_racial_abilities="on"))
    rs = load_draft(draft_id, client._drafts_dir)["ruleset"]
    assert rs["human_racial_abilities"] is False


def test_flag_enabled_with_advanced_and_lift(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(
        lift_demihuman_restrictions="on", human_racial_abilities="on"))
    rs = load_draft(draft_id, client._drafts_dir)["ruleset"]
    assert rs["human_racial_abilities"] is True


def test_flag_renders_in_advanced_options(tmp_path):
    client = _make_client(tmp_path)
    draft_id = start_draft(client, customise=True)
    r = client.get(f"/wizard/{draft_id}/rules")
    assert 'name="human_racial_abilities"' in r.text


def test_flag_no_pending_badge(tmp_path):
    client = _make_client(tmp_path)
    r = client.get("/settings?new=1")
    assert "rule-pending" not in r.text
    assert ">pending<" not in r.text


# ── Task 2: Human optional ability modifiers ───────────────────────────────

from aose.engine.ability_mods import apply_racial_modifiers


def test_human_optional_modifiers_loaded(data):
    human = data.races["human"]
    assert human.optional_ability_modifiers == {Ability.CHA: 1, Ability.CON: 1}


def test_non_human_has_no_optional_modifiers(data):
    for rid in ("elf", "dwarf", "halfling"):
        assert data.races[rid].optional_ability_modifiers == {}


def test_apply_includes_optional_when_requested(data):
    base = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10}
    human = data.races["human"]
    without = apply_racial_modifiers(base, human, include_optional=False)
    with_opt = apply_racial_modifiers(base, human, include_optional=True)
    assert without["CON"] == 10 and without["CHA"] == 10
    assert with_opt["CON"] == 11 and with_opt["CHA"] == 11


def test_optional_modifiers_clamp_at_18(data):
    base = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 18, "CHA": 18}
    human = data.races["human"]
    result = apply_racial_modifiers(base, human, include_optional=True)
    assert result["CON"] == 18 and result["CHA"] == 18


def test_post_racial_applies_optional_only_when_flag_on(tmp_path):
    # Flag on -> human CON/CHA +1 reflected in the adjust step's post-racial row.
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(
        lift_demihuman_restrictions="on", human_racial_abilities="on"))
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    r = client.get(f"/wizard/{draft_id}/adjust")
    # CON row shows 14 (13 + 1); CHA row shows 14.
    assert "14" in r.text


def test_post_racial_no_optional_when_flag_off(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form())  # flag off
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    from aose.web.wizard import _post_racial_abilities
    draft = load_draft(draft_id, client._drafts_dir)
    pr = _post_racial_abilities(draft, GameData.load(DATA_DIR))
    assert pr["CON"] == 13 and pr["CHA"] == 13


# ── Task 4: Blessed + locked HP via the roll route ─────────────────────────

def _drive_to_class_setup(client, draft_id, race="human", cls="fighter",
                          flag=False, abilities=None):
    rules = (_rules_form(lift_demihuman_restrictions="on", human_racial_abilities="on")
             if flag else _rules_form())
    client.post(f"/wizard/{draft_id}/rules", data=rules)
    _set_abilities(client, draft_id, dict(abilities or _GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": race})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": cls})
    client.post(f"/wizard/{draft_id}/adjust", data={})


def test_hp_locked_after_first_roll(tmp_path, strict):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    _drive_to_class_setup(client, draft_id)
    r1 = client.post(f"/wizard/{draft_id}/hp/roll")
    assert r1.status_code == 303
    first = load_draft(draft_id, client._drafts_dir)["hp_roll"]
    # A second roll attempt is rejected; the stored roll is unchanged.
    r2 = client.post(f"/wizard/{draft_id}/hp/roll")
    assert r2.status_code == 400
    assert load_draft(draft_id, client._drafts_dir)["hp_roll"] == first


def _roll_hp_through(client, draft_id, presses=30):
    """Press Roll until HP settles (Blessed sets, re-rolled 1s & 2s)."""
    for _ in range(presses):
        draft = load_draft(draft_id, client._drafts_dir)
        if "hp_roll" in draft or "hp_rolls" in draft:
            return draft
        assert client.post(f"/wizard/{draft_id}/hp/roll").status_code == 303
    raise AssertionError("HP never settled")


@pytest.fixture
def dice_seq(monkeypatch):
    """Load the wizard's hit dice with fixed results, in press order."""
    import aose.web.wizard as wiz
    seq: list[int] = []

    def fake(sides, rng=None):
        v = seq.pop(0)
        assert 1 <= v <= sides
        return v

    monkeypatch.setattr(wiz, "roll_die", fake)
    return seq


def _hp_state(client, draft_id):
    from aose.web.wizard import _hp_context
    draft = load_draft(draft_id, client._drafts_dir)
    return draft, _hp_context(draft, GameData.load(DATA_DIR))


def test_plain_roll_is_one_die_one_press_and_keeps_a_1(tmp_path, dice_seq):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    _drive_to_class_setup(client, draft_id, race="elf")
    dice_seq[:] = [1]
    client.post(f"/wizard/{draft_id}/hp/roll")
    draft, ctx = _hp_state(client, draft_id)
    assert draft["hp_roll"] == 1 and draft["hp_sets"] == [[[1]]]
    assert ctx["hp_done"] and ctx["hp_action"] is None and ctx["hp_best_of"] is None


def test_reroll_rule_shows_the_low_die_until_rerolled(tmp_path, dice_seq, strict):
    client = _make_client(tmp_path, RuleSet(reroll_1s_2s_hp_l1=True))
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(reroll_1s_2s_hp_l1="on"))
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "elf"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    dice_seq[:] = [2, 1, 5]
    client.post(f"/wizard/{draft_id}/hp/roll")
    draft, ctx = _hp_state(client, draft_id)
    assert "hp_roll" not in draft
    assert ctx["hp_action"] == "Re-roll the 1s and 2s"
    assert ctx["hp_sets"][0]["dice"][0] == {
        "class_name": "Fighter", "hit_die": "1d8", "rerolled": [], "value": 2, "low": True}
    page = client.get(f"/wizard/{draft_id}/class_setup")
    assert "Re-roll the 1s and 2s" in page.text
    client.post(f"/wizard/{draft_id}/hp/roll")
    draft, ctx = _hp_state(client, draft_id)
    assert draft["hp_sets"] == [[[2, 1]]] and "hp_roll" not in draft
    client.post(f"/wizard/{draft_id}/hp/roll")
    draft, ctx = _hp_state(client, draft_id)
    assert draft["hp_roll"] == 5
    assert ctx["hp_sets"][0]["dice"][0]["rerolled"] == [2, 1]
    assert ctx["hp_action"] is None
    # Strict: the settled roll is locked.
    assert client.post(f"/wizard/{draft_id}/hp/roll").status_code == 400


def test_reroll_rerolls_only_the_low_dice_of_a_multiclass_set(tmp_path, dice_seq):
    client = _make_client(tmp_path, RuleSet(multiclassing=True, reroll_1s_2s_hp_l1=True))
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(
        multiclassing="on", reroll_1s_2s_hp_l1="on"))
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "elf"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": ["fighter", "magic_user"]})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    dice_seq[:] = [6, 2, 4]
    client.post(f"/wizard/{draft_id}/hp/roll")
    client.post(f"/wizard/{draft_id}/hp/roll")
    draft = load_draft(draft_id, client._drafts_dir)
    assert draft["hp_sets"] == [[[6], [2, 4]]]
    assert draft["hp_rolls"] == [6, 4]


def test_blessed_rolls_one_set_per_press_and_keeps_the_better(tmp_path, dice_seq):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    _drive_to_class_setup(client, draft_id, race="human", flag=True)
    dice_seq[:] = [3, 7]
    client.post(f"/wizard/{draft_id}/hp/roll")
    draft, ctx = _hp_state(client, draft_id)
    assert "hp_roll" not in draft and ctx["hp_best_of"] == "Blessed"
    assert ctx["hp_action"] == "Roll second set"
    assert ctx["total_hp"] is None
    client.post(f"/wizard/{draft_id}/hp/roll")
    draft, ctx = _hp_state(client, draft_id)
    assert draft["hp_roll"] == 7
    assert [s["kept"] for s in ctx["hp_sets"]] == [False, True]


def test_blessed_with_reroll_settles_each_set_before_the_next(tmp_path, dice_seq):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(
        lift_demihuman_restrictions="on", human_racial_abilities="on",
        reroll_1s_2s_hp_l1="on"))
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    dice_seq[:] = [1, 4, 2, 4]
    _roll_hp_through(client, draft_id)
    draft, ctx = _hp_state(client, draft_id)
    assert draft["hp_sets"] == [[[1, 4]], [[2, 4]]]
    assert draft["hp_roll"] == 4
    assert [s["kept"] for s in ctx["hp_sets"]] == [True, False]   # tie keeps the first
    assert dice_seq == []


def test_partial_blessed_roll_already_locks_earlier_steps(tmp_path, dice_seq, strict):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    _drive_to_class_setup(client, draft_id, race="human", flag=True)
    dice_seq[:] = [3]
    client.post(f"/wizard/{draft_id}/hp/roll")
    r = client.get(f"/wizard/{draft_id}/race")
    assert r.status_code == 303 and r.headers["location"].endswith("/class_setup")


def test_non_strict_reroll_after_settling_starts_over(tmp_path, dice_seq):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(
        lift_demihuman_restrictions="on", human_racial_abilities="on"))
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    dice_seq[:] = [5, 6, 2]
    _roll_hp_through(client, draft_id)
    client.post(f"/wizard/{draft_id}/hp/roll")
    draft, ctx = _hp_state(client, draft_id)
    assert draft["hp_sets"] == [[[2]]] and "hp_roll" not in draft
    assert ctx["hp_action"] == "Roll second set"


def test_non_human_not_blessed(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    # Elf with the flag on -> Blessed is human-only: one press settles HP.
    _drive_to_class_setup(client, draft_id, race="elf", cls="fighter", flag=True)
    client.post(f"/wizard/{draft_id}/hp/roll")
    draft = load_draft(draft_id, client._drafts_dir)
    assert len(draft["hp_sets"]) == 1 and "hp_roll" in draft


def test_human_plus_one_con_raises_hp(tmp_path):
    """Effective CON includes Human +1 when the flag is on: HP reflects it."""
    from aose.web.wizard import _draft_to_spec
    from aose.engine.hp import max_hp
    # CON 12 (mod 0) -> 13 (mod +1) with the flag.
    abil = {"STR": 13, "INT": 13, "WIS": 13, "DEX": 13, "CON": 12, "CHA": 13}
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    _drive_to_class_setup(client, draft_id, race="human", flag=True, abilities=abil)
    _roll_hp_through(client, draft_id)
    client.post(f"/wizard/{draft_id}/identity", data={"name": "H", "alignment": "law"})
    data = GameData.load(DATA_DIR)
    spec = _draft_to_spec(load_draft(draft_id, client._drafts_dir), data)
    assert spec.abilities["CON"] == 13  # 12 + 1 optional
    # Roll is fixed in storage; HP = roll + effective CON mod (+1), min 1.
    roll = load_draft(draft_id, client._drafts_dir)["hp_roll"]
    assert max_hp(spec, data) == max(1, roll + 1)


# ── Task 5: consolidated step plumbing ─────────────────────────────────────

def _breadcrumb(text):
    start = text.index("wizard-steps")
    return text[start:text.index("</ol>", start)]


def test_breadcrumb_shows_single_class_setup(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    _drive_to_class_setup(client, draft_id)
    r = client.get(f"/wizard/{draft_id}/class_setup")
    bc = _breadcrumb(r.text)
    assert "HP &amp; Skills" in bc
    assert "Hit Points" not in bc
    assert "Proficiencies" not in bc
    # Exactly one occurrence of the step label in the breadcrumb.
    assert bc.count("HP &amp; Skills") == 1


def test_class_setup_incomplete_until_hp(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    _drive_to_class_setup(client, draft_id)
    # No HP yet -> equipment bounces back to class_setup.
    r = client.get(f"/wizard/{draft_id}/equipment")
    assert r.status_code == 303
    assert r.headers["location"].endswith("/class_setup")
    client.post(f"/wizard/{draft_id}/hp/roll")
    # HP rolled, no prof/spells required -> past class_setup, now needs identity.
    r = client.get(f"/wizard/{draft_id}/equipment")
    assert r.status_code == 303
    assert r.headers["location"].endswith("/identity")


def test_class_setup_incomplete_until_proficiencies(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(weapon_proficiency="on"))
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    client.post(f"/wizard/{draft_id}/hp/roll")
    # HP done but proficiencies still required -> equipment bounces back to class_setup.
    r = client.get(f"/wizard/{draft_id}/equipment")
    assert r.status_code == 303 and r.headers["location"].endswith("/class_setup")
    client.post(f"/wizard/{draft_id}/proficiencies",
                data={"weapon": ["sword", "spear", "mace", "hand_axe"]})
    # Proficiencies done -> class_setup complete, now needs identity.
    r = client.get(f"/wizard/{draft_id}/equipment")
    assert r.status_code == 303 and r.headers["location"].endswith("/identity")


def test_flag_toggle_clears_hp_and_adjustments(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    _drive_to_class_setup(client, draft_id, race="human", flag=True)
    _roll_hp_through(client, draft_id)
    # (Not strict, so the rules step is navigable: this test checks cascade
    # clearing, not strict-mode enforcement.)
    # Turn the flag off — Blessed eligibility + post-racial scores changed.
    client.post(f"/wizard/{draft_id}/rules",
                data=_rules_form(lift_demihuman_restrictions="on"))  # flag now off
    draft = load_draft(draft_id, client._drafts_dir)
    assert "hp_roll" not in draft
    assert "ability_adjustments" not in draft
    assert draft.get("race_id") == "human"  # race survives


# ── Task 6: unified page rendering ─────────────────────────────────────────

def test_page_shows_hp_section_only_for_plain_fighter(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    _drive_to_class_setup(client, draft_id)  # human fighter, no prof/spells
    r = client.get(f"/wizard/{draft_id}/class_setup")
    assert r.status_code == 200
    assert "Hit Points" in r.text or "Roll" in r.text
    markup = page_markup(r.text)  # the payload's game block names a save "Spells / …"
    assert "Weapon Proficiencies" not in markup
    assert "Spells" not in markup


def test_page_shows_proficiency_section_when_rule_on(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(weapon_proficiency="on"))
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    r = client.get(f"/wizard/{draft_id}/class_setup")
    assert "Sword" in r.text  # weapon picker present


def test_page_shows_spell_section_for_caster(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form())
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "magic_user"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    r = client.get(f"/wizard/{draft_id}/class_setup")
    assert "Magic Missile" in r.text


def test_continue_advances_only_when_complete(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    _drive_to_class_setup(client, draft_id)  # human fighter
    # Continue (POST /hp) before HP rolled -> bounce back to class_setup.
    r = client.post(f"/wizard/{draft_id}/hp")
    assert r.status_code == 303 and r.headers["location"].endswith("/class_setup")
    client.post(f"/wizard/{draft_id}/hp/roll")
    r = client.post(f"/wizard/{draft_id}/hp")
    assert r.headers["location"].endswith("/identity")


# ── Task 7: end-to-end through Class Setup ─────────────────────────────────

def test_full_flow_caster_with_proficiencies_and_blessed(tmp_path):
    import json
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(
        weapon_proficiency="on", lift_demihuman_restrictions="on",
        human_racial_abilities="on"))
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "magic_user"})
    client.post(f"/wizard/{draft_id}/adjust", data={})

    # All three sections on one page.
    page = client.get(f"/wizard/{draft_id}/class_setup")
    assert "Hit Points" in page.text
    assert "Dagger" in page.text          # magic-user proficiency picker
    assert "Magic Missile" in page.text   # arcane spell section

    _roll_hp_through(client, draft_id)
    client.post(f"/wizard/{draft_id}/proficiencies", data={"weapon": ["dagger"]})
    client.post(f"/wizard/{draft_id}/spells",
                data={"class_id": "magic_user", "spell_magic_user": ["magic_user_magic_missile"]})

    # Continue now advances to identity.
    cont = client.post(f"/wizard/{draft_id}/hp")
    assert cont.headers["location"].endswith("/identity")

    client.post(f"/wizard/{draft_id}/identity", data={"name": "Gandalf", "alignment": "neutral"})
    client.get(f"/wizard/{draft_id}/equipment")
    client.post(f"/wizard/{draft_id}/equipment")
    r = client.post(f"/wizard/{draft_id}/finalize")
    char_id = r.headers["location"].split("/")[-1]
    saved = json.loads((client._characters_dir / f"{char_id}.json").read_text())
    assert saved["abilities"]["CON"] == 14  # 13 + 1 optional CON
    assert saved["weapon_proficiencies"] == ["dagger"]
    assert saved["classes"][0]["spellbook"] == ["magic_user_magic_missile"]


# ── Task 8: consolidated save-and-advance ──────────────────────────────────

def test_consolidated_next_saves_all_sections(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(weapon_proficiency="on"))
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "magic_user"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    client.post(f"/wizard/{draft_id}/hp/roll")
    r = client.post(f"/wizard/{draft_id}/hp", data={
        "section": ["proficiencies", "spells"],
        "weapon": ["dagger"],
        "spell_magic_user": ["magic_user_magic_missile"],
    })
    assert r.status_code == 303
    assert r.headers["location"].endswith("/identity")
    draft = load_draft(draft_id, client._drafts_dir)
    assert draft["proficiencies"]["weapons"] == ["dagger"]
    assert draft["spellbooks"]["magic_user"] == ["magic_user_magic_missile"]


def test_consolidated_next_without_markers_still_advances(tmp_path):
    # Backward-compat: sections saved via their own routes, bare /hp advances.
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(weapon_proficiency="on"))
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "magic_user"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    _roll_hp_through(client, draft_id)
    client.post(f"/wizard/{draft_id}/proficiencies", data={"weapon": ["dagger"]})
    client.post(f"/wizard/{draft_id}/spells",
                data={"class_id": "magic_user", "spell_magic_user": ["magic_user_magic_missile"]})
    r = client.post(f"/wizard/{draft_id}/hp")
    assert r.headers["location"].endswith("/identity")


def test_consolidated_next_rejects_wrong_proficiency_count(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(weapon_proficiency="on"))
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    client.post(f"/wizard/{draft_id}/hp/roll")
    r = client.post(f"/wizard/{draft_id}/hp", data={"section": "proficiencies"})
    assert r.status_code == 400


def test_class_setup_page_has_no_per_section_save_buttons(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(weapon_proficiency="on"))
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "magic_user"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    body = client.get(f"/wizard/{draft_id}/class_setup").text
    assert "Save proficiencies" not in body
    assert "Save magic_user spells" not in body
    assert "Save Magic-User spells" not in body


def test_proficiency_table_carries_cap_metadata(tmp_path):
    # magic_user is non-martial: 1 proficiency slot.
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(weapon_proficiency="on"))
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "magic_user"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    body = client.get(f"/wizard/{draft_id}/class_setup").text
    assert 'data-required="1"' in body  # magic_user: 1 slot
    assert "prof-weapon" in body


def test_finalize_refuses_unsettled_hp(tmp_path, dice_seq):
    client = _make_client(tmp_path, RuleSet(reroll_1s_2s_hp_l1=True))
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form(reroll_1s_2s_hp_l1="on"))
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "elf"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    dice_seq[:] = [1]
    client.post(f"/wizard/{draft_id}/hp/roll")
    assert client.post(f"/wizard/{draft_id}/finalize").status_code == 400


def test_spell_picks_render_no_clickable_checkbox(tmp_path):
    """The sheaf styles every checkbox `display:inline-grid`, which beats the
    `hidden` attribute: a 'hidden' spell checkbox showed on each card, and
    ticking it bypassed Learn, so the counter stayed at 0 and Next stayed
    disabled. Picks travel as plain hidden inputs; Learn is the only control."""
    import re
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    client.post(f"/wizard/{draft_id}/rules", data=_rules_form())
    _set_abilities(client, draft_id, dict(_GOOD))
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "magic_user"})
    client.post(f"/wizard/{draft_id}/adjust", data={})

    page = client.get(f"/wizard/{draft_id}/class_setup").text
    assert "Magic Missile" in page
    spell_inputs = re.findall(r'<input[^>]*name="spell_magic_user"[^>]*>', page)
    assert spell_inputs == []  # nothing learned yet, nothing to tick

    client.post(f"/wizard/{draft_id}/spells",
                data={"class_id": "magic_user", "spell_magic_user": ["magic_user_magic_missile"]})
    page = client.get(f"/wizard/{draft_id}/class_setup").text
    spell_inputs = re.findall(r'<input[^>]*name="spell_magic_user"[^>]*>', page)
    assert len(spell_inputs) == 1
    assert 'type="hidden"' in spell_inputs[0]
    assert 'value="magic_user_magic_missile"' in spell_inputs[0]


def test_normal_human_cannot_be_picked_in_the_wizard(tmp_path):
    """A normal human is a monster (RB p97), not a class: the class step
    refuses it."""
    client = _make_client(tmp_path)
    draft_id = _new_draft(client)
    _drive_to_class_setup(client, draft_id)
    r = client.post(f"/wizard/{draft_id}/class", data={"class_id": "normal_human"})
    assert r.status_code == 400
