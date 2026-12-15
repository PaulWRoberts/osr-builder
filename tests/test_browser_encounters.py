"""Referee encounters in a real browser: pick monsters from the catalogue by
book, track their hit points, roll an attack, and hand the defeated ones to
Monster XP, which prices them from their Hit Dice.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from tests.test_browser_award_picker import _campaign  # noqa: E402
from tests.test_browser_party_stash import _signed_in, live  # noqa: E402,F401


def test_encounter_from_the_catalogue_to_monster_xp(live, browser):
    app, url = live
    bob, _eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    cid, aid, _character = _campaign(app)
    page = bob.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    page.goto(f"{url}/campaigns/{cid}")
    page.get_by_role("link", name="Encounters").click()
    page.get_by_label("Name").fill("Warren mouth")
    page.get_by_role("button", name="Create encounter").click()
    page.wait_for_selector("h1:has-text('Warren mouth')")

    # Pick from one book: Carcass Crawler 4 holds the grue.
    page.get_by_label("Source book").select_option(label="Carcass Crawler Issue 4 (8)")
    expect(page.locator("[data-pick]")).to_have_count(8)
    page.get_by_label("Search monsters").fill("grue")
    page.locator("[data-pick=grue]").click()
    page.get_by_label("Number to add").fill("2")
    page.get_by_label("Hit points", exact=True).select_option("average")
    page.get_by_role("button", name="Add Grue").click()
    first = page.get_by_role("article", name="Grue 1")
    expect(first.locator("[data-hp]")).to_have_text("27")      # 6* (27hp)
    expect(page.get_by_role("article", name="Grue 2")).to_be_visible()
    expect(first).to_contain_text("THAC0 14 [+5]")

    # Damage takes it down; it is defeated at 0 and folds into "Defeated (1)".
    first.get_by_label("Grue 1 hit points change").fill("-30")
    first.get_by_role("button", name="Apply hit points to Grue 1").click()
    page.get_by_role("button", name="Defeated (1)").click()
    expect(first.locator("[data-hp]")).to_have_text("-3")
    expect(first).to_contain_text("Grue 1 defeated")
    expect(page.locator("[data-log] li").first).to_have_text("Grue 1 takes 30 damage: 27 → -3 hp — defeated")

    # An attack roll is thrown and logged against the target AC.
    page.get_by_label("Target AC (descending)").fill("4")
    page.get_by_role("article", name="Grue 2").get_by_role("button", name="Grue 2 bite attack roll").click()
    expect(page.locator("[data-log] li").first).to_contain_text("Grue 2: bite attack: 1d20")
    expect(page.locator("[data-log] li").first).to_contain_text("vs AC 4")

    # A typed monster still works beside the catalogue.
    page.get_by_label("Monster name").fill("Cave orc")
    page.get_by_label("Hit Dice").fill("1")
    page.get_by_role("button", name="Add monster").click()
    orc = page.get_by_role("article", name="Cave orc 1")
    expect(orc).to_contain_text("THAC0 19 [+0]")
    hp = int(orc.locator("[data-hp]").text_content())
    assert 1 <= hp <= 8

    # Monster XP opens with the defeated grue, priced from 6*: 500 XP.
    # End fight prices it here; the Monster XP page (for pricing by hand) opens by URL.
    expect(page.get_by_role("link", name="Monster XP for this encounter")).to_have_count(0)
    page.goto(page.url.split("?")[0].replace("/encounters/", "/xp/monsters?encounter="))
    page.wait_for_selector("[data-from-encounter]")
    expect(page.get_by_label("Monster 1 name")).to_have_value("Grue")
    expect(page.get_by_label("Monster 1 Hit Dice")).to_have_value("6*")
    expect(page.locator("[data-monster-row]")).to_have_count(1)
    page.check(f"input[name=participant][value='a:{aid}']")
    expect(page.locator("[data-monster-total]")).to_contain_text("500 XP")
    assert errors == []


def test_an_ascending_ac_campaign_reads_and_rolls_ascending(live, browser):
    import json
    import re
    app, url = live
    bob, _eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    cid, _aid, _character = _campaign(app)
    with app.state.database.transaction() as conn:          # the campaign plays ascending AC
        row = conn.execute("SELECT ruleset FROM campaigns WHERE id=?", (cid,)).fetchone()
        conn.execute("UPDATE campaigns SET ruleset=? WHERE id=?",
                     (json.dumps({**json.loads(row["ruleset"]), "ac_system": "ascending"}), cid))
    page = bob.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/campaigns/{cid}")
    page.get_by_role("link", name="Encounters").click()
    page.get_by_label("Name").fill("Road ambush")
    page.get_by_role("button", name="Create encounter").click()
    page.wait_for_selector("h1:has-text('Road ambush')")

    # The typed AC is ascending, and the block reads ascending: AC 14, +0 to hit.
    page.get_by_label("Monster name").fill("Bandit")
    page.get_by_label("Hit Dice").fill("1")
    page.get_by_label("AC (ascending)").fill("14")
    page.get_by_role("button", name="Add monster").click()
    bandit = page.get_by_role("article", name="Bandit 1")
    expect(bandit).to_contain_text(re.compile(r"HD 1 · AC 14 · Attack \+0"))

    # An attack against the party's ascending AC 15 hits on 15 or more.
    page.get_by_label("Target AC (ascending)").fill("15")
    bandit.get_by_role("button", name="Bandit 1 attack attack roll").click()
    entry = page.locator("[data-log] li").first
    expect(entry).to_contain_text("vs AC 15")
    natural = int(re.search(r"1d20 → (\d+)", entry.text_content()).group(1))
    verdict = "hit" if natural == 20 or (natural != 1 and natural >= 15) else "miss"
    expect(entry).to_contain_text(f"{verdict} vs AC 15")
    assert errors == []


def test_the_party_joins_the_turn_order_with_linked_hit_points(live, browser):
    """Bob brings Eve's character into a fight: damage lands on her sheet,
    group initiative orders the sides, and Next turn steps through them."""
    from aose.characters.database import HostedCharacters
    from aose.characters.storage import load_character
    from aose.engine.hp import current_hp
    app, url = live
    bob, _eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    cid, aid, character = _campaign(app)
    page = bob.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/campaigns/{cid}/encounters")
    page.get_by_label("Name").fill("Bridge toll")
    page.get_by_role("button", name="Create encounter").click()
    page.wait_for_selector("h1:has-text('Bridge toll')")

    page.get_by_label("Monster name").fill("Troll")
    page.get_by_label("Hit Dice").fill("6+3")
    page.get_by_role("button", name="Add monster").click()
    page.get_by_role("button", name="Bring in the whole party").click()
    owner = HostedCharacters(app.state.database, "uid-eve")
    spec = load_character(character, owner)
    member = page.get_by_role("article", name=spec.name)
    start = int(member.locator("[data-hp]").text_content())

    member.get_by_label(f"{spec.name} hit points change").fill("1")
    member.get_by_label(f"{spec.name} hit points change").press("Enter")
    expect(member.locator("[data-hp]")).to_have_text(str(start - 1))
    data = app.state.games.get("ose")
    assert current_hp(load_character(character, owner), data) == start - 1   # on her sheet

    # Group initiative: the troll's side wins, so it goes first.
    page.get_by_label("Party initiative").fill("2")
    page.get_by_label("Monsters initiative").fill("5")
    page.get_by_role("button", name="Set initiative").click()
    rows = page.locator("[data-tracker] [data-combatant]")
    expect(rows.first).to_contain_text("Troll 1")
    expect(rows.nth(1)).to_contain_text(spec.name)
    page.get_by_role("button", name="Start combat").click()
    expect(page.locator("[data-tracker] .bar")).to_contain_text("Round 1 · Troll 1's turn")
    page.get_by_role("button", name="Next turn").click()
    expect(page.locator("[data-tracker] .bar")).to_contain_text(f"Round 1 · {spec.name}'s turn")
    page.get_by_role("button", name="Next turn").click()   # a new round clears initiative
    expect(page.locator("[data-tracker] .bar")).to_contain_text("Round 2")
    expect(page.get_by_label("Troll 1 initiative")).to_have_value("")
    assert errors == []


def _fight(page, url, cid, name):
    """A new encounter with three goblins (4 hp each) and an ogre (18 hp),
    the whole party in, combat started."""
    page.goto(f"{url}/campaigns/{cid}/encounters")
    page.get_by_label("Name").fill(name)
    page.get_by_role("button", name="Create encounter").click()
    page.wait_for_selector(f"h1:has-text('{name}')")
    for monster, hd, count in (("Goblin", "1", "3"), ("Ogre", "4", "1")):
        page.get_by_label("Monster name").fill(monster)
        page.get_by_label("Hit Dice").fill(hd)
        page.get_by_label("Number", exact=True).fill(count)
        page.get_by_label("Hit points for typed monsters").select_option("average")
        page.get_by_role("button", name="Add monster").click()
        expect(page.get_by_role("article", name=f"{monster} {count}")).to_be_visible()
    page.get_by_role("button", name="Bring in the whole party").click()
    expect(page.locator("[data-party-member]")).to_have_count(1)
    page.get_by_role("button", name="Start combat").click()
    expect(page.locator("[data-runbar]")).to_contain_text("Round 1")


def test_run_mode_quick_hit_points_and_ticked_damage(live, browser):
    """Once combat starts the page runs: monsters right after the turn order;
    the quick field damages, heals and sets; ticked goblins take one hit."""
    app, url = live
    bob, _eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    cid, _aid, _character = _campaign(app)
    page = bob.new_page()
    page.set_viewport_size({"width": 390, "height": 844})
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    _fight(page, url, cid, "Ogre den")

    # Run mode: no add panels; turn order, monsters, party, log in that order.
    expect(page.get_by_role("link", name="Run")).to_have_attribute("aria-current", "page")
    expect(page.locator("[data-catalogue]")).to_have_count(0)
    tops = [page.locator(sel).bounding_box()["y"]
            for sel in ("[data-tracker]", "[data-monsters]", "[data-party]", "[data-log]")]
    assert tops == sorted(tops), tops

    ogre = page.get_by_role("article", name="Ogre 1")
    hp = ogre.locator("[data-hp]")
    expect(hp).to_have_text("18")
    field = ogre.get_by_label("Ogre 1 hit points change")
    field.fill("-6")
    field.press("Enter")
    expect(hp).to_have_text("12")
    field.fill("+2")
    ogre.get_by_role("button", name="Apply hit points to Ogre 1").click()
    expect(hp).to_have_text("14")
    field.fill("=4")
    field.press("Enter")
    expect(hp).to_have_text("4")
    expect(page.locator("[data-combatant]").filter(has_text="Ogre 1")).to_have_attribute(
        "data-hp-state", "critical")
    expect(page).to_have_url(f"{url}/campaigns/{cid}/encounters/{page.url.rsplit('/', 1)[1]}")

    # Every goblin at once, then two of them.
    page.get_by_role("button", name="Tick all Goblin").click()
    ticked = page.get_by_label("Hit points change for ticked monsters")
    ticked.fill("-3")
    page.get_by_role("button", name="Apply to ticked").click()
    for n in (1, 2, 3):
        expect(page.get_by_role("article", name=f"Goblin {n}").locator("[data-hp]")).to_have_text("1")
    expect(hp).to_have_text("4")                                   # the ogre was not ticked
    expect(page.locator("[data-log] li").first).to_have_text(
        "3 damage to Goblin 1 4 → 1, Goblin 2 4 → 1, Goblin 3 4 → 1")
    page.get_by_role("button", name="Clear ticks").click()
    page.get_by_label("Tick Goblin 1").check()
    page.get_by_label("Tick Goblin 3").check()
    ticked.fill("2")
    page.get_by_role("button", name="Apply to ticked").click()
    expect(page.get_by_role("button", name="Defeated (2)")).to_be_visible()
    expect(page.get_by_role("article", name="Goblin 1")).to_have_count(0)
    expect(page.get_by_role("article", name="Goblin 2").locator("[data-hp]")).to_have_text("1")
    expect(page.locator("[data-combatant]").filter(has_text="Goblin 3")).to_contain_text("Goblin 3 -1/4 down")

    # Prep is a click away, and stays through a POST.
    page.get_by_role("link", name="Prep").click()
    expect(page.locator("[data-catalogue]")).to_be_visible()
    ogre.get_by_label("Ogre 1 hit points change").fill("+1")
    ogre.get_by_label("Ogre 1 hit points change").press("Enter")
    expect(hp).to_have_text("5")
    expect(page.locator("[data-catalogue]")).to_be_visible()
    assert page.url.endswith("?mode=prep")
    assert errors == []


def test_monster_xp_from_an_encounter_ticks_the_living_party(live, browser):
    app, url = live
    bob, _eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    cid, aid, _character = _campaign(app)
    page = bob.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    _fight(page, url, cid, "Goblin pass")
    page.get_by_role("article", name="Goblin 1").get_by_label("Goblin 1 hit points change").fill("-4")
    page.get_by_role("article", name="Goblin 1").get_by_label("Goblin 1 hit points change").press("Enter")
    expect(page.get_by_role("button", name="Defeated (1)")).to_be_visible()

    # End fight prices it here; the Monster XP page (for pricing by hand) opens by URL.
    expect(page.get_by_role("link", name="Monster XP for this encounter")).to_have_count(0)
    page.goto(page.url.split("?")[0].replace("/encounters/", "/xp/monsters?encounter="))
    page.wait_for_selector("[data-from-encounter]")
    expect(page.locator(f"input[name=participant][value='a:{aid}']")).to_be_checked()
    expect(page.get_by_label("Monster 1 name")).to_have_value("Goblin")
    expect(page.locator("[data-monster-total]")).to_contain_text("10 XP")     # HD 1: 10 XP (RB p10)
    assert errors == []
