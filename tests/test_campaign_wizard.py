"""Campaign PCs start in the GM-governed wizard and attach on commit only."""
import re
from types import SimpleNamespace

import pytest

from aose.characters.drafts import load_draft, save_draft
from aose.characters.storage import list_character_ids, load_character, save_character
from aose.data.games import Games
from aose.models import RuleSet
from aose.web.wizard import _wizard_steps
from tests.acquire_helpers import acquire_item
from tests.conftest import create_campaign_as
from tests.content_helpers import sources_except
from aose.paths import game_dir


@pytest.fixture(scope="module")
def game_data():
    from aose.data.loader import GameData
    return GameData.load(game_dir("ose"))


def _simple_character(rules=None):
    from aose.models import CharacterSpec, ClassEntry
    return CharacterSpec(name="Hero", abilities={a: 12 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
                         race_id="human", classes=[ClassEntry(class_id="fighter", hp_rolls=[5])],
                         alignment="neutral", ruleset=rules or RuleSet())


def test_campaign_draft_does_not_offer_an_editable_rules_step():
    steps = _wizard_steps({"campaign_id": "campaign", "ruleset": RuleSet().model_dump()})
    assert steps[0] == "abilities"
    assert "rules" not in steps


def test_repository_rejects_owner_changes_to_effective_campaign_rules(tmp_path, game_data):
    from aose.campaigns.service import CampaignService
    from aose.characters.database import Database, HostedCharacters
    db = Database(tmp_path / "campaign.sqlite3")
    service = CampaignService(db, Games.from_packs({"ose": game_data}))
    campaign = create_campaign_as(service, "player", "Campaign", "Player")
    owner = HostedCharacters(db, "player")
    spec = _simple_character()
    identity = save_character("hero", spec, owner)
    with db.transaction() as conn:
        service.complete_creation(conn, campaign["id"], "player", identity, 1)
    edited = load_character("hero", owner)
    edited.ruleset.ac_system = "ascending"
    with pytest.raises(ValueError, match="campaign|GM"):
        save_character("hero", edited, owner)
    assert load_character("hero", owner).ruleset.ac_system != "ascending"
    # Ordinary owner edits keep the effective policy and remain available.
    edited = load_character("hero", owner)
    edited.name = "Owner-chosen name"
    save_character("hero", edited, owner)
    assert load_character("hero", owner).name == "Owner-chosen name"


def test_bound_draft_load_requires_current_membership_and_policy(tmp_path, game_data):
    from aose.campaigns.service import CampaignService
    from aose.characters.database import Database, HostedCharacters
    from aose.web.wizard import _load
    from fastapi import HTTPException
    from starlette.requests import Request
    db = Database(tmp_path / "campaign.sqlite3")
    service = CampaignService(db)
    campaign = create_campaign_as(service, "player", "Campaign", "Player")
    policy = service.creation_rules(campaign["id"], "player")
    owner = HostedCharacters(db, "player")
    drafts = tmp_path / "drafts"
    save_draft("bound", {"campaign_id": campaign["id"], "campaign_rules_revision": policy["rules_revision"],
                         "ruleset": policy["ruleset"].model_dump()}, drafts)
    request = Request({"type": "http", "method": "GET", "path": "/", "headers": [],
                       "session": {"uid": "player"},
                       "state": {"characters_dir": owner, "drafts_dir": drafts},
                       "app": SimpleNamespace(state=SimpleNamespace(
                           auth_config=object(), database=db,
                           games=Games.from_packs({"ose": game_data})))})
    assert _load(request, "bound")["campaign_name"] == "Campaign"
    service.update_rules(campaign["id"], "player", RuleSet(ac_system="ascending"))
    with pytest.raises(HTTPException) as stale:
        _load(request, "bound")
    assert stale.value.status_code == 409
    service.archive(campaign["id"], "player")
    with pytest.raises(HTTPException) as archived:
        _load(request, "bound")
    assert archived.value.status_code == 409


@pytest.fixture
def campaign_setup(tmp_path):
    from tests.test_share_routes import _make
    from aose.campaigns.service import CampaignService
    from aose.characters.database import HostedCharacters
    app, client = _make(tmp_path)
    assert client.post("/login/session", json={"idToken": "tok-alice"}).status_code == 200
    service = CampaignService(app.state.database, app.state.games)
    rules = RuleSet(ac_system="ascending", weapon_proficiency=True)
    campaign = create_campaign_as(service, "uid-alice", "The GM's Expedition", "GM", ruleset=rules)
    return app, client, service, campaign["id"], rules, HostedCharacters(app.state.database, "uid-alice")


def _start(client, campaign_id):
    page = client.get("/campaigns")
    csrf = re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)
    response = client.post(f"/campaigns/{campaign_id}/characters/new", data={"csrf": csrf}, follow_redirects=False)
    assert response.status_code == 303, response.text
    response = client.get(response.headers["location"], follow_redirects=False)
    assert response.status_code == 303, response.text
    assert response.headers["location"].endswith("/abilities")
    return response.headers["location"].split("/")[2]


