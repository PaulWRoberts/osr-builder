"""Retainers for hire in a real browser: the referee rolls one up or builds one
in the wizard (setting its scores), and a player hires it into their character.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from tests.test_browser_award_picker import _campaign  # noqa: E402
from tests.test_browser_party_stash import _signed_in, live  # noqa: E402,F401


def _offers(app):
    """(offer id, the NPC's spec, status): an offer's spec is its character's."""
    from aose.models import CharacterSpec
    with app.state.database.connect() as conn:
        rows = conn.execute(
            """SELECT r.id, COALESCE(ch.spec, r.spec) AS npc, r.status FROM campaign_retainers r
               LEFT JOIN characters ch ON ch.id=r.character_id ORDER BY r.created_at""").fetchall()
    return [(row["id"], CharacterSpec.model_validate_json(row["npc"]), row["status"]) for row in rows]


def test_referee_rolls_up_a_retainer_and_a_player_hires_it(live, browser):
    from aose.characters.database import HostedCharacters
    from aose.characters.storage import load_character
    from aose.engine.ability_mods import base_loyalty
    from aose.engine.hp import max_hp
    app, url = live
    bob, eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    cid, _, character = _campaign(app)

    referee = bob.new_page()
    errors = []
    referee.on("pageerror", lambda exc: errors.append(str(exc)))
    referee.goto(f"{url}/campaigns/{cid}")
    referee.get_by_role("link", name="Retainers for hire").click()
    referee.wait_for_selector("[data-roll-up]")
    form = referee.locator("[data-roll-up] form")
    form.get_by_label("Name").fill("Wat")
    form.get_by_label("Class").select_option(label="Normal Human (no class)")
    expect(form.get_by_label("Level")).to_have_count(0)          # a normal human has no level
    form.get_by_label("Fee (gp a day)").fill("2")
    form.get_by_label("Share of treasure").select_option("full")
    form.get_by_label("Note (optional)").fill("wants a mule")
    form.get_by_role("button", name="Roll up").click()
    offer = referee.locator("[data-shelf=offered] [data-offer]")
    expect(offer).to_have_count(1)
    [(offer_id, spec, _)] = _offers(app)
    assert spec.monster.monster_id == "normal_human" and 1 <= spec.monster.hp_roll <= 4
    hp = max_hp(spec, app.state.games.get("ose"))                       # 1d4 + CON, min 1
    expect(offer.locator("[data-offer-hp]")).to_have_text(f"HP {hp}")
    expect(offer.locator("[data-ability=CON]")).to_contain_text(f"CON {spec.abilities['CON']}")

    # The referee keeps him on a full sheet until he is hired.
    offer.get_by_role("link", name="Open sheet").click()
    referee.wait_for_selector("[data-retainer-offer]")
    expect(referee.locator(".hpw .num")).to_have_text(f"{hp}/{hp}")
    expect(referee.get_by_text("Hire a retainer")).to_have_count(0)
    referee.locator("[data-retainer-offer] a").click()
    referee.wait_for_url(f"{url}/campaigns/{cid}/retainers")

    # Eve sees who is for hire and the terms, not the numbers, and hires him.
    player = eve.new_page()
    player.on("pageerror", lambda exc: errors.append(str(exc)))
    player.goto(f"{url}/campaigns/{cid}/retainers")
    row = player.locator(f"[data-offer='{offer_id}']")
    expect(row).to_contain_text("Wat")
    expect(row.locator("[data-offer-terms]")).to_have_text("2gp a day · full share")
    expect(row.locator("[data-offer-note]")).to_have_text("wants a mule")
    expect(row.locator("[data-offer-stats]")).to_have_count(0)
    row.get_by_role("button", name="Hire Wat").click()
    player.wait_for_url(f"{url}/character/{character}")
    pc = load_character(character, HostedCharacters(app.state.database, "uid-eve"))
    [hired] = pc.retainers
    assert hired.spec.abilities == spec.abilities and hired.spec.monster.hp_roll == spec.monster.hp_roll
    assert max_hp(hired.spec, app.state.games.get("ose")) == hp
    assert hired.loyalty == base_loyalty(int(pc.abilities["CHA"]))
    assert (hired.wage_cp, hired.share) == (200, "full")   # the offer's terms come with him
    assert _offers(app)[0][2] == "hired"

    # The referee's page now lists him as hired by Eve's character.
    referee.reload()
    expect(referee.locator("[data-shelf=offered] [data-offer]")).to_have_count(0)
    expect(referee.locator("[data-shelf=hired]")).to_contain_text(f"hired by {pc.name}")
    assert not errors, errors
    bob.close()
    eve.close()


def test_referee_builds_a_retainer_with_set_scores_and_offers_it(live, browser, tmp_path):
    from aose.characters.drafts import load_draft, save_draft
    app, url = live
    bob = _signed_in(browser, url, "bob")
    _signed_in(browser, url, "eve").close()
    cid, _, _ = _campaign(app)
    scores = {"STR": 17, "INT": 6, "WIS": 9, "DEX": 14, "CON": 16, "CHA": 8}

    page = bob.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/campaigns/{cid}/retainers")
    page.get_by_role("button", name="Build a retainer").click()
    page.wait_for_selector("h1:has-text('New Retainer')")
    draft_id = page.url.split("/")[-2]

    # Roll one score, then set all six instead.
    page.get_by_role("button", name="Roll STR").click()
    page.wait_for_selector("button:has-text('Roll INT')")
    page.get_by_text("Or set the scores").click()
    form = page.locator("[data-set-abilities]")
    for ability, score in scores.items():
        form.get_by_label(ability).fill(str(score))
    form.get_by_role("button", name="Set scores").click()
    page.wait_for_selector("text=Set by the referee.")
    for ability, score in scores.items():
        expect(page.locator("table.abilities-roll tr", has_text=ability).locator("td.num").first).to_have_text(str(score))
    drafts = tmp_path / "users/uid-bob/drafts"
    draft = load_draft(draft_id, drafts)
    assert draft["abilities"] == scores and "ability_dice" not in draft

    # The remaining steps are the ordinary wizard's, posted with this session.
    post = lambda step, **form: bob.request.post(f"{url}/wizard/{draft_id}/{step}", form=form)  # noqa: E731
    post("abilities")
    post("race", race_id="human")
    post("class", class_id="fighter")
    post("adjust")
    post("hp/roll")
    post("hp")
    post("identity", name="Hilde", alignment="law")
    post("equipment/roll-gold")
    rolled = load_draft(draft_id, drafts)
    hit_points = rolled.get("hp_rolls", [rolled.get("hp_roll")])[0]
    page.goto(f"{url}/wizard/{draft_id}/review")
    page.get_by_role("button", name="Offer for hire").click()
    # On to Hilde's own sheet, the referee's to manage until she is hired.
    page.wait_for_selector("[data-retainer-offer]")
    [(_, spec, status)] = _offers(app)
    assert status == "offered" and spec.abilities == scores
    hp = max(1, hit_points + 2)                                   # the roll, plus CON 16's +2
    expect(page.locator(".hpw .num")).to_have_text(f"{hp}/{hp}")
    page.locator("[data-retainer-offer] a").click()
    page.wait_for_url(f"{url}/campaigns/{cid}/retainers")
    offer = page.locator("[data-shelf=offered] [data-offer]")
    expect(offer).to_contain_text("Hilde")
    expect(offer.locator("[data-offer-hp]")).to_have_text(f"HP {hp}")
    assert not errors, errors
    bob.close()
