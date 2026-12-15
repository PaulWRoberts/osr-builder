"""A Dolmenwood campaign round in a real browser (4c Task 6), two users:

- Bob referees a Strict Dolmenwood campaign; Eve plays Wren, an elf enchanter
  with 1,750 XP (Level 2 at 1,750, DPB p63) and no prime XP modifier (INT and
  CHA 10). Wren has hired an adventurer retainer and a townsfolk.
- The referee sets Wren's Rune Granted modifier to +1 on the campaign's
  character page (Ruling A83; DPB p92: "usually from -2 to +2").
- Eve levels Wren up. Strict Mode shows her "Referee's modifier: +1" in place
  of the select, and the roll adds it: 2d6 (fixed at 5) + no Level bonus at
  Level 2 + 1 = 6, a lesser rune (p92).
- The referee awards one foe typed at 300 XP (Ruling A87). Townsfolk "are not
  counted as party members for the purposes of XP division" (p25), so the
  townsfolk isn't offered: 300 divides between Wren and the adventurer, 150
  each, and the retainer's share is halved to 75 (p25).

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import re

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")
expect = playwright_sync.expect

from aose.campaigns.service import CampaignService  # noqa: E402
from aose.characters.database import HostedCharacters  # noqa: E402
from aose.characters.storage import new_character_id, save_character  # noqa: E402
from aose.data.games import pinned_spec  # noqa: E402
from aose.models import CharacterSpec, ClassEntry, RuleSet  # noqa: E402
from tests.conftest import create_campaign_as, request_join_as  # noqa: E402
from tests.test_browser_dolmenwood_xp import live_both  # noqa: E402,F401
from tests.test_browser_party_stash import _signed_in  # noqa: E402,F401
from tests.test_campaign_routes import complete_created_character  # noqa: E402
from tests.test_dolmenwood_awards import Wood  # noqa: E402

TENS = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10}   # no prime XP modifier


def _strict_wood(app):
    """Bob's Strict Dolmenwood campaign, with Eve's Wren admitted to it."""
    service = CampaignService(app.state.database, app.state.games)
    cid = create_campaign_as(service, "uid-bob", "The Wood", "Bob", game="dolmenwood",
                             strict=True)["id"]
    token = service.invite(cid, "uid-bob")["token"]
    service.review_join(cid, "uid-bob", request_join_as(service, token, "uid-eve", "Eve")["id"], True)
    dw = app.state.games.get("dolmenwood")
    wren = pinned_spec(CharacterSpec(
        name="Wren", abilities=dict(TENS), race_id="elf", race_method="race_and_class",
        alignment="neutral", ruleset=RuleSet(game="dolmenwood"),
        classes=[ClassEntry(class_id="enchanter", level=1, xp=1750, hp_rolls=[4])],
        feature_choices={"kindred_glamour": ["awe"], "glamours": ["beguilement"],
                         "lesser_runes": ["fog_cloud"]}), dw)
    character_id = new_character_id()
    save_character(character_id, wren, HostedCharacters(app.state.database, "uid-eve", games=app.state.games))
    complete_created_character(app, cid, "uid-eve", character_id)
    with app.state.database.connect() as conn:
        aid = conn.execute("SELECT id FROM assignments WHERE character_id=?",
                           (character_id,)).fetchone()["id"]
    return Wood(app, {"bob": None, "eve": None}, cid, [aid]), character_id


def test_dolmenwood_campaign_round(live_both, browser, monkeypatch):  # noqa: F811
    app, url = live_both
    monkeypatch.setattr("aose.engine.grant_rolls.roll_dice", lambda dice, rng=None: 5)
    w, character_id = _strict_wood(app)
    aid = w.aids[0]
    ffion = w.adventurer(aid, "Ffion")
    w.townsfolk(aid, "Hob")
    bob, eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    errors = []

    # The referee sets Wren's Rune Granted modifier.
    referee = bob.new_page()
    referee.on("pageerror", lambda exc: errors.append(str(exc)))
    referee.goto(f"{url}/campaigns/{w.cid}/characters/{aid}")
    referee.get_by_label("Rune Granted modifier").select_option("1")
    with referee.expect_response(lambda r: r.request.method == "POST"
                                 and r.url.endswith("/grant-roll-modifier")):
        referee.get_by_role("button", name="Set modifier").click()
    expect(referee.get_by_label("Rune Granted modifier")).to_have_value("1")
    assert w.service.grant_roll_modifier_for_character(character_id) == 1

    # The player levels up; Strict Mode shows the referee's +1 and the roll uses it.
    player = eve.new_page()
    player.on("pageerror", lambda exc: errors.append(str(exc)))
    player.goto(f"{url}/character/{character_id}")
    record = player.get_by_role("tabpanel", name="I The Record")
    record.get_by_role("button", name="Level up → 2").click()
    dialog = player.get_by_role("dialog", name="Level Up: Enchanter")
    dialog.get_by_role("button", name="Roll HP").click()
    dialog.get_by_role("button", name="Confirm Level Up").click()
    expect(dialog).not_to_have_class(re.compile(r"\bon\b"))
    record.get_by_role("button", name=re.compile(r"Choices")).click()
    choices = player.get_by_role("dialog", name="Level-up choices")
    expect(choices).to_contain_text("Referee's modifier: +1")
    expect(choices.get_by_label("Referee modifier")).to_have_count(0)
    choices.get_by_role("button", name="Roll", exact=True).click()
    record.get_by_role("button", name=re.compile(r"Choices")).click()   # the roll reloads the sheet
    # 2d6 (5) + no Level bonus at Level 2 + the referee's +1 = 6: a lesser rune (p92).
    expect(choices).to_contain_text("Level 2: 6 · 1 lesser rune (randomly selected).")
    levelled = w.spec(aid)
    assert levelled.classes[0].level == 2 and levelled.grant_rolls == {"rune_granted": {2: 6}}
    pc_before = levelled.classes[0].xp
    ffion_before = {r.id: r for r in levelled.retainers}[ffion].spec.classes[0].xp
    assert (pc_before, ffion_before) == (1750, 0)

    # The referee awards one foe typed at 300 XP; the townsfolk isn't offered.
    with app.state.database.transaction() as conn:   # paid at once, not held for town
        conn.execute("UPDATE campaigns SET monster_xp_timing='immediate' WHERE id=?", (w.cid,))
    referee.goto(f"{url}/campaigns/{w.cid}/xp/monsters")
    expect(referee.get_by_role("checkbox", name="Ffion")).to_be_visible()
    expect(referee.get_by_role("checkbox", name="Hob")).to_have_count(0)
    referee.check(f"input[name=participant][value='a:{aid}']")
    referee.get_by_role("checkbox", name="Ffion").check()
    referee.get_by_label("Foe 1 name").fill("Bog troll")
    referee.get_by_label("Foe 1 XP each").fill("300")
    referee.get_by_label("Foe 1 number").fill("1")
    total = referee.locator("[data-monster-total]")
    expect(total).to_contain_text("300 XP")
    expect(total).to_contain_text("150 each for 2 characters")
    referee.get_by_role("button", name="Preview award").click()
    expect(referee.get_by_role("heading", name="Preview award")).to_be_visible()
    referee.get_by_role("button", name="Confirm award").click()
    expect(referee.get_by_role("heading", name="Award receipt")).to_be_visible()

    # Wren (no prime XP modifier) gains 150; Ffion's half share is 75 (DPB p25).
    after = w.spec(aid)
    hired = {r.id: r for r in after.retainers}
    assert after.classes[0].xp - pc_before == 150
    assert hired[ffion].spec.classes[0].xp - ffion_before == 75
    assert [r.spec.monster.xp for r in after.retainers if r.spec.monster] == [0]

    # The player's sheet shows the new total.
    player.reload()
    expect(player.get_by_role("tabpanel", name="I The Record")).to_contain_text("1,900")
    assert not errors, errors
    bob.close()
    eve.close()
