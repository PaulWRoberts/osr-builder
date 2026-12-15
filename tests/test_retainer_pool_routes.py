"""Retainers for hire over HTTP: the referee builds one in the wizard (setting
or rolling its abilities) or rolls one up; a player hires it into their
campaign character."""
import re

from fastapi.testclient import TestClient

from aose.campaigns.retainer_pool import RetainerPoolService
from aose.characters.drafts import load_draft, save_draft
from aose.characters.storage import list_character_ids, load_character
from aose.characters.database import HostedCharacters
from aose.models import CharacterSpec
from tests.test_campaign_wizard import campaign_setup, game_data  # noqa: F401

SCORES = {"STR": 16, "INT": 9, "WIS": 8, "DEX": 13, "CON": 15, "CHA": 7}


def _csrf(client, path="/campaigns"):
    return re.search(r'name="csrf" value="([^"]+)"', client.get(path).text).group(1)


def _start_retainer(client, campaign_id):
    response = client.post(f"/campaigns/{campaign_id}/retainers/build",
                           data={"csrf": _csrf(client)}, follow_redirects=False)
    assert response.status_code == 303, response.text
    assert response.headers["location"].endswith("&retainer=1")
    response = client.get(response.headers["location"], follow_redirects=False)
    assert response.status_code == 303, response.text
    return response.headers["location"].split("/")[2]


def _offers(app):
    with app.state.database.connect() as conn:
        return conn.execute(
            """SELECT r.*, COALESCE(ch.spec, r.spec) AS npc, ch.owner_uid AS npc_owner
               FROM campaign_retainers r LEFT JOIN characters ch ON ch.id=r.character_id
               ORDER BY r.created_at""").fetchall()


def test_referee_builds_a_retainer_in_the_wizard_with_set_scores(campaign_setup, tmp_path):
    app, client, service, campaign_id, rules, owner = campaign_setup
    # the wizard start is one-use and only from the campaign page
    assert client.get(f"/wizard/new?campaign_id={campaign_id}&retainer=1",
                      follow_redirects=False).status_code == 403
    draft_id = _start_retainer(client, campaign_id)
    drafts = tmp_path / "users/uid-alice/drafts"
    assert load_draft(draft_id, drafts)["retainer"] is True
    page = client.get(f"/wizard/{draft_id}/abilities")
    assert "New Retainer" in page.text and "Set scores" in page.text
    response = client.post(f"/wizard/{draft_id}/abilities/set",
                           data={**SCORES, "CHA": "19"}, follow_redirects=False)
    assert response.status_code == 400                      # 3–18 only
    response = client.post(f"/wizard/{draft_id}/abilities/set", data=SCORES,
                           follow_redirects=False)
    assert response.status_code == 303
    draft = load_draft(draft_id, drafts)
    assert draft["abilities"] == SCORES and "ability_dice" not in draft
    draft.update({"abilities_confirmed": True, "name": "Hilde", "race_id": "human",
                  "class_id": "fighter", "alignment": "law", "hp_roll": 6})
    save_draft(draft_id, draft, drafts)
    response = client.post(f"/wizard/{draft_id}/finalize", follow_redirects=False)
    assert response.status_code == 303, response.text
    [row] = _offers(app)
    # on to the retainer's own sheet, which the referee keeps until a hire
    assert response.headers["location"] == f"/character/{row['character_id']}"
    assert row["npc_owner"] == "uid-alice"
    sheet = client.get(response.headers["location"])
    assert sheet.status_code == 200 and "For hire" in sheet.text
    assert "Hire a retainer" not in sheet.text                 # an NPC hires no one
    assert "Hilde" not in client.get("/").text                 # off the referee's list
    assert row["character_id"] in list_character_ids(owner)
    spec = CharacterSpec.model_validate_json(row["npc"])
    assert (spec.name, spec.abilities, spec.classes[0].hp_rolls) == ("Hilde", SCORES, [6])
    assert spec.ruleset == rules.model_copy(update={"training": False})
    page = client.get(f"/campaigns/{campaign_id}/retainers")
    assert page.status_code == 200 and "Hilde" in page.text


def test_only_a_retainer_draft_may_set_scores(campaign_setup):
    app, client, service, campaign_id, rules, owner = campaign_setup
    response = client.post(f"/campaigns/{campaign_id}/characters/new",
                           data={"csrf": _csrf(client)}, follow_redirects=False)
    draft_id = client.get(response.headers["location"],
                          follow_redirects=False).headers["location"].split("/")[2]
    assert client.post(f"/wizard/{draft_id}/abilities/set", data=SCORES,
                       follow_redirects=False).status_code == 403
    assert "Set scores" not in client.get(f"/wizard/{draft_id}/abilities").text


