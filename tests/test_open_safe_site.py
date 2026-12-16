"""Open sign-up to the safe view (AOSE_PUBLIC_OPEN), request limits
(aose/web/ratelimit.py) and per-account storage caps for the hosted site."""
from __future__ import annotations

import dataclasses

import pytest
from fastapi.testclient import TestClient

from aose.characters.storage import StorageLimitReached
from aose.data.games import Games
from aose.paths import DATA_ROOT, PROJECT_ROOT
from aose.web.app import create_app
from aose.web.auth.config import AuthConfig
from aose.web.auth.verify import FakeVerifier, VerifiedUser
from aose.web.ratelimit import RateLimiter
from tests.conftest import give_username
from tests.test_access import _config
from tests.test_public_tier import BOOK_TEXT, SPA, _acolyte, _sign_in, _store, _thorin

STRANGER = {"tok-sam": VerifiedUser(uid="uid-sam", email="sam@example.org", email_verified=True)}


def _open_app(tmp_path, *, public_open=True, limiter=None):
    (tmp_path / "whitelist.txt").write_text("", encoding="utf-8")
    config = dataclasses.replace(_config(tmp_path), public_tier=True, public_open=public_open)
    app = create_app(games=Games.load(DATA_ROOT, available=["ose", "dolmenwood"]),
                     auth_config=config, auth_verifier=FakeVerifier(STRANGER),
                     examples_dir=PROJECT_ROOT / "examples", sites={})
    app.state.rate_limiter = limiter
    give_username(app.state.database, "uid-sam", "Sam")
    return app


# --- open sign-up ---------------------------------------------------------

def test_anyone_signs_in_to_the_safe_view_when_the_site_is_open(tmp_path):
    app = _open_app(tmp_path)
    sam, signed = _sign_in(app, "tok-sam")
    assert signed.status_code == 200
    page = sam.get(f"/character/{_thorin(app, 'uid-sam')}", headers=SPA)
    assert page.status_code == 200
    assert "Detect Construction Tricks" in page.text and BOOK_TEXT not in page.text


def test_without_open_sign_up_a_stranger_is_still_refused(tmp_path):
    app = _open_app(tmp_path, public_open=False)
    _, signed = _sign_in(app, "tok-sam")
    assert signed.status_code == 403


def test_open_sign_up_needs_the_public_tier(monkeypatch, tmp_path):
    monkeypatch.setenv("AOSE_AUTH", "1")
    monkeypatch.setenv("AOSE_SESSION_SECRET", "x" * 32)
    monkeypatch.setenv("AOSE_PUBLIC_OPEN", "1")
    monkeypatch.delenv("AOSE_PUBLIC_TIER", raising=False)
    with pytest.raises(ValueError, match="AOSE_PUBLIC_TIER"):
        AuthConfig.from_env(tmp_path)
    monkeypatch.setenv("AOSE_PUBLIC_TIER", "1")
    assert AuthConfig.from_env(tmp_path).public_open


# --- request limits -------------------------------------------------------

class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_the_limiter_counts_a_sliding_window_and_says_how_long_to_wait():
    clock = Clock()
    limiter = RateLimiter({"write": [(3, 60.0), (5, 3600.0)]}, clock=clock)
    assert [limiter.hit("write", "a") for _ in range(3)] == [None, None, None]
    assert limiter.hit("write", "a") == pytest.approx(60.0)
    assert limiter.hit("write", "b") is None          # another client is unaffected
    clock.now = 30.0
    assert limiter.hit("write", "a") == pytest.approx(30.0)
    clock.now = 61.0                                   # the first three left the minute
    assert limiter.hit("write", "a") is None and limiter.hit("write", "a") is None
    # Five in the hour now: the hour window refuses until the first leaves it.
    assert limiter.hit("write", "a") == pytest.approx(3600.0 - 61.0)
    assert limiter.hit("read", "a") is None           # an unknown bucket has no limit


