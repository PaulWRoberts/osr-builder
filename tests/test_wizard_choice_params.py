"""A feature pick's text, typed in the wizard, reaches the finished character
(Phase 4c review I1).

The wizard keeps a pick's text param (the OSE Slayer's foe, Carcass Crawler #1)
in the draft's ``choice_params``; finalize must carry it into the spec, so the
sheet reads "vs undead" and the campaign content check admits the character.

Dolmenwood's only text param is the fighter's Slayer, a combat talent first
taken at Level 2 (DPB p64): the wizard doesn't offer it at creation, so a
Dolmenwood character can't carry a foe out of the wizard, and the check
refuses a Slayer pick that comes without its foe in either game.
"""
import json

import pytest
from fastapi.testclient import TestClient

from aose.campaigns.content import (
    CampaignContentError, validate_campaign_acquisitions, validate_campaign_creation,
)
from aose.characters import load_character
from aose.characters.drafts import load_draft, save_draft
from aose.data.games import Games, pinned_spec
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from tests.settings_helpers import use_ruleset
from tests.twin import EXAMPLES_DIR

SPA = {"X-AOSE-SPA": "1"}
ABILITIES = {"STR": 13, "INT": 10, "WIS": 10, "DEX": 13, "CON": 13, "CHA": 10}


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture
def client(tmp_path, games):
    settings = tmp_path / "settings.json"
    use_ruleset(settings, RuleSet(combat_talents=True))
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=settings,
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.tmp = tmp_path
    return c


def _new(client, query=""):
    r = client.get(f"/wizard/new{query}")
    assert r.status_code == 303, r.text
    draft_id = r.headers["location"].strip("/").split("/")[1]
    drafts = client.tmp / "drafts"
    draft = load_draft(draft_id, drafts)
    draft["abilities"] = dict(ABILITIES)
    save_draft(draft_id, draft, drafts)
    return draft_id


def _post(client, draft_id, step, data=None):
    r = client.post(f"/wizard/{draft_id}/{step}", data=data)
    assert r.status_code == 303, (step, r.text)
    return r


def _finalize(client, draft_id) -> CharacterSpec:
    r = _post(client, draft_id, "finalize")
    return load_character(r.headers["location"].rsplit("/", 1)[1], client.tmp / "characters")


def _modifier_conditions(spec, data):
    sheet = build_sheet(spec, data)
    return json.dumps(sheet.model_dump(mode="json"))


def test_ose_wizard_slayer_keeps_its_foe(client, games):
    ose = games.get("ose")
    draft_id = _new(client)
    _post(client, draft_id, "abilities", {})
    _post(client, draft_id, "race", {"race_id": "human"})
    _post(client, draft_id, "class", {"class_id": "fighter"})
    _post(client, draft_id, "adjust", {})
    _post(client, draft_id, "hp/roll")
    _post(client, draft_id, "hp", {"section": "features", "choice_combat_talents": "slayer",
                                   "param_slayer": "undead"})
    assert load_draft(draft_id, client.tmp / "drafts")["choice_params"] == {"slayer": "undead"}
    _post(client, draft_id, "hp")
    _post(client, draft_id, "identity", {"name": "Ada", "alignment": "neutral"})
    client.get(f"/wizard/{draft_id}/equipment")
    _post(client, draft_id, "equipment")
    spec = _finalize(client, draft_id)

    assert spec.feature_choices == {"combat_talents": ["slayer"]}
    assert spec.choice_params == {"slayer": "undead"}
    assert "vs undead" in _modifier_conditions(spec, ose)
    # The character page shows the foe too.
    cid = next((client.tmp / "characters").glob("*.json")).stem
    page = client.get(f"/character/{cid}", headers=SPA)
    assert page.status_code == 200 and "vs undead" in page.text
    # A campaign with combat talents admits the finished character.
    validate_campaign_creation(spec, spec.ruleset, ose)