def _ready(tmp_path, draft_id):
    drafts = tmp_path / "users/uid-alice/drafts"
    draft = load_draft(draft_id, drafts)
    draft.update({"name": "Campaign Hero", "race_id": "human", "class_id": "fighter",
                  "alignment": "law", "hp_roll": 5,
                  "abilities": {a: 12 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")}})
    save_draft(draft_id, draft, drafts)
    return draft


def test_campaign_start_requires_csrf_post_and_snapshots_gm_rules(campaign_setup, tmp_path):
    app, client, service, campaign_id, rules, owner = campaign_setup
    before = list((tmp_path / "users/uid-alice/drafts").glob("*.json"))
    assert client.get(f"/wizard/new?campaign_id={campaign_id}", follow_redirects=False).status_code == 403
    assert list((tmp_path / "users/uid-alice/drafts").glob("*.json")) == before
    draft_id = _start(client, campaign_id)
    draft = load_draft(draft_id, tmp_path / "users/uid-alice/drafts")
    assert RuleSet.model_validate(draft["ruleset"]) == rules
    assert draft["campaign_id"] == campaign_id
    assert isinstance(draft["campaign_rules_revision"], int)
    page = client.get(f"/wizard/{draft_id}/abilities")
    assert "The GM&#39;s Expedition" in page.text or "The GM's Expedition" in page.text
    assert "controlled by the GM" in page.text
    assert f"/wizard/{draft_id}/rules" not in page.text
    assert client.post(f"/wizard/{draft_id}/rules", data={"ac_system": "ascending"}).status_code == 403
    assert client.get(f"/wizard/{draft_id}/rules", follow_redirects=False).headers["location"].endswith("/abilities")


def test_campaign_completion_attaches_atomically_and_old_retries_do_not_reattach(campaign_setup, tmp_path):
    app, client, service, campaign_id, rules, owner = campaign_setup
    draft_id = _start(client, campaign_id)
    _ready(tmp_path, draft_id)
    response = client.post(f"/wizard/{draft_id}/finalize", follow_redirects=False)
    assert response.status_code == 303, response.text
    hero = response.headers["location"].rsplit("/", 1)[1]
    spec = load_character(hero, owner)
    assert spec.ruleset == rules
    ids = list_character_ids(owner)
    assignment = service.detail(campaign_id, "uid-alice")["assignments"][0]
    service.withdraw(campaign_id, "uid-alice", assignment["id"])
    retry = client.post(f"/wizard/{draft_id}/finalize", follow_redirects=False)
    assert retry.status_code == 303
    assert service.detail(campaign_id, "uid-alice")["assignments"] == []
    assert retry.headers["location"] == response.headers["location"]
    assert list_character_ids(owner) == ids


def test_policy_changes_invalidate_in_progress_campaign_drafts(campaign_setup, tmp_path):
    app, client, service, campaign_id, rules, owner = campaign_setup
    draft_id = _start(client, campaign_id)
    _ready(tmp_path, draft_id)
    before = list_character_ids(owner)
    service.update_rules(campaign_id, "uid-alice", RuleSet(ac_system="descending_thac0"))
    assert client.get(f"/wizard/{draft_id}/abilities").status_code == 409
    assert client.post(f"/wizard/{draft_id}/finalize", follow_redirects=False).status_code == 409
    assert list_character_ids(owner) == before
    assert service.detail(campaign_id, "uid-alice")["assignments"] == []


def test_departure_invalidates_campaign_draft_access(campaign_setup, tmp_path):
    app, client, service, campaign_id, rules, owner = campaign_setup
    draft_id = _start(client, campaign_id)
    _ready(tmp_path, draft_id)
    before = list_character_ids(owner)
    service.archive(campaign_id, "uid-alice")
    assert client.post(f"/wizard/{draft_id}/finalize", follow_redirects=False).status_code == 409
    assert list_character_ids(owner) == before


def test_assigned_character_owner_cannot_override_effective_gm_rules(campaign_setup, tmp_path):
    app, client, service, campaign_id, rules, owner = campaign_setup
    draft_id = _start(client, campaign_id)
    _ready(tmp_path, draft_id)
    response = client.post(f"/wizard/{draft_id}/finalize", follow_redirects=False)
    assert response.status_code == 303
    hero = response.headers["location"].rsplit("/", 1)[1]
    spec = load_character(hero, owner)
    spec.ruleset.ac_system = "descending_thac0"
    with pytest.raises(ValueError, match="campaign|GM"):
        save_character(hero, spec, owner)
    assert load_character(hero, owner).ruleset == rules


def test_assigned_repository_rejects_new_items_from_disabled_sources(tmp_path, game_data):
    from aose.campaigns.service import CampaignService
    from aose.characters.database import Database, HostedCharacters
    from tests.acquire_helpers import add_free_item
    db = Database(tmp_path / "campaign.sqlite3")
    service = CampaignService(db, Games.from_packs({"ose": game_data}))
    rules = RuleSet(content_sources=sources_except("carcass_crawler_3"))
    campaign = create_campaign_as(service, "player", "Campaign", "Player", ruleset=rules)
    owner = HostedCharacters(db, "player", games=Games.from_packs({"ose": game_data}))
    spec = _simple_character(rules)
    identity = save_character("hero", spec, owner)
    with db.transaction() as conn:
        service.complete_creation(conn, campaign["id"], "player", identity, 1)
    add_free_item(spec, "barrel", game_data)
    with pytest.raises(ValueError, match="disabled|source|campaign|GM"):
        save_character("hero", spec, owner)
    assert not load_character("hero", owner).items
    assert not load_character("hero", owner).containers
    without_data = HostedCharacters(db, "player")
    permitted = load_character("hero", without_data)
    permitted.notes = "Private note remains editable"
    save_character("hero", permitted, without_data)
    add_free_item(permitted, "torch", game_data)
    with pytest.raises(ValueError, match="Game data"):
        save_character("hero", permitted, without_data)


@pytest.mark.parametrize("endpoint,field,forbidden", [
    ("class", "class_id", "acolyte"), ("race", "race_id", "goblin"),
])
def test_campaign_wizard_post_rejects_disabled_race_or_class(campaign_setup, tmp_path, endpoint, field, forbidden):
    app, client, service, campaign_id, rules, owner = campaign_setup
    rules.content_sources=sources_except("carcass_crawler_1")
    service.update_rules(campaign_id, "uid-alice", rules)
    draft_id = _start(client, campaign_id)
    draft = _ready(tmp_path, draft_id)
    response = client.post(f"/wizard/{draft_id}/{endpoint}", data={field: forbidden}, follow_redirects=False)
    assert response.status_code == 403
    unchanged = load_draft(draft_id, tmp_path / "users/uid-alice/drafts")
    assert unchanged.get(field) == draft.get(field)


def test_campaign_wizard_rejects_disabled_equipment_on_add_and_finalize(campaign_setup, tmp_path):
    from tests.acquire_helpers import add_free_item
    app, client, service, campaign_id, rules, owner = campaign_setup
    rules.content_sources=sources_except("carcass_crawler_3")
    service.update_rules(campaign_id, "uid-alice", rules)
    draft_id = _start(client, campaign_id)
    draft = _ready(tmp_path, draft_id)
    draft["gold"] = 50
    save_draft(draft_id, draft, tmp_path / "users/uid-alice/drafts")
    response = acquire_item(client, f"/wizard/{draft_id}", "barrel", mode="buy")
    assert response.status_code == 403
    current_draft = load_draft(draft_id, tmp_path / "users/uid-alice/drafts")
    assert not current_draft.get("items") and not current_draft.get("containers")
    # Finalization validates the full snapshot as a separate persistence guard.
    spec = _simple_character(rules)
    add_free_item(spec, "barrel", app.state.games.get("ose"))
    draft["items"] = [item.model_dump(mode="json") for item in spec.items]
    draft["containers"] = [item.model_dump(mode="json") for item in spec.containers]
    save_draft(draft_id, draft, tmp_path / "users/uid-alice/drafts")
    before = list_character_ids(owner)
    assert client.post(f"/wizard/{draft_id}/finalize", follow_redirects=False).status_code == 403
    assert list_character_ids(owner) == before


def test_campaign_owner_post_cannot_add_disabled_catalog_content(campaign_setup, tmp_path):
    from tests.test_share_routes import _owner_form
    app, client, service, campaign_id, rules, owner = campaign_setup
    rules.content_sources=sources_except("carcass_crawler_3")
    service.update_rules(campaign_id, "uid-alice", rules)
    draft_id = _start(client, campaign_id)
    _ready(tmp_path, draft_id)
    finalized = client.post(f"/wizard/{draft_id}/finalize", follow_redirects=False)
    assert finalized.status_code == 303
    hero = finalized.headers["location"].rsplit("/", 1)[1]
    response = acquire_item(client, f"/character/{hero}", "barrel", mode="add",
                            extra=_owner_form(app, hero))
    assert response.status_code == 403
    assert not load_character(hero, owner).containers
