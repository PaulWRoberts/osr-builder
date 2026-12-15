"""Magical research in a real browser (3r Task 6): the Grimoire's research drawer.

- A Dolmenwood magician writes her own spell, researches it, pays the two
  weeks one at a time, and on the final week writes it into a new book made
  from a carried blank spell book (DPB p78; A74). The die is fixed.
- An OSE magic-user researches ESP, pays all four weeks at once with no book
  to pick (OSE books hold any number of spells), and fails the 15% roll.

Needs Playwright's Chromium; skips when it is missing. Desktop Chromium, plus
the drawer at phone width (375px).
"""
from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from aose.characters import load_character  # noqa: E402
from aose.characters.storage import save_character  # noqa: E402
from aose.data.games import Games, pinned_spec  # noqa: E402
from aose.engine.spell_sources import starting_book_source  # noqa: E402
from aose.models import ContainerInstance, ItemInstance, RuleSet  # noqa: E402
from aose.paths import DATA_ROOT  # noqa: E402
from tests.test_browser_dolmenwood import live_server  # noqa: E402,F401
from tests.test_browser_party_stash import live  # noqa: E402,F401
from tests.test_research import caster, gp_at  # noqa: E402

L2 = "magic_user_esp"


def _fix_die(monkeypatch, value, seen):
    def fake(dice, rng=None):
        seen.append(dice)
        return value
    monkeypatch.setattr("aose.engine.research.roll", fake)


def _open_drawer(browser, url, *, width=1280, height=900):
    page = browser.new_context(reduced_motion="reduce",
                               viewport={"width": width, "height": height}).new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url)
    page.get_by_role("tab", name=re.compile("Grimoire")).press("Enter")
    grimoire = page.get_by_role("tabpanel", name=re.compile("Grimoire"))
    grimoire.get_by_role("button", name="Research", exact=True).click()
    drawer = page.get_by_role("dialog", name="Spell research")
    expect(drawer).to_be_visible()
    return page, grimoire, drawer, errors


def _pay(page, drawer, label):
    with page.expect_response(lambda r: r.url.endswith("/pay")):
        drawer.get_by_role("button", name=label).click()


def test_dolmenwood_magician_writes_researches_and_books_a_spell(live_server, browser, tmp_path,
                                                                 monkeypatch):
    dw = Games.load(DATA_ROOT).get("dolmenwood")
    book = starting_book_source(dw.classes["magician"], 0, dw)
    book.entries = book.entries[:2]                                  # one page left
    spec = pinned_spec(caster("magician", 1, stashed_gp=5000, ruleset=RuleSet(game="dolmenwood"),
                              race_method="race_and_class",
                              spellbook=[e.spell_id for e in book.entries]), dw)
    spec.spell_sources.append(book)
    spec.items.append(ItemInstance(instance_id="blank1", catalog_id="spell_book_blank"))
    save_character("mallow", spec, tmp_path / "characters")
    page, grimoire, drawer, errors = _open_drawer(browser, f"{live_server}/character/mallow")

    # Write a Rank 1 spell of her own (outside a campaign: no referee to wait for).
    write = drawer.get_by_role("region", name="Write a new spell")
    write.get_by_label("Name", exact=True).fill("Ember Ward")
    write.get_by_label("Rank").select_option("1")
    write.get_by_label("Description").fill("A ring of warm air.\n<b>not bold</b>")
    write.get_by_role("button", name="Write spell").click()
    own = drawer.get_by_role("region", name="Your own spells")
    expect(own).to_contain_text("Ember Ward")
    expect(own).to_contain_text("<b>not bold</b>")                   # shown as text
    stored = load_character("mallow", tmp_path / "characters")
    (cs,) = stored.custom_spells

    # Research it: Rank 1 is 2 weeks and 1,000gp (DPB p78), 1-in-6 to fail.
    own.get_by_role("button", name="Research").click()
    expect(grimoire.get_by_test_id("research-status")).to_have_text(
        "Researching Ember Ward · week 0 of 2")
    under_way = drawer.get_by_role("region", name="Research under way")
    expect(under_way.get_by_label("Write it into")).to_have_count(0)   # not the final week yet
    _pay(page, under_way, "Pay 500gp")
    expect(grimoire.get_by_test_id("research-status")).to_have_text(
        "Researching Ember Ward · week 1 of 2")
    assert gp_at(load_character("mallow", tmp_path / "characters"), "stashed") == 4500

    # The final week: write it into a new book made from the blank one.
    seen = []
    _fix_die(monkeypatch, 2, seen)                                   # 2 > 1: success
    target = under_way.get_by_label("Write it into")
    expect(target.locator("option")).to_have_count(2)                # the book with room, the blank
    expect(target.locator("option[value=new]")).to_have_text(re.compile(r"a new book$"))
    target.select_option("new")
    under_way.get_by_label("New book's name").fill("Folio of the Fen")
    _pay(page, under_way, "Pay 500gp")
    expect(drawer.get_by_test_id("research-outcome")).to_have_text("Succeeded: Ember Ward learned")
    expect(grimoire.get_by_test_id("research-status")).to_have_count(0)
    assert seen == ["1d6"]

    stored = load_character("mallow", tmp_path / "characters")
    assert gp_at(stored, "stashed") == 4000                          # 1,000gp in all
    assert cs.id in stored.classes[0].spellbook
    books = {s.name: [e.spell_id for e in s.entries] for s in stored.spell_sources}
    assert books["Folio of the Fen"] == [cs.id]
    assert len(books[book.name]) == 2                                # the other book untouched
    assert not any(i.catalog_id == "spell_book_blank" for i in stored.items)

    drawer.get_by_role("button", name="Dismiss").click()
    expect(drawer.get_by_test_id("research-outcome")).to_have_count(0)
    assert not errors, errors


