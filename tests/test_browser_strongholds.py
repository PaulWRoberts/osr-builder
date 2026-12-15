"""The stronghold planner in a real browser (OSE Advanced pp123-127).

A 9th-level cleric plans the book's worked example (p123), ticks "in favour"
and pays half; a town house recorded as built is listed as Built with its value.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")

from aose.characters import load_character, save_character  # noqa: E402
from aose.models import CharacterSpec, ClassEntry, RuleSet  # noqa: E402
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401


def _cleric():
    return CharacterSpec(
        name="Anselm", abilities={"STR": 10, "INT": 10, "WIS": 15, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", alignment="law", ruleset=RuleSet(),
        classes=[ClassEntry(class_id="cleric", level=9, hp_rolls=[6] * 9)])


def _start_plan(page, name, site="wilderness"):
    page.get_by_role("button", name="Plan a stronghold").click()
    modal = page.locator("#modal-stronghold-new")
    modal.get_by_label("Name").fill(name)
    modal.get_by_label("Site").select_option(site)
    modal.get_by_role("button", name="Start the plan").click()
    page.get_by_role("button", name=name).click()
    page.get_by_role("heading", name=name).wait_for()


def _add(page, kind, **fields):
    form = page.locator("form.sh-add")
    form.get_by_label("Add").select_option(kind)
    for label, value in fields.items():
        field = form.get_by_label(re.compile(f"^{label}"))
        if field.evaluate("el => el.tagName") == "SELECT":
            field.select_option(value)
        else:
            field.fill(str(value))
    count = page.locator(".sh-lines li").count()
    form.get_by_role("button", name="Add to the plan").click()
    page.wait_for_function(f"() => document.querySelectorAll('.sh-lines li:not(.empty)').length > {count - 1}"
                           f" && document.querySelectorAll('.sh-lines li').length >= {count}")


def test_cleric_plans_the_p123_stronghold_at_half_price(local_live, browser, tmp_path):
    _, url = local_live
    save_character("anselm", _cleric(), tmp_path / "characters")
    page = browser.new_context().new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/character/anselm#sheet-3")
    _start_plan(page, "Abbey of the Dawn")

    _add(page, "structure", Structure="barbican")
    _add(page, "structure", Structure="bastion", Count=2)
    form = page.locator("form.sh-add")
    form.get_by_label("Add").select_option("run")
    assert form.get_by_label(re.compile("^What")).input_value() == "moat"   # never blank
    _add(page, "run", What="wall_castle", Length=200)
    _add(page, "delving", Sections=200)
    price = page.get_by_test_id("stronghold-price")
    page.wait_for_function("() => document.querySelector('[data-testid=stronghold-price]')"
                           ".textContent.includes('206,250')")
    ledger = page.get_by_label("The reckoning")
    assert "165,000" in ledger.text_content()
    assert "412 days (14 months)" in ledger.text_content()

    page.get_by_label("in favour with their god", exact=False).check()
    page.locator("form.sh-settings").get_by_role("button", name="Save").click()
    page.wait_for_function("() => document.querySelector('[data-testid=stronghold-price]')"
                           ".textContent.includes('103,125')")
    assert "206,250" in ledger.text_content()          # the value is unchanged
    assert "103,125" in price.text_content()
    spec = load_character("anselm", tmp_path / "characters")
    assert spec.strongholds[0].in_favour and len(spec.strongholds[0].lines) == 4
    assert errors == []


def test_town_house_recorded_as_built(local_live, browser, tmp_path):
    _, url = local_live
    save_character("anselm", _cleric(), tmp_path / "characters")
    page = browser.new_context().new_page()
    page.goto(f"{url}/character/anselm#sheet-3")
    _start_plan(page, "Town house", site="town")
    _add(page, "structure", Structure="civilian_stone")
    settings = page.locator("form.sh-settings")
    settings.get_by_label("Interior").select_option("none")
    settings.get_by_role("button", name="Save").click()
    page.wait_for_function("() => document.querySelector('[data-testid=stronghold-price]')"
                           ".textContent.includes('1,200')")
    page.once("dialog", lambda d: d.accept())
    page.get_by_role("button", name="Record as built").click()
    page.get_by_text("Built · in a town").wait_for()
    page.get_by_role("button", name="Back to Anselm").click()
    row = page.get_by_role("listitem").filter(has=page.get_by_role("button", name="Town house"))
    row.wait_for()
    assert "Built" in row.text_content() and "1,200gp" in row.text_content()
    assert load_character("anselm", tmp_path / "characters").strongholds[0].status == "complete"