def test_too_many_sign_ins_from_one_address_get_a_429(tmp_path):
    app = _open_app(tmp_path, limiter=RateLimiter({"signin": [(2, 60.0)]}))
    assert [_sign_in(app, "tok-sam")[1].status_code for _ in range(2)] == [200, 200]
    _, refused = _sign_in(app, "tok-sam")
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) >= 1


def test_page_loads_and_posts_are_limited_per_client(tmp_path):
    app = _open_app(tmp_path, limiter=RateLimiter({"read": [(3, 60.0)], "write": [(1, 60.0)]}))
    sam, _ = _sign_in(app, "tok-sam")
    assert [sam.get("/", headers=SPA).status_code for _ in range(3)] == [200, 200, 200]
    assert sam.get("/", headers=SPA).status_code == 429
    assert sam.get("/static/favicon.svg").status_code == 200     # assets aren't counted
    assert sam.post("/logout").status_code != 429                 # the first post passes
    assert sam.post("/settings", data={}).status_code == 429


def test_an_oversized_post_is_refused(tmp_path):
    app = _open_app(tmp_path, limiter=RateLimiter({}))
    client = TestClient(app, follow_redirects=False)
    response = client.post("/login/session", content=b"x" * (2 * 1024 * 1024 + 1),
                           headers={"content-type": "application/json"})
    assert response.status_code == 413


# --- storage caps ---------------------------------------------------------

def test_an_account_cannot_keep_more_characters_than_the_cap(monkeypatch, tmp_path):
    app = _open_app(tmp_path)
    _sign_in(app, "tok-sam")   # seeds the examples
    from aose.characters.database import HostedCharacters
    from aose.characters.storage import list_character_ids
    held = len(list_character_ids(HostedCharacters(app.state.database, "uid-sam")))
    monkeypatch.setenv("AOSE_MAX_CHARACTERS", str(held))
    with pytest.raises(StorageLimitReached, match="Delete one"):
        _store(app, "uid-sam", _acolyte())
    monkeypatch.setenv("AOSE_MAX_CHARACTERS", str(held + 1))
    assert _store(app, "uid-sam", _acolyte())


def test_an_account_cannot_run_more_campaigns_than_the_cap(monkeypatch, tmp_path):
    from aose.campaigns.service import CampaignError, CampaignService
    app = _open_app(tmp_path)
    service = CampaignService(app.state.database, app.state.games)
    monkeypatch.setenv("AOSE_MAX_CAMPAIGNS", "1")
    service.create("uid-sam", "First")
    with pytest.raises(CampaignError) as refused:
        service.create("uid-sam", "Second")
    assert refused.value.status == 403


# --- the sign-in page's wording ---------------------------------------------

INVITE_ONLY = "invite-only"
OPEN_WORDING = "Sign in with any Google account"


def test_sign_in_page_says_anyone_can_join_when_sign_up_is_open(tmp_path):
    page = TestClient(_open_app(tmp_path)).get("/login").text
    assert OPEN_WORDING in page and INVITE_ONLY not in page


def test_sign_in_page_stays_invite_only_without_open_sign_up(tmp_path):
    page = TestClient(_open_app(tmp_path, public_open=False)).get("/login").text
    assert INVITE_ONLY in page and OPEN_WORDING not in page


def test_full_only_site_stays_invite_only_beside_an_open_public_site(tmp_path):
    """Open accounts are refused on a full-only host, so its page mustn't
    invite them."""
    (tmp_path / "whitelist.txt").write_text("", encoding="utf-8")
    config = dataclasses.replace(_config(tmp_path), public_tier=True, public_open=True)
    app = create_app(games=Games.load(DATA_ROOT, available=["ose", "dolmenwood"]),
                     auth_config=config, auth_verifier=FakeVerifier(STRANGER),
                     examples_dir=PROJECT_ROOT / "examples",
                     sites={"builder.test": "ose", "ose.test": "ose"},
                     public_sites={"builder.test"})
    full = TestClient(app, base_url="http://ose.test").get("/login").text
    public = TestClient(app, base_url="http://builder.test").get("/login").text
    assert INVITE_ONLY in full and OPEN_WORDING not in full
    assert OPEN_WORDING in public and INVITE_ONLY not in public
