"""Referee XP in a real browser: monster XP priced as the referee types and
confirmed; treasure handed out through Award party lands at once and its XP
waits as pending treasure until it is returned to base.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from tests.test_browser_award_picker import _campaign  # noqa: E402
from tests.test_browser_party_stash import _signed_in, live  # noqa: E402,F401


def _xp(app, character):
    from aose.models import CharacterSpec
    with app.state.database.connect() as conn:
        spec = conn.execute("SELECT spec FROM characters WHERE id=?", (character,)).fetchone()["spec"]
    return CharacterSpec.model_validate_json(spec).classes[0].xp


def test_monster_xp_and_treasure_returned_to_base(live, browser):
    app, url = live
    bob, _eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    cid, aid, character = _campaign(app)
    page = bob.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    start = _xp(app, character)

    # Monster XP: totals update while typing (paid at once, not held for town).
    with app.state.database.transaction() as conn:
        conn.execute("UPDATE campaigns SET monster_xp_timing='immediate' WHERE id=?", (cid,))
    page.goto(f"{url}/campaigns/{cid}/xp/monsters")
    page.check(f"input[name=participant][value='a:{aid}']")
    page.get_by_label("Monster 1 name").fill("Giant scorpion")
    page.get_by_label("Monster 1 Hit Dice").fill("4*")
    page.get_by_label("Monster 1 number").fill("2")
    expect(page.locator("[data-monster-total]")).to_contain_text("250 XP")
    page.get_by_role("button", name="Add monster").click()
    page.get_by_label("Monster 2 Hit Dice").fill("1")
    page.get_by_label("Monster 2 extraordinary peril").check()
    expect(page.locator("[data-monster-total]")).to_contain_text("265 XP")
    page.get_by_role("button", name="Preview award").click()
    page.wait_for_selector("h1:has-text('Preview award')")
    assert "Giant scorpion" in page.text_content("main")
    page.get_by_role("button", name="Confirm award").click()
    page.wait_for_selector("h1:has-text('Award receipt')")
    after_monsters = _xp(app, character)
    assert after_monsters > start

    # Award party: the coins land now; their XP is pending treasure.
    page.goto(f"{url}/campaigns/{cid}/awards/new")
    page.check(f"input[name=recipient][value='{aid}']")
    page.get_by_role("button", name="Allocate award").click()
    page.wait_for_selector("[data-treasure-xp]")
    page.fill("input[name=coin_gp]", "300")
    page.fill("input[name=treasure_name]", "Scorpion nest")
    expect(page.locator(f"input[name=treasure_participant][value='a:{aid}']")).to_be_checked()
    page.get_by_role("button", name="Preview exact award").click()
    page.wait_for_selector("[data-pending-treasure]")
    assert "300 XP for treasure" in page.text_content("[data-pending-treasure]")
    page.get_by_role("button", name="Confirm award").click()
    page.wait_for_selector("h1:has-text('Award receipt')")
    assert _xp(app, character) == after_monsters

    page.goto(f"{url}/campaigns/{cid}/xp/treasure")
    haul = page.locator("[data-shelf=pending] [data-haul]")
    expect(haul).to_have_count(1)
    expect(haul.locator("[data-haul-summary]")).to_contain_text("300 XP")
    haul.locator(".xp-return summary").click()
    haul.get_by_role("button", name="Preview award").click()
    page.wait_for_selector("h1:has-text('Preview award')")
    page.get_by_role("button", name="Confirm award").click()
    page.wait_for_selector("h1:has-text('Award receipt')")
    assert _xp(app, character) > after_monsters
    page.goto(f"{url}/campaigns/{cid}/xp/treasure")
    expect(page.locator("[data-shelf=awarded] [data-haul]")).to_have_count(1)
    assert errors == []


def test_award_fills_a_retainers_share_of_the_coins_and_the_referee_lowers_it(live, browser):
    """Eve's character and her half-share retainer: 300gp is 1.5 shares, so
    the page fills Wat's share with 100gp. The referee lowers it to 60gp; the
    other 240gp is the character's. Retainer XP is untouched."""
    from aose.characters.database import HostedCharacters
    from aose.characters.storage import load_character, save_character
    from aose.models.character import Retainer
    from tests.test_retainer_pay import _npc
    app, url = live
    bob, _eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    cid, aid, character = _campaign(app)
    store = HostedCharacters(app.state.database, "uid-eve", app.state.games)
    pc = load_character(character, store)
    pc.retainers = [Retainer(id="wat", spec=_npc("Wat"), loyalty=7, share="half")]
    save_character(character, pc, store)
    gp = lambda spec: sum(c.count for c in spec.coins if c.denom == "gp" and c.location.kind == "carried")
    before = gp(pc)

    page = bob.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/campaigns/{cid}/awards/new")
    page.check(f"input[name=recipient][value='{aid}']")
    page.get_by_role("button", name="Allocate award").click()
    page.wait_for_selector("[data-treasure-xp]")
    page.select_option("select[name=coin_mode]", "pool")
    page.fill("input[name=coin_gp]", "300")
    share = page.locator("[data-retainer-share=wat] input[name^=coin_ret_gp]")
    expect(share).to_have_value("100")
    share.fill("60")
    expect(page.locator("[data-coin-summary]")).to_contain_text("GP: 60 to retainers, 240 each, 0 left")
    page.get_by_role("button", name="Preview exact award").click()
    page.wait_for_selector("[data-retainer-coins]")
    page.get_by_role("button", name="Confirm award").click()
    page.wait_for_selector("h1:has-text('Award receipt')")
    pc = load_character(character, store)
    assert gp(pc) == before + 240
    assert gp(pc.retainers[0].spec) == 60 and pc.retainers[0].spec.classes[0].xp == 0
    assert errors == []
