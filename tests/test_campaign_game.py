"""Hosted campaigns belong to one game (Phase 0, Task 10).

A campaign stores its game (``campaigns.game``); every campaign page resolves
that game's data, and only that game's. The twin game (``tests/twin.py``) is
OSE's data under another id, so a route that reads the wrong pack still works
but the spy sees the other id.
"""
import json
import re
import sqlite3
import uuid

import pytest
from starlette.datastructures import FormData
from starlette.requests import Request

from aose.campaigns.service import CampaignError, CampaignService
from aose.characters import load_draft
from aose.characters.database import Database, HostedCharacters
from aose.characters.settings import UserPreset, UserSettings, save_user_settings
from aose.characters.storage import load_character, new_character_id, save_character
from aose.data.games import Games
from aose.engine.hp import current_hp
from aose.models import RuleSet
from aose.paths import PROJECT_ROOT
from aose.web.routes import spec_and_game
from aose.web.settings_routes import parse_ruleset_from_form
from tests.conftest import create_campaign_as, page_markup, request_join_as
from tests.twin import (
    EXAMPLES_DIR, TWIN_ID, dev_client, spy, twin_client, twin_games, twin_hosted_app, twin_spec)

SPA = {"X-AOSE-SPA": "1"}
PINNED = {"ac_system": "ascending"}
REFEREE = "dev-referee"
TWIN_DENOMS = ["pp", "gp", "sp", "cp"]     # the twin has no electrum
CAMPAIGN_GAME_UNAVAILABLE = "This campaign's game isn't available on this site."
CAMPAIGN_GAME_UNLOADED = "This campaign belongs to a game this site doesn't have."
NO_SUCH_GAME = "No such game."


# ── helpers ────────────────────────────────────────────────────────────────

def _hosted(tmp_path, monkeypatch, games=None):
    """An auth-on twin app and a client signed in as ``Referee``."""
    app = twin_hosted_app(tmp_path, games)
    return app, dev_client(app, monkeypatch, "Referee")


def _csrf(client):
    page = client.get("/campaigns")
    assert page.status_code == 200, page.text
    return re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)


def _twin_rules():
    """Thorin's rules in the twin game (``descending_thac0``, as stored)."""
    return twin_spec(load_character("thorin", EXAMPLES_DIR)).ruleset


def _stored_campaign(app, ruleset):
    """A campaign run by ``Referee`` whose rules are stored exactly as given:
    a service with no registry never applies pins."""
    service = CampaignService(app.state.database)
    return create_campaign_as(service, REFEREE, "Wood", "Referee", ruleset=ruleset)["id"]


def _stored(app, campaign_id):
    """The campaign's stored ``(game, RuleSet)``."""
    with app.state.database.connect() as conn:
        row = conn.execute("SELECT game, ruleset FROM campaigns WHERE id=?",
                           (campaign_id,)).fetchone()
    return row["game"], RuleSet.model_validate_json(row["ruleset"])


def _campaign_character(app, campaign_id):
    """Thorin created in the campaign under its stored rules:
    ``(character id, assignment id)``."""
    games = app.state.games
    service = CampaignService(app.state.database, games)
    owner = HostedCharacters(app.state.database, REFEREE, games)
    policy = service.creation_rules(campaign_id, REFEREE)
    spec = load_character("thorin", EXAMPLES_DIR)
    spec.ruleset = policy["ruleset"]
    with app.state.database.transaction() as conn:
        identity = save_character(new_character_id(), spec, owner)
        assignment = service.complete_creation(conn, campaign_id, REFEREE, identity,
                                               policy["rules_revision"])
    return identity, assignment["id"]


def _location_id(response):
    assert response.status_code == 303, response.text
    return response.headers["location"].rstrip("/").rsplit("/", 1)[1]


def _unavailable_twin():
    """Both packs loaded; only OSE offered."""
    games = twin_games()
    return Games.from_packs({"ose": games.get("ose"), TWIN_ID: games.get(TWIN_ID)},
                            available=["ose"])


def _ose_only():
    """Only OSE's pack loaded: the twin's campaigns have no data here."""
    return Games.from_packs({"ose": twin_games().get("ose")})


