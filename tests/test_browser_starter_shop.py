"""The wizard's starter shop in a real browser: categories a new character
rarely buys start folded (``rarely`` in ``GameProfile.shop_categories``), and gear the
class can't use sinks below the rest and says why when its row opens.
Needs Playwright's Chromium; skips when it is missing."""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from fastapi.testclient import TestClient  # noqa: E402
from playwright.sync_api import expect  # noqa: E402

from aose.characters.drafts import load_draft  # noqa: E402
from tests.test_browser_party_stash import _free_port  # noqa: E402,F401
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401
from tests.wizard_helpers import drive_wizard_to_equipment  # noqa: E402

PHONE = {"viewport": {"width": 390, "height": 844}, "has_touch": True, "is_mobile": True}


@pytest.mark.parametrize("size", ["desktop", "phone"])
def test_starter_shop_folds_ships_and_sinks_what_the_class_cannot_use(local_live, browser, tmp_path, size):
    app, url = local_live
    draft_id = drive_wizard_to_equipment(TestClient(app, follow_redirects=False), tmp_path,
                                         class_id="cleric")
    context = browser.new_context(reduced_motion="reduce", **(PHONE if size == "phone" else
                                                              {"viewport": {"width": 1440, "height": 900}}))
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/wizard/{draft_id}/equipment")

    # Everyday categories are open; ships, poisons and mounts are folded.
    gear = page.locator('details[data-shop-category="adventuring_gear"]')
    expect(gear).to_have_attribute("open", "")
    for folded in ("vehicles", "ship_weaponry", "poisons", "animals"):
        expect(page.locator(f'details[data-shop-category="{folded}"]')).not_to_have_attribute("open", "")
    galley = page.locator('tr[data-item="galley_war"]')
    expect(galley).to_be_hidden()
    # One click away: open Vehicles and the war galley is there, priced out.
    page.locator('summary[data-shop-category="vehicles"]').click()
    expect(galley).to_be_visible()
    expect(galley.locator('button[data-pick="buy"]')).to_be_disabled()
    # A search still opens a folded category.
    page.locator('summary[data-shop-category="vehicles"]').click()
    expect(galley).to_be_hidden()
    page.get_by_label("Search items").fill("poison")
    expect(page.locator('details[data-shop-category="poisons"]')).to_have_attribute("open", "")
    page.get_by_label("Search items").fill("")

    # A cleric can't use edged weapons (PB p48): they sink below the usable
    # ones, and the reason is in words when the row opens (no hover on phones).
    rows = page.locator('details[data-shop-category="weapons"] tr.shop-row')
    flags = rows.evaluate_all("rs => rs.map(r => !!r.querySelector('.not-usable'))")
    assert True in flags and False in flags
    assert flags == sorted(flags)                    # every usable row first
    sword = page.locator('details[data-shop-category="weapons"] tr.shop-row[data-item="sword"]')
    expect(sword.locator(".not-usable")).to_have_text("Not usable")
    why = page.locator('tr[data-detail-for="shop-weapons-sword"] .not-usable-why')
    expect(why).to_be_hidden()
    sword.locator("td").first.click()
    expect(why).to_be_visible()
    expect(why).to_have_text("Not usable. Your class cannot use this item.")

    # The purse and Next stay pinned to the foot of the window while the shop
    # scrolls, and the purse follows each purchase.
    page.evaluate("window.scrollTo(0, 0)")
    next_btn = page.get_by_role("button", name="Next: Review →")
    purse = page.get_by_test_id("shop-purse")
    expect(next_btn).to_be_in_viewport()
    expect(purse).to_be_in_viewport()
    gold = load_draft(draft_id, tmp_path / "drafts")["gold"]
    expect(purse).to_contain_text(f"{gold} gp")
    with page.expect_response(lambda r: r.url.endswith("/acquire")):
        page.locator('button[data-pick="buy"][data-item="torch"]').click()
    expect(purse).to_contain_text(f"{gold - 1} gp")
    expect(page.get_by_test_id("shop-spent")).to_have_text("spent 1 gp")
    # It is on the receipt, and Return gives the full price back.
    page.get_by_role("button", name="Receipt (1)").click()
    receipt = page.get_by_role("region", name="Receipt")
    expect(receipt.get_by_role("heading", name="Bought so far")).to_be_visible()
    expect(receipt.get_by_role("listitem")).to_have_count(1)
    expect(receipt.get_by_role("listitem")).to_contain_text("Torch ×6")
    with page.expect_response(lambda r: r.url.endswith("/acquire/return")):
        receipt.get_by_role("button", name="Return Torch ×6 for 1 gp").click()
    expect(purse).to_contain_text(f"{gold} gp")
    expect(receipt.get_by_role("listitem")).to_have_count(0)
    expect(page.get_by_test_id("shop-spent")).to_have_count(0)
    page.keyboard.press("Escape")
    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight / 2)")
    expect(next_btn).to_be_in_viewport()
    # The folded categories keep the step short: only the four everyday
    # categories are open (rows are 40 px touch targets on a phone).
    height = page.evaluate("document.documentElement.scrollHeight")
    assert height < (4600 if size == "phone" else 3600), height
    assert errors == []
