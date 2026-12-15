"""A treasure package in a real browser: built, awarded to the party stash and a
character, seen by a player without its secrets, and reversed.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from tests.test_browser_award_picker import PICKER, _campaign  # noqa: E402
from tests.test_browser_party_stash import _signed_in, live  # noqa: E402,F401


def test_referee_builds_package_awards_to_stash_and_character_and_reverses(live, browser):
    from aose.characters.database import HostedCharacters
    from aose.characters.storage import load_character
    app, url = live
    bob, eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))  # signing in seeds examples
    cid, aid, character = _campaign(app)
    name = load_character(character, HostedCharacters(app.state.database, "uid-eve")).name

    page = bob.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    # Build the package.
    page.goto(f"{url}/campaigns/{cid}/packages/new")
    page.fill("input[name=name]", "Goblin hoard")
    page.fill("input[name=coin_gp]", "60")
    page.click("[data-drawer=drawer-award-picker]")
    page.wait_for_selector(f"{PICKER}.on")
    page.fill(f"{PICKER} #shop-search", "arrow")
    page.click(f"{PICKER} button[data-pick=add][data-item=arrow]")
    page.fill(f"{PICKER} input[aria-label='Custom item']", "Deed to the mill")
    page.click(f"{PICKER} button[data-pick=possession]")
    page.click(f"{PICKER} [data-tab=enchant]")
    page.select_option(f"{PICKER} #ench-select", "sword_plus_1")
    page.select_option(f"{PICKER} #ench-base-select", "sword")
    page.click(f"{PICKER} button[data-pick=enchanted]")
    page.click(f"{PICKER} [data-close]")
    page.wait_for_selector(f"{PICKER}.on", state="detached")
    lot = page.locator("[data-lot=package]")
    expect(lot.locator("[data-lot-line]")).to_have_count(3)
    lot.locator("[data-lot-line=enchanted] input.acq-appearance").fill("silver-chased")
    page.get_by_role("button", name="Create package").click()
    page.wait_for_selector("[data-package] >> text=Goblin hoard")
    summary = page.locator("[data-package-summary]").first.text_content()
    assert "60 gp" in summary and "3 items" in summary

    # Award it to Eve's character and the party stash.
    page.get_by_role("link", name="Award").first.click()
    page.wait_for_selector("[data-awarding-package]")
    page.check(f"input[name=recipient][value='{aid}']")
    page.check("input[name=stash]")
    page.get_by_role("button", name="Allocate award").click()
    page.wait_for_selector("h1:has-text('Allocate award')")
    stash_lot = page.locator("[data-lot=stash]")
    expect(stash_lot.locator("[data-lot-line]")).to_have_count(3)  # the package starts with the stash
    stash_lot.locator("[data-lot-line=catalog] select.acq-move").select_option(label=name)
    eve_lot = page.locator(f"[data-lot='{aid}']")
    expect(eve_lot.locator("[data-lot-line=catalog]")).to_have_count(1)
    expect(stash_lot.locator("[data-lot-line]")).to_have_count(2)

    page.get_by_role("button", name="Preview exact award").click()
    page.wait_for_selector("h1:has-text('Preview award')")
    assert page.locator("[data-leftovers]").count() == 0  # nothing was removed
    page.get_by_role("button", name="Confirm award").click()
    page.wait_for_selector("h1:has-text('Award receipt')")
    assert "Goblin hoard" in page.text_content("main")

    # Eve: the arrows are on her sheet; the stash shows the disguise, never the name.
    sheet = eve.new_page()
    sheet.goto(f"{url}/character/{character}")
    sheet.wait_for_selector("text=Arrows (quiver of 20)")
    roster = eve.new_page()
    roster.goto(f"{url}/campaigns/{cid}")
    roster.wait_for_selector("#party-stash")
    stash_text = roster.text_content("#party-stash")
    assert "silver-chased" in stash_text and "Deed to the mill" in stash_text
    assert "Sword +1" not in stash_text
    assert "30 gp" in stash_text  # the pool of 60 gp splits between the character and the stash
    log = roster.locator("#party-stash h2:has-text('Recent') + ul li")
    expect(log).to_have_count(1)
    log_text = log.text_content()
    assert log.locator("strong").text_content() == "The referee", log_text
    assert "silver-chased (unidentified)" in log_text and "Deed to the mill" in log_text, log_text
    assert "Sword +1" not in log_text, log_text

    # Bob reverses from the receipt; the stash empties.
    page.get_by_text("Correct this award").click()
    page.get_by_role("button", name="Reverse entire award").click()
    page.wait_for_selector("h1:has-text('Award reversed')")
    roster.reload()
    roster.wait_for_selector("#party-stash")
    roster.wait_for_selector("#party-stash .bar .meta:has-text('0 things')")
    assert roster.locator("#party-stash .gbody > p:has-text('Empty.')").count() == 1
    assert not errors, errors
    bob.close()
    eve.close()


def test_package_delete_asks_first(live, browser):
    from aose.campaigns.packages import PackagesService
    app, url = live
    bob = _signed_in(browser, url, "bob")
    _signed_in(browser, url, "eve").close()
    cid, _, _ = _campaign(app)
    PackagesService(app.state.database, app.state.games.get("ose")).create(cid, "uid-bob", name="Goblin hoard")
    page = bob.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/campaigns/{cid}/packages")
    page.wait_for_selector("[data-package] >> text=Goblin hoard")
    asked = []

    def answer(dialog, accept):
        asked.append(dialog.message)
        dialog.accept() if accept else dialog.dismiss()

    page.once("dialog", lambda d: answer(d, False))
    page.get_by_role("button", name="Delete Goblin hoard").click()
    page.wait_for_timeout(300)
    assert asked and "Goblin hoard" in asked[0], asked
    assert page.locator("[data-package]").count() == 1          # dismissed: nothing deleted
    page.once("dialog", lambda d: answer(d, True))
    page.get_by_role("button", name="Delete Goblin hoard").click()
    page.wait_for_selector("[data-package]", state="detached")
    assert len(asked) == 2
    assert PackagesService(app.state.database, app.state.games.get("ose")).list(cid, "uid-bob")["ready"] == []
    assert not errors, errors
    bob.close()
