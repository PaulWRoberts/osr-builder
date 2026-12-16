# tests/test_ops_routes.py
from pathlib import Path

from fastapi.testclient import TestClient

from aose.web.app import create_app
from aose.web.auth.config import AuthConfig
from aose.web.auth.verify import FakeVerifier, VerifiedUser
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")


def _auth_client(tmp_path) -> TestClient:
    """A client for an auth-ON app — the deployed configuration."""
    (tmp_path / "whitelist.txt").write_text("alice@gmail.com", encoding="utf-8")
    cfg = AuthConfig(
        session_secret="test-session-secret",
        whitelist_path=tmp_path / "whitelist.txt",
        users_root=tmp_path / "users",
        firebase_project_id="demo", firebase_api_key="k",
        firebase_auth_domain="demo.firebaseapp.com",
        use_emulator=True, emulator_host="localhost:9099", cookie_secure=False,
    )
    tokens = {
        "tok-alice": VerifiedUser(
            uid="uid-alice", email="alice@gmail.com", email_verified=True
        )
    }
    app = create_app(
        data_dir=DATA_DIR,
        characters_dir=tmp_path / "characters",
        drafts_dir=tmp_path / "drafts",
        settings_path=tmp_path / "settings.json",
        auth_config=cfg,
        auth_verifier=FakeVerifier(tokens),
    )
    return TestClient(app)


def test_healthz_is_public_when_auth_on(tmp_path):
    resp = _auth_client(tmp_path).get("/healthz", follow_redirects=False)
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_robots_txt_is_public_when_auth_on(tmp_path):
    resp = _auth_client(tmp_path).get("/robots.txt", follow_redirects=False)
    assert resp.status_code == 200
    assert "User-agent: *" in resp.text
    assert "Disallow: /" in resp.text


def test_ordinary_page_is_still_gated(tmp_path):
    """Guard: making two paths public must not make everything public."""
    resp = _auth_client(tmp_path).get("/", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/login"


NOINDEX = "noindex, nofollow, noarchive, nosnippet"


def test_x_robots_tag_on_login_page(tmp_path):
    resp = _auth_client(tmp_path).get("/login")
    assert resp.headers["x-robots-tag"] == NOINDEX


def test_x_robots_tag_on_gated_redirect(tmp_path):
    """The header must survive the auth middleware's 303, not just 200s."""
    resp = _auth_client(tmp_path).get("/", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["x-robots-tag"] == NOINDEX


def test_x_robots_tag_on_robots_txt(tmp_path):
    resp = _auth_client(tmp_path).get("/robots.txt")
    assert resp.headers["x-robots-tag"] == NOINDEX


def test_browser_safety_headers_on_login_and_redirects(tmp_path):
    client = _auth_client(tmp_path)
    for resp in (client.get("/login"), client.get("/", follow_redirects=False),
                 client.get("/robots.txt")):
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert resp.headers["x-frame-options"] == "SAMEORIGIN"
        assert resp.headers["referrer-policy"] == "strict-origin-when-cross-origin"


def test_hsts_only_over_https_and_only_for_this_host(tmp_path):
    client = _auth_client(tmp_path)
    assert "strict-transport-security" not in client.get("/login").headers
    secure = TestClient(client.app, base_url="https://testserver")
    hsts = secure.get("/login").headers["strict-transport-security"]
    assert hsts == "max-age=31536000"
    assert "includesubdomains" not in hsts.lower()
