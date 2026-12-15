"""Materials and weapon condition in a real browser (CC5 p16-17).

The shop row carries a material drop-down (default: the setting's dominant
material) whose price and bundle follow the pick; the Enchant tab picks a
material for the base; an owned weaker-material weapon bends, breaks and is
destroyed from its item modal, and a bent one is repaired for coin.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from aose.characters import load_character, save_character  # noqa: E402
from aose.models import CharacterSpec, ClassEntry, CoinStack, RuleSet  # noqa: E402
from tests.content_helpers import ALL_SOURCES  # noqa: E402
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401

DRAWER = "#drawer-equip"
RULES = RuleSet(weaker_materials=True, enhanced_materials=True, dominant_material="bronze",
                encumbrance="detailed", content_sources=ALL_SOURCES)


def _hero(gp=6000):
    return CharacterSpec(
        name="Hero", abilities={"STR": 13, "INT": 10, "WIS": 10, "DEX": 10,
                                "CON": 10, "CHA": 10}, race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral", ruleset=RULES, coins=[CoinStack(denom="gp", count=gp)])


def _open_shop(page):
    page.click("#sheet-3 [data-drawer=drawer-equip] >> nth=0")
    page.wait_for_selector(f"{DRAWER}.on")


def _close(page, sel):
    page.click(f"{sel} [data-close]")
    page.wait_for_selector(f"{sel}.on", state="detached")


def _item_modal(page, name):
    """Open the carried item whose row reads ``name``; return the modal selector."""
    row = page.locator("details[data-pane-kind=carried] li[data-modal^='modal-item-carried-']",
                       has=page.locator("span.nm", has_text=name)).first
    modal = row.get_attribute("data-modal")
    row.click()
    page.wait_for_selector(f"#{modal}.on")
    return f"#{modal}"


def test_shop_material_select_and_weapon_condition(local_live, browser, tmp_path):
    app, url = local_live
    characters = tmp_path / "characters"
    save_character("hero", _hero(), characters)

    page = browser.new_context().new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/character/hero#sheet-3")
    _open_shop(page)

    # The sword row defaults to the dominant material, priced to match.
    page.fill(f"{DRAWER} #shop-search", "sword")
    select = page.locator(f"{DRAWER} select.material-select[data-material-for=sword]")
    row = page.locator(f"{DRAWER} tr.shop-row[data-item=sword]")
    assert select.input_value() == "bronze"
    assert row.locator("td.n").first.text_content().strip() == "10 gp"

    # Adamantine: 10 gp × 5 (steel in a bronze world) × 100.
    select.select_option("mithral")
    assert row.locator("td.n").nth(1).text_content().strip() == "30"   # half the weight
    select.select_option("adamantine")
    assert row.locator("td.n").first.text_content().strip() == "5,000 gp"
    row.locator("button[data-pick=buy]").click()
    page.wait_for_function("() => document.querySelector('#drawer-equip [data-testid=shop-purse] .wide')"
                           ".textContent.trim() === '1,000 gp'")
    select.select_option("bronze")
    row.locator("button[data-pick=buy]").click()
    page.wait_for_function("() => document.querySelector('#drawer-equip [data-testid=shop-purse] .wide')"
                           ".textContent.trim() === '990 gp'")

    # Enchant: a material for the base, reset to steel when the base changes.
    page.click(f"{DRAWER} [data-intent=found]")
    page.click(f"{DRAWER} [data-tab=enchant]")
    material = page.locator(f"{DRAWER} #ench-material-select")
    page.select_option(f"{DRAWER} #ench-select", "sword_plus_1")
    page.select_option(f"{DRAWER} #ench-base-select", "sword")
    assert material.is_visible() and material.input_value() == ""
    material.select_option("silver")
    page.click(f"{DRAWER} button[data-pick=enchanted]")
    page.wait_for_selector("details[data-pane-kind=carried] .tag.stamp:has-text('enchanted')")
    _close(page, DRAWER)

    names = page.locator("details[data-pane-kind=carried] span.nm").all_text_contents()
    assert "Adamantine Sword" in names and "Bronze Sword" in names
    spec = load_character("hero", characters)
    enchanted = [i for i in spec.items if i.enchantment_id == "sword_plus_1"]
    assert [i.material_id for i in enchanted] == ["silver"]

    # Bend: the name says so, and a repair is offered at a third of the price.
    modal = _item_modal(page, "Bronze Sword")
    bend = page.locator(f"{modal} button", has_text="Bend")
    assert bend.get_attribute("title")
    bend.click()
    page.wait_for_selector(f"{modal}.on", state="detached")
    modal = _item_modal(page, "Bronze Sword (bent)")
    assert page.locator(f"{modal} button", has_text="Repair (").is_visible()
    # the card is the bent sword's: adjusted damage, and the note said aloud
    card = page.locator(f"{modal} .detail-card")
    assert "1d6-1" in card.locator(".detail-stats").text_content()
    assert card.locator(".detail-notes").text_content().startswith("Bent:")
    page.locator(f"{modal} button", has_text="Break").click()
    page.wait_for_selector(f"{modal}.on", state="detached")
    modal = _item_modal(page, "Bronze Sword (broken)")
    page.locator(f"{modal} button", has_text="Destroy").click()
    page.wait_for_selector(f"{modal}.on", state="detached")

    # Destroyed: struck through and tagged; no Equip, no condition buttons; Drop stays.
    dead = page.locator("details[data-pane-kind=carried] li.destroyed")
    assert dead.count() == 1
    assert "Destroyed" in dead.text_content()
    assert dead.locator("span.nm").text_content() == "Bronze Sword"
    assert dead.locator("span.nm").evaluate(
        "el => getComputedStyle(el).textDecorationLine") == "line-through"
    modal = _item_modal(page, "Bronze Sword")
    buttons = page.locator(f"{modal} button").all_text_contents()
    assert not any(b.strip() in ("Equip", "Bend", "Break", "Destroy") for b in buttons), buttons
    assert not any(b.startswith("Repair") for b in buttons)
    assert page.locator(f"{modal} button", has_text="Drop").is_visible()
    assert not errors, errors
