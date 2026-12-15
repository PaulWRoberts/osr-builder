"""The full-access list (aose.characters.access) and the two sites
(aose.web.sites): who may sign in, to which game packs, on which host."""
import asyncio

import pytest
from fastapi.testclient import TestClient

from aose import admin
from aose.characters import access
from aose.characters.database import HostedCharacters
from aose.characters.storage import list_character_ids, load_character
from aose.data.games import Games
from aose.paths import DATA_ROOT, PROJECT_ROOT
from aose.web.app import create_app
from aose.web.auth.config import AuthConfig
from aose.web.auth.verify import FakeVerifier, VerifiedUser
from aose.web.sites import SitesError, parse_sites, request_host, site_game
from tests.conftest import give_username

OSE_HOST = "ose.test"
DW_HOST = "dw.test"
SITES = {OSE_HOST: "ose", DW_HOST: "dolmenwood"}
SPA = {"X-AOSE-SPA": "1"}
USERS = {
    "tok-alice": VerifiedUser(uid="uid-alice", email="Alice@Gmail.com", email_verified=True),
    "tok-bob": VerifiedUser(uid="uid-bob", email="bob@example.org", email_verified=True),
    "tok-bob2": VerifiedUser(uid="uid-bob-2", email="bob@example.org", email_verified=True),
    "tok-owner": VerifiedUser(uid="uid-owner", email="owner@example.org", email_verified=True),
}


def _config(tmp_path, admins=()):
    return AuthConfig(
        session_secret="access-tests", whitelist_path=tmp_path / "whitelist.txt",
        users_root=tmp_path / "users", firebase_project_id="demo", firebase_api_key="k",
        firebase_auth_domain="demo.firebaseapp.com", use_emulator=True,
        emulator_host="localhost:9099", cookie_secure=False, admin_emails=frozenset(admins))


def _app(tmp_path, whitelist=("alice@gmail.com",), *, sites=None, admins=(), available=None):
    if whitelist is not None:
        (tmp_path / "whitelist.txt").write_text("\n".join(whitelist), encoding="utf-8")
    games = Games.load(DATA_ROOT, available=available or ["ose", "dolmenwood"])
    app = create_app(games=games, auth_config=_config(tmp_path, admins),
                     auth_verifier=FakeVerifier(USERS), examples_dir=PROJECT_ROOT / "examples",
                     sites=sites or {})
    for uid, name in (("uid-alice", "Alice"), ("uid-bob", "Bob"), ("uid-owner", "Owner")):
        give_username(app.state.database, uid, name)
    return app


def _client(app, host="testserver"):
    return TestClient(app, base_url=f"http://{host}", follow_redirects=False)


def _sign_in(app, token, host="testserver"):
    client = _client(app, host)
    response = client.post("/login/session", json={"idToken": token})
    return client, response


def _grant(app, email, packs=("*",)):
    with app.state.database.transaction() as conn:
        access.grant(conn, email, packs=packs, actor="test")


def _games_of(app, uid):
    owner = HostedCharacters(app.state.database, uid)
    return {load_character(c, owner).ruleset.game for c in list_character_ids(owner)}


# ── importing whitelist.txt ──────────────────────────────────────────────

def test_whitelist_is_imported_once_as_grants_for_the_offered_games(tmp_path):
    app = _app(tmp_path, ("  Alice@Gmail.com ", "# a comment", ""), available=["ose"])
    with app.state.database.connect() as conn:
        rows = access.list_grants(conn)
    assert [(r["email"], r["tier"], r["packs"]) for r in rows] == [("alice@gmail.com", "full", "ose")]
    # Editing the file no longer changes anything: it was imported once.
    (tmp_path / "whitelist.txt").write_text("bob@example.org", encoding="utf-8")
    assert access.import_whitelist(app.state.database, tmp_path / "whitelist.txt", ["ose"]) is None
    assert _sign_in(app, "tok-bob")[1].status_code == 403
    assert _sign_in(app, "tok-alice")[1].status_code == 200


def test_a_missing_whitelist_sets_no_marker(tmp_path):
    app = _app(tmp_path, whitelist=None)
    (tmp_path / "whitelist.txt").write_text("bob@example.org", encoding="utf-8")
    marker = access.import_whitelist(app.state.database, tmp_path / "whitelist.txt", ["ose"])
    assert marker is not None and marker["imported"] == 1


def test_a_wildcard_whitelist_grandfathers_known_users_only(tmp_path):
    (tmp_path / "whitelist.txt").write_text("*\n", encoding="utf-8")
    db_dir = tmp_path
    # A user who used the site before the import (hosted_users row).
    app = _app(tmp_path, whitelist=None)
    with app.state.database.transaction() as conn:
        conn.execute("DELETE FROM access_meta")
        conn.execute("INSERT OR IGNORE INTO hosted_users(uid) VALUES ('uid-bob')")
    marker = access.import_whitelist(app.state.database, db_dir / "whitelist.txt", ["ose"])
    assert marker["wildcard"] and marker["grandfather_uids"] == ["uid-bob"]
    client, signed = _sign_in(app, "tok-bob")
    assert signed.status_code == 200
    with app.state.database.connect() as conn:
        assert [r["packs"] for r in access.list_grants(conn)] == ["ose"]
    # Nobody else gets in through the old '*'.
    assert _sign_in(app, "tok-owner")[1].status_code == 403


