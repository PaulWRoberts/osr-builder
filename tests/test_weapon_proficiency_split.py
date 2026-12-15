"""Weapon proficiency split into three rules (PB p25): Weapon proficiency,
Non-proficient attacks (the penalty) and Weapon specialisation (+1/+1)."""
import json

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, load_draft, save_draft
from aose.data.loader import GameData
from aose.engine.attacks import attack_profiles
from aose.models import CharacterSpec, ClassEntry, ItemInstance, RuleSet
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from tests.settings_helpers import use_ruleset
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
ALL = dict(weapon_proficiency=True, non_proficient_attacks=True, weapon_specialisation=True)


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def fighter(rules, **kw):
    return CharacterSpec(
        name="Ada", race_id="human", alignment="neutral",
        abilities={"STR": 12, "INT": 12, "WIS": 12, "DEX": 12, "CON": 12, "CHA": 12},
        classes=[ClassEntry(class_id="fighter", hp_rolls=[6])], ruleset=rules, **kw)


def wielding(weapon, rules, **kw):
    return fighter(rules, items=[ItemInstance(instance_id="w", catalog_id=weapon, equip="main_hand")], **kw)


def profile(spec, data, weapon):
    return next(p for p in attack_profiles(spec, data) if p.weapon_id == weapon)


# ── A ruleset from before the split keeps all three ──────────────────────────

def test_old_ruleset_with_proficiency_gets_both_split_rules():
    rs = RuleSet.model_validate({"weapon_proficiency": True})
    assert rs.non_proficient_attacks and rs.weapon_specialisation
    rs = RuleSet.model_validate_json('{"weapon_proficiency": true, "cantrips": true}')
    assert rs.non_proficient_attacks and rs.weapon_specialisation and rs.cantrips


def test_old_ruleset_without_proficiency_gets_neither():
    rs = RuleSet.model_validate({"weapon_proficiency": False})
    assert not rs.non_proficient_attacks and not rs.weapon_specialisation
    assert not RuleSet().non_proficient_attacks


def test_current_ruleset_keeps_its_choices():
    rs = RuleSet.model_validate({"weapon_proficiency": True, "non_proficient_attacks": False,
                                 "weapon_specialisation": False})
    assert rs.weapon_proficiency and not rs.non_proficient_attacks and not rs.weapon_specialisation
    rs = RuleSet(weapon_proficiency=True, weapon_specialisation=False)
    assert not rs.non_proficient_attacks and not rs.weapon_specialisation
    # A dump round-trips unchanged.
    assert RuleSet.model_validate(rs.model_dump()) == rs


def test_saved_local_character_from_before_the_split_keeps_all_three(tmp_path):
    raw = fighter(RuleSet()).model_dump(mode="json")
    raw["ruleset"] = {k: v for k, v in raw["ruleset"].items()
                      if k not in ("non_proficient_attacks", "weapon_specialisation")}
    raw["ruleset"]["weapon_proficiency"] = True
    (tmp_path / "abc.json").write_text(json.dumps(raw), encoding="utf-8")
    rs = load_character("abc", tmp_path).ruleset
    assert rs.weapon_proficiency and rs.non_proficient_attacks and rs.weapon_specialisation


def test_rules_form_does_not_switch_the_split_rules_on():
    from tests.settings_helpers import parse_form
    rs = parse_form({"weapon_proficiency": "on"})
    assert rs.weapon_proficiency and not rs.non_proficient_attacks and not rs.weapon_specialisation
    rs = parse_form({"non_proficient_attacks": "on", "weapon_specialisation": "on"})
    assert not (rs.weapon_proficiency or rs.non_proficient_attacks or rs.weapon_specialisation)
    rs = parse_form({k: "on" for k in ALL})
    assert rs == RuleSet(**ALL)


# ── Non-proficient attacks ───────────────────────────────────────────────────

def test_penalty_only_under_non_proficient_attacks(data):
    on = profile(wielding("sword", RuleSet(**ALL), weapon_proficiencies=["spear"]), data, "sword")
    off = profile(wielding("sword", RuleSet(**{**ALL, "non_proficient_attacks": False}),
                           weapon_proficiencies=["spear"]), data, "sword")
    assert not on.proficient and off.proficient
    assert on.to_hit_ascending == off.to_hit_ascending - 2


def test_sheet_shows_penalty_only_under_non_proficient_attacks(data):
    spec = fighter(RuleSet(**ALL), weapon_proficiencies=["sword"])
    assert build_sheet(spec, data).proficiencies.penalty == -2
    spec = fighter(RuleSet(**{**ALL, "non_proficient_attacks": False}), weapon_proficiencies=["sword"])
    assert build_sheet(spec, data).proficiencies.penalty is None


# ── Weapon specialisation ────────────────────────────────────────────────────

def test_specialisation_bonus_only_under_weapon_specialisation(data):
    kw = dict(weapon_proficiencies=["sword"], weapon_specialisations=["sword"])
    on = profile(wielding("sword", RuleSet(**ALL), **kw), data, "sword")
    off = profile(wielding("sword", RuleSet(**{**ALL, "weapon_specialisation": False}), **kw), data, "sword")
    assert on.specialised and not off.specialised
    assert on.to_hit_ascending == off.to_hit_ascending + 1


def test_specialisation_needs_weapon_proficiency(data):
    from aose.engine.proficiency import specialisation_allowed
    fighter_cls = data.classes["fighter"]
    assert specialisation_allowed([fighter_cls], RuleSet(**ALL))
    assert not specialisation_allowed([fighter_cls], RuleSet(**{**ALL, "weapon_specialisation": False}))
    assert not specialisation_allowed([fighter_cls], RuleSet(weapon_specialisation=True))


