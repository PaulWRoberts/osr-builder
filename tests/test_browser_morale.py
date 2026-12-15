"""Morale and loyalty in a real browser: a retainer's loyalty check and its
own figures roll from its sheet, and the referee checks a group of monsters'
morale at once in an encounter (aose/engine/morale.py).

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing. Desktop Chromium only.
"""
from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from aose.characters import save_character  # noqa: E402
from aose.data.loader import GameData  # noqa: E402
from aose.engine import retainers as retainers_engine  # noqa: E402
from aose.models import CharacterSpec, ClassEntry  # noqa: E402
from aose.paths import game_dir  # noqa: E402
from tests.test_browser_award_picker import _campaign  # noqa: E402
from tests.test_browser_party_stash import _signed_in, live  # noqa: E402,F401
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401

READOUT = re.compile(r"(?P<label>.+?): (?P<notation>2d6\S*) → (?P<total>-?\d+)"
                     r"(?: \((?P<dice>[\d · ]+)\))? — (?P<outcome>.+)")


def _boss_with_retainer():
    data = GameData.load(game_dir("ose"))
    pc = CharacterSpec(name="Boss", abilities={"STR": 12, "INT": 10, "WIS": 10, "DEX": 10,
                                               "CON": 10, "CHA": 13},
                       race_id="human", alignment="neutral",
                       classes=[ClassEntry(class_id="fighter", level=3, hp_rolls=[8, 8, 8])])
    ret = retainers_engine.generate_retainer(
        name="Sten", class_ids=["fighter"], level=1, race_id="human",
        alignment="neutral", hiring_spec=pc, data=data)
    ret.spec.classes[0].hp_rolls = [8]
    pc.retainers = [ret]
    return pc, ret


def test_a_retainer_checks_loyalty_from_its_sheet(local_live, browser, tmp_path):
    _app, url = local_live
    pc, ret = _boss_with_retainer()
    save_character("boss", pc, tmp_path / "characters")
    page = browser.new_context().new_page()
    page.add_init_script("localStorage.setItem('aose.dice', 'off')")
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/character/boss")
    page.get_by_role("tab", name="Possessions").click()
    page.get_by_role("listitem").filter(has_text="Sten").first.click()
    page.get_by_role("button", name="Full sheet").click()

    page.get_by_test_id("retainer-checks").get_by_role("button", name="Loyalty check").click()
    toast = page.locator(".app-toast.roll", has_text="Sten: loyalty check:").last
    toast.wait_for()
    match = READOUT.search(toast.inner_text())
    assert match, toast.inner_text()
    total = int(match["total"])
    assert match["outcome"] == (f"{'stays loyal' if total <= ret.loyalty else 'fails (flees in peril; leaves after an adventure)'}"
                                f" (needs {ret.loyalty} or less)")

    # the retainer's own STR score rolls, not the PC's
    score = ret.spec.abilities["STR"]
    page.get_by_role("button", name=f"Roll a STR check for Sten ({score})").click()
    expect(page.locator(".app-toast.roll", has_text="STR check:").last).to_be_visible()
    assert errors == []


def test_the_referee_checks_a_groups_morale(live, browser):
    app, url = live
    bob, _eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    cid, _aid, _character = _campaign(app)
    page = bob.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/campaigns/{cid}/encounters")
    page.get_by_label("Name").fill("Road toll")
    page.get_by_role("button", name="Create encounter").click()
    page.wait_for_selector("h1:has-text('Road toll')")

    # three typed bandits with no morale score
    page.get_by_label("Monster name").fill("Bandit")
    page.get_by_label("Hit Dice").fill("1")
    page.get_by_label("Number", exact=True).fill("3")
    page.get_by_role("button", name="Add monster").click()
    expect(page.get_by_role("article", name="Bandit 3")).to_be_visible()

    groups = page.locator("[data-morale-groups]")
    groups.get_by_label("Morale score for Bandit").fill("2")
    groups.get_by_role("button", name="Morale check for 3 Bandit").click()
    # a score of 2 never fights: every bandit breaks, no dice
    for n in (1, 2, 3):
        expect(page.get_by_role("article", name=f"Bandit {n}")).to_contain_text("fled or surrendered")
    expect(page.locator("[data-log] li").first).to_contain_text("Bandit 1 never fights")

    # Rally brings one back; it can check again with its saved score
    page.get_by_role("button", name="Rally Bandit 1").click()
    first = page.get_by_role("article", name="Bandit 1")
    expect(first).not_to_contain_text("fled or surrendered")
    expect(first.get_by_role("button", name="Bandit 1 morale check")).to_be_visible()
    assert errors == []
