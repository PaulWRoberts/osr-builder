"""A campaign whose game is off here keeps its exits (4c Task 4).

A Dolmenwood campaign made while both games were on, then the site restarts
with ``AOSE_GAMES=ose`` (the pack loaded but not offered), or without the
Dolmenwood pack at all: the campaign list still shows it, unlinked and
tagged (linked while the pack is loaded, since its page still opens), with the way out each member has (the referee archives it, a player
leaves; after archiving anyone may leave). An unloaded game's campaign pages
are 404s; an unavailable one's still open (docs/ARCHITECTURE.md, "Games")."""
import re

import pytest
from fastapi.testclient import TestClient

from aose.campaigns.service import CampaignService
from aose.web.app import create_app
from aose.web.auth.config import AuthConfig
from aose.web.auth.verify import FakeVerifier, VerifiedUser
from tests.conftest import create_campaign_as, give_username, request_join_as
from tests.test_campaign_routes import ROOT

SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}
NAMES = ("bob", "eve")


def _app(tmp_path):
    whitelist = tmp_path / "whitelist.txt"
    whitelist.write_text("bob@example.org\neve@example.org", encoding="utf-8")
    cfg = AuthConfig(session_secret="unloaded-exits", whitelist_path=whitelist,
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


def _rows(client):
    return {c["id"]: c for c in client.get("/campaigns", headers=SPA).json()["data"]["campaigns"]}


def _then_ose(tmp_path, monkeypatch, unload):
    """Campaigns made with both games on (one OSE, one Dolmenwood, each with
    a referee and a player), then the app restarted with only OSE offered
    (``unload``: and no Dolmenwood pack loaded)."""
    app, _ = _app(tmp_path)
    assert app.state.games.is_available("dolmenwood")
    for name in NAMES:
        give_username(app.state.database, f"uid-{name}", name.capitalize())
    service = CampaignService(app.state.database, app.state.games)
    ids = {}
    for game in ("ose", "dolmenwood"):
        cid = create_campaign_as(service, "uid-bob", f"The {game}", "Bob", game=game)["id"]
        token = service.invite(cid, "uid-bob")["token"]
        service.review_join(cid, "uid-bob", request_join_as(service, token, "uid-eve", "Eve")["id"], True)
        ids[game] = cid
    monkeypatch.setenv("AOSE_GAMES", "ose")
    app, clients = _app(tmp_path)
    if unload:
        from aose.data.games import Games
        app.state.games = Games.from_packs({"ose": app.state.games.get("ose")})
    assert not app.state.games.is_available("dolmenwood")
    return ids, clients


@pytest.fixture
def two_games_then_ose(tmp_path, monkeypatch):
    return _then_ose(tmp_path, monkeypatch, unload=False)


@pytest.mark.parametrize("unload, page", [(False, 200), (True, 404)])
def test_unloaded_campaign_keeps_its_exits(tmp_path, monkeypatch, unload, page):
    ids, clients = _then_ose(tmp_path, monkeypatch, unload)
    bob, eve = clients["bob"], clients["eve"]
    cid = ids["dolmenwood"]
    row = _rows(eve)[cid]
    assert (row["game"], row["available"]) == ("dolmenwood", False)
    assert eve.get(f"/campaigns/{cid}", headers=SPA).status_code == page
    html = eve.get("/campaigns").text
    assert "Game not available here" in html
    # A loaded pack's campaign still opens (A89), so its row links to the
    # page with the history; a removed pack's has no page to link to.
    assert row["loaded"] is (not unload)
    assert (f'href="/campaigns/{cid}"' in html) is (not unload)
    assert f'action="/campaigns/{cid}/leave"' in html and f'action="/campaigns/{cid}/archive"' not in html
    referee_html = bob.get("/campaigns").text
    assert f'action="/campaigns/{cid}/archive"' in referee_html
    assert f'action="/campaigns/{cid}/leave"' not in referee_html

    # The player leaves: gone from their list, still the referee's.
    left = eve.post(f"/campaigns/{cid}/leave", data={"csrf": _csrf(eve), "confirm_exit": "yes"})
    assert left.status_code == 303 and left.headers["location"] == "/campaigns"
    assert cid not in _rows(eve)

    # The referee archives it and lands back on the list (not a 404 page) ...
    archived = bob.post(f"/campaigns/{cid}/archive", data={"csrf": _csrf(bob)})
    assert archived.status_code == 303 and archived.headers["location"] == "/campaigns"
    row = _rows(bob)[cid]
    assert (row["status"], row["available"]) == ("archived", False)
    # ... where the archived row offers Leave, which takes it off the list.
    assert f'action="/campaigns/{cid}/leave"' in bob.get("/campaigns").text
    gone = bob.post(f"/campaigns/{cid}/leave", data={"csrf": _csrf(bob), "confirm_exit": "yes"})
    assert gone.status_code == 303
    assert cid not in _rows(bob)


def test_available_campaigns_unchanged(two_games_then_ose):
    ids, clients = two_games_then_ose
    bob, eve = clients["bob"], clients["eve"]
    cid = ids["ose"]
    for client in (bob, eve):
        row = _rows(client)[cid]
        assert (row["game"], row["available"]) == ("ose", True)
        html = client.get("/campaigns").text
        assert f'href="/campaigns/{cid}"' in html
        assert f'action="/campaigns/{cid}/leave"' not in html
        assert f'action="/campaigns/{cid}/archive"' not in html
    assert eve.get(f"/campaigns/{cid}", headers=SPA).status_code == 200
    # Archiving an available campaign still opens it.
    archived = bob.post(f"/campaigns/{cid}/archive", data={"csrf": _csrf(bob)})
    assert archived.headers["location"] == f"/campaigns/{cid}"


def test_without_a_registry_every_row_is_available(two_games_then_ose, tmp_path):
    from aose.characters.database import Database
    service = CampaignService(Database(tmp_path / "aose.sqlite3"))
    rows = service.list_for("uid-eve")
    assert rows and all(r["available"] for r in rows)
