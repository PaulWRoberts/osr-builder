"""Rollable tables in a real browser: the referee builds a table of their own
with a typed monster, rolls it, and sends the rolled monster to a new
encounter with its fixed hit points; a book treasure type rolls too.

Needs Playwright's Chromium; skips when it is missing.
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from tests.test_browser_award_picker import _campaign  # noqa: E402
from tests.test_browser_party_stash import _signed_in, live  # noqa: E402,F401


def test_custom_table_roll_to_encounter(live, browser):
    app, url = live
    bob, _eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    cid, _aid, _character = _campaign(app)
    page = bob.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    page.goto(f"{url}/campaigns/{cid}")
    page.get_by_role("link", name="Tables", exact=True).click()
    page.get_by_role("link", name="New table").click()
    page.get_by_label("Table name").fill("Crypt of the hermit")
    page.get_by_label("Die", exact=True).fill("1d2")
    page.get_by_role("button", name="Number rows 1…2 to fit the die").click()
    for row in (1, 2):
        page.get_by_label(f"Row {row} text").fill("The hermit")
        page.get_by_label(f"Row {row} what").select_option("typed")
        page.get_by_label(f"Row {row} monster name").fill("Hermit")
        page.get_by_label(f"Row {row} hit dice").fill("2")
        page.get_by_label(f"Row {row} hit points").fill("7")
        page.get_by_label(f"Row {row} number appearing").fill("2")
    page.get_by_role("button", name="Save table").click()
    roll = page.get_by_role("button", name="Roll on Crypt of the hermit")
    roll.click()
    add = page.get_by_role("button", name="Add 2 × Hermit to encounter").first
    add.click()
    page.wait_for_selector("h1:has-text('Hermit')")
    for label in ("Hermit 1", "Hermit 2"):
        expect(page.get_by_role("article", name=label).locator("[data-hp]")).to_have_text("7")

    # A book treasure type rolls and lands on the recent results.
    page.goto(f"{url}/campaigns/{cid}/tables")
    page.get_by_label("Treasure type").select_option("A")
    page.get_by_role("button", name="Roll treasure").click()
    expect(page.get_by_text("Treasure type A").first).to_be_visible()
    assert errors == []