# ── the per-request check ────────────────────────────────────────────────

def test_a_revoke_takes_effect_on_the_next_request(tmp_path):
    app = _app(tmp_path)
    client, signed = _sign_in(app, "tok-alice")
    assert signed.status_code == 200 and client.get("/").status_code == 200
    with app.state.database.transaction() as conn:
        access.revoke(conn, "alice@gmail.com", actor="test")
    response = client.get("/")
    assert response.status_code == 303 and response.headers["location"] == "/login"
    # The session was cleared, and a POST is refused the same way.
    assert client.post("/import", files={"file": ("x.json", "{}")}).status_code == 303


def test_admin_emails_get_in_with_an_empty_list(tmp_path):
    app = _app(tmp_path, whitelist=(), admins=("owner@example.org",))
    client, signed = _sign_in(app, "tok-owner", OSE_HOST)
    assert signed.status_code == 200
    assert client.get("/").status_code == 200


def test_a_recycled_email_is_refused_until_confirmed(tmp_path):
    app = _app(tmp_path, ("bob@example.org",))
    assert _sign_in(app, "tok-bob")[1].status_code == 200
    assert _sign_in(app, "tok-bob2")[1].status_code == 403
    with app.state.database.transaction() as conn:
        assert access.confirm(conn, "bob@example.org", actor="test")
    assert _sign_in(app, "tok-bob2")[1].status_code == 200


def test_a_session_without_an_email_is_signed_out(tmp_path):
    app = _app(tmp_path)
    client, _ = _sign_in(app, "tok-alice")
    with app.state.database.transaction() as conn:
        conn.execute("DELETE FROM sign_ins")
        access.revoke(conn, "alice@gmail.com", actor="test")
    assert client.get("/").headers["location"] == "/login"


def test_a_grant_without_a_pack_cannot_load_it_even_when_it_is_loaded(tmp_path):
    """The rollback case: Dolmenwood loaded but not offered, an OSE-only user
    opening a shared Dolmenwood sheet gets a 404, not the sheet."""
    from aose.characters import shares
    app = _app(tmp_path, ("alice@gmail.com", "bob@example.org"), available=["ose"])
    _grant(app, "alice@gmail.com")             # Alice: every pack
    _sign_in(app, "tok-alice")
    owner = HostedCharacters(app.state.database, "uid-alice", app.state.games)
    ysolde = load_character("ysolde_fennick", PROJECT_ROOT / "examples")
    from aose.characters.storage import new_character_id, save_character
    cid = new_character_id()
    save_character(cid, ysolde, owner)
    shares.set_shared(app.state.database, "uid-alice", cid, True)
    bob, _ = _sign_in(app, "tok-bob")          # Bob: OSE only (the import)
    response = bob.get(f"/character/{cid}")
    assert response.status_code == 404
    assert "Ysolde" not in response.text


# ── two sites ────────────────────────────────────────────────────────────

def test_parse_sites_validates_and_matches_hosts():
    games = Games.load(DATA_ROOT)
    sites = parse_sites("A.test=ose, *.dw.localhost=dolmenwood, *.localhost=ose", games)
    assert sites == {"a.test": "ose", "*.dw.localhost": "dolmenwood", "*.localhost": "ose"}
    assert site_game(sites, "x.dw.localhost") == "dolmenwood"
    assert site_game(sites, "x.localhost") == "ose"
    assert site_game(sites, "elsewhere.test") is None
    for bad in ("a.test", "a.test=nowhere", "a b=ose", "a.test=ose,a.test=ose"):
        with pytest.raises(SitesError):
            parse_sites(bad, games)
    assert request_host({"host": "Ose.Test:8443"}) == "ose.test"
    assert request_host({"host": "[::1]:8000"}) == "[::1]"


def test_an_unknown_host_gets_a_404_but_healthz_answers(tmp_path):
    app = _app(tmp_path, sites=SITES)
    client = _client(app, "elsewhere.test")
    assert client.get("/login").status_code == 404
    assert client.get("/healthz").status_code == 200
    assert client.get("/robots.txt").status_code == 200
    # X-Forwarded-Host is never trusted.
    assert client.get("/login", headers={"X-Forwarded-Host": OSE_HOST}).status_code == 404


def test_the_dolmenwood_host_forbids_a_user_without_a_dolmenwood_grant(tmp_path):
    app = _app(tmp_path, ("alice@gmail.com",), sites=SITES, available=["ose"])
    client, signed = _sign_in(app, "tok-alice", DW_HOST)
    assert signed.status_code == 200
    page = client.get("/")
    assert page.status_code == 403 and "No access" in page.text
    data = client.get("/", headers=SPA)
    assert data.status_code == 403 and "access" in data.json()["detail"]
    # Signing in there seeded nothing of Dolmenwood's.
    assert "dolmenwood" not in _games_of(app, "uid-alice")
    # The same user on the OSE host is fine, and sees only OSE.
    ose, _ = _sign_in(app, "tok-alice", OSE_HOST)
    assert ose.get("/").status_code == 200
    assert _games_of(app, "uid-alice") == {"ose"}