def _refused(call, status):
    """The message of the CampaignError ``call()`` raises with ``status``."""
    with pytest.raises(CampaignError) as refused:
        call()
    assert refused.value.status == status
    return str(refused.value)


# ── the column ─────────────────────────────────────────────────────────────

_OLD_CAMPAIGNS = """CREATE TABLE campaigns (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, referee_uid TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('active','archived')),
    revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0),
    ruleset TEXT NOT NULL DEFAULT '{}',
    rules_revision INTEGER NOT NULL DEFAULT 1 CHECK(rules_revision > 0),
    strict_mode INTEGER NOT NULL DEFAULT 0 CHECK(strict_mode IN (0,1)),
    no_magic_shop INTEGER NOT NULL DEFAULT 0 CHECK(no_magic_shop IN (0,1)),
    magic_item_xp INTEGER NOT NULL DEFAULT 0 CHECK(magic_item_xp IN (0,1)))"""
_OLD_MEMBERS = """CREATE TABLE members (
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    uid TEXT NOT NULL, display_name TEXT NOT NULL, id TEXT NOT NULL UNIQUE,
    PRIMARY KEY(campaign_id,uid))"""


def test_old_db_gains_game_column_idempotently(tmp_path):
    """A hosted DB from before campaigns had a game: its campaigns are OSE's."""
    path = tmp_path / "aose.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute(_OLD_CAMPAIGNS)
    conn.execute(_OLD_MEMBERS)
    conn.execute("INSERT INTO campaigns(id,name,referee_uid,status,ruleset) "
                 "VALUES('c1','Keep','u1','active','{}')")
    conn.execute("INSERT INTO members(campaign_id,uid,display_name,id) VALUES('c1','u1','Ref','m1')")
    conn.commit()
    conn.close()

    Database(path)
    database = Database(path)   # the second start finds the column and adds nothing
    with database.connect() as conn:
        assert "game" in {row[1] for row in conn.execute("PRAGMA table_info(campaigns)")}
        assert conn.execute("SELECT game FROM campaigns WHERE id='c1'").fetchone()["game"] == "ose"
    service = CampaignService(database, twin_games())
    assert service.game_of("c1", "u1") == "ose"
    assert service.detail("c1", "u1")["campaign"]["game"] == "ose"


def test_create_stores_the_campaigns_game(tmp_path):
    service = CampaignService(Database(tmp_path / "c.sqlite3"), twin_games())
    named = create_campaign_as(service, "ref", "Wood", "Ref", game=TWIN_ID)
    assert named["game"] == TWIN_ID and named["ruleset"]["game"] == TWIN_ID
    by_rules = service.create("ref", "Wood 2", RuleSet(game=TWIN_ID))
    assert by_rules["game"] == TWIN_ID
    assert service.create("ref", "Keep")["game"] == "ose"   # the default game
    assert service.game_of(named["id"], "ref") == TWIN_ID
    with pytest.raises(CampaignError) as mixed:   # a passed ruleset names its game
        service.create("ref", "Mixed", {}, game=TWIN_ID)
    assert mixed.value.status == 400
    with pytest.raises(CampaignError) as outsider:
        service.game_of(named["id"], "stranger")
    assert outsider.value.status == 404
    # No registry: no pins, but the game named still holds.
    assert CampaignService(service.database).create("ref", "Bare", game=TWIN_ID)["game"] == TWIN_ID
    ose_only = CampaignService(service.database, _unavailable_twin())
    for kwargs in ({"game": TWIN_ID}, {"ruleset": RuleSet(game=TWIN_ID)}):
        with pytest.raises(CampaignError) as unavailable:
            ose_only.create("ref", "Switched off", **kwargs)
        assert unavailable.value.status == 404


def test_registry_less_create_refuses_rules_for_another_game(tmp_path):
    """Without a registry the named game and the rules' game must still agree."""
    service = CampaignService(Database(tmp_path / "c.sqlite3"))
    assert service.games is None
    create_campaign_as(service, "ref", "Keep", "Ref")
    message = _refused(lambda: service.create("ref", "Mixed", RuleSet(game="ose"), game=TWIN_ID), 400)
    assert message == "Campaign rules are for another game."
    assert [c["name"] for c in service.list_for("ref")] == ["Keep"]


