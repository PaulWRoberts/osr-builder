"""The referee's turn clock in a real browser: light a torch, explore an
hour, and see the torch burnt out, the rest overdue and the wandering monster
checks due; a rest turn clears the debt.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from tests.test_browser_award_picker import _campaign  # noqa: E402
from tests.test_browser_party_stash import _signed_in, live  # noqa: E402,F401


def test_an_hour_in_the_dungeon(live, browser):
    app, url = live
    bob, _eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    cid, _aid, _character = _campaign(app)
    page = bob.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    page.goto(f"{url}/campaigns/{cid}")
    page.get_by_role("link", name="Turn clock").click()
    expect(page.get_by_test_id("clock-turn")).to_have_text("Turn 0")

    page.get_by_label("Light source").select_option("torch")
    page.get_by_role("button", name="Light", exact=True).click()
    torch = page.locator("[data-light='Torch 1']")
    expect(torch).to_contain_text("6 turns left")

    page.get_by_role("button", name="+1 hour").click()
    expect(page.get_by_test_id("clock-turn")).to_have_text("Turn 6")
    expect(torch).to_contain_text("burnt out")
    expect(page.get_by_test_id("clock-rest")).to_contain_text("Rest overdue")
    expect(page.get_by_test_id("clock-rest")).to_contain_text("−1 to attack and damage")
    expect(page.get_by_test_id("clock-checks")).to_contain_text("3 wandering monster checks due")

    page.get_by_role("button", name="Rest 1 turn").click()
    expect(page.get_by_test_id("clock-turn")).to_have_text("Turn 7")
    expect(page.get_by_test_id("clock-rest")).to_contain_text("Rest due in 5 turns")

    page.get_by_role("button", name="Roll check").click()
    expect(page.get_by_test_id("clock-checks")).to_contain_text("2 wandering monster checks due")
    expect(page.locator("[data-log] li").first).to_contain_text("wandering monster check")
    assert errors == []
