"""The referee's wage-offer selects and the referee's promotion in a real
browser (the 4a review's M4, ruling A97), in Bob's Strict Dolmenwood campaign
with Eve's Wren:

- Retainers for hire: Bob rolls up a townsfolk on Mean, "a daily rate" of 2sp
  (DPB p135): the row reads "0.2gp a day · no share" and the stored offer
  holds 20cp.
- Wren's campaign sheet: Bob sets her townsfolk Hob to Poor (5sp a day, 50cp).
- Bob promotes Hob to a fighter on Decent: an adventurer takes the offer's
  share (two-thirds) and no fee (p135). Under Strict Mode Eve's own sheet has
  no Promote for a townsfolk (A97).

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import re

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")
expect = playwright_sync.expect

from tests.test_browser_dolmenwood_campaign import _strict_wood  # noqa: E402
from tests.test_browser_dolmenwood_xp import live_both  # noqa: E402,F401
from tests.test_browser_party_stash import _signed_in  # noqa: E402,F401


def test_referee_offer_selects_and_promotion(live_both, browser):  # noqa: F811
    app, url = live_both
    w, character_id = _strict_wood(app)
    aid = w.aids[0]
    bob = _signed_in(browser, url, "bob")
    errors = []
    referee = bob.new_page()
    referee.on("pageerror", lambda exc: errors.append(str(exc)))

    # Retainers for hire: a townsfolk rolled up on Mean.
    referee.goto(f"{url}/campaigns/{w.cid}/retainers")
    form = referee.locator("[data-roll-up] form")
    form.get_by_label("Name").fill("Cob")
    form.locator("select[name=class_id]").select_option(label="Townsfolk (no class)")
    form.get_by_label("Offer").select_option("mean")
    form.get_by_role("button", name="Roll up").click()
    offer = referee.locator("[data-shelf=offered] [data-offer]")
    expect(offer).to_have_count(1)
    expect(offer.locator("[data-offer-terms]")).to_have_text("0.2gp a day · no share")
    with app.state.database.connect() as conn:
        assert [tuple(r) for r in conn.execute(
            "SELECT wage_cp, share FROM campaign_retainers")] == [(20, "none")]

    # Wren's campaign sheet: Hob's pay set to Poor.
    hob = w.townsfolk(aid, "Hob")
    referee.goto(f"{url}/campaigns/{w.cid}/characters/{aid}")
    row = referee.locator(f"[data-retainer-terms='{hob}']")
    row.locator("form[action$='/retainer-terms']").get_by_label("Offer").select_option("poor")
    row.get_by_role("button", name="Set pay").click()
    referee.wait_for_url("**/campaigns/receipts/**")
    expect(referee.locator("[data-retainer-terms]")).to_contain_text("Hob's pay")
    r = {r.id: r for r in w.spec(aid).retainers}[hob]
    assert (r.wage_cp, r.share) == (50, "none")
    referee.goto(f"{url}/campaigns/{w.cid}/characters/{aid}")
    row = referee.locator(f"[data-retainer-terms='{hob}']")
    expect(row).to_contain_text("0.5gp a day · no share")

    # The referee promotes Hob to a fighter on Decent: two-thirds share, no fee.
    promote = row.locator("[data-retainer-promote]")
    promote.get_by_label("Promote to").select_option("fighter")
    promote.get_by_label("New offer").select_option("decent")
    promote.get_by_role("button", name="Promote").click()
    referee.wait_for_url("**/campaigns/receipts/**")
    expect(referee.get_by_role("heading", name="Retainer promotion receipt")).to_be_visible()
    r = {r.id: r for r in w.spec(aid).retainers}[hob]
    assert r.spec.monster is None and [(e.class_id, e.level) for e in r.spec.classes] == [("fighter", 1)]
    assert (r.wage_cp, r.share) == (0, "two_thirds")
    referee.goto(f"{url}/campaigns/{w.cid}/characters/{aid}")
    expect(referee.locator(f"[data-retainer-terms='{hob}']")).to_contain_text("no fee · two-thirds share")
    expect(referee.locator("[data-retainer-promote]")).to_have_count(0)
    assert not errors, errors
    bob.close()


def test_under_strict_the_player_sees_no_promote_for_a_townsfolk(live_both, browser):  # noqa: F811
    app, url = live_both
    w, character_id = _strict_wood(app)
    w.townsfolk(w.aids[0], "Hob")
    eve = _signed_in(browser, url, "eve")
    page = eve.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/character/{character_id}")
    page.get_by_role("tab", name="Possessions").click()
    page.locator("li[data-kind=retainer]", has_text="Hob").click()
    page.get_by_role("dialog", name="Hob \u2014 retainer").get_by_role(
        "button", name=re.compile("Full sheet")).click()
    expect(page.locator("[data-no-xp]")).to_be_visible()      # Hob's full sheet is open
    expect(page.locator("[data-retainer-terms]")).to_contain_text("set by the referee")
    expect(page.get_by_role("button", name="Promote")).to_have_count(0)
    assert not errors, errors
    eve.close()
