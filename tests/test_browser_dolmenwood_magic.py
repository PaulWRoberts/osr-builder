"""Dolmenwood's spell-casters end to end in a real browser (plan 3a Task 8).

- A human magician made through the wizard rolls one of the six premade
  starting spell books (DPB p72). The sheet's Grimoire then lists that book's
  three spells and carries the book itself.
- A Level 1 cleric with 1,500 XP levels up to 2 (DPB p60: Level 2 at 1,500 XP),
  rolls 1d6 hit points, gains one Rank 1 slot and picks a Holy Order: St Signis,
  +1 Attack against undead (p61).

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing. Desktop Chromium only.
"""
from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from aose.characters import load_character  # noqa: E402
from aose.characters.storage import save_character  # noqa: E402
from aose.data.games import Games, pinned_spec  # noqa: E402
from aose.models import CharacterSpec, ClassEntry, RuleSet  # noqa: E402
from aose.paths import DATA_ROOT  # noqa: E402
from tests.test_browser_dolmenwood import ABILITIES, _pick, live_server  # noqa: E402,F401


def _new_page(browser):
    page = browser.new_context(reduced_motion="reduce").new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    return page, errors


def test_dolmenwood_magician_rolls_a_starting_book(live_server, browser, tmp_path):
    dw = Games.load(DATA_ROOT).get("dolmenwood")
    books = {b.name: b.spell_ids for b in dw.classes["magician"].starting_spell_books.books}
    page, errors = _new_page(browser)
    page.goto(live_server)
    page.get_by_role("button", name="New Character").click()
    page.get_by_role("link", name="Dolmenwood").click()

    expect(page).to_have_url(re.compile(r"/abilities$"))
    for ability in ABILITIES:
        page.get_by_role("button", name=f"Roll {ability}").click()
    page.get_by_role("button", name=re.compile(r"^Continue")).click()
    page.get_by_text("Kindred and class", exact=True).click()
    page.get_by_role("button", name=re.compile(r"^Next: Kindred")).click()
    _pick(page, "Human")
    page.get_by_role("button", name=re.compile(r"^Next: Class")).click()
    _pick(page, "Magician")
    page.get_by_role("button", name=re.compile(r"^Next")).click()
    expect(page.get_by_role("heading", name="Ability Score Adjustments")).to_be_visible()
    page.get_by_role("button", name=re.compile(r"^Next: HP")).click()
    page.get_by_role("button", name="Roll HP").click()

    # The spells step: no free pick, one of six premade books (DPB p72).
    shelf = page.get_by_role("radiogroup", name="Magician starting spell book")
    expect(shelf.get_by_role("radio")).to_have_count(6)
    expect(shelf.get_by_role("radio", checked=True)).to_have_count(0)
    # A book's spell opens in place without choosing the book (review M5).
    first = dw.spells[dw.classes["magician"].starting_spell_books.books[0].spell_ids[0]]
    read = shelf.get_by_role("button", name=first.name).first
    read.click()
    expect(read).to_have_attribute("aria-expanded", "true")
    expect(shelf).to_contain_text(first.range)
    expect(shelf.get_by_role("radio", checked=True)).to_have_count(0)
    page.get_by_role("button", name="Roll d6").click()
    picked = shelf.get_by_role("radio", checked=True)
    expect(picked).to_have_count(1)
    label = picked.evaluate("r => r.closest('label').innerText")
    name = next(n for n in books if n in label)
    page.get_by_role("button", name=re.compile(r"^Next: Identity")).click()

    page.get_by_role("textbox", name="Character Name").fill("Mallow")
    page.get_by_role("button", name=re.compile(r"^Roll age")).click()
    page.get_by_role("button", name=re.compile(r"^Roll lifespan")).click()
    expect(page.get_by_role("button", name=re.compile(r"^Re-roll lifespan"))).to_be_visible()
    page.get_by_role("radio", name="Neutral").check()
    page.get_by_role("button", name=re.compile(r"^Next: Equipment")).click()
    expect(page.get_by_role("heading", name="Equipment")).to_be_visible()
    method = page.get_by_role("group", name="Starting equipment")
    if method.count():
        method.get_by_role("button", name=re.compile(r"^Buy equipment")).click()
    page.get_by_role("button", name="Roll starting gold").click()
    page.get_by_role("button", name=re.compile(r"^Next")).click()
    expect(page.get_by_role("heading", name="Review")).to_be_visible()
    page.get_by_role("button", name=re.compile(r"^Save Character")).click()
    expect(page).to_have_url(re.compile(r"/character/\w+$"))

    char_id = page.url.rstrip("/").rsplit("/", 1)[1]
    stored = load_character(char_id, tmp_path / "characters")
    magician = stored.classes[0]
    assert stored.race_id == "human" and magician.class_id == "magician"
    assert 1 <= magician.hp_rolls[0] <= 4                                      # 1d4, p72
    assert sorted(magician.spellbook) == sorted(books[name])
    (book,) = stored.spell_sources
    assert book.name == name and sorted(e.spell_id for e in book.entries) == sorted(books[name])

    page.get_by_role("tab", name=re.compile("Grimoire")).press("Enter")   # toasts cover the tabs
    grimoire = page.get_by_role("tabpanel", name=re.compile("Grimoire"))
    spells = grimoire.get_by_label("Spells", exact=True)
    for spell_id in books[name]:
        expect(spells).to_contain_text(dw.spells[spell_id].name)
    slots = grimoire.get_by_label("Arcane spell slots")                     # one Rank 1 slot (p72)
    expect(slots).to_contain_text("Rank 1")
    expect(slots).not_to_contain_text("1st")
    carried = grimoire.get_by_label("Carried books and scrolls")
    expect(carried.get_by_role("listitem")).to_have_count(1)
    expect(carried).to_contain_text(re.compile(rf"{re.escape(name)}\s*carried · 3 spells"))
    assert not errors, errors


