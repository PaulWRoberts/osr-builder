"""Party stash in a real browser: pages keep up with other players.

In a campaign the tab holds a live event stream (``aose/web/live.py``,
``frontend/src/lib/live.svelte.js``): someone else's move toasts and the
sheet quietly re-reads.  Two fallbacks keep a page honest when an event was
missed (``frontend/src/lib/state.svelte.js``): a move refused because someone
got there first (409) re-reads the page, and a shared page re-reads when its
window regains focus after going stale.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import json
import socket
import threading
import time
from pathlib import Path

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")
expect = playwright_sync.expect

from tests.conftest import give_username  # noqa: E402
from tests.test_party_stash_routes import give, party  # noqa: E402
from aose.paths import game_dir

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def live(tmp_path):
    import uvicorn

    from aose.web.app import create_app
    from aose.web.auth.config import AuthConfig
    from aose.web.auth.verify import FakeVerifier, VerifiedUser

    whitelist = tmp_path / "whitelist.txt"
    whitelist.write_text("bob@example.org\neve@example.org", encoding="utf-8")
    cfg = AuthConfig(session_secret="party-stash-browser", whitelist_path=whitelist,
                     users_root=tmp_path / "users", firebase_project_id="demo",
                     firebase_api_key="k", firebase_auth_domain="demo.firebaseapp.com",
                     use_emulator=True, emulator_host="localhost:9099", cookie_secure=False)
    tokens = {name: VerifiedUser(uid=f"uid-{name}", email=f"{name}@example.org", email_verified=True)
              for name in ("bob", "eve")}
    app = create_app(data_dir=game_dir("ose"), auth_config=cfg, auth_verifier=FakeVerifier(tokens),
                     examples_dir=ROOT / "examples")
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


def _signed_in(browser, url, name):
    context = browser.new_context()
    response = context.request.post(f"{url}/login/session", data=json.dumps({"idToken": name}),
                                    headers={"Content-Type": "application/json"})
    assert response.ok, response.text()
    return context


def _server_move(app, uid, character_id, **kwargs):
    """Another player acting, straight through the service."""
    from aose.campaigns.party_stash import PartyStashService
    from aose.characters.database import HostedCharacters
    PartyStashService(app.state.database, app.state.games.get("ose")).move(
        HostedCharacters(app.state.database, uid, app.state.games), character_id, **kwargs)


PANE = "[data-pane-kind=party] .inv-pane-summary"


def test_stale_sheet_catches_up_after_a_refusal_and_on_focus(live, browser):
    from aose.models.storage import StorageLocation
    app, url = live
    bob_context, eve_context = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    _, ids = party(app)
    give(app, "uid-bob", ids["bob"], items=[{"instance_id": "torches", "catalog_id": "torch", "count": 3}],
         coins=[{"denom": "gp", "count": 40}])
    _server_move(app, "uid-bob", ids["bob"], deposit=True, category="item", ref_id="torches")

    page = eve_context.new_page()
    page.clock.install()
    page.goto(f"{url}/character/{ids['eve']}")
    page.wait_for_selector(PANE)
    assert page.text_content(PANE).startswith("1 item")

    # Bob takes the torches while Eve's page still shows them …
    _server_move(app, "uid-bob", ids["bob"], deposit=False, category="item", ref_id="torches",
                 dest=StorageLocation(kind="carried"))
    # … then Eve tries: refused, told why, and her page now shows the truth.
    page.evaluate("""() => {
        const select = document.querySelector('[id^="modal-item-party-"] select.move-dest');
        const carried = [...select.options].findIndex((o) => o.dataset.kind === 'carried');
        select.value = String(carried - 1);
        select.dispatchEvent(new Event('change', { bubbles: true }));
    }""")
    page.wait_for_selector("text=no longer in the party stash")
    page.wait_for_function(f"document.querySelector('{PANE}').textContent.startsWith('0 items')")

    # Bob deposits gold while Eve looks elsewhere; she comes back later.
    _server_move(app, "uid-bob", ids["bob"], deposit=True, category="coin", ref_id="gp", count=40,
                 src=StorageLocation(kind="carried"))
    assert page.text_content(PANE).startswith("0 items")
    page.clock.fast_forward(11_000)
    page.evaluate("() => window.dispatchEvent(new Event('focus'))")
    page.wait_for_function(f"document.querySelector('{PANE}').textContent.includes('40 gp')")
    bob_context.close()
    eve_context.close()


def _listening(app, uid, timeout=10.0):
    from aose.web.live import hub_of
    deadline = time.time() + timeout
    while hub_of(app).listeners(uid) < 1:
        assert time.time() < deadline, "the page never opened its event stream"
        time.sleep(0.05)


def test_live_event_toasts_and_refreshes_without_a_click(live, browser):
    from aose.models.storage import StorageLocation
    app, url = live
    bob_context, eve_context = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    _, ids = party(app)
    give(app, "uid-bob", ids["bob"], coins=[{"denom": "gp", "count": 40}])

    page = eve_context.new_page()
    page.goto(f"{url}/character/{ids['eve']}")
    page.wait_for_selector(PANE)
    assert page.text_content(PANE).startswith("0 items")
    _listening(app, "uid-eve")

    _server_move(app, "uid-bob", ids["bob"], deposit=True, category="coin", ref_id="gp", count=40,
                 src=StorageLocation(kind="carried"))
    toast = page.locator(".app-toast.event", has_text="put 40 gp in the party stash")
    toast.wait_for()
    page.wait_for_function(f"document.querySelector('{PANE}').textContent.includes('40 gp')")
    # the toast is still up once the pane has refreshed (it stays until
    # dismissed), and dismissing it removes it
    expect(toast).to_have_count(1)
    toast.locator("button.x").click()
    expect(page.locator(".app-toast.event")).to_have_count(0)
    bob_context.close()
    eve_context.close()
