"""The referee's session flow in a real browser (spec 2026-12-14-session-xp-flow):
start a session, end a fight from its encounter (Monster XP held for town),
record treasure, then Back in town divides everything once between the
survivors, by the book or per fight; and dividing a treasure recorded by hand
through Award party makes no second haul, its odd coins going to the stash.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import math
import re

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from tests.test_browser_award_picker import _campaign  # noqa: E402
from tests.test_browser_party_stash import _signed_in, live  # noqa: E402,F401


def _spec(app, aid):
    from tests.test_referee_xp import _spec as spec
    return spec(app, aid)


def _xp_service(app):
    from aose.campaigns.treasure_xp import XpService
    return XpService(app.state.database, app.state.games.get("ose"))


def _gain(app, spec, share):
    """What ``share`` XP lands as for a one-class character (prime requisite)."""
    from aose.engine import leveling
    data = app.state.games.get("ose")
    cls = data.classes[spec.classes[0].class_id]
    return math.floor(share * (1 + leveling.xp_adjustment_pct(spec, data, cls) / 100) + 1e-9)


def test_session_end_fight_and_back_in_town(live, browser):
    from tests.test_referee_xp import _hire
    app, url = live
    bob, _eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    cid, aid, _character = _campaign(app)
    wat = _hire(app, aid, "Wat")                     # Eve's character hires a retainer
    pc = _spec(app, aid)
    name = pc.name
    pc_key, wat_key = f"a:{aid}", f"r:{aid}:{wat}"
    page = bob.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    # Start a session in a new adventure from the roster's Play group.
    page.goto(f"{url}/campaigns/{cid}")
    page.get_by_role("link", name="Start session").click()
    page.get_by_label("Adventure name").fill("The Goblin Warren")
    page.get_by_role("button", name="Start session").click()
    expect(page.get_by_role("heading", level=1)).to_have_text("Session 1 · The Goblin Warren")
    expect(page.get_by_label(f"{name} attendance")).to_have_value("present")

    # An encounter: one ogre (HD 4+1: 125 XP), the whole party, the ogre slain.
    page.get_by_role("link", name="+ New encounter").click()
    page.get_by_label("Name").fill("Ogre lair")
    page.get_by_role("button", name="Create encounter").click()
    page.wait_for_selector("h1:has-text('Ogre lair')")
    page.get_by_label("Monster name").fill("Ogre")
    page.get_by_label("Hit Dice").fill("4+1")
    page.get_by_role("button", name="Add monster").click()
    page.get_by_role("button", name="Bring in the whole party").click()
    ogre = page.get_by_role("article", name="Ogre 1")
    ogre.get_by_label("Ogre 1 hit points change").fill("-60")
    ogre.get_by_role("button", name="Apply hit points to Ogre 1").click()
    expect(page.get_by_role("button", name="Defeated (1)")).to_be_visible()

    # End fight: Wat was held back; the XP is held for Back in town.
    page.locator("header").get_by_role("button", name="End fight").click()
    dialog = page.get_by_role("dialog", name="End fight: Ogre lair")
    expect(dialog.get_by_label(re.compile(name))).to_be_checked()
    dialog.get_by_label(re.compile(r"\bWat\b")).uncheck()
    expect(dialog.locator("[data-end-fight-xp]")).to_have_text("125 XP goes to the adventure tally.")
    dialog.get_by_role("button", name="End fight").click()
    expect(page.get_by_role("heading", level=1)).to_have_text("Session 1 · The Goblin Warren")
    expect(page.locator("[data-tally]")).to_contain_text("125 XP")
    assert _spec(app, aid).classes[0].xp == pc.classes[0].xp           # nothing paid yet
    # The encounter list shows it ended; its page offers Reopen.
    expect(page.get_by_role("list", name="Ended encounters")).to_contain_text("Ogre lair")

    # Treasure found by both while the session runs joins the adventure.
    _xp_service(app).create(cid, "uid-bob", name="Ogre's chest", participants=[pc_key, wat_key],
                            entries=[{"kind": "coins", "label": "Coins", "coins": {"gp": 300}}])
    page.reload()
    expect(page.locator("[data-tally]")).to_contain_text("425 XP")
    timeline = page.locator("[data-timeline]")
    expect(timeline.get_by_role("button", name=re.compile("^Wat at Ogre lair: held back"))).to_be_visible()

    # Back in town: by the book 425 / 2 = 212 each, 1 left over.
    page.get_by_role("link", name="Back in town").first.click()
    expect(page.get_by_role("heading", level=1)).to_have_text("Back in town: The Goblin Warren")
    shares = page.locator("[data-town-shares]")
    expect(shares.locator(f"[data-share='{pc_key}'] [data-share-xp]")).to_have_text("212")
    expect(shares.locator(f"[data-share='{wat_key}'] [data-gains]")).to_have_text("106")
    expect(page.locator("[data-town-summary]")).to_have_text("425 XP / 2 = 212 each, 1 left over (dropped).")

    # Per fight: the ogre is the PC's alone; the chest is shared.
    page.get_by_label("Per fight: each fight shared by who was in it").check()
    expect(shares.locator(f"[data-share='{pc_key}'] [data-share-xp]")).to_have_text("275")
    expect(shares.locator(f"[data-share='{wat_key}'] [data-share-xp]")).to_have_text("150")
    expect(shares.locator(f"[data-share='{wat_key}'] [data-gains]")).to_have_text("75")

    page.get_by_role("button", name="Preview award").click()
    page.wait_for_selector("h1:has-text('Preview award')")
    breakdown = page.locator("[data-town-breakdown]")
    expect(breakdown).to_contain_text("Per fight")
    pc_gain, wat_gain = _gain(app, pc, 275), _gain(app, pc.retainers[0].spec, 150 // 2)
    expect(breakdown.locator(f"[data-breakdown='{pc_key}'] [data-breakdown-gains]")).to_have_text(f"{pc_gain:,}")
    page.get_by_role("button", name="Confirm award").click()
    page.wait_for_selector("h1:has-text('Award receipt')")
    after = _spec(app, aid)
    assert after.classes[0].xp == pc.classes[0].xp + pc_gain
    assert after.retainers[0].spec.classes[0].xp == pc.retainers[0].spec.classes[0].xp + wat_gain
    # Everything is home: nothing pending, the adventure closed.
    page.goto(f"{url}/campaigns/{cid}/session")
    expect(page.locator("[data-tally]")).to_contain_text("0 hauls not yet home")
    assert errors == []


def test_divide_a_recorded_treasure_with_odd_coins_to_the_stash(live, browser):
    from aose.campaigns.party_stash import PartyStashService
    from tests.test_session_xp_flow import _pc
    app, url = live
    bob, _eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    cid, aid, _character = _campaign(app)
    mira = _pc(app, cid, "uid-eve", "Mira")
    haul = _xp_service(app).create(cid, "uid-bob", name="Silver hoard", participants=[f"a:{aid}", f"a:{mira}"],
                                   entries=[{"kind": "coins", "label": "Coins", "coins": {"gp": 301}}])
    gp = lambda spec: sum(c.count for c in spec.coins if c.denom == "gp" and c.location.kind == "carried")
    before = gp(_spec(app, aid)), gp(_spec(app, mira))
    page = bob.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    page.goto(f"{url}/campaigns/{cid}/xp/treasure")
    page.get_by_role("link", name="Divide this treasure: Silver hoard").click()
    expect(page.locator("[data-dividing]")).to_have_text("Dividing Silver hoard")
    page.check(f"input[name=recipient][value='{aid}']")
    page.check(f"input[name=recipient][value='{mira}']")
    page.get_by_role("button", name="Allocate award").click()
    expect(page.locator("[data-dividing]")).to_contain_text("this award makes no new treasure record")
    expect(page.locator("input[name=coin_gp]")).to_have_value("301")
    expect(page.get_by_label("The party stash")).to_be_checked()
    expect(page.locator("[data-coin-summary]")).to_contain_text("GP: 150 each, 1 left over to the party stash")
    expect(page.get_by_label("Record as found treasure")).to_have_count(0)
    page.get_by_role("button", name="Preview exact award").click()
    page.wait_for_selector("[data-award-stash]")
    page.get_by_role("button", name="Confirm award").click()
    page.wait_for_selector("h1:has-text('Award receipt')")

    assert (gp(_spec(app, aid)), gp(_spec(app, mira))) == (before[0] + 150, before[1] + 150)
    stash = PartyStashService(app.state.database, app.state.games.get("ose")).view(cid, "uid-bob")
    assert [(e["name"], e["count"]) for e in stash["entries"] if e["category"] == "coin"] == [("gp", 1)]
    page.goto(f"{url}/campaigns/{cid}/xp/treasure")
    hauls = page.locator("[data-haul]")
    expect(hauls).to_have_count(1)                                   # still only the one haul
    expect(page.locator(f"[data-shelf=pending] [data-haul='{haul['id']}']")).to_contain_text("Award that divided it")
    expect(page.get_by_role("link", name="Divide this treasure: Silver hoard")).to_have_count(0)
    assert errors == []
