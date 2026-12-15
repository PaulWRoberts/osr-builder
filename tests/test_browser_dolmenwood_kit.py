"""Dolmenwood's gear in a real browser (plan 2b Task 6).

The wizard with ``?game=dolmenwood`` and the player's default preset: the
rolled kit is the only method (DPB p19, buying is the optional rule). A
grimalkin hunter rolls its kit; a Small kindred gets a shortbow where the book
gives a longbow (DPB p68), the backpack holds 2 preserved rations and a tinder
box, and the belt pouch 3d6 gp (p19). Then the sheet of a fighter in plate with
a shield and a longsword under slot encumbrance: 5 equipped slots, Speed 30
(DPB p149's own example).

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing. Chromium only: desktop, and a 375px phone for the
Equipment step's layout (fix wave D5).
"""
from __future__ import annotations

import re
import threading
import time

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from aose.characters import load_character, save_character  # noqa: E402
from aose.characters.drafts import load_draft  # noqa: E402
from aose.data.games import Games  # noqa: E402
from aose.models.character import ItemInstance  # noqa: E402
from aose.paths import DATA_ROOT  # noqa: E402
from tests.golden_specs import _dw_spec  # noqa: E402
from tests.test_browser_dolmenwood import ABILITIES, _pick  # noqa: E402
from tests.test_browser_party_stash import _free_port  # noqa: E402,F401
from tests.test_game_picker import _app  # noqa: E402

WEAPONS = "class.hunter.weapons"


