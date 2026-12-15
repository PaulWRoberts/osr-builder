"""Hired specialists in a real browser (PB p120-121).

Hire an armourer, then two assistants and a blacksmith under them: the card
reads 10 weapons a month. Pay a month's wages: the coins fall by
100 + 30 + 25 = 155gp.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")

from aose.characters import load_character, save_character  # noqa: E402
from aose.models import CharacterSpec, ClassEntry, CoinStack, RuleSet  # noqa: E402
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401


def _lord():
    return CharacterSpec(
        name="Wyn", abilities={k: 12 for k in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
        race_id="human", alignment="law", ruleset=RuleSet(),
        coins=[CoinStack(denom="gp", count=500)],
        classes=[ClassEntry(class_id="fighter", level=9, hp_rolls=[8] * 9)])


def _hire(page, specialist, count=1, works_under=None):
    page.get_by_role("button", name="Hire specialist").click()
    modal = page.locator("#modal-specialist-hire")
    modal.get_by_label("Specialist").select_option(specialist)
    modal.get_by_label("How many").fill(str(count))
    if works_under:
        modal.get_by_label("Works under").select_option(label=works_under)
    rows = page.locator("li[data-kind=specialist]").count()
    modal.get_by_role("button", name="Hire", exact=True).click()
    page.wait_for_function(f"() => document.querySelectorAll('li[data-kind=specialist]').length > {rows}")


def test_armourer_with_helpers_then_payday(local_live, browser, tmp_path):
    _, url = local_live
    save_character("wyn", _lord(), tmp_path / "characters")
    page = browser.new_context().new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/character/wyn#sheet-3")

    _hire(page, "armourer")
    _hire(page, "assistant_armourer", count=2, works_under="Armourer")
    _hire(page, "blacksmith", works_under="Armourer")

    page.locator("li[data-kind=specialist]", has_text=re.compile(r"^\s*Armourer\b")).first.click()
    output = page.get_by_test_id("specialist-output").filter(visible=True)
    assert "10 weapons, 6 shields, or 2 suits of armour a month" in output.text_content()
    assert "maintains 100 troops" in output.text_content()
    page.locator(".overlay.on [data-close]").click()

    page.get_by_role("button", name="Pay company").click()
    pay = page.locator("#modal-company-pay [data-pay=monthly]")
    assert "Monthly" in pay.text_content() and "155gp in all" in pay.text_content()
    pay.get_by_role("button", name="Pay a month").click()
    page.wait_for_function("() => !document.querySelector('#modal-company-pay.on')")
    spec = load_character("wyn", tmp_path / "characters")
    assert sum(c.count for c in spec.coins if c.denom == "gp") == 345
    assert all(h.months_paid == 1 for h in spec.specialists)
    assert errors == []