def test_ose_magic_user_pays_every_week_at_once_and_fails(live_server, browser, tmp_path,
                                                          monkeypatch):
    save_character("mu", caster(level=3, stashed_gp=3000), tmp_path / "characters")
    page, grimoire, drawer, errors = _open_drawer(browser, f"{live_server}/character/mu",
                                                  width=375, height=812)
    research = drawer.get_by_role("region", name="Magic-User research")
    research.get_by_label("Spell to research").select_option(L2)
    expect(research).to_contain_text("15% chance of failure (PB p134)")
    research.get_by_role("button", name="Begin research").click()
    under_way = drawer.get_by_role("region", name="Research under way")
    expect(under_way).to_contain_text("week 0 of 4")

    under_way.get_by_label("Weeks").fill("4")
    expect(under_way.get_by_role("button", name="Pay 2000gp")).to_be_visible()
    expect(under_way.get_by_label("Write it into")).to_have_count(0)   # OSE: no book to pick
    expect(drawer.get_by_role("region", name="Rewrite a lost spell book")).to_be_visible()
    seen = []
    _fix_die(monkeypatch, 10, seen)                                  # 10 <= 15: failure
    _pay(page, under_way, "Pay 2000gp")
    expect(drawer.get_by_test_id("research-outcome")).to_have_text(
        "Failed (rolled 10): the time and gold are lost")
    assert seen == ["1d100"]
    stored = load_character("mu", tmp_path / "characters")
    assert gp_at(stored, "stashed") == 1000 and L2 not in stored.classes[0].spellbook

    # At 375px the drawer fits the screen: nothing runs off its right edge.
    width = page.evaluate("document.querySelector('#drawer-research .ov-card').getBoundingClientRect().right")
    assert width <= 376
    assert not errors, errors


# ── Phase 3r Task 8: the Mentor, studying, and the referee's approval ─────

def _dw_magician(dw, *, full_book=True, **spec):
    """A Dolmenwood magician L1 (INT 10: no Intelligence modifier) carrying her
    first premade starting book: three spells, so the book is full (DPB p78)."""
    book = starting_book_source(dw.classes["magician"], 0, dw)
    if not full_book:
        book.entries = book.entries[:2]
    caster_spec = caster("magician", 1, ruleset=spec.pop("ruleset", RuleSet(game="dolmenwood")),
                         race_method="race_and_class",
                         spellbook=[e.spell_id for e in book.entries], **spec)
    caster_spec.abilities = {**caster_spec.abilities, "INT": 10}
    caster_spec = pinned_spec(caster_spec, dw)
    caster_spec.spell_sources.append(book)
    return caster_spec


def _rank1_unknown(dw, spec):
    known = set(spec.classes[0].spellbook)
    lists = set(dw.classes["magician"].spell_lists)
    return sorted((s for s in dw.spells.values()
                   if s.level == 1 and set(s.spell_lists) & lists and s.id not in known),
                  key=lambda s: s.name)


def _page(browser, url):
    page = browser.new_context(reduced_motion="reduce").new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url)
    page.get_by_role("tab", name=re.compile("Grimoire")).press("Enter")
    return page, page.get_by_role("tabpanel", name=re.compile("Grimoire")), errors


