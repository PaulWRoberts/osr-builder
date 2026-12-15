"""Dolmenwood foe XP in a real browser (4c Task 3, Ruling A87): the referee
types each foe's XP, townsfolk retainers aren't offered a share (DPB p25),
and the confirmed award lands on the character.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import threading
import time

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")
expect = playwright_sync.expect

from tests.conftest import give_username  # noqa: E402
from tests.test_browser_party_stash import ROOT, _free_port, _signed_in  # noqa: E402,F401
from tests.test_dolmenwood_awards import _wood  # noqa: E402


@pytest.fixture
def live_both(tmp_path):
    """A live auth-on app offering every game pack."""
    import uvicorn

    from aose.web.app import create_app
    from aose.web.auth.config import AuthConfig
    from aose.web.auth.verify import FakeVerifier, VerifiedUser

    whitelist = tmp_path / "whitelist.txt"
    whitelist.write_text("bob@example.org\neve@example.org", encoding="utf-8")
    cfg = AuthConfig(session_secret="dw-xp-browser", whitelist_path=whitelist,
                     users_root=tmp_path / "users", firebase_project_id="demo",
                     firebase_api_key="k", firebase_auth_domain="demo.firebaseapp.com",
                     use_emulator=True, emulator_host="localhost:9099", cookie_secure=False)
    tokens = {name: VerifiedUser(uid=f"uid-{name}", email=f"{name}@example.org", email_verified=True)
              for name in ("bob", "eve")}
    app = create_app(auth_config=cfg, auth_verifier=FakeVerifier(tokens), examples_dir=ROOT / "examples")
    for name in tokens:
        give_username(app.state.database, f"uid-{name}", name.capitalize())
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    yield app, f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


def test_referee_types_foe_xp_and_townsfolk_take_no_share(live_both, browser):
    app, url = live_both
    w = _wood((app, {"bob": None, "eve": None}))
    aid = w.aids[0]
    hireling = w.adventurer(aid, "Hireling")
    w.townsfolk(aid, "Hob")
    page = _signed_in(browser, url, "bob").new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    with app.state.database.transaction() as conn:   # paid at once, not held for town
        conn.execute("UPDATE campaigns SET monster_xp_timing='immediate' WHERE id=?", (w.cid,))
    page.goto(f"{url}/campaigns/{w.cid}/xp/monsters")
    expect(page.get_by_role("checkbox", name="Hireling")).to_be_visible()
    expect(page.get_by_role("checkbox", name="Hob")).to_have_count(0)
    page.check(f"input[name=participant][value='a:{aid}']")
    page.get_by_role("checkbox", name="Hireling").check()
    page.get_by_label("Foe 1 name").fill("Bog troll")
    page.get_by_label("Foe 1 XP each").fill("300")
    page.get_by_label("Foe 1 number").fill("2")
    page.get_by_role("button", name="Add foe").click()
    page.get_by_label("Foe 2 name").fill("Wisp")
    page.get_by_label("Foe 2 XP each").fill("40")
    expect(page.locator("[data-monster-total]")).to_contain_text("640 XP")
    expect(page.locator("[data-monster-total]")).to_contain_text("320 each for 2 characters")
    page.get_by_role("button", name="Preview award").click()
    page.wait_for_selector("h1:has-text('Preview award')")
    assert "Bog troll" in page.text_content("main")
    page.get_by_role("button", name="Confirm award").click()
    page.wait_for_selector("h1:has-text('Award receipt')")

    spec = w.spec(aid)
    assert spec.classes[0].xp == 320                 # breggle fighter: no XP modifier
    hired = {r.id: r for r in spec.retainers}
    assert hired[hireling].spec.classes[0].xp == 160  # a retainer's XP is halved (DPB p25)
    assert [r.spec.monster.xp for r in spec.retainers if r.spec.monster] == [0]
    assert errors == []
