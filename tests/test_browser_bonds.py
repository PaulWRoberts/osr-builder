"""Bonding a beast master's animal companion in a real browser (CC3: one
companion per level, their Hit Dice together no more than the level).

A 2nd-level beast master opens Companions from the Company ribbon, finds the
normal wolf (2+2 HD) in the monster catalogue and bonds it as "Grey": the
Company list shows it under Animal Companions with its rolled hit points,
the limits read 1 of 2 and 2 of 2 HD, and no more Hit Dice are left. The
wolf's card shows the catalogue's THAC0; Dismiss parts with it.

Needs Playwright's Chromium; skips when it is missing.
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from aose.characters import load_character, save_character  # noqa: E402
from aose.models import CharacterSpec, ClassEntry, RuleSet  # noqa: E402
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401


def test_beast_master_bonds_a_wolf_from_the_catalogue(local_live, browser, tmp_path):
    _, url = local_live
    chars = tmp_path / "characters"
    save_character("bm", CharacterSpec(
        name="Bran", abilities={k: 13 for k in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
        race_id="human", alignment="neutral",
        ruleset=RuleSet(content_sources=["carcass_crawler_3"]),
        classes=[ClassEntry(class_id="beast_master", level=2, hp_rolls=[4, 4])]), chars)
    page = browser.new_context().new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("dialog", lambda d: d.accept())
    page.goto(f"{url}/character/bm#sheet-3")

    page.get_by_role("button", name="Companions").click()
    modal = page.locator("#modal-bond")
    assert "0 of 2 · 0 of 2 HD" in modal.get_by_test_id("bond-limits-animal_companions").text_content()
    modal.get_by_label("Search the monster catalogue").fill("wolf")
    modal.get_by_role("radio", name="Normal Wolf").check()
    modal.get_by_label("Name of the animal companion").fill("Grey")
    modal.get_by_role("button", name="Bond animal companion").click()

    row = page.locator("li[data-kind=companion]", has_text="Grey")
    row.wait_for()
    wolf = load_character("bm", chars).animals[0]
    assert wolf.stats.hd == "2+2" and 4 <= wolf.stats.hp <= 18
    assert f"{wolf.stats.hp}/{wolf.stats.hp} hp" in row.text_content()
    assert "1 of 2 · 2 of 2 HD" in page.locator("li.grp", has_text="Animal Companions").text_content()

    page.get_by_role("button", name="Companions").click()
    assert "No Hit Dice to spare" in modal.text_content()
    modal.locator("[data-close]").click()

    row.click()
    card = page.locator(f"#modal-companion-{wolf.instance_id}")
    assert "THAC0" in card.text_content() and "17" in card.text_content()
    assert "bite (1d6)" in card.text_content()
    card.get_by_role("button", name="Dismiss").click()
    page.locator("li.empty", has_text="no animal companion yet").wait_for()
    assert load_character("bm", chars).animals == []
    assert errors == []