def test_service_refuses_what_needs_an_unloaded_games_data(tmp_path):
    """A registry without the campaign's pack: creating a campaign in that
    game, changing its rules and finishing a character in it are all 404s,
    and nothing is written."""
    database = Database(tmp_path / "c.sqlite3")
    games = twin_games()
    full = CampaignService(database, games)
    ose_only = CampaignService(database, _ose_only())
    campaign = create_campaign_as(full, "ref", "Wood", "Ref", game=TWIN_ID)
    cid = campaign["id"]

    for kwargs in ({"game": TWIN_ID}, {"ruleset": RuleSet(game=TWIN_ID)}):
        assert _refused(lambda: ose_only.create("ref", "Wood 2", **kwargs), 404) == NO_SUCH_GAME
    assert [c["name"] for c in full.list_for("ref")] == ["Wood"]

    stored = full.detail(cid, "ref")["campaign"]
    rules = RuleSet.model_validate(stored["ruleset"]).model_copy(update={"subduing": True})
    assert _refused(lambda: ose_only.update_rules(cid, "ref", rules), 404) == CAMPAIGN_GAME_UNLOADED
    assert full.detail(cid, "ref")["campaign"]["rules_revision"] == stored["rules_revision"]

    policy = full.creation_rules(cid, "ref")
    spec = load_character("thorin", EXAMPLES_DIR)
    spec.ruleset = policy["ruleset"]
    owner = HostedCharacters(database, "ref", games)
    with database.transaction() as conn:
        identity = save_character(new_character_id(), spec, owner)
        message = _refused(lambda: ose_only.complete_creation(
            conn, cid, "ref", identity, policy["rules_revision"]), 404)
    assert message == CAMPAIGN_GAME_UNLOADED
    assert full.detail(cid, "ref")["assignments"] == []


@pytest.mark.parametrize("registry", [True, False], ids=["registry", "no-registry"])
def test_update_rules_refuses_game_change(tmp_path, registry):
    service = CampaignService(Database(tmp_path / "c.sqlite3"),
                              twin_games() if registry else None)
    campaign = create_campaign_as(service, "ref", "Keep", "Ref")
    assert campaign["game"] == "ose"
    with pytest.raises(CampaignError) as refused:
        service.update_rules(campaign["id"], "ref", RuleSet(game=TWIN_ID))
    assert refused.value.status == 400
    assert str(refused.value) == "Campaign rules can't change game."
    assert service.game_of(campaign["id"], "ref") == "ose"
    assert service.detail(campaign["id"], "ref")["campaign"]["rules_revision"] == 1


# ── creating a campaign and its characters ─────────────────────────────────

def test_campaign_create_form_posts_to_its_game(tmp_path, monkeypatch):
    app, client = _hosted(tmp_path, monkeypatch)
    calls = spy(app.state.games)
    twin = client.get(f"/campaigns?game={TWIN_ID}")
    assert twin.status_code == 200
    assert f'action="/campaigns?game={TWIN_ID}"' in page_markup(twin.text)
    assert set(calls) == {TWIN_ID}
    assert 'action="/campaigns"' in page_markup(client.get("/campaigns").text)
    assert client.get("/campaigns?game=nowhere").status_code == 404


def test_twin_campaign_draft_takes_campaign_game(tmp_path, monkeypatch):
    app, client = _hosted(tmp_path, monkeypatch)
    cid = _location_id(client.post(f"/campaigns?game={TWIN_ID}",
                                   data={"csrf": _csrf(client), "name": "Wood"},
                                   follow_redirects=False))
    assert _stored(app, cid)[0] == TWIN_ID
    start = client.post(f"/campaigns/{cid}/characters/new", data={"csrf": _csrf(client)},
                        follow_redirects=False)
    assert start.status_code == 303, start.text
    calls = spy(app.state.games)
    r = client.get(start.headers["location"], follow_redirects=False)
    draft_id = r.headers["location"].strip("/").split("/")[1]
    draft = load_draft(draft_id, tmp_path / "users" / REFEREE / "drafts")
    assert draft["campaign_id"] == cid and draft["ruleset"]["game"] == TWIN_ID
    assert set(calls) == {TWIN_ID}