def test_dolmenwood_mentor_lesson_needs_a_book(live_server, browser, tmp_path):
    """DPB p78 with A74: a Mentor's spell is written into a carried book with
    room, or a carried blank book that becomes a new one. The lesson is free."""
    dw = Games.load(DATA_ROOT).get("dolmenwood")
    spec = _dw_magician(dw, stashed_gp=100)
    spell = _rank1_unknown(dw, spec)[0]
    save_character("wren", spec, tmp_path / "characters")
    page, grimoire, errors = _page(browser, f"{live_server}/character/wren")

    # The only book is full and no blank book is carried: no lesson.
    grimoire.get_by_role("button", name="Memorise", exact=True).click()
    drawer = page.get_by_role("dialog", name="Manage spells")
    expect(drawer).to_contain_text("A learned spell must be written into a spell book")
    expect(drawer.get_by_role("button", name="Learn from mentor")).to_be_disabled()
    expect(drawer.get_by_label("Write it into")).to_have_count(0)

    # With a blank book carried, the lesson turns it into a new Woldish book.
    spec.items.append(ItemInstance(instance_id="blank1", catalog_id="spell_book_blank"))
    save_character("wren", spec, tmp_path / "characters")
    page.reload()
    page.get_by_role("tab", name=re.compile("Grimoire")).press("Enter")
    grimoire.get_by_role("button", name="Memorise", exact=True).click()
    drawer.get_by_label("Mentor").select_option(spell.id)
    target = drawer.get_by_label("Write it into")
    expect(target.locator("option")).to_have_count(1)                  # the full book isn't offered
    target.select_option("new")
    drawer.get_by_label("New book's name").fill("Wren's Primer")
    drawer.get_by_label("Language").select_option(label="Woldish")
    with page.expect_response(lambda r: r.url.endswith("/spells/learn")):
        drawer.get_by_role("button", name="Learn from mentor").click()

    stored = load_character("wren", tmp_path / "characters")
    assert spell.id in stored.classes[0].spellbook
    books = {s.name: s for s in stored.spell_sources}
    assert [e.spell_id for e in books["Wren's Primer"].entries] == [spell.id]
    assert books["Wren's Primer"].language == "woldish"
    assert len(books[spec.spell_sources[0].name].entries) == 3        # the full book untouched
    assert not any(i.catalog_id == "spell_book_blank" for i in stored.items)
    assert gp_at(stored, "stashed") == 100                            # a Mentor charges no gold
    assert not errors, errors


def test_dolmenwood_study_fails_then_succeeds(live_server, browser, tmp_path, monkeypatch):
    """DPB p78 and p144: studying a spell book is an Intelligence Check (d6 + INT
    modifier, 4 or more). The book is scribed in Woldish and, under Slots, lands
    in the carried backpack: still to hand. A failed spell can't be studied
    again before the next Level."""
    dw = Games.load(DATA_ROOT).get("dolmenwood")
    rules = RuleSet(game="dolmenwood", **{**dw.game.pinned_rules, "encumbrance": "slots"})
    spec = _dw_magician(dw, ruleset=rules)
    spec.containers.append(ContainerInstance(instance_id="pack1", catalog_id="backpack"))
    failed, learned = _rank1_unknown(dw, spec)[:2]
    save_character("sedge", spec, tmp_path / "characters")
    page, grimoire, errors = _page(browser, f"{live_server}/character/sedge")

    # Scribe a second book in Woldish holding two spells she doesn't know.
    grimoire.get_by_role("button", name="Scribe").click()
    market = page.get_by_role("dialog", name="Market and Workshop")
    # Scribe opens the drawer on Found or given, at the spell book form.
    expect(market.locator("[data-intent=found]")).to_have_attribute("aria-pressed", "true")
    expect(market.get_by_role("button", name="Spell book or scroll")).to_have_attribute("aria-pressed", "true")
    market.get_by_label("Type").select_option("spellbook")
    market.get_by_label("Language").select_option(label="Woldish")
    market.get_by_label("Name (optional)").fill("Marsh Primer")
    for spell in (failed, learned):
        market.get_by_label("Spell to add").select_option(spell.id)
        market.get_by_role("button", name="Add", exact=True).click()
    with page.expect_response(lambda r: "/acquire" in r.url):
        market.get_by_role("button", name="Add to inventory").click()
    stored = load_character("sedge", tmp_path / "characters")
    primer = next(s for s in stored.spell_sources if s.name == "Marsh Primer")
    assert primer.language == "woldish"
    assert (primer.location.kind, primer.location.id) == ("container", "pack1")
    page.keyboard.press("Escape")

    def study(spell, die):
        monkeypatch.setattr("aose.engine.ability_mods.roll", lambda dice, rng=None: die)
        grimoire.get_by_label("Carried books and scrolls").get_by_text("Marsh Primer").click()
        modal = page.get_by_role("dialog", name="Marsh Primer")
        row = modal.get_by_role("listitem").filter(has_text=spell.name)
        with page.expect_response(lambda r: r.url.endswith("/spell-sources/copy")):
            row.get_by_role("button", name="Study").click()

    study(failed, 2)                                                  # 2 + 0 < 4: fails
    study(learned, 4)                                                 # 4 + 0: succeeds
    grimoire.get_by_label("Carried books and scrolls").get_by_text("Marsh Primer").click()
    modal = page.get_by_role("dialog", name="Marsh Primer")
    row = modal.get_by_role("listitem").filter(has_text=failed.name)
    expect(row).to_contain_text("study failed")
    expect(row.get_by_role("button", name="Study")).to_have_count(0)
    expect(modal.get_by_role("button", name="Study")).to_have_count(0)   # the other is known now

    stored = load_character("sedge", tmp_path / "characters")
    assert stored.classes[0].study_failed == {failed.id: 1}
    assert learned.id in stored.classes[0].spellbook
    assert failed.id not in stored.classes[0].spellbook
    assert not errors, errors


