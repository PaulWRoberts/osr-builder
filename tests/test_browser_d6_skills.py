"""CC1 D6 thief skills in a real browser (Carcass Crawler 1 p29).

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing. Desktop Chromium only.
"""
from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from aose.characters import load_character, save_character  # noqa: E402
from aose.models import CharacterSpec, ClassEntry, RuleSet  # noqa: E402
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401

ABILS = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 14, "CON": 10, "CHA": 10}


def _thief(level, points, xp=0):
    return CharacterSpec(name="Nim", abilities=ABILS, race_id="human", alignment="neutral",
                         classes=[ClassEntry(class_id="thief", level=level, xp=xp, hp_rolls=[3] * level)],
                         ruleset=RuleSet(d6_thief_skills=True), expertise_points=points)


def _open(page, url, sheet):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/character/nim#sheet-{sheet}")
    return errors


def _seal_count(page):
    return page.get_by_role("button", name="Choices").locator("b")


def _choices(page):
    return page.get_by_role("dialog", name="Level-up choices")


def _spend(page, skill_id):
    modal = _choices(page)
    # A closed overlay stays in the accessibility tree; "on" marks it open.
    if "on" not in (modal.get_attribute("class") or ""):
        page.get_by_role("button", name="Choices").click()
        expect(modal).to_have_class(re.compile(r"\bon\b"))
    modal.get_by_label("Skill", exact=True).select_option(skill_id)
    modal.get_by_role("button", name="Spend").click()


def _skill(page, name):
    return page.get_by_label("Skills", exact=True).get_by_role("listitem").filter(has_text=name)


def test_new_thief_spends_its_starting_points(local_live, browser, tmp_path):
    _app, url = local_live
    save_character("nim", _thief(1, {}), tmp_path / "characters")
    page = browser.new_context().new_page()
    errors = _open(page, url, 1)
    expect(_seal_count(page)).to_have_text("4")
    for skill_id, left in (("open_locks", "3"), ("open_locks", "2"), ("climb_sheer_surfaces", "1")):
        _spend(page, skill_id)
        expect(_seal_count(page)).to_have_text(left)
    assert load_character("nim", tmp_path / "characters").expertise_points == {
        "thief": {"open_locks": 2, "climb_sheer_surfaces": 1}}
    page.goto(f"{url}/character/nim#sheet-2")
    expect(_skill(page, "Open locks")).to_contain_text("3-in-6")
    expect(_skill(page, "Climb sheer surfaces")).to_contain_text("2-in-6")
    expect(_skill(page, "Pick pockets")).to_contain_text("1-in-6")
    assert not errors, errors


def test_expertise_stops_at_five_in_six_and_the_percentile_features_go(local_live, browser, tmp_path):
    _app, url = local_live
    save_character("nim", _thief(4, {"thief": {"climb_sheer_surfaces": 3, "hide_in_shadows": 1}},
                                 xp=4800), tmp_path / "characters")
    page = browser.new_context().new_page()
    errors = _open(page, url, 1)
    expect(_seal_count(page)).to_have_text("6")                   # 4 + 2 + 2 + 2 earned, 4 spent
    page.get_by_role("button", name="Choices").click()
    select = _choices(page).get_by_label("Skill", exact=True)
    climb = select.get_by_role("option", name="Climb sheer surfaces (4-in-6 → 5-in-6)")
    expect(climb).to_have_count(1)
    _spend(page, "climb_sheer_surfaces")
    expect(_seal_count(page)).to_have_text("5")
    expect(select.get_by_role("option", name=re.compile(r"^Climb sheer surfaces"))).to_have_count(0)
    page.goto(f"{url}/character/nim#sheet-2")
    expect(_skill(page, "Climb sheer surfaces")).to_contain_text("5-in-6")
    abilities = page.get_by_label("Special abilities", exact=True).get_by_role("listitem")
    expect(abilities.filter(has_text="D6 Thief Skills")).to_have_count(1)
    for gone in (re.compile(r"^\s*Thief Skills"), "Read Languages", "Rolling Skill Checks"):
        expect(abilities.filter(has_text=gone)).to_have_count(0)
    assert not errors, errors
