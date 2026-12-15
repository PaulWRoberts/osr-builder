"""Twin-game labels that only the browser renders: the retainer's own sheet
and the class card's detail lines (both are client-side state).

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
from tests.test_twin_labels import _hire, _twin_draft  # noqa: E402
from tests.twin import twin_client  # noqa: E402


@pytest.fixture
def twin_live(tmp_path):
    """The twin-registry app (local mode) on a real port."""
    import uvicorn

    client = twin_client(tmp_path)
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(client.app, host="127.0.0.1", port=port,
                                           log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    yield client, f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


def test_twin_retainer_sheet_says_kindred_and_speed(twin_live, browser, tmp_path):
    client, url = twin_live
    _hire(tmp_path, client.twin_id)
    page = browser.new_context().new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/character/{client.twin_id}")
    page.get_by_role("tab", name="Possessions").click()
    page.get_by_role("listitem").filter(has_text="Gimli").first.click()
    page.get_by_role("button", name="Full sheet").click()
    identity = page.get_by_test_id("retainer-identity")
    expect(identity).to_contain_text("Kindred:")
    expect(identity).not_to_contain_text("Race:")
    expect(page.get_by_test_id("retainer-movement")).to_have_text("Speed")
    assert not errors, errors


def test_twin_class_card_says_kindred(twin_live, browser, tmp_path):
    client, url = twin_live
    draft_id = _twin_draft(client, tmp_path, demihumans="demihuman_classes")
    page = browser.new_context().new_page()
    page.goto(f"{url}/wizard/{draft_id}/class")
    page.get_by_role("radio", name=re.compile(r"^Dwarf ")).focus()   # picks the card to read
    expect(page.get_by_text("sets your kindred too")).to_be_visible()
    expect(page.get_by_text("sets your race")).to_have_count(0)
    expect(page.get_by_title("Kindred-as-class entry", exact=False)).to_have_count(1)
