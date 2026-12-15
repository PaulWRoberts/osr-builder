"""GM awards in a real browser: the shared shop picker fills a recipient's lot.

The award page hosts one ``AcquisitionLot`` per recipient; "Add items for …"
opens the same ``ShopPicker`` the sheet uses, in an overlay.  Picks land in the
lot unidentified, post as JSON acquisition lines, and arrive on the player's
sheet through preview → confirm.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from tests.conftest import create_campaign_as, request_join_as  # noqa: E402
from tests.test_browser_party_stash import _signed_in, live  # noqa: E402,F401
from tests.test_campaign_routes import complete_created_character, seeded_id  # noqa: E402

PICKER = "#drawer-award-picker"


def _campaign(app):
    """Bob referees; Eve plays her seeded character."""
    from aose.campaigns.service import CampaignService
    service = CampaignService(app.state.database)
    cid = create_campaign_as(service, "uid-bob", "The Black March", "Bob")["id"]
    token = service.invite(cid, "uid-bob")["token"]
    request = request_join_as(service, token, "uid-eve", "Eve")
    service.review_join(cid, "uid-bob", request["id"], True)
    character = seeded_id(app, "uid-eve")
    aid = complete_created_character(app, cid, "uid-eve", character)["id"]
    return cid, aid, character


def test_gm_awards_arrows_and_enchanted_sword_from_picker(live, browser):
    from aose.characters.database import HostedCharacters
    from aose.characters.storage import load_character
    app, url = live
    bob, eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))  # signing in seeds examples
    cid, aid, character = _campaign(app)
    name = load_character(character, HostedCharacters(app.state.database, "uid-eve")).name

    page = bob.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/campaigns/{cid}/awards/new")
    page.check(f"input[name=recipient][value='{aid}']")
    page.get_by_role("button", name="Allocate award").click()
    page.get_by_role("button", name=f"Add items for {name}").click()
    page.wait_for_selector(f"{PICKER}.on")
    assert page.text_content(f"{PICKER} h3") == f"Add items for {name}"

    # Shop: search, add a quiver — the lot row counts arrows, not quivers.
    page.fill(f"{PICKER} #shop-search", "arrow")
    page.click(f"{PICKER} button[data-pick=add][data-item=arrow]")
    lot = f"[data-lot='{aid}']"
    count = page.locator(f"{lot} [data-lot-line=catalog] input[type=number]")
    assert count.input_value() == "20"

    # Enchant: Sword +1 arrives unidentified unless the GM ticks it.
    page.click(f"{PICKER} [data-tab=enchant]")
    page.select_option(f"{PICKER} #ench-select", "sword_plus_1")
    page.select_option(f"{PICKER} #ench-base-select", "sword")
    page.click(f"{PICKER} button[data-pick=enchanted]")
    assert page.text_content(f"{PICKER} [data-lot-size]") == "2 in award"
    page.click(f"{PICKER} [data-close]")
    page.wait_for_selector(f"{PICKER}.on", state="detached")
    sword = page.locator(f"{lot} [data-lot-line=enchanted]")
    assert "Sword +1" in sword.text_content()
    assert not sword.locator("input[type=checkbox]").is_checked()
    sword.locator("input.acq-appearance").fill("a notched blade")

    # A refused preview is toasted, naming the character; the page and its lot stay.
    page.evaluate("""(aid) => {
        const input = document.querySelector(`input[name="lines_${aid}"]`);
        const lines = JSON.parse(input.value);
        lines[0].count = 0;
        input.value = JSON.stringify(lines);
    }""", aid)
    page.evaluate("() => document.querySelector('[data-award-form]').requestSubmit()")
    page.locator(".app-toast", has_text=f"{name}: ").wait_for()
    assert page.locator(f"{lot} [data-lot-line]").count() == 2
    assert sword.locator("input.acq-appearance").input_value() == "a notched blade"
    # the lot re-serialises from its rows on the next edit
    for value in ("21", "20"):
        count.fill(value)
        count.dispatch_event("change")
    assert '"count":20' in page.locator(f"input[name='lines_{aid}']").input_value()

    page.get_by_role("button", name="Preview exact award").click()
    page.get_by_role("button", name="Confirm award").click()
    page.wait_for_selector("h1:has-text('Award receipt')")
    assert "Arrows (quiver of 20) × 20" in page.text_content("main")
    assert not errors, errors

    spec = load_character(character, HostedCharacters(app.state.database, "uid-eve"))
    arrows = sum(i.count for i in spec.items if i.catalog_id == "arrow" and not i.enchantment_id)
    held = next(i for i in spec.items if i.enchantment_id == "sword_plus_1")
    assert not held.identified and held.appearance == "a notched blade"

    sheet = eve.new_page()
    sheet.goto(f"{url}/character/{character}")
    sheet.wait_for_selector("text=a notched blade (unidentified)")
    text = sheet.text_content("main")
    assert "Sword +1" not in text
    assert arrows >= 20 and "Arrows (quiver of 20)" in text
    bob.close()
    eve.close()


def test_award_picker_names_the_character_and_clamps_the_count(live, browser):
    from aose.characters.database import HostedCharacters
    from aose.characters.storage import load_character, save_character
    app, url = live
    bob = _signed_in(browser, url, "bob")
    _signed_in(browser, url, "eve").close()  # signing in seeds Eve's character
    cid, aid, character = _campaign(app)
    owner = HostedCharacters(app.state.database, "uid-eve", app.state.games)
    spec = load_character(character, owner)
    spec.classes[0].class_id = "thief"  # no plate mail for a thief
    save_character(character, spec, owner)

    page = bob.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/campaigns/{cid}/awards/new")
    page.check(f"input[name=recipient][value='{aid}']")
    page.get_by_role("button", name="Allocate award").click()
    page.get_by_role("button", name=f"Add items for {spec.name}").click()
    page.wait_for_selector(f"{PICKER}.on")

    # The tooltip speaks of the recipient, not of "your" class.
    why = page.locator(f"{PICKER} tr[data-detail-for$='-plate_mail'] .not-usable-why")
    page.fill(f"{PICKER} #shop-search", "plate mail")   # every category starts folded here
    page.locator(f"{PICKER} tr.shop-row[data-item=plate_mail] button.row-name").click()
    expect(why).to_have_text("Not usable. This character's class cannot use this item.")
    expect(page.locator(PICKER).get_by_text("Your class cannot use this item")).to_have_count(0)

    # A count past the limit shows the clamped number it will post.
    page.fill(f"{PICKER} #shop-search", "arrow")
    page.click(f"{PICKER} button[data-pick=add][data-item=arrow]")
    page.click(f"{PICKER} [data-close]")
    page.wait_for_selector(f"{PICKER}.on", state="detached")
    count = page.locator(f"[data-lot='{aid}'] [data-lot-line=catalog] input[type=number]")
    # (the second and fourth leave the lot's count unchanged: no re-render helps)
    for typed, shown in (("5000", "1000"), ("7000", "1000"), ("0", "1"), ("-3", "1")):
        count.fill(typed)
        count.dispatch_event("change")
        assert count.input_value() == shown, typed
        assert f'"count":{shown}' in page.locator(f"input[name='lines_{aid}']").input_value()
    assert not errors, errors
    bob.close()
