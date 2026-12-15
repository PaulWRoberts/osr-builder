"""Slot encumbrance in a real browser: counters, the slot table, movement,
and gear bought in the shop landing in the backpack (CC2 pp28-29)."""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402
from aose.characters import load_character, save_character  # noqa: E402
from aose.models import AnimalInstance  # noqa: E402
from aose.models.storage import StorageLocation  # noqa: E402
from tests.slot_helpers import hero, inside, item, morgan, ose, pack  # noqa: E402
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401


def _page(browser, url, char_id):
    page = browser.new_context().new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/character/{char_id}")
    return page, errors


def test_morgan_counters_table_and_movement(local_live, browser, tmp_path):
    _app, url = local_live
    save_character("morgan", morgan(ose()), tmp_path / "characters")
    page, errors = _page(browser, url, "morgan")
    page.get_by_role("tab", name="The Record").click()
    expect(page.get_by_test_id("movement-base")).to_have_text("60′")
    page.get_by_role("tab", name="Possessions").click()
    expect(page.get_by_test_id("slot-equipped")).to_have_text("6 / 9")
    expect(page.get_by_test_id("slot-packed")).to_have_text("4 / 16")
    expect(page.get_by_test_id("slot-fill")).to_have_text("4 items")
    page.get_by_test_id("slot-box").click()
    expect(page.get_by_test_id("slot-current-row")).to_contain_text("60′")
    assert not errors, errors


def test_buying_gear_stows_it_and_updates_the_counters(local_live, browser, tmp_path):
    _app, url = local_live
    save_character("hero", hero(ose(), coins=100, containers=[pack("backpack", "bp")]),
                   tmp_path / "characters")
    page, errors = _page(browser, url, "hero")
    page.get_by_role("tab", name="Possessions").click()
    expect(page.get_by_test_id("slot-equipped")).to_have_text("1 / 9")   # the purse
    expect(page.get_by_test_id("slot-packed")).to_have_text("0 / 16")
    page.get_by_role("button", name="Shop", exact=True).click()
    page.locator("#drawer-equip").get_by_label("Search items").fill("rope")
    # The shop's own data hooks, as tests/test_browser_materials.py uses them.
    page.locator("#drawer-equip tr.shop-row[data-item=rope_50ft] button[data-pick=buy]").click()
    expect(page.get_by_test_id("slot-packed")).to_have_text("1 / 16")
    expect(page.get_by_test_id("slot-equipped")).to_have_text("1 / 9")
    rope = [i for i in load_character("hero", tmp_path / "characters").items
            if i.catalog_id == "rope_50ft"]
    assert [i.location for i in rope] == [inside("bp")]
    assert not errors, errors


def test_company_list_and_mule_card_count_items(local_live, browser, tmp_path):   # review M9
    """A mule in slot mode: the Company row and its card count items (3
    crowbars + a 10' pole + a sack holding a rope = 6) against coin capacity /
    100 (4,000 cn = 40), and its pane has no cn column."""
    _app, url = local_live
    mule = StorageLocation(kind="animal", id="mule1")
    spec = hero(ose(), items=[item("crowbar", 3, at=mule), item("pole_10ft", at=mule),
                              item("rope_50ft", at=inside("sk"))],
                containers=[pack("sack_large", "sk", at=mule)])
    spec.animals = [AnimalInstance(instance_id="mule1", catalog_id="mule")]
    save_character("hero", spec, tmp_path / "characters")
    page, errors = _page(browser, url, "hero")
    page.get_by_role("tab", name="Possessions").click()
    page.get_by_text("Mule · 6 / 40 items").click()
    card = page.get_by_role("dialog", name="Mule — animal")
    expect(card).to_contain_text("load 6 / 40 items")
    expect(card.get_by_text("Crowbar")).to_be_visible()
    expect(card.locator(".inv-pane .w").first).to_be_hidden()
    assert not errors, errors