def test_a_modal_reopened_while_an_action_is_in_flight_stays_open(live_server, browser, tmp_path,
                                                                  monkeypatch):
    """A modal action's Study button closes its modal at once (data-close); the
    page is shown when the answer lands. A player who reopens the modal before
    then must keep it: the late answer closes only the overlay it was sent
    from, while that one is still open."""
    dw = Games.load(DATA_ROOT).get("dolmenwood")
    spec = _dw_magician(dw)
    other = starting_book_source(dw.classes["magician"], 1, dw)     # spells she doesn't know
    spec.spell_sources.append(other)
    save_character("fen", spec, tmp_path / "characters")
    monkeypatch.setattr("aose.engine.ability_mods.roll", lambda dice, rng=None: 2)   # fails
    page, grimoire, errors = _page(browser, f"{live_server}/character/fen")
    held = []
    page.route("**/spell-sources/copy", lambda route: held.append(route))   # hold the answer
    first, second = (dw.spells[e.spell_id].name for e in other.entries[:2])

    book = grimoire.get_by_label("Carried books and scrolls").get_by_text(other.name)
    modal = page.get_by_role("dialog", name=other.name)
    book.click()
    with page.expect_request(lambda r: r.url.endswith("/spell-sources/copy")):
        modal.get_by_role("listitem").filter(has_text=first).get_by_role("button", name="Study").click()
    book.click()                                                     # reopened mid-flight
    with page.expect_response(lambda r: r.url.endswith("/spell-sources/copy")):
        held.pop().continue_()
    expect(modal.get_by_role("listitem").filter(has_text=first)).to_contain_text("study failed")
    # Still open: the other spell's Study button takes a real click.
    modal.get_by_role("listitem").filter(has_text=second).get_by_role("button", name="Study").click(
        trial=True)
    assert not errors, errors