def test_level_up_picker_offers_specialise_only_under_the_rule(data):
    spec = fighter(RuleSet(**ALL))
    assert build_sheet(spec, data).proficiency_can_specialise
    spec = fighter(RuleSet(**{**ALL, "weapon_specialisation": False}))
    sheet = build_sheet(spec, data)
    assert not sheet.proficiency_can_specialise
    assert any(c.kind == "proficiency" for c in sheet.level_choices)


@pytest.fixture
def client_for(tmp_path):
    def make(rules):
        settings = tmp_path / "settings.json"
        use_ruleset(settings, rules)
        (tmp_path / "examples").mkdir(exist_ok=True)
        app = create_app(data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
                         drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                         settings_path=settings)
        c = TestClient(app, follow_redirects=False)
        c._drafts_dir = tmp_path / "drafts"
        return c
    return make


def _fighter_draft(client):
    draft_id = client.get("/wizard/new").headers["location"].split("/")[2]
    draft = load_draft(draft_id, client._drafts_dir)
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, client._drafts_dir)
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    return draft_id


def test_wizard_refuses_specialising_without_the_rule(client_for):
    client = client_for(RuleSet(weapon_proficiency=True, non_proficient_attacks=True))
    draft_id = _fighter_draft(client)
    assert "Specialise" not in client.get(f"/wizard/{draft_id}/class_setup").text
    r = client.post(f"/wizard/{draft_id}/proficiencies",
                    data={"weapon": ["sword", "spear", "mace"], "specialise": ["sword"]})
    assert r.status_code == 400
    r = client.post(f"/wizard/{draft_id}/proficiencies",
                    data={"weapon": ["sword", "spear", "mace", "hand_axe"]})
    assert r.status_code == 303


# ── Only one specialisation (PB p25: "a single, specific type of weapon") ────

def test_wizard_refuses_a_second_specialisation(client_for):
    client = client_for(RuleSet(**ALL))
    draft_id = _fighter_draft(client)
    r = client.post(f"/wizard/{draft_id}/proficiencies",
                    data={"weapon": ["sword", "spear"], "specialise": ["sword", "spear"]})
    assert r.status_code == 400
    r = client.post(f"/wizard/{draft_id}/proficiencies",
                    data={"weapon": ["sword", "spear", "mace"], "specialise": ["sword"]})
    assert r.status_code == 303


def test_sheet_refuses_a_second_specialisation(client_for):
    from aose.characters import save_character
    client = client_for(RuleSet(**ALL))
    spec = fighter(RuleSet(**ALL), weapon_proficiencies=["sword", "spear"],
                   weapon_specialisations=["sword"])
    spec.classes[0].level = 4      # a 5th slot, unspent
    save_character("a" * 32, spec, client.app.state.characters_dir)
    r = client.post(f"/character/{'a' * 32}/proficiency/add",
                    data={"weapon_id": "spear", "specialise": "true"})
    assert r.status_code == 400
    r = client.post(f"/character/{'a' * 32}/proficiency/add", data={"weapon_id": "mace"})
    assert r.status_code == 303


def test_level_up_picker_stops_offering_specialise_once_specialised(data):
    spec = fighter(RuleSet(**ALL), weapon_proficiencies=["sword"], weapon_specialisations=["sword"])
    sheet = build_sheet(spec, data)
    assert not sheet.proficiency_can_specialise
    assert "sword" not in {w["id"] for w in sheet.proficiency_weapon_options}


def test_campaign_refuses_a_second_specialisation(data):
    from aose.campaigns.content import CampaignContentError, validate_campaign_acquisitions
    rules = RuleSet(**ALL)
    before = fighter(rules, weapon_proficiencies=["sword", "spear"], weapon_specialisations=["sword"])
    after = before.model_copy(deep=True)
    after.weapon_specialisations.append("spear")
    with pytest.raises(CampaignContentError):
        validate_campaign_acquisitions(before, after, rules, data, canonical_rules=rules)


# ── Campaigns ────────────────────────────────────────────────────────────────

def test_campaign_without_specialisation_refuses_new_specialisations(data):
    from aose.campaigns.content import CampaignContentError, validate_campaign_acquisitions
    canonical = RuleSet(weapon_proficiency=True, non_proficient_attacks=True)
    before = fighter(canonical, weapon_proficiencies=["sword"])
    after = before.model_copy(deep=True)
    after.weapon_specialisations.append("sword")
    with pytest.raises(CampaignContentError):
        validate_campaign_acquisitions(before, after, canonical, data, canonical_rules=canonical)
    after = before.model_copy(deep=True)
    after.weapon_proficiencies.append("spear")
    validate_campaign_acquisitions(before, after, canonical, data, canonical_rules=canonical)


def test_campaign_grandfathers_an_existing_specialisation(data):
    from aose.campaigns.policy import derive_effective_rules
    spec = fighter(RuleSet(**ALL), weapon_proficiencies=["sword"], weapon_specialisations=["sword"])
    new = RuleSet(weapon_proficiency=True, non_proficient_attacks=True)
    assert derive_effective_rules(spec, spec.ruleset, new, data).weapon_specialisation
    plain = fighter(RuleSet(**ALL), weapon_proficiencies=["sword"])
    assert not derive_effective_rules(plain, plain.ruleset, new, data).weapon_specialisation


def test_campaign_projection_keeps_the_split_rules():
    from aose.campaigns.projection import campaign_spec
    spec = fighter(RuleSet(weapon_proficiency=True))
    spec.ruleset.non_proficient_attacks = spec.ruleset.weapon_specialisation = False
    rs = campaign_spec(spec).ruleset
    assert rs.weapon_proficiency and not rs.non_proficient_attacks and not rs.weapon_specialisation
