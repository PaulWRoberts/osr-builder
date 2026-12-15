"""The campaign content check sees a repeat pick's text (4c Task 2).

A Dolmenwood fighter's Slayer talent is repeatable, each pick for a different
foe (DPB p64): its n-th text param is stored under ``choice_params["slayer#n"]``
(the plain id for the first). A new param must name a pick the character holds,
must not be blank, and must not repeat another pick's foe (case ignored).
"""
import pytest
from fastapi.testclient import TestClient

from aose.campaigns.content import (
    CampaignContentError, validate_campaign_acquisitions, validate_campaign_creation,
)
from aose.characters import load_character, save_character
from aose.characters.storage import new_character_id
from aose.data.games import Games, pinned_spec
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT
from aose.web.app import create_app
from tests.test_campaign_dolmenwood import both  # noqa: F401  (fixture)
from tests.twin import EXAMPLES_DIR

ABILITIES = {"STR": 13, "INT": 10, "WIS": 10, "DEX": 13, "CON": 10, "CHA": 10}
TAKEN = "already taken for"
INVALID = "Choose a valid class or race feature option"


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


def fighter(dw, *, picks=(), params=None, level=6):
    return pinned_spec(CharacterSpec(
        name="Wren", abilities=dict(ABILITIES), race_id="human", alignment="neutral",
        classes=[ClassEntry(class_id="fighter", level=level, hp_rolls=[8] + [5] * (level - 1))],
        ruleset=RuleSet(game="dolmenwood"),
        feature_choices={"combat_talents": list(picks)} if picks else {},
        choice_params=dict(params or {})), dw)


def fighter_with_slayers(dw, *foes):
    params = {("slayer" if n == 1 else f"slayer#{n}"): foe for n, foe in enumerate(foes, 1)}
    return fighter(dw, picks=["slayer"] * len(foes), params=params)


def admit(before, after, dw):
    validate_campaign_acquisitions(before, after, after.ruleset, dw)


def refuse(before, after, dw, match):
    with pytest.raises(CampaignContentError, match=match):
        admit(before, after, dw)


def test_repeat_pick_params_are_checked(dw):
    one = fighter_with_slayers(dw, "Goblins")
    two = fighter_with_slayers(dw, "Goblins", "Wolves")
    admit(one, two, dw)
    refuse(one, fighter_with_slayers(dw, "Goblins", "goblins"), dw, TAKEN)
    refuse(two, fighter_with_slayers(dw, "Goblins", "Goblins"), dw, TAKEN)   # #2 re-texted


def test_param_without_its_pick_is_refused(dw):
    one = fighter_with_slayers(dw, "Goblins")
    orphan = fighter(dw, picks=["slayer"], params={"slayer": "Goblins", "slayer#2": "Trolls"})
    refuse(one, orphan, dw, INVALID)
    # A param for an option the character never picked.
    stray = fighter(dw, picks=["slayer"], params={"slayer": "Goblins", "cleave": "Trolls"})
    refuse(one, stray, dw, INVALID)


def test_blank_param_is_refused(dw):
    one = fighter_with_slayers(dw, "Goblins")
    refuse(one, fighter_with_slayers(dw, "Goblins", "   "), dw, INVALID)
    with pytest.raises(CampaignContentError, match=INVALID):
        validate_campaign_creation(fighter_with_slayers(dw, ""), fighter(dw).ruleset, dw)


def test_creation_with_distinct_foes_is_admitted_and_duplicates_refused(dw):
    rules = fighter(dw).ruleset
    validate_campaign_creation(fighter_with_slayers(dw, "Goblins", "Wolves"), rules, dw)
    with pytest.raises(CampaignContentError, match=TAKEN):
        validate_campaign_creation(fighter_with_slayers(dw, "Wolves", "WOLVES"), rules, dw)


@pytest.fixture
def client(tmp_path, games):
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.characters_dir = tmp_path / "characters"
    return c


def test_route_built_repeat_picks_meet_the_check(client, dw):
    """The level-up talent route's stored shape is the one the check reads."""
    cid = new_character_id()
    save_character(cid, fighter(dw), client.characters_dir)
    before = load_character(cid, client.characters_dir)
    for foe in ("Goblins", "Wolves"):
        r = client.post(f"/character/{cid}/talent/add",
                        data={"group_id": "combat_talents", "option_id": "slayer", "param": foe})
        assert r.status_code == 303
    after = load_character(cid, client.characters_dir)
    assert after.choice_params == {"slayer": "Goblins", "slayer#2": "Wolves"}
    admit(before, after, dw)
    retexted = after.model_copy(deep=True)
    retexted.choice_params["slayer#2"] = "GOBLINS"
    refuse(after, retexted, dw, TAKEN)


def test_ose_campaign_fighter_with_slayer_is_unaffected(games):
    """OSE's Slayer (Carcass Crawler #1) has a text param but isn't repeatable."""
    ose = games.get("ose")
    rules = RuleSet(combat_talents=True)
    spec = CharacterSpec(
        name="Ada", abilities=dict(ABILITIES), race_id="human", alignment="neutral",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])], ruleset=rules,
        feature_choices={"combat_talents": ["slayer"]}, choice_params={"slayer": "Orcs"})
    validate_campaign_creation(spec, rules, ose)
    before = spec.model_copy(update={"feature_choices": {}, "choice_params": {}})
    validate_campaign_acquisitions(before, spec, rules, ose)
    renamed = spec.model_copy(update={"choice_params": {"slayer": "Goblins"}})
    validate_campaign_acquisitions(spec, renamed, rules, ose)


def _with_retainer(dw, *, picks=(), params=None):
    from aose.models import Retainer
    employer = fighter(dw, level=1)
    employer.retainers = [Retainer(id="r1", loyalty=7, spec=fighter(dw, picks=picks, params=params))]
    return employer


def _retainer_party(both, spec):  # noqa: F811
    from tests.test_campaign_grant_roll_modifier import _party
    return _party(both, strict=False, spec=spec)


def _forge(party, **retainer_fields):
    spec = party.spec()
    spec.retainers[0].spec = spec.retainers[0].spec.model_copy(update=retainer_fields)
    save_character(party.character_id, spec, party.owner)


def test_a_retainers_params_pass_the_save_guard(both, dw):  # noqa: F811
    """Phase 4c review M10: a retainer's repeat-pick text is checked by the
    hosted save guard like the player character's: an orphan or a repeated
    foe is refused, a second foe through the retainer's talent route is kept."""
    party = _retainer_party(both, _with_retainer(dw, picks=["slayer"], params={"slayer": "Goblins"}))
    with pytest.raises(CampaignContentError, match=INVALID):
        _forge(party, choice_params={"slayer": "Goblins", "slayer#5": "Trolls"})
    with pytest.raises(CampaignContentError, match=TAKEN):
        _forge(party, feature_choices={"combat_talents": ["slayer", "slayer"]},
               choice_params={"slayer": "Goblins", "slayer#2": "GOBLINS"})
    stamp = party.stamp()
    r = party.player.post(f"/character/{party.character_id}/retainer/r1/talent/add",
                          data={**stamp, "group_id": "combat_talents", "option_id": "slayer",
                                "param": "Wolves"})
    assert r.status_code == 303, r.text
    assert party.spec().retainers[0].spec.choice_params == {"slayer": "Goblins", "slayer#2": "Wolves"}
