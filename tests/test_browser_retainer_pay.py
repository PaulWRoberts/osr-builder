"""Retainer pay in a real browser (OSE Advanced, Retainers: Wages and Upkeep,
Shares of Treasure).

Hire a retainer on 2gp a day and a half share from Hire retainer; the
Company list shows the cadence. Pay company: three days' fees come out of the
PC's coins into the retainer's purse (6gp), and the book's example share —
2,750gp found by 5 PCs and a half-share retainer, divided by 5.5 — gives the
retainer 250gp out of the treasure.

Needs Playwright's Chromium; skips when it is missing.
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from aose.characters import load_character, save_character  # noqa: E402
from aose.models import CharacterSpec, ClassEntry, CoinStack, RuleSet  # noqa: E402
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401


def _gp(spec):
    return sum(c.count for c in spec.coins if c.denom == "gp" and c.location.kind == "carried")


def test_hire_on_a_fee_and_share_then_pay_days_and_a_treasure_share(local_live, browser, tmp_path):
    _, url = local_live
    save_character("wyn", CharacterSpec(
        name="Wyn", abilities={k: 13 for k in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
        race_id="human", alignment="law", ruleset=RuleSet(), coins=[CoinStack(denom="gp", count=100)],
        classes=[ClassEntry(class_id="fighter", level=4, hp_rolls=[8] * 4)]), tmp_path / "characters")
    page = browser.new_context().new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/character/wyn#sheet-3")

    page.get_by_role("button", name="Hire retainer").click()
    hire = page.locator("#modal-hire")
    hire.get_by_label("Retainer name").fill("Wat")
    hire.get_by_label("Class").select_option("fighter")
    hire.get_by_label("Alignment").select_option("law")
    hire.get_by_role("spinbutton", name="Fee").fill("2")
    hire.get_by_label("Share of treasure").select_option("half")
    hire.get_by_role("button", name="Hire", exact=True).click()
    row = page.locator("li[data-kind=retainer]", has_text="Wat")
    row.wait_for()
    assert "2gp a day · half share" in row.text_content()
    kit = _gp(load_character("wyn", tmp_path / "characters").retainers[0].spec)

    page.get_by_role("button", name="Pay company").click()
    daily = page.locator("#modal-company-pay [data-pay=daily]")
    assert "Daily" in daily.text_content() and "2gp a day" in daily.text_content()
    daily.get_by_label("Days to pay").fill("3")
    assert "6gp in all" in daily.text_content()
    daily.get_by_role("button", name="Pay 3 days").click()
    page.wait_for_function("() => !document.querySelector('#modal-company-pay.on')")
    spec = load_character("wyn", tmp_path / "characters")
    assert _gp(spec) == 94
    assert _gp(spec.retainers[0].spec) == kit + 6 and spec.retainers[0].days_paid == 3

    page.get_by_role("button", name="Pay company").click()
    share = page.locator("#modal-company-pay [data-pay=share]")
    assert "Treasure share" in share.text_content()
    share.get_by_label("Treasure recovered (gp)").fill("2750")
    share.get_by_label("Player characters").fill("5")
    assert "2,750gp ÷ 5.5 shares = 500gp a share" in share.locator("[data-share-split]").text_content()
    share.get_by_role("button", name="Pay shares").click()
    page.wait_for_function("() => !document.querySelector('#modal-company-pay.on')")
    spec = load_character("wyn", tmp_path / "characters")
    assert _gp(spec) == 94                                 # out of the treasure, not Wyn's purse
    assert _gp(spec.retainers[0].spec) == kit + 256 and spec.retainers[0].shares_paid_cp == 25_000
    assert errors == []