def test_a_full_grant_reaches_both_sites_and_is_redirected_between_them(tmp_path):
    app = _app(tmp_path, ("alice@gmail.com",), sites=SITES)
    _grant(app, "alice@gmail.com")
    dw, _ = _sign_in(app, "tok-alice", DW_HOST)
    assert dw.get("/").status_code == 200
    ose, _ = _sign_in(app, "tok-alice", OSE_HOST)
    index = ose.get("/", headers=SPA).json()
    names = {c["name"] for c in index["data"]["characters"]}
    assert "Ysolde Fennick" not in names         # each site lists its own game
    owner = HostedCharacters(app.state.database, "uid-alice")
    ysolde = next(c for c in list_character_ids(owner)
                  if load_character(c, owner).ruleset.game == "dolmenwood")
    moved = ose.get(f"/character/{ysolde}")
    assert moved.status_code == 303
    assert moved.headers["location"] == f"https://{DW_HOST}/character/{ysolde}"


def test_sign_in_needs_sites_or_games_when_configured_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("AOSE_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("AOSE_AUTH", "1")
    monkeypatch.setenv("AOSE_SESSION_SECRET", "s")
    with pytest.raises(ValueError, match="AOSE_SITES"):
        create_app(games_root=DATA_ROOT, seed_from_examples=False, auth_verifier=object())
    monkeypatch.setenv("AOSE_SITES", "a.test=nowhere")
    with pytest.raises(SitesError):
        create_app(games_root=DATA_ROOT, seed_from_examples=False, auth_verifier=object())
    monkeypatch.setenv("AOSE_SITES", "a.test=ose")
    assert create_app(games_root=DATA_ROOT, seed_from_examples=False,
                      auth_verifier=object()).state.sites == {"a.test": "ose"}


# ── live events ──────────────────────────────────────────────────────────

def test_a_busy_event_stream_still_closes_after_a_revoke():
    from aose.web import live

    class FakeRequest:
        async def is_disconnected(self):
            return False

    hub = live.EventHub()
    allowed = {"ok": True}

    async def run():
        sub = hub.subscribe("u")
        frames = []
        stream = live.stream(FakeRequest(), sub, heartbeat=0.01,
                             still_allowed=lambda: allowed["ok"])
        async for frame in stream:
            frames.append(frame)
            sub.queue.put_nowait(live.event("busy"))
            if len(frames) == 3:
                allowed["ok"] = False
            await asyncio.sleep(0.02)
            if len(frames) > 50:
                break
        return frames

    frames = asyncio.run(run())
    assert 3 <= len(frames) < 10
    assert hub.listeners("u") == 0


# ── the admin script ─────────────────────────────────────────────────────

def test_admin_script_grants_lists_revokes_and_checks_health(tmp_path, monkeypatch, capsys):
    app = _app(tmp_path, ("alice@gmail.com",))
    monkeypatch.setenv("AOSE_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(admin, "database_path", lambda: app.state.database.path)
    assert admin.main(["access", "grant", "Bob@Example.org", "--packs", "*", "--note", "table"]) == 0
    assert admin.main(["access", "list"]) == 0
    listed = capsys.readouterr().out
    assert "bob@example.org: full *" in listed and "alice@gmail.com: full" in listed
    assert _sign_in(app, "tok-bob")[1].status_code == 200
    assert admin.main(["access", "revoke", "alice@gmail.com"]) == 0
    assert "alice" not in (tmp_path / "whitelist.txt").read_text(encoding="utf-8")
    assert _sign_in(app, "tok-alice")[1].status_code == 403
    assert admin.main(["health", "--deep"]) == 0
    assert "sampled characters load" in capsys.readouterr().out
    with app.state.database.connect() as conn:
        actions = [r["action"] for r in conn.execute("SELECT action FROM access_log ORDER BY id")]
    assert actions[-2:] == ["grant", "revoke"]


def test_dev_users_get_every_pack(tmp_path):
    from aose.web.auth.dev_login import dev_email, ensure_dev_user
    app = _app(tmp_path, whitelist=())
    uid = ensure_dev_user(app.state.database, tmp_path / "users", PROJECT_ROOT / "examples",
                          "Tester", app.state.games)
    found = access.resolve_access(app.state.database, dev_email(uid), uid)
    assert found is not None and found.covers("dolmenwood")


def test_an_uninvited_sign_in_is_refused_with_a_message_on_the_page(tmp_path):
    app = _app(tmp_path, whitelist=("alice@gmail.com",))
    client, response = _sign_in(app, "tok-bob")
    assert response.status_code == 403
    assert response.json() == {"error": "not invited"}
    assert "session" not in client.cookies
    page = client.get("/login").text
    assert 'id="auth-error" class="auth-error" role="alert"' in page
    assert "hasn't been invited yet" in page
    assert "auth/unauthorized-domain" in page
