"""Making a Dolmenwood character end to end in a real browser (plan 2a Task 13).

New Character -> Dolmenwood, then every wizard step by hand, then the sheet.
The checks are the rules' results: the grimalkin's size, type and listening
chance (DPB p41), its immortality (p41), the thief's Attack +0, Climb Wall 4
and 1d4 hit points (p74-75), Speed 40 under 400 coins (p148), and no Large
weapon in the shop for a Small kindred (p41).

DPB p19 makes the rolled kit standard and buying the option, so the player's
default Dolmenwood preset here is Weight encumbrance with buying on; where the
equipment step offers a choice, the test picks buying.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing. Desktop Chromium only.
"""
from __future__ import annotations

import re
import threading
import time

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from aose.characters import UserPreset, UserSettings, load_character, save_user_settings  # noqa: E402
from aose.data.games import Games  # noqa: E402
from aose.models import RuleSet  # noqa: E402
from aose.paths import DATA_ROOT  # noqa: E402
from tests.test_browser_party_stash import _free_port  # noqa: E402,F401
from tests.test_game_picker import _app  # noqa: E402

ABILITIES = ("STR", "INT", "WIS", "DEX", "CON", "CHA")


def _modifier(score: int) -> int:
    """DPB p22: one table for every ability modifier."""
    for top, mod in ((3, -3), (5, -2), (8, -1), (12, 0), (15, 1), (17, 2)):
        if score <= top:
            return mod
    return 3


@pytest.fixture
def live_server(tmp_path):
    """OSE and Dolmenwood, local mode, on a real port."""
    import uvicorn

    buying = UserPreset(id="dw_buying", name="Dolmenwood, buying",
                        ruleset=RuleSet(game="dolmenwood", encumbrance="detailed",
                                        buy_equipment=True))
    save_user_settings(tmp_path / "settings.json",
                       UserSettings(presets=[buying], default_presets={"dolmenwood": "dw_buying"}))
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


def _pick(page, name):
    """Highlight a card in a select-one list, then take it."""
    page.get_by_role("radio", name=re.compile(rf"^{name}\b")).focus()
    page.get_by_role("button", name=re.compile(rf"^Select {name}\b")).click()


def _buy(page, name):
    page.get_by_label("Search items").fill(name.lower())
    with page.expect_response(lambda r: r.url.endswith("/acquire")):
        page.get_by_role("row", name=re.compile(rf"^{name}\b")).get_by_role("button", name="Buy").click()


def test_make_a_grimalkin_thief(live_server, browser, tmp_path):
    page = browser.new_context(reduced_motion="reduce").new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(live_server)
    page.get_by_role("button", name="New Character").click()
    page.get_by_role("link", name="Dolmenwood").click()

    # Abilities: 3d6 in order, one at a time.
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
    _pick(page, "Thief")
    page.get_by_role("button", name=re.compile(r"^Next")).click()

    # Adjustments are optional; take none.
    expect(page.get_by_role("heading", name="Ability Score Adjustments")).to_be_visible()
    page.get_by_role("button", name=re.compile(r"^Next: HP")).click()
    page.get_by_role("button", name="Roll HP").click()
    # A grimalkin knows one randomly determined glamour (DPB p41).
    page.get_by_role("button", name="Roll d20").click()
    expect(page.get_by_role("button", name="Re-roll d20")).to_be_visible()
    page.get_by_role("button", name=re.compile(r"^Next: Identity")).click()

    # Identity: a grimalkin is immortal (no lifespan) and can't learn Liturgic.
    page.get_by_role("textbox", name="Character Name").fill("Tomkin")
    expect(page.get_by_role("group", name="Lifespan")).to_contain_text("Immortal")
    expect(page.get_by_role("button", name=re.compile(r"^Roll lifespan"))).to_have_count(0)
    expect(page.get_by_role("checkbox", name="Liturgic")).to_have_count(0)
    page.get_by_role("button", name="Roll age (1d100 × 10 years)").click()
    expect(page.get_by_role("button", name=re.compile(r"^Re-roll age"))).to_be_visible()
    page.get_by_role("radio", name="Neutral").check()
    page.get_by_role("button", name=re.compile(r"^Next: Equipment")).click()

    # Equipment: buy from the shop; it offers no Large weapon to a Small kindred.
    expect(page.get_by_role("heading", name="Equipment")).to_be_visible()
    method = page.get_by_role("group", name="Starting equipment")
    if method.count():
        method.get_by_role("button", name=re.compile(r"^Buy equipment")).click()
    page.get_by_role("button", name="Roll starting gold").click()
    # Only the latest roll's toast stays up (it replaces the ability rolls');
    # dismiss it so it can't cover the shop.
    gold = page.get_by_role("alert").filter(has_text="Starting gold")
    expect(gold).to_be_visible()
    expect(page.get_by_role("alert")).to_have_count(1)
    gold.get_by_role("button", name="Dismiss").click()
    page.get_by_label("Search items").fill("bow")
    expect(page.get_by_role("row", name=re.compile(r"^Shortbow"))).to_be_visible()
    expect(page.get_by_role("row", name=re.compile(r"^Longbow"))).to_have_count(0)
    _buy(page, "Shortsword")
    _buy(page, "Leather Armour")
    page.get_by_label("Search items").fill("")
    # The first usable weapon and armour bought are readied on purchase: the
    # sheet's attack and armour class below show them.
    page.get_by_role("button", name=re.compile(r"^Next")).click()

    expect(page.get_by_role("heading", name="Review")).to_be_visible()
    page.get_by_role("button", name=re.compile(r"^Save Character")).click()
    expect(page).to_have_url(re.compile(r"/character/\w+$"))
    char_id = page.url.rstrip("/").rsplit("/", 1)[1]
    stored = load_character(char_id, tmp_path / "characters")
    con = _modifier(stored.abilities["CON"])
    dex = _modifier(stored.abilities["DEX"])
    roll = stored.classes[0].hp_rolls[0]
    assert stored.race_id == "grimalkin" and 1 <= roll <= 4               # thief 1d4
    glamours = {o.id for o in Games.load(DATA_ROOT).get("dolmenwood").choice_tables["glamours"].options}
    assert len(stored.feature_choices["kindred_glamour"]) == 1
    assert set(stored.feature_choices["kindred_glamour"]) <= glamours
    hp = max(1, roll + con)

    record = page.get_by_role("tabpanel", name="I The Record")
    expect(record).to_contain_text(re.compile(r"Kindred:\s*Grimalkin\s*·\s*Small Fairy"))
    expect(record.get_by_role("button", name=re.compile(r"^Attack \+0\b"))).to_be_visible()
    expect(record.get_by_role("button", name=f"{hp} /{hp} Hit points")).to_be_visible()
    expect(record.get_by_role("button", name=f"{12 + dex} Armour class")).to_be_visible()
    expect(record.get_by_role("row", name="Encounter Speed 40")).to_be_visible()

    skills = page.get_by_role("tabpanel", name="II Particulars")
    expect(skills.get_by_role("listitem").filter(has_text="Climb Wall")).to_have_text(
        re.compile(r"Climb Wall\s*Target 4"))
    expect(skills.get_by_role("listitem").filter(has_text="Listen")).to_have_text(
        re.compile(r"Listen\s*Target 5"))                                  # grimalkin, DPB p41
    assert not errors, errors