def test_ose_wizard_drops_a_param_for_an_unpicked_option(client, games):
    """Only the text of an option still picked is kept (a Slayer swapped
    for Cleave leaves no stray foe behind)."""
    draft_id = _new(client)
    for step, form in (("abilities", {}), ("race", {"race_id": "human"}),
                       ("class", {"class_id": "fighter"}), ("adjust", {}), ("hp/roll", None)):
        _post(client, draft_id, step, form)
    _post(client, draft_id, "hp", {"section": "features", "choice_combat_talents": "slayer",
                                   "param_slayer": "undead"})
    _post(client, draft_id, "hp", {"section": "features", "choice_combat_talents": "cleave"})
    _post(client, draft_id, "hp")
    _post(client, draft_id, "identity", {"name": "Ada", "alignment": "neutral"})
    client.get(f"/wizard/{draft_id}/equipment")
    _post(client, draft_id, "equipment")
    spec = _finalize(client, draft_id)
    assert spec.feature_choices == {"combat_talents": ["cleave"]}
    assert spec.choice_params == {}
    validate_campaign_creation(spec, spec.ruleset, games.get("ose"))


def test_dolmenwood_wizard_offers_no_slayer_at_creation(client, games):
    """DPB p64: the fighter's talents start at Level 2, so the wizard neither
    offers nor stores a Slayer, and the finished fighter holds no foe."""
    draft_id = _new(client, "?game=dolmenwood")
    for step, form in (("abilities", {}), ("method", {"race_method": "race_and_class"}),
                       ("race", {"race_id": "human"}), ("class", {"class_id": "fighter"}),
                       ("adjust", {}), ("hp/roll", None)):
        _post(client, draft_id, step, form)
    view = client.get(f"/wizard/{draft_id}/class_setup", headers=SPA).text
    assert "Slayer" not in view
    _post(client, draft_id, "hp", {"section": "features", "choice_combat_talents": "slayer",
                                   "param_slayer": "Goblins"})
    draft = load_draft(draft_id, client.tmp / "drafts")
    assert "combat_talents" not in draft.get("feature_choices", {})
    assert not draft.get("choice_params")


def _dw_fighter(dw, picks=(), params=None):
    return pinned_spec(CharacterSpec(
        name="Wren", abilities=dict(ABILITIES), race_id="human", alignment="neutral",
        classes=[ClassEntry(class_id="fighter", level=2, hp_rolls=[8, 5])],
        ruleset=RuleSet(game="dolmenwood"),
        feature_choices={"combat_talents": list(picks)} if picks else {},
        choice_params=dict(params or {})), dw)


def test_a_new_text_pick_without_its_text_is_refused(games):
    """A lost foe can't come back silently: a new Slayer pick needs its text,
    in either game. One already held without it (a character the old wizard
    made) is kept."""
    dw, ose = games.get("dolmenwood"), games.get("ose")
    before = _dw_fighter(dw)
    with pytest.raises(CampaignContentError, match="Slayer: choose Enemy type"):
        validate_campaign_acquisitions(before, _dw_fighter(dw, ["slayer"]), before.ruleset, dw)
    validate_campaign_acquisitions(before, _dw_fighter(dw, ["slayer"], {"slayer": "Goblins"}),
                                   before.ruleset, dw)
    rules = RuleSet(combat_talents=True)
    lost = CharacterSpec(
        name="Ada", abilities=dict(ABILITIES), race_id="human", alignment="neutral",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])], ruleset=rules,
        feature_choices={"combat_talents": ["slayer"]})
    with pytest.raises(CampaignContentError, match="Slayer: choose Enemy type"):
        validate_campaign_creation(lost, rules, ose)
    # Held already: a later, unrelated save still goes through.
    renamed = lost.model_copy(update={"name": "Ada the Bold"})
    validate_campaign_acquisitions(lost, renamed, rules, ose)
    # A second Dolmenwood Slayer needs its own foe; the first's lost text is grandfathered.
    held = _dw_fighter(dw, ["slayer"])
    with pytest.raises(CampaignContentError, match="Slayer: choose Enemy type"):
        validate_campaign_acquisitions(held, _dw_fighter(dw, ["slayer", "slayer"]), held.ruleset, dw)
    validate_campaign_acquisitions(
        held, _dw_fighter(dw, ["slayer", "slayer"], {"slayer#2": "Wolves"}), held.ruleset, dw)