def test_campaign_of_an_unavailable_game_starts_no_character(tmp_path, monkeypatch):
    app, client = _hosted(tmp_path, monkeypatch, _unavailable_twin())
    cid = _stored_campaign(app, RuleSet(game=TWIN_ID))
    r = client.post(f"/campaigns/{cid}/characters/new", data={"csrf": _csrf(client)},
                    headers=SPA, follow_redirects=False)
    assert r.status_code == 404
    assert r.json()["data"]["message"] == CAMPAIGN_GAME_UNAVAILABLE
    assert client.get(f"/campaigns/{cid}").status_code == 200   # the campaign still opens


def test_wizard_refuses_a_campaign_draft_for_an_unavailable_game(tmp_path, monkeypatch):
    app, client = _hosted(tmp_path, monkeypatch)
    cid = _stored_campaign(app, RuleSet(game=TWIN_ID))
    start = client.post(f"/campaigns/{cid}/characters/new", data={"csrf": _csrf(client)},
                        follow_redirects=False)
    assert start.status_code == 303, start.text
    # The site stops offering the twin between the two requests.
    games = app.state.games
    app.state.games = Games.from_packs({"ose": games.get("ose"), TWIN_ID: games.get(TWIN_ID)},
                                       available=["ose"])
    drafts = tmp_path / "users" / REFEREE / "drafts"
    before = set(drafts.glob("*.json"))
    r = client.get(start.headers["location"], follow_redirects=False)
    assert r.status_code == 404
    assert r.json()["detail"] == CAMPAIGN_GAME_UNAVAILABLE
    assert set(drafts.glob("*.json")) == before


def test_campaign_of_an_unloaded_game_is_refused(tmp_path, monkeypatch):
    app, client = _hosted(tmp_path, monkeypatch, _ose_only())
    cid = _stored_campaign(app, RuleSet(game=TWIN_ID))
    for path in (f"/campaigns/{cid}", f"/campaigns/{cid}/rules"):
        r = client.get(path, headers=SPA)
        assert r.status_code == 404, path
        assert r.json()["data"]["message"] == CAMPAIGN_GAME_UNLOADED
    csrf = _csrf(client)
    rules = _stored(app, cid)[1]
    for path in (f"/campaigns/{cid}/rules", f"/campaigns/{cid}/awards/allocate"):
        r = client.post(path, data={"csrf": csrf, "ruleset_form": "1", "rules_revision": "1"},
                        headers=SPA, follow_redirects=False)
        assert r.status_code == 404, path
        assert r.json()["data"]["message"] == CAMPAIGN_GAME_UNLOADED
    assert _stored(app, cid)[1] == rules   # the rules save wrote nothing