def test_referee_approves_a_players_new_spell(live, browser, monkeypatch):
    """In a campaign a player's own spell waits for the referee, who sets its
    level and failure chance (PB p134: at least 15%); the player then researches
    it: a level 1 spell is 2 weeks and 1,000gp."""
    from aose.characters.database import HostedCharacters
    from tests.test_browser_award_picker import _campaign
    from tests.test_browser_party_stash import _signed_in
    app, url = live
    bob, eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    cid, aid, character = _campaign(app)
    store = HostedCharacters(app.state.database, "uid-eve", app.state.games)
    spec = caster(level=1, stashed_gp=2000)
    spec.name = load_character(character, store).name
    save_character(character, spec, store)
    errors = []

    player = eve.new_page()
    player.on("pageerror", lambda exc: errors.append(str(exc)))
    _, _, drawer, _ = _open_drawer_on(player, f"{url}/character/{character}")
    write = drawer.get_by_role("region", name="Write a new spell")
    write.get_by_label("Name", exact=True).fill("Eve's Ember")
    write.get_by_label("Level").select_option("1")
    write.get_by_label("Description").fill("A spark that lights a fire.")
    write.get_by_role("button", name="Propose to the referee").click()
    own = drawer.get_by_role("region", name="Your own spells")
    expect(own).to_contain_text("Awaiting the referee")
    expect(own.get_by_role("button", name="Research")).to_have_count(0)

    referee = bob.new_page()
    referee.on("pageerror", lambda exc: errors.append(str(exc)))
    referee.goto(f"{url}/campaigns/{cid}/characters/{aid}")
    section = referee.get_by_role("region", name="Spell research")
    expect(section).to_contain_text("Awaiting your approval")
    section.get_by_label("Level").select_option("1")
    section.get_by_label(re.compile(r"^Failure")).fill("20")
    section.get_by_role("button", name="Approve").click()
    expect(referee.get_by_role("heading", name="Research receipt")).to_be_visible()
    (cs,) = load_character(character, store).custom_spells
    assert (cs.status, cs.approved_by, cs.level, cs.fail_at_or_below) == ("approved", "Bob", 1, 20)

    _, grimoire, drawer, _ = _open_drawer_on(player, f"{url}/character/{character}")
    drawer.get_by_role("region", name="Your own spells").get_by_role("button", name="Research").click()
    under_way = drawer.get_by_role("region", name="Research under way")
    expect(under_way).to_contain_text("week 0 of 2")
    under_way.get_by_label("Weeks").fill("2")
    seen = []
    _fix_die(monkeypatch, 21, seen)                                  # 21 > 20: success
    _pay(player, under_way, "Pay 1000gp")
    expect(drawer.get_by_test_id("research-outcome")).to_have_text("Succeeded: Eve's Ember learned")
    assert seen == ["1d100"]
    stored = load_character(character, store)
    assert cs.id in stored.classes[0].spellbook
    assert gp_at(stored, "stashed") == 1000
    assert stored.custom_spells[0].approved_by == "Bob"
    assert not errors, errors


def _open_drawer_on(page, url):
    page.goto(url)
    page.get_by_role("tab", name=re.compile("Grimoire")).press("Enter")
    grimoire = page.get_by_role("tabpanel", name=re.compile("Grimoire"))
    grimoire.get_by_role("button", name="Research", exact=True).click()
    drawer = page.get_by_role("dialog", name="Spell research")
    expect(drawer).to_be_visible()
    return page, grimoire, drawer, None


def test_ose_drawers_use_ose_terms_and_explain_what_waits(live_server, browser, tmp_path):
    """A76 and the 3r review's M3, M5, M12: an OSE magic-user's Spells drawer
    says "Learn a spell" / "Add to spell book" (never Mentor or Study); the
    reversed name asks only for a reversible spell; while a project runs, the
    greyed research buttons say why."""
    save_character("mu", caster(level=3, stashed_gp=3000), tmp_path / "characters")
    page, grimoire, errors = _page(browser, f"{live_server}/character/mu")
    grimoire.get_by_role("button", name="Memorise", exact=True).click()
    spells = page.get_by_role("dialog", name="Manage spells")
    expect(spells.get_by_role("button", name="Add to spell book").first).to_be_visible()
    expect(spells.get_by_label("Learn a spell").first).to_be_visible()
    expect(spells).not_to_contain_text("Mentor")
    expect(spells).not_to_contain_text("Study")
    page.keyboard.press("Escape")

    grimoire.get_by_role("button", name="Research", exact=True).click()
    drawer = page.get_by_role("dialog", name="Spell research")
    write = drawer.get_by_role("region", name="Write a new spell")
    expect(write.get_by_label("Reversed name")).to_have_count(0)
    write.get_by_label("Reversible").check()
    expect(write.get_by_label("Reversed name")).to_be_visible()
    write.get_by_label("Reversible").uncheck()
    expect(write.get_by_label("Reversed name")).to_have_count(0)

    expect(drawer.get_by_test_id("research-busy")).to_have_count(0)
    research = drawer.get_by_role("region", name="Magic-User research")
    research.get_by_label("Spell to research").select_option(L2)
    research.get_by_role("button", name="Begin research").click()
    expect(drawer.get_by_role("region", name="Research under way")).to_contain_text("week 0 of 4")
    expect(research.get_by_role("button", name="Begin research")).to_be_disabled()
    expect(research.get_by_test_id("research-busy")).to_have_text(
        "One project at a time: finish or abandon the research under way.")
    assert load_character("mu", tmp_path / "characters").research[0].spell_ids == [L2]
    assert not errors, errors
