"""The game picker and the settings switch, in a real browser (Chromium).

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import re
import threading
import time

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402
from tests.test_browser_party_stash import _free_port  # noqa: E402,F401
from tests.test_game_picker import _app  # noqa: E402


@pytest.fixture
def live_server(tmp_path):
    """OSE and Dolmenwood, local mode, on a real port."""
    import uvicorn

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(_app(tmp_path), host="127.0.0.1", port=port,
                                           log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


def test_new_character_asks_which_game_and_starts_dolmenwood(live_server, browser):
    page = browser.new_context().new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(live_server)
    page.get_by_role("button", name="New Character").click()
    page.get_by_role("link", name="Dolmenwood").click()
    expect(page).to_have_url(re.compile(r"/wizard/\w+/abilities"))
    expect(page.locator("[data-game-id]")).to_have_attribute("data-game-id", "dolmenwood")
    expect(page.locator("a.brass")).to_have_text("Dolmenwood Character Builder")
    assert not errors, errors


def test_new_character_starts_ose_from_the_menu(live_server, browser):
    page = browser.new_context().new_page()
    page.goto(live_server)
    page.get_by_role("button", name="New Character").click()
    page.get_by_role("link", name="Old-School Essentials").click()
    expect(page).to_have_url(re.compile(r"/wizard/\w+/"))
    expect(page.locator("[data-game-id]")).to_have_attribute("data-game-id", "ose")


def test_settings_switches_game(live_server, browser):
    page = browser.new_context().new_page()
    page.goto(f"{live_server}/settings")
    expect(page.locator("[data-game-id]")).to_have_attribute("data-game-id", "ose")
    page.get_by_role("link", name="Dolmenwood").click()
    expect(page.get_by_text("Dolmenwood (standard)")).to_be_visible()
    expect(page.locator("[data-game-id]")).to_have_attribute("data-game-id", "dolmenwood")
    expect(page.get_by_role("link", name="Dolmenwood", exact=True)).to_have_attribute("aria-current", "true")
