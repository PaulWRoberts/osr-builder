"""Retainers as hireable characters in a real browser
(spec 2026-12-11-hireable-characters).

Wat is offered as a retainer from his own Record; Wyn hires him from the
Hire list (he is not rolled up); Wat's own sheet then reads "Employed by
Wyn". Wyn grants him 200 XP (halved: 100) and dismisses him, and Wat is back
in the list, free, with the 100 XP he earned in service.

Needs Playwright's Chromium; skips when it is missing.
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from aose.characters import load_character, save_character  # noqa: E402
from aose.models import CharacterSpec, ClassEntry, RuleSet  # noqa: E402
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401


def _fighter(name, level, cha):
    return CharacterSpec(
        name=name, abilities={"STR": 12, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": cha},
        race_id="human", alignment="law", ruleset=RuleSet(),
        classes=[ClassEntry(class_id="fighter", level=level, hp_rolls=[8] * level)])


def test_offer_hire_and_dismiss_a_character(local_live, browser, tmp_path):
    _, url = local_live
    folder = tmp_path / "characters"
    save_character("wyn", _fighter("Wyn", 4, 13), folder)
    save_character("wat", _fighter("Wat", 1, 9), folder)
    page = browser.new_context().new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("dialog", lambda dialog: dialog.accept())

    page.goto(f"{url}/character/wat")
    page.get_by_role("button", name="Offer as a retainer").click()
    page.get_by_role("button", name="Make a regular character").wait_for()
    assert load_character("wat", folder).for_hire

    page.goto(f"{url}/character/wyn#sheet-3")
    page.get_by_role("button", name="Hire retainer").click()
    page.locator("#modal-hire").get_by_role("button", name="Hire Wat").click()
    page.locator("li[data-kind=retainer]", has_text="Wat").wait_for()
    [retainer] = load_character("wyn", folder).retainers
    assert retainer.character_id == "wat"

    page.goto(f"{url}/character/wat")
    employed = page.locator("[data-employed]")
    employed.wait_for()
    assert "Wyn" in employed.text_content()

    page.goto(f"{url}/character/wyn#sheet-3")
    page.locator("li[data-kind=retainer]", has_text="Wat").click()
    page.get_by_role("button", name="Full sheet ☞").click()
    page.get_by_label("Experience to grant").fill("200")
    with page.expect_response(lambda r: r.url.endswith("/xp") and r.request.method == "POST"):
        page.get_by_role("button", name="Grant (½)").click()
    page.get_by_role("button", name="Dismiss Wat").wait_for(state="attached")
    page.click("#ret-2-tab")
    with page.expect_response(lambda r: r.url.endswith("/remove") and r.request.method == "POST"):
        page.get_by_role("button", name="Dismiss Wat").click()

    assert load_character("wyn", folder).retainers == []
    wat = load_character("wat", folder)
    assert wat.employment is None and wat.for_hire
    assert wat.classes[0].xp == 100
    assert errors == []