def test_cleric_takes_a_holy_order_at_level_2(live_server, browser, tmp_path):
    dw = Games.load(DATA_ROOT).get("dolmenwood")
    spec = pinned_spec(CharacterSpec(
        name="Ambrose", abilities={"STR": 10, "INT": 10, "WIS": 14, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", alignment="law",
        classes=[ClassEntry(class_id="cleric", level=1, xp=1500, hp_rolls=[4])],
        ruleset=RuleSet(game="dolmenwood")), dw)
    save_character("ambrose", spec, tmp_path / "characters")
    page, errors = _new_page(browser)
    page.goto(f"{live_server}/character/ambrose")

    record = page.get_by_role("tabpanel", name="I The Record")
    record.get_by_role("button", name="Level up → 2").click()
    dialog = page.get_by_role("dialog", name="Level Up: Cleric")
    dialog.get_by_role("button", name="Roll HP").click()
    dialog.get_by_role("button", name="Confirm Level Up").click()
    expect(record.get_by_role("button", name=re.compile(r"Choices"))).to_be_visible()
    stored = load_character("ambrose", tmp_path / "characters")
    (cleric,) = stored.classes
    assert cleric.level == 2 and len(cleric.hp_rolls) == 2 and 1 <= cleric.hp_rolls[1] <= 6  # 1d6, p60
    hp = sum(cleric.hp_rolls)                                                  # CON 10: no modifier
    expect(record.get_by_role("button", name=f"{hp} /{hp} Hit points")).to_be_visible()

    # One Holy Order to choose at Level 2 (p61).
    record.get_by_role("button", name=re.compile(r"Choices")).click()
    choices = page.get_by_role("dialog").filter(has=page.get_by_label("Holy Order"))
    expect(choices).to_contain_text("Holy Order (1 to choose)")
    choices.get_by_label("Holy Order").select_option(label="The Order of St Signis")
    choices.get_by_role("button", name="Add").click()
    expect(record.get_by_role("button", name=re.compile(r"Choices"))).to_have_count(0)
    assert load_character("ambrose", tmp_path / "characters").feature_choices == {"holy_order": ["st_signis"]}

    # The order's +1 Attack against undead is listed, and a Rank 1 slot opens (p60).
    record.get_by_role("button", name=re.compile(r"^Attack \+")).click()
    expect(page.get_by_role("dialog", name="Attack")).to_contain_text(re.compile(r"St Signis.*\+1 bonus"))
    page.keyboard.press("Escape")
    page.get_by_role("tab", name="IV Grimoire 1 slot unmemorised").press("Enter")
    grimoire = page.get_by_role("tabpanel", name=re.compile("Grimoire"))
    expect(grimoire.get_by_label("Holy spell slots")).to_contain_text("Rank 1")   # p60, p100
    expect(grimoire.get_by_role("listitem").filter(has_text="Rank 1")).to_have_text(
        re.compile(r"Rank 1\s*0 of 1 memorised"))
    expect(grimoire).not_to_contain_text("Divine")
    expect(grimoire).not_to_contain_text("1st circle")
    assert not errors, errors


def test_an_ose_clerics_grimoire_keeps_divine_and_circles(live_server, browser, tmp_path):
    """OSE's own words are unchanged: a Level 2 cleric has one 1st-level slot
    (OSE PB p38), shown as "Divine" and "1st circle"."""
    ose = Games.load(DATA_ROOT).get("ose")
    spec = pinned_spec(CharacterSpec(
        name="Aldous", abilities={"STR": 10, "INT": 10, "WIS": 14, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", alignment="law",
        classes=[ClassEntry(class_id="cleric", level=2, xp=1500, hp_rolls=[4, 3])],
        ruleset=RuleSet(game="ose")), ose)
    save_character("aldous", spec, tmp_path / "characters")
    page, errors = _new_page(browser)
    page.goto(f"{live_server}/character/aldous")
    page.get_by_role("tab", name=re.compile("Grimoire")).press("Enter")
    grimoire = page.get_by_role("tabpanel", name=re.compile("Grimoire"))
    expect(grimoire.get_by_label("Divine spell slots")).to_contain_text("1st")
    expect(grimoire.get_by_role("listitem").filter(has_text="1st circle")).to_have_text(
        re.compile(r"1st circle\s*0 of 1 memorised"))
    expect(grimoire).not_to_contain_text("Rank")
    assert not errors, errors


def test_a_magicians_kit_stows_its_book_under_slots(live_server, browser, tmp_path):
    """Review M8: under Slot Encumbrance with the rolled kit (DPB p19, p72),
    the starting book lands in the kit's backpack (p149) and takes a stowed
    slot. The draft is made to the equipment step by the route helpers; the
    kit is rolled and applied in the browser."""
    from aose.engine.slots import carried_load
    from tests.test_dolmenwood_kits import roll_feature_choices
    from tests.test_wizard_starting_book import _app_client, draft_at_spells, post
    from aose.characters.drafts import load_draft, save_draft
    dw = Games.load(DATA_ROOT).get("dolmenwood")
    client = _app_client(tmp_path)
    d = draft_at_spells(client, "magician", race_id="human", game="dolmenwood")
    draft = load_draft(d, tmp_path / "drafts")
    draft["ruleset"].update(encumbrance="slots", buy_equipment=False)
    save_draft(d, draft, tmp_path / "drafts")
    post(client, d, "spells", {"book_magician": "2"})
    post(client, d, "hp")
    post(client, d, "identity/age-roll")
    roll_feature_choices(client, d)
    client.post(f"/wizard/{d}/identity/lifespan-roll")
    post(client, d, "identity", {"name": "Quill", "alignment": "neutral"})
    book = dw.classes["magician"].starting_spell_books.books[2].name

    page, errors = _new_page(browser)
    page.goto(f"{live_server}/wizard/{d}/equipment")
    rolls = page.get_by_role("button", name=re.compile(r"^Roll (?!a pick)"))
    expect(rolls.first).to_be_visible()
    while rolls.count():
        name = rolls.first.get_attribute("aria-label")
        rolls.first.click()
        expect(page.get_by_role("button", name=name, exact=True)).to_have_count(0)
    page.get_by_role("button", name="Roll a pick for Adventuring items").click()
    expect(page.get_by_role("button", name=re.compile(r"^Remove "))).not_to_have_count(0)
    page.get_by_role("button", name="Apply kit").click()
    expect(page.get_by_role("button", name="Apply kit")).to_have_count(0)
    page.get_by_role("button", name=re.compile(r"^Next")).click()
    expect(page.get_by_role("heading", name="Review")).to_be_visible()
    page.get_by_role("button", name=re.compile(r"^Save Character")).click()
    expect(page).to_have_url(re.compile(r"/character/\w+$"))

    stored = load_character(page.url.rstrip("/").rsplit("/", 1)[1], tmp_path / "characters")
    (source,) = stored.spell_sources
    pack = next(c for c in stored.containers if c.catalog_id == "backpack")
    assert (source.name, source.location.kind, source.location.id) == (book, "container", pack.instance_id)
    packed = carried_load(stored, dw).packed
    without = carried_load(stored.model_copy(update={"spell_sources": []}), dw).packed
    assert packed == without + 1                                   # the book takes a stowed slot

    page.get_by_role("tab", name=re.compile("Grimoire")).press("Enter")
    grimoire = page.get_by_role("tabpanel", name=re.compile("Grimoire"))
    carried = grimoire.get_by_label("Carried books and scrolls")
    expect(carried).to_contain_text(re.compile(rf"{re.escape(book)}\s*in Backpack · 3 spells"))
    page.get_by_role("tab", name=re.compile("Possessions")).press("Enter")
    expect(page.get_by_test_id("slot-packed")).to_have_text(re.compile(rf"^{packed} / "))
    assert not errors, errors
