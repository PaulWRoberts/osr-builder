"""The sheet's Market and Workshop in a real browser: the purse counts the
coins on the person (a belt pouch included, DPB p19), every purchase lands on
this visit's receipt, Return gives the full price back, and closing the
drawer ends the visit (no refunds after that, only selling).
Needs Playwright's Chromium; skips when it is missing."""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from aose.characters import load_character, save_character  # noqa: E402
from aose.data.games import Games, pinned_spec  # noqa: E402
from aose.models import (  # noqa: E402
    CharacterSpec, ClassEntry, CoinStack, ContainerInstance, RuleSet)
from aose.models.storage import StorageLocation  # noqa: E402
from aose.paths import DATA_ROOT  # noqa: E402
from tests.slot_helpers import hero, ose  # noqa: E402
from tests.test_browser_dolmenwood import live_server  # noqa: E402,F401

DRAWER = "#drawer-equip"


def _open_market(browser, url, char_id):
    page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/character/{char_id}")
    page.get_by_role("tab", name="Possessions").click()
    page.get_by_role("button", name="Shop", exact=True).click()
    drawer = page.get_by_role("dialog", name="Market and Workshop")
    expect(drawer).to_be_visible()
    return page, drawer, errors


def test_buy_return_and_done(live_server, browser, tmp_path):
    characters = tmp_path / "characters"
    save_character("hero", hero(ose(), coins=50, encumbrance="detailed"), characters)
    page, drawer, errors = _open_market(browser, live_server, "hero")
    purse = drawer.get_by_test_id("shop-purse")
    expect(purse).to_contain_text("50 gp")

    # Buy a 50' rope (1 gp, PB p124): the purse and "spent" follow.
    drawer.get_by_label("Search items").fill("rope")
    with page.expect_response(lambda r: r.url.endswith("/acquire")):
        drawer.locator("button[data-pick=buy][data-item=rope_50ft]").click()
    expect(purse).to_contain_text("49 gp")
    expect(drawer.get_by_test_id("shop-spent")).to_have_text("spent 1 gp")

    # The receipt lists it; Return gives the whole gold piece back.
    drawer.get_by_role("button", name="Receipt (1)").click()
    receipt = drawer.get_by_role("region", name="Receipt")
    expect(receipt.get_by_role("listitem")).to_have_count(1)
    with page.expect_response(lambda r: r.url.endswith("/acquire/return")):
        receipt.get_by_role("button", name="Return Rope (50') for 1 gp").click()
    expect(purse).to_contain_text("50 gp")
    expect(receipt.get_by_role("listitem")).to_have_count(0)
    spec = load_character("hero", characters)
    assert sum(c.count for c in spec.coins if c.denom == "gp") == 50
    assert not any(i.catalog_id == "rope_50ft" for i in spec.items)

    # Buy it again and close the drawer: the visit ends, the rope is kept.
    with page.expect_response(lambda r: r.url.endswith("/acquire")):
        drawer.locator("button[data-pick=buy][data-item=rope_50ft]").click()
    with page.expect_response(lambda r: r.url.endswith("/acquire/done")):
        drawer.get_by_role("button", name="Done").click()
    spec = load_character("hero", characters)
    assert spec.shop_visit == []
    assert [i.catalog_id for i in spec.items if i.catalog_id == "rope_50ft"] == ["rope_50ft"]
    assert sum(c.count for c in spec.coins if c.denom == "gp") == 49
    assert not errors, errors


def test_dolmenwood_purse_spends_the_belt_pouch(live_server, browser, tmp_path):
    dw = Games.load(DATA_ROOT).get("dolmenwood")
    pouch = StorageLocation(kind="container", id="pouch")
    spec = pinned_spec(CharacterSpec(
        name="Ysolde", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        alignment="neutral", ruleset=RuleSet(game="dolmenwood"),
        containers=[ContainerInstance(instance_id="pouch", catalog_id="belt_pouch")],
        coins=[CoinStack(denom="gp", count=13, location=pouch)]), dw)
    characters = tmp_path / "characters"
    save_character("ysolde", spec, characters)
    page, drawer, errors = _open_market(browser, live_server, "ysolde")

    # The kit's gold sits in the belt pouch (DPB p19) and the purse counts it.
    purse = drawer.get_by_test_id("shop-purse")
    expect(purse).to_contain_text("13 gp")
    drawer.get_by_label("Search items").fill("torches")
    buy = drawer.locator("button[data-pick=buy][data-item=torches]")
    expect(buy).to_be_enabled()
    with page.expect_response(lambda r: r.url.endswith("/acquire")):
        buy.click()
    expect(purse).to_contain_text("12 gp")
    stored = load_character("ysolde", characters)
    assert [(c.count, c.location.id) for c in stored.coins] == [(12, "pouch")]
    assert not errors, errors
