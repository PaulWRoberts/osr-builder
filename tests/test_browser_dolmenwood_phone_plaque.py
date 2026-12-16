"""The plaque on a phone: the ☰ menu stays on screen and reaches Settings.

Dolmenwood's title ("Dolmenwood Character Builder") is the longest the plaque
carries; on an iPhone 16 Pro (402px) it used to push the ☰ menu past the right
edge of the screen, so Settings could not be reached.
"""
from __future__ import annotations

import threading
import time

import pytest

pytest.importorskip("playwright.sync_api")

from aose.data.games import Games  # noqa: E402
from aose.paths import DATA_ROOT  # noqa: E402
from aose.web.app import create_app  # noqa: E402
from tests.test_browser_party_stash import _free_port  # noqa: E402

ON_SCREEN_JS = """
(el) => {
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.left >= 0 && r.right <= document.documentElement.clientWidth;
}
"""


@pytest.fixture
def live_url(tmp_path):
    """Dolmenwood alone, so the index shows its title on the plaque."""
    import uvicorn

    app = create_app(games=Games.load(DATA_ROOT, available=["dolmenwood"]),
                     characters_dir=tmp_path / "characters", drafts_dir=tmp_path / "drafts",
                     settings_path=tmp_path / "settings.json", examples_dir=tmp_path / "examples",
                     seed_from_examples=False)
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.mark.parametrize("width", [320, 375, 402, 440])
def test_phone_menu_stays_on_screen_and_opens_settings(live_url, browser, width):
    page = browser.new_page(viewport={"width": width, "height": 874}, is_mobile=True, has_touch=True)
    page.goto(live_url)
    menu = page.get_by_label("Menu")
    menu.wait_for()

    assert page.evaluate("document.documentElement.scrollWidth") <= width, "the plaque widens the page"
    assert menu.evaluate(ON_SCREEN_JS), "the ☰ menu is off the screen"

    menu.tap()
    settings = page.locator(".plaque .menu-list").get_by_role("link", name="Settings")
    assert settings.evaluate(ON_SCREEN_JS), "Settings in the open menu is off the screen"
    settings.tap()
    page.wait_for_url(f"{live_url}/settings")
