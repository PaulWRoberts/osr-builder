"""Surprise, initiative and reaction in a real browser: the sheet's
Initiative figure and reaction link roll, and the encounter page's
Encounter rolls panel rolls both sides and logs them.

Needs Playwright's Chromium; skips when it is missing.
"""
from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from aose.characters import save_character  # noqa: E402
from aose.models import CharacterSpec, ClassEntry, RuleSet  # noqa: E402
from tests.test_browser_award_picker import _campaign  # noqa: E402
from tests.test_browser_party_stash import _signed_in, live  # noqa: E402,F401
from tests.test_browser_rolls import _last_roll, _open  # noqa: E402
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401

REACTIONS = {2: "Attacks", 5: "Hostile, may attack", 8: "Unsure, confused, cautious",
             11: "Indifferent, may negotiate"}       # PB p235


def _reaction(total):
    return next((words for top, words in REACTIONS.items() if total <= top), "Eager, friendly")


def test_sheet_rolls_initiative_and_reaction(local_live, browser, tmp_path):
    _app, url = local_live
    # DEX 16: +1 initiative (individual); CHA 16: +1 reaction (PB p234)
    spec = CharacterSpec(name="Nim", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 16,
                                                "CON": 10, "CHA": 16},
                         race_id="human", alignment="neutral",
                         classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
                         ruleset=RuleSet(individual_initiative=True))
    save_character("nim", spec, tmp_path / "characters")
    page = browser.new_context().new_page()
    errors = _open(page, url, 1)

    page.get_by_role("button", name="Roll initiative (+1)").click()
    roll = _last_roll(page, "Initiative")
    assert roll["notation"] == "1d6+1" and 2 <= int(roll["total"]) <= 7
    # the label still opens the breakdown
    page.get_by_role("button", name="Initiative — breakdown").click()
    expect(page.locator("#modal-init")).to_have_class(re.compile(r"\bon\b"))
    page.keyboard.press("Escape")

    page.get_by_role("button", name="Roll a reaction (2d6 + CHA)").click()
    roll = _last_roll(page, "Reaction")
    total = int(roll["total"])
    assert roll["notation"] == "2d6+1" and 3 <= total <= 13
    assert roll["outcome"] == _reaction(total)

    page.get_by_role("button", name="Roll surprise for the party").click()
    roll = _last_roll(page, "Party surprise")
    assert roll["outcome"] == f"{'surprised' if int(roll['total']) <= 2 else 'not surprised'} (2-in-6)"
    assert not errors


def test_encounter_panel_rolls_surprise_initiative_and_reaction(live, browser):
    app, url = live
    bob, _eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    cid, _aid, _character = _campaign(app)
    page = bob.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/campaigns/{cid}/encounters")
    page.get_by_label("Name").fill("Bridge")
    page.get_by_role("button", name="Create encounter").click()
    page.wait_for_selector("h1:has-text('Bridge')")
    log = page.locator("[data-log] li").first

    page.get_by_label("Monsters surprised on, in 6").fill("4")
    page.get_by_role("button", name="Roll surprise").click()
    expect(log).to_contain_text("Surprise: party ")
    match = re.search(r"party (\d) \(on 2-in-6\), monsters (\d) \(on 4-in-6\)", log.inner_text())
    assert match, log.inner_text()

    page.get_by_role("button", name="Roll initiative").click()
    expect(log).to_contain_text("Initiative: party ")
    party, monsters = map(int, re.search(r"party (\d), monsters (\d)", log.inner_text()).groups())
    first = ("the party acts first" if party > monsters else
             "the monsters act first" if monsters > party else "tied")
    expect(log).to_contain_text(first)

    page.get_by_label("Reaction modifier").fill("-1")
    page.get_by_role("button", name="Roll reaction (2d6)").click()
    expect(log).to_contain_text("Reaction: ")
    total = int(re.search(r"Reaction: (-?\d+) \(2d6-1\)", log.inner_text()).group(1))
    expect(log).to_contain_text(_reaction(total))
    assert not errors
