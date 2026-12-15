"""No one new joins a campaign whose game is off here (ruling A100).

A Dolmenwood campaign made while both games were on, then the site restarts
with ``AOSE_GAMES=ose``. A new member could make no character (the wizard
answers 404), so a new join request and the referee's approval are refused
with the reason. Declining a request still works, and the members already in
keep their exits (A89, ``test_campaign_unloaded_exits``). An OSE campaign on
the same site takes joins as before.
"""
import re

import pytest
from fastapi.testclient import TestClient

from aose.campaigns.service import (
    GAME_CLOSED_TO_JOINS_MESSAGE, CampaignError, CampaignService,
)
from aose.web.app import create_app
from aose.web.auth.config import AuthConfig
from aose.web.auth.verify import FakeVerifier, VerifiedUser
from tests.conftest import create_campaign_as, give_username, request_join_as
from tests.test_campaign_routes import ROOT

SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}
NAMES = ("bob", "eve", "fay", "gus")


def _app(tmp_path):
    whitelist = tmp_path / "whitelist.txt"
    whitelist.write_text("\n".join(f"{n}@example.org" for n in NAMES), encoding="utf-8")
    cfg = AuthConfig(session_secret="unavailable-joins", whitelist_path=whitelist,
                     users_root=tmp_path / "users", firebase_project_id="demo",
                     firebase_api_key="k", firebase_auth_domain="demo.firebaseapp.com",
                     use_emulator=True, emulator_host="localhost:9099", cookie_secure=False)
    tokens = {n: VerifiedUser(uid=f"uid-{n}", email=f"{n}@example.org", email_verified=True)
              for n in NAMES}
    app = create_app(auth_config=cfg, auth_verifier=FakeVerifier(tokens),
                     examples_dir=ROOT / "examples")
    clients = {n: TestClient(app, follow_redirects=False) for n in NAMES}
    for name, client in clients.items():
        assert client.post("/login/session", json={"idToken": name}).status_code == 200
    return app, clients


def _csrf(client):
    return re.search(r'name="csrf" value="([^"]+)"', client.get("/campaigns").text).group(1)


@pytest.fixture
def switched_off(tmp_path, monkeypatch):
    """One campaign per game, each with an open invitation and a request from
    Fay still pending; then only OSE is offered."""
    app, _ = _app(tmp_path)
    for name in NAMES:
        give_username(app.state.database, f"uid-{name}", name.capitalize())
    service = CampaignService(app.state.database, app.state.games)
    made = {}
    for game in ("ose", "dolmenwood"):
        cid = create_campaign_as(service, "uid-bob", f"The {game}", "Bob", game=game)["id"]
        token = service.invite(cid, "uid-bob")["token"]
        service.review_join(cid, "uid-bob", request_join_as(service, token, "uid-eve", "Eve")["id"], True)
        pending = request_join_as(service, token, "uid-fay", "Fay")["id"]
        made[game] = {"id": cid, "token": token, "pending": pending}
    monkeypatch.setenv("AOSE_GAMES", "ose")
    app, clients = _app(tmp_path)
    assert not app.state.games.is_available("dolmenwood")
    return app, clients, made


def test_a_new_join_request_is_refused_with_the_reason(switched_off):
    app, clients, made = switched_off
    gus = clients["gus"]
    dw = made["dolmenwood"]
    page = gus.get(f"/campaigns/join/{dw['token']}", headers=SPA)
    assert page.status_code == 200
    assert page.json()["data"]["closed_reason"] == GAME_CLOSED_TO_JOINS_MESSAGE
    r = gus.post(f"/campaigns/join/{dw['token']}", data={"csrf": _csrf(gus)})
    assert r.status_code == 409 and GAME_CLOSED_TO_JOINS_MESSAGE in r.text
    service = CampaignService(app.state.database, app.state.games)
    with pytest.raises(CampaignError) as err:
        service.request_join(dw["token"], "uid-gus")
    assert err.value.status == 409
    # The OSE campaign on the same site still takes requests.
    ose = made["ose"]
    assert gus.get(f"/campaigns/join/{ose['token']}", headers=SPA).json()["data"]["closed_reason"] is None
    assert gus.post(f"/campaigns/join/{ose['token']}", data={"csrf": _csrf(gus)}).status_code == 303


def test_approval_is_refused_but_decline_and_exits_still_work(switched_off):
    app, clients, made = switched_off
    bob, eve = clients["bob"], clients["eve"]
    dw = made["dolmenwood"]
    # The roster says why, and offers only Decline.
    roster = bob.get(f"/campaigns/{dw['id']}", headers=SPA).json()["data"]
    assert roster["closed_to_joins"] == GAME_CLOSED_TO_JOINS_MESSAGE
    html = bob.get(f"/campaigns/{dw['id']}").text
    assert f"/requests/{dw['pending']}/decline" in html
    assert f"/requests/{dw['pending']}/approve" not in html
    assert bob.get(f"/campaigns/{made['ose']['id']}", headers=SPA).json()["data"]["closed_to_joins"] is None
    approve = bob.post(f"/campaigns/{dw['id']}/requests/{dw['pending']}/approve",
                       data={"csrf": _csrf(bob)})
    assert approve.status_code == 409 and GAME_CLOSED_TO_JOINS_MESSAGE in approve.text
    service = CampaignService(app.state.database, app.state.games)
    members = {m["display_name"] for m in service.detail(dw["id"], "uid-bob")["members"]}
    assert "Fay" not in members
    decline = bob.post(f"/campaigns/{dw['id']}/requests/{dw['pending']}/decline",
                       data={"csrf": _csrf(bob)})
    assert decline.status_code == 303
    # An existing member still leaves (A89).
    left = eve.post(f"/campaigns/{dw['id']}/leave", data={"csrf": _csrf(eve), "confirm_exit": "yes"})
    assert left.status_code == 303
    # The OSE campaign's approval is unchanged.
    ose = made["ose"]
    assert bob.post(f"/campaigns/{ose['id']}/requests/{ose['pending']}/approve",
                    data={"csrf": _csrf(bob)}).status_code == 303
    members = {m["display_name"] for m in service.detail(ose["id"], "uid-bob")["members"]}
    assert "Fay" in members