def test_a_player_cannot_build_or_roll_up_retainers(campaign_setup, tmp_path):
    app, client, service, campaign_id, rules, owner = campaign_setup
    bob = TestClient(app)
    assert bob.post("/login/session", json={"idToken": "tok-bob"}).status_code == 200
    token = service.invite(campaign_id, "uid-alice")["token"]
    from tests.conftest import request_join_as
    request_id = request_join_as(service, token, "uid-bob", "Bob")["id"]
    service.review_join(campaign_id, "uid-alice", request_id, True)
    csrf = _csrf(bob)
    assert bob.post(f"/campaigns/{campaign_id}/retainers/build", data={"csrf": csrf},
                    follow_redirects=False).status_code == 403
    assert bob.post(f"/campaigns/{campaign_id}/retainers/generate",
                    data={"csrf": csrf, "class_id": "fighter"},
                    follow_redirects=False).status_code == 403
    assert _offers(app) == []


def test_roll_up_then_a_player_hires_into_their_character(campaign_setup, tmp_path):
    app, client, service, campaign_id, rules, owner = campaign_setup
    response = client.post(f"/campaigns/{campaign_id}/retainers/generate", data={
        "csrf": _csrf(client), "name": "", "class_id": "random", "race_id": "random",
        "level": "1", "alignment": "random", "note": "1 gp a day"},
        follow_redirects=False)
    assert response.status_code == 303, response.text
    [row] = _offers(app)
    offered = CharacterSpec.model_validate_json(row["npc"])
    # Bob joins with a character
    bob = TestClient(app)
    assert bob.post("/login/session", json={"idToken": "tok-bob"}).status_code == 200
    token = service.invite(campaign_id, "uid-alice")["token"]
    from tests.conftest import request_join_as
    request_id = request_join_as(service, token, "uid-bob", "Bob")["id"]
    service.review_join(campaign_id, "uid-alice", request_id, True)
    from tests.test_campaign_wizard import _simple_character
    from aose.characters.storage import save_character
    bob_chars = HostedCharacters(app.state.database, "uid-bob")
    hero = CharacterSpec.model_validate(_simple_character(rules).model_dump()
                                        | {"name": "Bors", "abilities": {**SCORES, "CHA": 13}})
    identity = save_character("bors", hero, bob_chars)
    with app.state.database.transaction() as conn:
        service.complete_creation(conn, campaign_id, "uid-bob", identity,
                                  service.creation_rules(campaign_id, "uid-bob")["rules_revision"])
    page = bob.get(f"/campaigns/{campaign_id}/retainers")
    assert page.status_code == 200 and offered.name in page.text and "1 gp a day" in page.text
    response = bob.post(f"/campaigns/{campaign_id}/retainers/{row['id']}/hire",
                        data={"csrf": _csrf(bob), "character_id": identity},
                        follow_redirects=False)
    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"/character/{identity}"
    [hired] = load_character(identity, bob_chars).retainers
    assert hired.spec.abilities == offered.abilities and hired.loyalty == 8   # CHA 13
    assert RetainerPoolService(app.state.database).offered_count(campaign_id) == 0


def test_a_dolmenwood_referee_offers_a_wage_offer(campaign_setup):
    """Two games, Phase 4a Task 6: in a game with wage offers (DPB p135) the
    pool's forms post one ``offer``, read by the NPC's kind."""
    from aose.campaigns.service import CampaignService
    from aose.data.games import Games
    from aose.paths import DATA_ROOT
    from tests.conftest import create_campaign_as
    app, client, _, _, _, _ = campaign_setup
    app.state.games = Games.load(DATA_ROOT, available=["ose", "dolmenwood"])   # both games on
    from aose.characters.access import grant
    with app.state.database.transaction() as conn:   # the whitelist import granted OSE only
        grant(conn, "alice@gmail.com", packs=("*",))
    campaign = create_campaign_as(CampaignService(app.state.database, app.state.games),
                                  "uid-alice", "The Wood", "GM", game="dolmenwood")
    cid = campaign["id"]
    page = client.get(f"/campaigns/{cid}/retainers")
    assert 'name="offer"' in page.text and 'name="wage_gp"' not in page.text
    csrf = _csrf(client)
    form = {"csrf": csrf, "class_id": "townsfolk", "race_method": "race_and_class",
            "alignment": "neutral"}
    assert client.post(f"/campaigns/{cid}/retainers/generate", data=form,
                       follow_redirects=False).status_code == 400          # no offer chosen
    response = client.post(f"/campaigns/{cid}/retainers/generate", data={**form, "offer": "mean"},
                           follow_redirects=False)
    assert response.status_code == 303, response.text
    [row] = _offers(app)
    assert (row["wage_cp"], row["wage_gp"], row["share"]) == (20, 0, "none")
    page = client.get(f"/campaigns/{cid}/retainers")
    assert "0.2gp a day · no share" in page.text and "Mean (0.2gp a day)" in page.text
    response = client.post(f"/campaigns/{cid}/retainers/{row['id']}",
                           data={"csrf": csrf, "revision": "1", "note": "", "offer": "lavish"},
                           follow_redirects=False)
    assert response.status_code == 303, response.text
    assert _offers(app)[0]["wage_cp"] == 1000
