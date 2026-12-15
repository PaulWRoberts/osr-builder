"""The local-only /dev/login route and the dev campaign seed."""
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from aose.web.app import create_app
from aose.web.auth import dev_login
from aose.web.auth.config import AuthConfig
from tests.test_share_routes import DATA_DIR, PROJECT_ROOT, _make


def _dev_app(tmp_path):
    app, _ = _make(tmp_path)
    cfg = replace(app.state.auth_config, dev_login=True)
    app = create_app(data_dir=DATA_DIR, auth_config=cfg, examples_dir=PROJECT_ROOT / "examples")
    return app


@pytest.fixture
def loopback_testclient(monkeypatch):
    # Starlette's TestClient reports its client host as "testclient".
    monkeypatch.setattr(dev_login, "LOOPBACK_HOSTS", {"testclient"})


def test_route_absent_unless_enabled(tmp_path):
    _, client = _make(tmp_path)
    assert client.get("/dev/login?as=Referee", follow_redirects=False).status_code == 404


def test_signs_in_as_named_user_with_username(tmp_path, loopback_testclient):
    client = TestClient(_dev_app(tmp_path))
    response = client.get("/dev/login?as=Referee&next=/campaigns", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/campaigns"
    # Signed in with a username: no /login or /welcome detour.
    assert client.get("/campaigns", follow_redirects=False).status_code == 200


def test_switching_user_replaces_the_session(tmp_path, loopback_testclient):
    app = _dev_app(tmp_path)
    client = TestClient(app)
    client.get("/dev/login?as=Referee")
    client.get("/dev/login?as=Player")
    from aose.web.auth.usernames import username_for
    assert username_for(app.state.database, "dev-player") == "Player"


def test_refuses_non_loopback_clients(tmp_path):
    client = TestClient(_dev_app(tmp_path))  # host "testclient" is not loopback
    assert client.get("/dev/login?as=Referee", follow_redirects=False).status_code == 404


def test_rejects_bad_names_and_offsite_next(tmp_path, loopback_testclient):
    client = TestClient(_dev_app(tmp_path))
    assert client.get("/dev/login?as=x", follow_redirects=False).status_code == 400
    response = client.get("/dev/login?as=Referee&next=//evil.example", follow_redirects=False)
    assert response.headers["location"] == "/"


def test_env_refuses_dev_login_with_secure_cookies(tmp_path, monkeypatch):
    monkeypatch.setenv("AOSE_AUTH", "1")
    monkeypatch.setenv("AOSE_SESSION_SECRET", "s")
    monkeypatch.setenv("AOSE_DEV_LOGIN", "1")
    monkeypatch.delenv("AOSE_COOKIE_INSECURE", raising=False)
    with pytest.raises(ValueError, match="AOSE_COOKIE_INSECURE"):
        AuthConfig.from_env(tmp_path)
    monkeypatch.setenv("AOSE_COOKIE_INSECURE", "1")
    assert AuthConfig.from_env(tmp_path).dev_login is True


def test_dev_login_is_off_by_default_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv("AOSE_AUTH", "1")
    monkeypatch.setenv("AOSE_SESSION_SECRET", "s")
    monkeypatch.delenv("AOSE_DEV_LOGIN", raising=False)
    assert AuthConfig.from_env(tmp_path).dev_login is False


def test_seed_builds_a_campaign_each_role_can_open(tmp_path, loopback_testclient):
    app = _dev_app(tmp_path)
    seeded = dev_login.seed_dev_campaign(app.state.database, app.state.auth_config.users_root,
                                         PROJECT_ROOT / "examples", app.state.games)
    campaign = f"/campaigns/{seeded['campaign_id']}"

    referee = TestClient(app)
    referee.get("/dev/login?as=Referee")
    page = referee.get(campaign)
    assert page.status_code == 200
    assert "Dev Campaign" in page.text
    assert "Player2" in page.text  # the pending join request

    player = TestClient(app)
    player.get("/dev/login?as=Player")
    assert player.get(campaign).status_code == 200

    outsider = TestClient(app)
    outsider.get("/dev/login?as=Player2")
    assert outsider.get(campaign, follow_redirects=False).status_code in (403, 404)


def test_seed_uses_the_sites_default_game(tmp_path, loopback_testclient):
    """Phase 4c review M8: with ``AOSE_GAMES=dolmenwood`` the dev campaign
    is a Dolmenwood one, built from that game's first example (Ysolde)."""
    from aose.campaigns.service import CampaignService
    from aose.data.games import Games
    from aose.paths import DATA_ROOT
    app = _dev_app(tmp_path)
    games = Games.load(DATA_ROOT, available=["dolmenwood"])
    seeded = dev_login.seed_dev_campaign(app.state.database, app.state.auth_config.users_root,
                                         PROJECT_ROOT / "examples", games)
    service = CampaignService(app.state.database, games)
    assert service.game_of(seeded["campaign_id"], seeded["referee"]) == "dolmenwood"
    names = [a["name"] for a in service.detail(seeded["campaign_id"], seeded["referee"])["assignments"]]
    assert names == ["Ysolde Fennick"]


def test_seed_skips_the_campaign_when_the_default_game_has_no_example(tmp_path):
    """No example for the default game: the users are made, the campaign isn't."""
    import shutil
    from aose.data.games import Games
    from aose.paths import DATA_ROOT
    app = _dev_app(tmp_path)
    examples = tmp_path / "ose-examples"
    examples.mkdir()
    shutil.copy(PROJECT_ROOT / "examples" / "thorin.json", examples)
    games = Games.load(DATA_ROOT, available=["dolmenwood"])
    seeded = dev_login.seed_dev_campaign(app.state.database, app.state.auth_config.users_root,
                                         examples, games)
    assert seeded["campaign_id"] is None and seeded["referee"]
