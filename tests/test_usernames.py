"""Site-wide hosted usernames: storage, the /welcome gate, and campaign names."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters.database import Database
from aose.web.app import create_app
from aose.web.auth.config import AuthConfig
from aose.web.auth.usernames import UsernameError, claim_username, username_for
from aose.web.auth.verify import FakeVerifier, VerifiedUser
from tests.conftest import give_username
from aose.paths import game_dir

ROOT = Path(__file__).resolve().parents[1]


def _make(tmp_path):
    whitelist = tmp_path / "whitelist.txt"
    whitelist.write_text("alice@example.org\nbob@example.org", encoding="utf-8")
    cfg = AuthConfig(session_secret="username-tests", whitelist_path=whitelist,
                     users_root=tmp_path / "users", firebase_project_id="demo",
                     firebase_api_key="k", firebase_auth_domain="demo.firebaseapp.com",
                     use_emulator=True, emulator_host="localhost:9099", cookie_secure=False)
    tokens = {name: VerifiedUser(uid=f"uid-{name}", email=f"{name}@example.org", email_verified=True)
              for name in ("alice", "bob")}
    app = create_app(data_dir=game_dir("ose"), auth_config=cfg,
                     auth_verifier=FakeVerifier(tokens), examples_dir=ROOT / "examples")
    clients = {}
    for name in tokens:
        client = TestClient(app, follow_redirects=False)
        assert client.post("/login/session", json={"idToken": name}).status_code == 200
        clients[name] = client
    return app, clients


def _csrf(client, url="/campaigns"):
    response = client.get(url)
    assert response.status_code == 200, response.text
    return re.search(r'name="csrf" value="([^"]+)"', response.text).group(1)


def test_claim_and_read(tmp_path):
    db = Database(tmp_path / "db.sqlite3")
    assert username_for(db, "uid-a") is None
    assert claim_username(db, "uid-a", "  Alice ") == "Alice"
    assert username_for(db, "uid-a") == "Alice"


def test_username_case_insensitive_unique(tmp_path):
    db = Database(tmp_path / "db.sqlite3")
    claim_username(db, "uid-a", "Alice")
    with pytest.raises(UsernameError, match="That username is taken."):
        claim_username(db, "uid-b", "alice")
    assert username_for(db, "uid-b") is None


def test_username_immutable(tmp_path):
    db = Database(tmp_path / "db.sqlite3")
    claim_username(db, "uid-a", "Alice")
    with pytest.raises(UsernameError, match="Your username is already set."):
        claim_username(db, "uid-a", "Alicia")
    assert username_for(db, "uid-a") == "Alice"


@pytest.mark.parametrize("bad", ["ab", "a" * 25, "a b", "é", "", "abc!"])
def test_username_format(tmp_path, bad):
    db = Database(tmp_path / "db.sqlite3")
    with pytest.raises(UsernameError, match="Usernames are 3–24 letters, numbers, _ or -."):
        claim_username(db, "uid-a", bad)


def test_username_format_ok(tmp_path):
    db = Database(tmp_path / "db.sqlite3")
    assert claim_username(db, "uid-a", "A_b-9") == "A_b-9"
    assert claim_username(db, "uid-b", "a" * 24) == "a" * 24


def test_claim_rewrites_member_names(tmp_path):
    from aose.campaigns.repository import ensure_schema
    db = Database(tmp_path / "db.sqlite3")
    ensure_schema(db)
    with db.transaction() as conn:
        conn.execute("INSERT INTO campaigns(id,name,referee_uid,status) VALUES('c','Keep','uid-x','active')")
        conn.execute("INSERT INTO members(campaign_id,uid,display_name,id) VALUES('c','uid-a','Old','m1')")
        conn.execute("INSERT INTO members(campaign_id,uid,display_name,id) VALUES('c','uid-x','Ref','m2')")
        conn.execute("INSERT INTO join_requests(id,campaign_id,uid,display_name,status) "
                     "VALUES('r1','c','uid-a','Old','declined')")
    claim_username(db, "uid-a", "Alice")
    with db.connect() as conn:
        names = dict(conn.execute("SELECT uid, display_name FROM members").fetchall())
        request = conn.execute("SELECT display_name FROM join_requests").fetchone()[0]
    assert names == {"uid-a": "Alice", "uid-x": "Ref"}
    assert request == "Alice"


def test_claim_without_campaign_tables(tmp_path):
    db = Database(tmp_path / "db.sqlite3")
    assert claim_username(db, "uid-a", "Alice") == "Alice"


def test_gate_redirects_to_welcome(tmp_path):
    app, clients = _make(tmp_path)
    alice = clients["alice"]
    response = alice.get("/")
    assert response.status_code == 303 and response.headers["location"] == "/welcome"
    response = alice.get("/character/0123456789abcdef0123456789abcdef")
    assert response.status_code == 303
    assert response.headers["location"] == "/welcome?next=/character/0123456789abcdef0123456789abcdef"
    response = alice.get("/", headers={"X-AOSE-SPA": "1"})
    assert response.status_code == 200 and response.json()["redirect"] == "/welcome"
    response = alice.post("/campaigns", data={"name": "X"})
    assert response.status_code == 303 and response.headers["location"] == "/welcome"
    assert alice.get("/welcome").status_code == 200
    response = alice.get("/logout")
    assert response.headers["location"] == "/login"


def test_gate_keeps_invite_destination(tmp_path):
    app, clients = _make(tmp_path)
    response = clients["alice"].get("/campaigns/join/sometoken")
    assert response.status_code == 303
    assert response.headers["location"] == "/welcome?next=/campaigns/join/sometoken"
    page = clients["alice"].get(response.headers["location"])
    assert 'name="next" value="/campaigns/join/sometoken"' in page.text
    response = clients["alice"].post("/welcome", data={"username": "Alice",
                                                       "next": "/campaigns/join/sometoken"})
    assert response.status_code == 303
    assert response.headers["location"] == "/campaigns/join/sometoken"


@pytest.mark.parametrize("target", ["//evil.test/x", "https://evil.test/", "evil", "/\\evil.test"])
def test_welcome_ignores_offsite_next(tmp_path, target):
    app, clients = _make(tmp_path)
    response = clients["alice"].post("/welcome", data={"username": "Alice", "next": target})
    assert response.status_code == 303 and response.headers["location"] == "/"


def test_anonymous_shared_sheet_not_gated(tmp_path):
    app, _ = _make(tmp_path)
    anonymous = TestClient(app, follow_redirects=False)
    response = anonymous.get("/character/0123456789abcdef0123456789abcdef")
    assert response.headers.get("location") != "/welcome"


def test_welcome_page_renders_form(tmp_path):
    app, clients = _make(tmp_path)
    html = clients["alice"].get("/welcome").text
    assert "Choose your username" in html
    assert "It can&#39;t be changed later." in html or "It can't be changed later." in html
    assert 'name="username"' in html and 'maxlength="24"' in html
    assert "Save username" in html


def test_welcome_post_sets_and_redirects(tmp_path):
    app, clients = _make(tmp_path)
    alice = clients["alice"]
    response = alice.post("/welcome", data={"username": "Alice"})
    assert response.status_code == 303 and response.headers["location"] == "/"
    assert username_for(app.state.database, "uid-alice") == "Alice"
    assert alice.get("/").status_code == 200


def test_welcome_when_set_redirects_home(tmp_path):
    app, clients = _make(tmp_path)
    give_username(app.state.database, "uid-alice", "Alice")
    response = clients["alice"].get("/welcome")
    assert response.status_code == 303 and response.headers["location"] == "/"
    response = clients["alice"].post("/welcome", data={"username": "Other"})
    assert response.status_code == 303 and response.headers["location"] == "/"
    assert username_for(app.state.database, "uid-alice") == "Alice"


def test_welcome_taken_shows_error(tmp_path):
    app, clients = _make(tmp_path)
    give_username(app.state.database, "uid-bob", "Alice")
    response = clients["alice"].post("/welcome", data={"username": "ALICE"})
    assert response.status_code == 400
    assert "That username is taken." in response.text
    assert 'name="username"' in response.text and 'value="ALICE"' in response.text
    assert username_for(app.state.database, "uid-alice") is None


def test_campaign_create_uses_username(tmp_path):
    app, clients = _make(tmp_path)
    give_username(app.state.database, "uid-alice", "Alice")
    alice = clients["alice"]
    assert "Your name in this campaign" not in alice.get("/campaigns").text
    response = alice.post("/campaigns", data={"csrf": _csrf(alice), "name": "Keep"})
    assert response.status_code == 303, response.text
    with app.state.database.connect() as conn:
        assert conn.execute("SELECT display_name FROM members WHERE uid='uid-alice'").fetchone()[0] == "Alice"


def test_join_uses_username(tmp_path):
    app, clients = _make(tmp_path)
    give_username(app.state.database, "uid-alice", "Alice")
    give_username(app.state.database, "uid-bob", "Bob_9")
    alice, bob = clients["alice"], clients["bob"]
    campaign = alice.post("/campaigns", data={"csrf": _csrf(alice), "name": "Keep"}).headers["location"]
    response = alice.post(campaign + "/invitations", data={"csrf": _csrf(alice)})
    invitation = re.search(r'data-invitation-path="([^"]+)"', response.text).group(1)
    assert "Your name in this campaign" not in bob.get(invitation).text
    response = bob.post(invitation, data={"csrf": _csrf(bob, invitation)})
    assert response.status_code == 303, response.text
    with app.state.database.connect() as conn:
        assert conn.execute("SELECT display_name FROM join_requests WHERE uid='uid-bob'").fetchone()[0] == "Bob_9"


def test_campaign_service_requires_username(tmp_path):
    from aose.campaigns.service import CampaignError, CampaignService
    db = Database(tmp_path / "db.sqlite3")
    service = CampaignService(db)
    with pytest.raises(CampaignError) as excinfo:
        service.create("uid-a", "Keep")
    assert excinfo.value.status == 403 and str(excinfo.value) == "Choose a username first."


def test_no_gate_auth_off(tmp_path):
    app = create_app(data_dir=game_dir("ose"), characters_dir=tmp_path / "characters",
                     examples_dir=tmp_path / "empty", seed_from_examples=False)
    client = TestClient(app, follow_redirects=False)
    assert client.get("/").status_code == 200
    assert client.get("/welcome").status_code == 404


def test_racing_claim_for_same_uid_reports_already_set(tmp_path):
    """If the pre-insert check is stale (a racing double submit won), the
    uid-key clash is reported as already set, not as a taken name."""
    from contextlib import contextmanager

    from aose.web.auth.usernames import UsernameAlreadySet

    class StaleCheck:
        def __init__(self, conn):
            self.conn, self.first = conn, True

        def execute(self, sql, *args):
            if self.first and sql.startswith("SELECT 1 FROM usernames WHERE uid"):
                self.first = False
                return self.conn.execute("SELECT 1 WHERE 0")
            return self.conn.execute(sql, *args)

    class Racy(Database):
        @contextmanager
        def transaction(self):
            with super().transaction() as conn:
                yield StaleCheck(conn)

    db = Racy(tmp_path / "db.sqlite3")
    claim_username(Database(tmp_path / "db.sqlite3"), "uid-a", "Alice")
    with pytest.raises(UsernameAlreadySet):
        claim_username(db, "uid-a", "Alicia")


def test_plaque_shows_username_never_email(tmp_path):
    app, clients = _make(tmp_path)
    alice = clients["alice"]
    welcome = alice.get("/welcome").text
    assert "alice@example.org" not in welcome
    assert "Sign out</a>" in welcome and 'class="who"' not in welcome
    give_username(app.state.database, "uid-alice", "Alice")
    for html in (alice.get("/").text, alice.get("/login").text):
        assert "alice@example.org" not in html
        assert '<span class="who">(Alice)</span>' in html
    payload = alice.get("/", headers={"X-AOSE-SPA": "1"}).json()
    assert payload["session"]["username"] == "Alice"
    assert "alice@example.org" not in str(payload)


def test_welcome_pattern_keeps_escaped_hyphen(tmp_path):
    app, clients = _make(tmp_path)
    assert r'pattern="[A-Za-z0-9_\-]{3,24}"' in clients["alice"].get("/welcome").text
