"""The sheet's Grimoire tab shows only when the character can use something on
it now: a 1st-level cleric has no spells yet ("from 2nd level"), so no tab; at
2nd level it has one. Needs Playwright's Chromium; skips when it is missing."""
from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from aose.characters import save_character  # noqa: E402
from aose.models import ClassEntry  # noqa: E402
from tests.slot_helpers import hero, ose  # noqa: E402
from tests.test_browser_dolmenwood import live_server  # noqa: E402,F401


def test_grimoire_tab_waits_for_the_clerics_first_spell(live_server, browser, tmp_path):
    characters = tmp_path / "characters"
    for char_id, level in (("cleric1", 1), ("cleric2", 2)):
        save_character(char_id, hero(ose()).model_copy(update={"classes": [
            ClassEntry(class_id="cleric", level=level, xp=1500 * (level - 1),
                       hp_rolls=[6] * level)]}), characters)
    page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{live_server}/character/cleric1")
    expect(page.get_by_role("tab", name="Possessions")).to_be_visible()
    expect(page.get_by_role("tab", name=re.compile("Grimoire"))).to_have_count(0)
    page.goto(f"{live_server}/character/cleric2")
    page.get_by_role("tab", name=re.compile("Grimoire")).press("Enter")
    grimoire = page.get_by_role("tabpanel", name=re.compile("Grimoire"))
    expect(grimoire).to_contain_text("divine caster · level 2")
    expect(grimoire.get_by_role("listitem").filter(has_text="Memorised today")).to_contain_text("0 of 1")
    assert not errors, errors