@pytest.fixture
def live_server(tmp_path):
    """OSE and Dolmenwood, local mode, no saved settings (the pack's preset)."""
    import uvicorn

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(_app(tmp_path), host="127.0.0.1", port=port,
                                           log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


def _weapon_grants(tmp_path, draft_id) -> list[str]:
    part = load_draft(draft_id, tmp_path / "drafts")["kit"]["parts"][WEAPONS]
    return [g.get("id") or g.get("ammo") for g in part["grants"]]


def test_roll_a_dolmenwood_kit(live_server, browser, tmp_path):
    page = browser.new_context(reduced_motion="reduce").new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{live_server}/wizard/new?game=dolmenwood")

    expect(page).to_have_url(re.compile(r"/abilities$"))
    for ability in ABILITIES:
        page.get_by_role("button", name=f"Roll {ability}").click()
    page.get_by_role("button", name=re.compile(r"^Continue")).click()
    expect(page.get_by_role("heading", name="How to Play Non-human Kindreds")).to_be_visible()
    page.get_by_text("Kindred and class", exact=True).click()
    expect(page.get_by_role("radio", name=re.compile(r"^Kindred and class"))).to_be_checked()
    page.get_by_role("button", name=re.compile(r"^Next: Kindred")).click()
    expect(page.get_by_role("heading", name="Choose Kindred")).to_be_visible()
    _pick(page, "Grimalkin")
    page.get_by_role("button", name=re.compile(r"^Next: Class")).click()
    _pick(page, "Hunter")
    page.get_by_role("button", name=re.compile(r"^Next")).click()
    expect(page.get_by_role("heading", name="Ability Score Adjustments")).to_be_visible()
    page.get_by_role("button", name=re.compile(r"^Next: HP")).click()
    page.get_by_role("button", name="Roll HP").click()
    page.get_by_role("button", name="Roll d20").click()   # the grimalkin's glamour
    page.get_by_role("button", name=re.compile(r"^Next: Identity")).click()
    page.get_by_role("textbox", name="Character Name").fill("Pounce")
    page.get_by_role("button", name="Roll age (1d100 × 10 years)").click()
    expect(page.get_by_role("button", name=re.compile(r"^Re-roll age"))).to_be_visible()
    page.get_by_role("radio", name="Neutral").check()
    page.get_by_role("button", name=re.compile(r"^Next: Equipment")).click()

    # The kit is the only method: no choice, no gold roll (DPB p19).
    expect(page.get_by_role("heading", name="Equipment")).to_be_visible()
    expect(page.get_by_text(re.compile(r"^Starting equipment: Starting equipment"))).to_be_visible()
    expect(page.get_by_role("group", name="Starting equipment")).to_have_count(0)
    expect(page.get_by_role("button", name="Roll starting gold")).to_have_count(0)
    draft_id = page.url.split("/wizard/", 1)[1].split("/", 1)[0]

    # Roll every part that waits on a roll (gold, armour, weapons, the trinket).
    rolls = page.get_by_role("button", name=re.compile(r"^Roll (?!a pick)"))
    expect(rolls.first).to_be_visible()
    for left in range(rolls.count() - 1, -1, -1):
        rolls.first.click()
        expect(rolls).to_have_count(left)
    # A pressed Roll button hides while its roll is out (putAway in
    # state.svelte.js), so the count above drops before the draft is saved:
    # wait for the last answer, as Apply kit shows only once every part is in.
    expect(page.get_by_role("button", name="Apply kit")).to_be_visible()
    # Re-roll the weapons until the longbow row (3-4 of d6, twice) comes up:
    # a Small kindred receives it as a shortbow (DPB p68).
    for _ in range(60):
        if "shortbow" in _weapon_grants(tmp_path, draft_id):
            break
        with page.expect_response(lambda r: r.url.endswith("/kit/roll")):
            page.get_by_role("button", name="Re-roll Weapons").click()
    weapons = _weapon_grants(tmp_path, draft_id)
    assert "shortbow" in weapons and "longbow" not in weapons
    part = page.get_by_test_id(f"kit-part-{WEAPONS}")
    expect(part).to_contain_text("Shortbow")
    expect(part).not_to_contain_text("Longbow")
    gold = int(page.get_by_test_id("kit-gold").inner_text())
    assert 3 <= gold <= 18

    page.get_by_role("button", name="Apply kit").click()
    # Buying is the optional rule (DPB p19), off here: no shop, and the step
    # says where the kit's gold is (fix wave I1).
    expect(page.get_by_text(f"Your {gold} gp is in your belt pouch.")).to_be_visible()
    expect(page.get_by_label("Search items")).to_have_count(0)
    expect(page.get_by_text("Buy what you need from the shop below.")).to_have_count(0)
    page.get_by_role("button", name=re.compile(r"^Next: Review")).click()
    expect(page.get_by_role("heading", name="Review")).to_be_visible()
    page.get_by_role("button", name=re.compile(r"^Save Character")).click()
    expect(page).to_have_url(re.compile(r"/character/\w+$"))

    stored = load_character(page.url.rstrip("/").rsplit("/", 1)[1], tmp_path / "characters")
    ids = [i.catalog_id for i in stored.items]
    assert "shortbow" in ids and "longbow" not in ids
    where = {c.catalog_id: c.instance_id for c in stored.containers}
    packed = {i.catalog_id: i.count for i in stored.items
              if i.location.kind == "container" and i.location.id == where["backpack"]}
    assert packed == {"rations_preserved": 2, "tinder_box": 1, "waterskin": 1}   # gear (I4)
    assert [(c.denom, c.count, c.location.id) for c in stored.coins] == [
        ("gp", gold, where["belt_pouch"])]
    assert set(where) == {"backpack", "belt_pouch"}
    assert any(p.startswith("Grimalkin trinket ") for p in stored.other_possessions)

    possessions = page.get_by_role("tabpanel", name=re.compile("Possessions"))
    expect(possessions).to_contain_text("Shortbow")
    expect(possessions).to_contain_text("Tinder Box")
    assert not errors, errors


def test_slot_speed_on_the_sheet(live_server, browser, tmp_path):
    dw = Games.load(DATA_ROOT).get("dolmenwood")
    spec = _dw_spec("Fighter", "human", dw.classes["fighter"], 1, dw,
                    rules={"encumbrance": "slots"})
    spec.coins = []
    spec.items = [ItemInstance(instance_id="plate", catalog_id="plate_mail", equip="armor"),
                  ItemInstance(instance_id="shield", catalog_id="shield", equip="off_hand"),
                  ItemInstance(instance_id="sword", catalog_id="longsword", equip="main_hand")]
    save_character("fighter", spec, tmp_path / "characters")
    page = browser.new_context(reduced_motion="reduce").new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{live_server}/character/fighter")
    record = page.get_by_role("tabpanel", name=re.compile("The Record"))
    expect(record.get_by_role("row", name="Encounter Speed 30")).to_be_visible()
    page.get_by_role("tab", name="Possessions").click()
    expect(page.get_by_test_id("slot-equipped")).to_have_text("5 / 10")   # 3 + 1 + 1
    expect(page.get_by_test_id("slot-packed")).to_have_text("0 / 16")
    assert not errors, errors


def test_the_equipment_step_fits_a_375px_phone(live_server, browser, tmp_path):
    """Review D5: the Dolmenwood Equipment step (the kit panel, then the applied
    kit's inventory and the purse note) never scrolls sideways at 375px."""
    import httpx

    with httpx.Client(base_url=live_server, follow_redirects=False) as http:
        r = http.get("/wizard/new?game=dolmenwood")
        draft_id = r.headers["location"].strip("/").split("/")[1]
        drafts = tmp_path / "drafts"
        from aose.characters.drafts import save_draft
        draft = load_draft(draft_id, drafts)
        draft["abilities"] = dict(zip(ABILITIES, (15, 11, 12, 13, 14, 13)))
        save_draft(draft_id, draft, drafts)
        for step, form in (("abilities", {}), ("method", {"race_method": "race_and_class"}),
                           ("race", {"race_id": "mossling"}),
                           ("class", {"class_id": "knight"}), ("adjust", {}), ("hp/roll", None),
                           ("hp", None), ("identity/age-roll", None)):
            assert http.post(f"/wizard/{draft_id}/{step}", data=form).status_code == 303, step
        # The mossling's choice groups (3b Task 8) and the knight's liege (DPB p71).
        for gid in ("knack", "symbiotic_flesh", "liege"):
            r = http.post(f"/wizard/{draft_id}/feature-choices/roll", data={"group_id": gid})
            assert r.status_code == 303, r.text
        http.post(f"/wizard/{draft_id}/identity/lifespan-roll")
        r = http.post(f"/wizard/{draft_id}/identity", data={"name": "Moss", "alignment": "neutral"})
        assert r.headers["location"].endswith("/equipment")

    context = browser.new_context(viewport={"width": 375, "height": 812}, has_touch=True,
                                  is_mobile=True, reduced_motion="reduce")
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{live_server}/wizard/{draft_id}/equipment")
    expect(page.get_by_role("heading", name="Equipment")).to_be_visible()
    overflow = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    assert page.evaluate(overflow) <= 0
    rolls = page.get_by_role("button", name=re.compile(r"^Roll (?!a pick)"))
    expect(rolls.first).to_be_visible()
    for left in range(rolls.count() - 1, -1, -1):
        rolls.first.click()
        expect(rolls).to_have_count(left)
    # The rolled parts are on screen only once the last answer is (see above).
    expect(page.get_by_role("button", name="Apply kit")).to_be_visible()
    assert page.evaluate(overflow) <= 0
    page.get_by_role("button", name="Apply kit").click()
    expect(page.get_by_test_id("no-shop-banner")).to_contain_text(re.compile(r"Your \d+ gp is in your belt pouch\."))
    assert page.evaluate(overflow) <= 0
    # A mossling knight wears pinecone armour (Ruling A65), on a phone too.
    stored = load_draft(draft_id, tmp_path / "drafts")
    assert [i["catalog_id"] for i in stored["items"] if i["equip"] == "armor"] == ["pinecone_armour"]
    assert not errors, errors
    context.close()