def test_members_can_leave_a_campaign_of_an_unloaded_game(tmp_path, monkeypatch):
    """Leaving, withdrawing a character, removing a member and archiving need
    no game data: they still work (with the same checks) once the campaign's
    pack is gone, while its pages stay 404s."""
    app, referee = _hosted(tmp_path, monkeypatch)
    player = dev_client(app, monkeypatch, "Player")
    cid = _stored_campaign(app, _twin_rules())
    _, aid = _campaign_character(app, cid)
    service = CampaignService(app.state.database)
    for uid, name in (("dev-player", "Player"), ("dev-player2", "Player2")):
        request_join_as(service, service.invite(cid, REFEREE)["token"], uid, name)
    for join in service.detail(cid, REFEREE)["join_requests"]:
        service.review_join(cid, REFEREE, join["id"], True)
    member_id = next(m["id"] for m in service.detail(cid, REFEREE)["members"]
                     if m["name"] == "Player2")
    ref_csrf, player_csrf = _csrf(referee), _csrf(player)
    app.state.games = _ose_only()   # the twin's pack is gone

    assert referee.get(f"/campaigns/{cid}", headers=SPA).status_code == 404
    # The same checks as ever: the player can't withdraw the GM's character.
    r = player.post(f"/campaigns/{cid}/characters/{aid}/withdraw",
                    data={"csrf": player_csrf, "confirm_exit": "yes"}, headers=SPA)
    assert r.status_code == 403
    assert r.json()["data"]["message"] == "Only the character owner or GM can remove this assignment."
    r = referee.post(f"/campaigns/{cid}/characters/{aid}/withdraw",
                     data={"csrf": ref_csrf, "confirm_exit": "yes"}, follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (303, f"/campaigns/{cid}")
    r = player.post(f"/campaigns/{cid}/leave", data={"csrf": player_csrf, "confirm_exit": "yes"},
                    follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (303, "/campaigns")
    r = referee.post(f"/campaigns/{cid}/members/{member_id}/remove", data={"csrf": ref_csrf},
                     follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (303, f"/campaigns/{cid}")
    r = referee.post(f"/campaigns/{cid}/archive", data={"csrf": ref_csrf}, follow_redirects=False)
    # Back to the list: the campaign's own page is a 404 here (4c audit 4c-4.1).
    assert (r.status_code, r.headers["location"]) == (303, "/campaigns")

    detail = service.detail(cid, REFEREE)
    assert detail["campaign"]["status"] == "archived"
    assert [m["name"] for m in detail["members"]] == ["Referee"]
    with app.state.database.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM assignments").fetchone()[0] == 0
    assert referee.get(f"/campaigns/{cid}", headers=SPA).status_code == 404


def test_campaign_pages_check_membership_once_per_request(tmp_path, monkeypatch):
    """However many helpers a page calls, it builds one campaign service and
    checks membership (and looks the campaign's game up) once."""
    app, client = _hosted(tmp_path, monkeypatch)
    cid = _stored_campaign(app, _twin_rules())
    _campaign_character(app, cid)
    counts = {}
    real_init, real_game_of = CampaignService.__init__, CampaignService.game_of

    def counting_init(self, *args, **kwargs):
        counts["services"] += 1
        real_init(self, *args, **kwargs)

    def counting_game_of(self, *args, **kwargs):
        counts["membership"] += 1
        return real_game_of(self, *args, **kwargs)

    monkeypatch.setattr(CampaignService, "__init__", counting_init)
    monkeypatch.setattr(CampaignService, "game_of", counting_game_of)
    for path in (f"/campaigns/{cid}", f"/campaigns/{cid}/rules", f"/campaigns/{cid}/awards/new"):
        counts.update(services=0, membership=0)
        r = client.get(path, headers=SPA)
        assert r.status_code == 200, (path, r.text)
        assert counts == {"services": 1, "membership": 1}, path


# ── campaign pages read their campaign's game ──────────────────────────────

def test_twin_campaign_rules_page_is_the_twins(tmp_path, monkeypatch):
    app, client = _hosted(tmp_path, monkeypatch)
    cid = _stored_campaign(app, RuleSet(game=TWIN_ID))
    calls = spy(app.state.games)
    r = client.get(f"/campaigns/{cid}/rules", headers=SPA)
    assert r.status_code == 200, r.text
    payload = r.json()
    assert payload["game"]["id"] == TWIN_ID
    assert payload["game"]["terms"]["race"] == "Kindred"
    assert set(calls) == {TWIN_ID}


def test_twin_campaign_awards_and_xp_use_its_game(tmp_path, monkeypatch):
    app, client = _hosted(tmp_path, monkeypatch)
    cid = _stored_campaign(app, _twin_rules())
    _, aid = _campaign_character(app, cid)
    csrf = _csrf(client)
    calls = spy(app.state.games)
    roster = client.get(f"/campaigns/{cid}", headers=SPA)
    allocate = client.post(f"/campaigns/{cid}/awards/allocate",
                           data={"csrf": csrf, "recipient": aid}, headers=SPA)
    monsters = client.get(f"/campaigns/{cid}/xp/monsters", headers=SPA)
    for response in (roster, allocate, monsters):
        assert response.status_code == 200, response.text
        assert response.json()["game"]["id"] == TWIN_ID
    assert allocate.json()["data"]["denoms"] == TWIN_DENOMS
    assert set(calls) == {TWIN_ID}


def test_campaign_coin_forms_parse_the_campaigns_coins(tmp_path, monkeypatch):
    """The twin has no electrum: a posted ``coin_ep`` is not one of its coins."""
    app, client = _hosted(tmp_path, monkeypatch)
    cid = _stored_campaign(app, _twin_rules())
    _, aid = _campaign_character(app, cid)
    csrf = _csrf(client)
    coins = {"coin_gp": "3", "coin_ep": "7"}
    r = client.post(f"/campaigns/{cid}/packages",
                    data={"csrf": csrf, "name": "Hoard", **coins}, follow_redirects=False)
    assert r.status_code == 303, r.text
    with app.state.database.connect() as conn:
        stored = json.loads(conn.execute("SELECT coins FROM treasure_packages").fetchone()["coins"])
    assert stored == {"gp": 3}
    r = client.post(f"/campaigns/{cid}/awards/preview",
                    data={"csrf": csrf, "recipient": aid, "xp_amount": "0", **coins},
                    follow_redirects=False)
    assert r.status_code == 303, r.text
    with app.state.database.connect() as conn:
        payload = json.loads(conn.execute("SELECT payload FROM award_previews").fetchone()["payload"])
    assert payload["recipients"][0]["allocation"]["coins"] == {"pp": 0, "gp": 3, "sp": 0, "cp": 0}


def test_receipt_shows_its_campaigns_game(tmp_path, monkeypatch):
    app, client = _hosted(tmp_path, monkeypatch)
    cid = _stored_campaign(app, _twin_rules())
    character_id, aid = _campaign_character(app, cid)
    owner = HostedCharacters(app.state.database, REFEREE)
    r = client.post(f"/campaigns/{cid}/characters/{aid}/hp", data={
        "csrf": _csrf(client), "action": "damage", "amount": "1",
        "revision": owner.revision(character_id), "operation_id": uuid.uuid4().hex},
        follow_redirects=False)
    assert r.status_code == 303, r.text
    calls = spy(app.state.games)
    receipt = client.get(r.headers["location"], headers=SPA)
    assert receipt.status_code == 200, receipt.text
    assert receipt.json()["game"]["id"] == TWIN_ID
    assert receipt.json()["data"]["denoms"] == TWIN_DENOMS
    assert set(calls) == {TWIN_ID}


# ── pins win at every entry point (spec §4, §10.4) ─────────────────────────
# Each leg starts from ``descending_thac0`` (stored, posted or the RuleSet
# default) on a twin that pins ``ac_system: ascending``, and returns what the
# entry point produced.

def _leg_draft_snapshot(tmp_path, monkeypatch):
    client = twin_client(tmp_path, games=twin_games(PINNED))
    path = tmp_path / "settings.json"
    stored = RuleSet(game=TWIN_ID, ac_system="descending_thac0")
    save_user_settings(path, UserSettings(presets=[UserPreset(id="mine", name="Mine", ruleset=stored)],
                                          default_presets={TWIN_ID: "mine"}))
    assert json.loads(path.read_text())["presets"][0]["ruleset"]["ac_system"] == "descending_thac0"
    r = client.get(f"/wizard/new?game={TWIN_ID}", follow_redirects=False)
    assert r.status_code == 303, r.text
    draft = load_draft(r.headers["location"].strip("/").split("/")[1], tmp_path / "drafts")
    assert draft["preset_id"] == "mine"
    return [draft["ruleset"]["ac_system"]]


def _leg_preset_save(tmp_path, monkeypatch):
    client = twin_client(tmp_path, games=twin_games(PINNED))
    path = tmp_path / "settings.json"
    form = {"name": "Mine", "ac_system": "descending_thac0"}
    r = client.post(f"/settings/presets?game={TWIN_ID}", data=form, follow_redirects=False)
    assert r.status_code == 303, r.text
    created = json.loads(path.read_text())["presets"][0]
    r = client.post(f"/settings/presets/{created['id']}", data=form, follow_redirects=False)
    assert r.status_code == 303, r.text
    edited = json.loads(path.read_text())["presets"][0]
    return [created["ruleset"]["ac_system"], edited["ruleset"]["ac_system"]]


def _leg_form_parse(tmp_path, monkeypatch):
    data = twin_games(PINNED).get(TWIN_ID)
    return [parse_ruleset_from_form(FormData([("ac_system", "descending_thac0")]), data).ac_system]


def _leg_campaign_create(tmp_path, monkeypatch):
    app, client = _hosted(tmp_path, monkeypatch, twin_games(PINNED))
    service = CampaignService(app.state.database, app.state.games)
    assert RuleSet().ac_system == "descending_thac0"
    bare = service.create(REFEREE, "Bare", ruleset=None, game=TWIN_ID)["id"]
    posted = service.create(REFEREE, "Posted", RuleSet(game=TWIN_ID, ac_system="descending_thac0"))["id"]
    # The route: with no rule form the GM's stored (unpinned) twin default
    # supplies the rules; with the form, the posted rules.
    settings = tmp_path / "users" / REFEREE / "settings.json"
    save_user_settings(settings, UserSettings(
        presets=[UserPreset(id="mine", name="Mine",
                            ruleset=RuleSet(game=TWIN_ID, ac_system="descending_thac0"))],
        default_presets={TWIN_ID: "mine"}))
    csrf = _csrf(client)
    by_default = _location_id(client.post(f"/campaigns?game={TWIN_ID}",
                                          data={"csrf": csrf, "name": "Default"},
                                          follow_redirects=False))
    by_form = _location_id(client.post(f"/campaigns?game={TWIN_ID}", data={
        "csrf": csrf, "name": "Form", "ruleset_form": "1", "ac_system": "descending_thac0"},
        follow_redirects=False))
    stored = [_stored(app, cid) for cid in (bare, posted, by_default, by_form)]
    assert {game for game, _ in stored} == {TWIN_ID}
    return [rules.ac_system for _, rules in stored]


def _leg_campaign_update(tmp_path, monkeypatch):
    app, client = _hosted(tmp_path, monkeypatch, twin_games(PINNED))
    unpinned = RuleSet(game=TWIN_ID, ac_system="descending_thac0")
    direct, routed = _stored_campaign(app, unpinned), _stored_campaign(app, unpinned)
    assert _stored(app, direct)[1].ac_system == "descending_thac0"
    CampaignService(app.state.database, app.state.games).update_rules(direct, REFEREE, unpinned)
    r = client.post(f"/campaigns/{routed}/rules", data={
        "csrf": _csrf(client), "rules_revision": "1", "ac_system": "descending_thac0"},
        follow_redirects=False)
    assert r.status_code == 303, r.text
    return [_stored(app, cid)[1].ac_system for cid in (direct, routed)]


def _leg_character_load(tmp_path, monkeypatch):
    client = twin_client(tmp_path, games=twin_games(PINNED))
    characters = tmp_path / "characters"
    assert load_character(client.twin_id, characters).ruleset.ac_system == "descending_thac0"
    request = Request({"type": "http", "method": "GET", "path": "/", "headers": [],
                       "app": client.app, "state": {"characters_dir": characters}})
    spec, _ = spec_and_game(request, client.twin_id)
    return [spec.ruleset.ac_system]


def _leg_campaign_sheet(tmp_path, monkeypatch):
    app, client = _hosted(tmp_path, monkeypatch, twin_games(PINNED))
    cid = _stored_campaign(app, _twin_rules())
    character_id, aid = _campaign_character(app, cid)
    stored = load_character(character_id, HostedCharacters(app.state.database, REFEREE))
    assert stored.ruleset.ac_system == "descending_thac0"
    r = client.get(f"/campaigns/{cid}/characters/{aid}", headers=SPA)
    assert r.status_code == 200, r.text
    sheet_html = r.json()["data"]["sheet_html"]
    # sheet_print.html prints Attack Bonus only for ascending AC, else THAC0.
    ascending = "<span>Attack Bonus</span>" in sheet_html and "<span>THAC0</span>" not in sheet_html
    return ["ascending" if ascending else "descending_thac0"]


ENTRY_POINTS = {
    "draft snapshot": _leg_draft_snapshot,
    "preset save": _leg_preset_save,
    "form parse": _leg_form_parse,
    "campaign create": _leg_campaign_create,
    "campaign rules update": _leg_campaign_update,
    "character load": _leg_character_load,
    "campaign sheet": _leg_campaign_sheet,
}


@pytest.mark.parametrize("entry_point", ENTRY_POINTS)
def test_pins_apply_at_every_entry_point(entry_point, tmp_path, monkeypatch):
    """Spec §4: a game's pins win at every entry point (listed in
    ``ENTRY_POINTS``), so each yields the pinned ``ascending``.

    Parked for Phase 2: the write-back internals of ``AwardsService``,
    ``XpService`` and ``PartyStashService`` read ``characters.spec`` and store
    it again unpinned. Pinning on a write path changes stored data, a decision
    that belongs with Phase 2's real Dolmenwood pins.
    """
    results = ENTRY_POINTS[entry_point](tmp_path, monkeypatch)
    assert results and set(results) == {"ascending"}, results


# ── the hosted save guard meets pinned and stored rules ────────────────────

def _stamp(client, character_id):
    """The revision and identity a character form posts back."""
    version = client.get(f"/character/{character_id}", headers=SPA).json()["versions"][character_id]
    return {"revision": version["revision"], "character_identity": version["identity"]}


def _tamper(monkeypatch, **rules):
    """Make the character routes hand storage a spec whose rules differ by
    ``rules`` from the pinned ones (a player changing rules the GM owns)."""
    from aose.web import routes
    real = routes.pinned_spec

    def tampered(spec, data):
        pinned = real(spec, data)
        return pinned.model_copy(update={"ruleset": pinned.ruleset.model_copy(update=rules)})

    monkeypatch.setattr(routes, "pinned_spec", tampered)


def test_campaign_character_saves_after_a_pin_is_added(tmp_path, monkeypatch):
    """The campaign and its character were stored before the twin pinned
    ``ac_system: ascending``. Routes hand storage the pinned spec; the guard
    compares it with the stored rules pinned the same way, so the owner's
    writes still save."""
    app, client = _hosted(tmp_path, monkeypatch, twin_games(PINNED))
    cid = _stored_campaign(app, _twin_rules())
    character_id, _ = _campaign_character(app, cid)
    owner = HostedCharacters(app.state.database, REFEREE)
    assert load_character(character_id, owner).ruleset.ac_system == "descending_thac0"

    r = client.post(f"/character/{character_id}/hp/set",
                    data={"value": "3", **_stamp(client, character_id)}, follow_redirects=False)
    assert r.status_code == 303, r.text
    r = client.post(f"/character/{character_id}/name",
                    data={"name": "Thorin the Pinned", **_stamp(client, character_id)},
                    follow_redirects=False)
    assert r.status_code == 303, r.text
    saved = load_character(character_id, owner)
    assert saved.name == "Thorin the Pinned"
    assert current_hp(saved, app.state.games.get(TWIN_ID)) == 3


@pytest.mark.parametrize("rules", [{"subduing": True}, {"ac_system": "descending_matrix"}],
                         ids=["unpinned rule", "pinned rule"])
def test_the_guard_still_refuses_a_rules_change(rules, tmp_path, monkeypatch):
    """Changing a rule, pinned or not, is still the GM's call: 409, nothing saved."""
    app, client = _hosted(tmp_path, monkeypatch, twin_games(PINNED))
    cid = _stored_campaign(app, _twin_rules())
    character_id, _ = _campaign_character(app, cid)
    owner = HostedCharacters(app.state.database, REFEREE)
    stamp = _stamp(client, character_id)
    before = load_character(character_id, owner)
    _tamper(monkeypatch, **rules)
    r = client.post(f"/character/{character_id}/name",
                    data={"name": "Thorin the Rogue", **stamp}, follow_redirects=False)
    assert r.status_code == 409, r.text
    assert "controlled by the GM" in r.text
    assert load_character(character_id, owner) == before


# ── app.state.game_data is gone ────────────────────────────────────────────

_GONE = re.compile(r"""state\.game_data|["']game_data["']|default_game_data""")


def test_no_app_state_game_data_left():
    """No route reaches one app-wide game's data: every reader resolves its
    subject's game (``aose.web.game_context``)."""
    hits = [f"{path.relative_to(PROJECT_ROOT).as_posix()}:{number}: {line.strip()}"
            for path in sorted((PROJECT_ROOT / "aose").rglob("*.py"))
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if _GONE.search(line)]
    assert hits == []
