"""Dolmenwood's optional rules and kindred backgrounds in a real browser
(plan 4b Task 8).

- The wizard's rules step lists Other Combat Matters (DPB p168); a breggle
  fighter made under Death's door and Training rolls a background from the
  breggle table (DPB p34), shown under Particulars.
- Death's door (DPB p168), on a phone (375px): a blow past 0 HP leaves the
  character dying at 0, with a 2-in-6 chance each Round and no Bind wounds;
  magical healing saves them at 1 HP for a point from a random ability score.
- Training (DPB p25): 250gp a week per Level with a mentor; alone, a quarter
  of that a week for twice the weeks (62.5gp at Level 1), paid from coins.
- Simple spell books (DPB p78): a Mentor's spell goes into the one book with
  no picker, so the book holds four spells.

The server's dice are fixed by patching the engine's roll, as the other
browser tests do. Needs Playwright's Chromium; skips when it is missing.
Desktop Chromium, plus the death's-door flow at phone width.
"""
from __future__ import annotations

import random
import re

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from aose.characters import load_character  # noqa: E402
from aose.characters.storage import save_character  # noqa: E402
from aose.data.games import Games, pinned_spec  # noqa: E402
from aose.engine.currency import total_value_cp  # noqa: E402
from aose.engine.spell_sources import starting_book_source  # noqa: E402
from aose.models import Ability, CharacterSpec, ClassEntry, CoinStack, RuleSet  # noqa: E402
from aose.paths import DATA_ROOT  # noqa: E402
from tests.test_browser_dolmenwood import ABILITIES, _pick, live_server  # noqa: E402,F401
from tests.test_dw_training import dw_fighter  # noqa: E402

DW = Games.load(DATA_ROOT).get("dolmenwood")


def _new_page(browser, **context):
    page = browser.new_context(reduced_motion="reduce", **context).new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    return page, errors


def _act(page, overlay_id, button, path):
    """Press a button in a modal or popover and wait until the finished action
    has closed it: a closed overlay drops its ``on`` class (and with it the
    pointer), though a closing modal still reads as visible."""
    with page.expect_response(lambda r: r.url.endswith(path)):
        button.click()
    expect(page.locator(f"#{overlay_id}")).not_to_have_class(re.compile(r"(^|\s)on(\s|$)"))


def _breggle_fighter(**rules) -> CharacterSpec:
    return pinned_spec(CharacterSpec(
        name="Hobb", abilities={a.value: 10 for a in Ability},
        race_id="breggle", race_method="race_and_class", alignment="neutral",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        ruleset=RuleSet(game="dolmenwood", **rules)), DW)


def test_dolmenwood_rules_in_the_wizard(live_server, browser, tmp_path, monkeypatch):
    from aose.engine import secondary_skills
    rolled = []
    real = secondary_skills.roll_step

    def fixed(entries, history, rng=None):
        step = real(entries, history, random.Random(4))
        rolled.append(step)
        return step
    monkeypatch.setattr(secondary_skills, "roll_step", fixed)

    page, errors = _new_page(browser)
    page.goto(live_server)
    page.get_by_role("button", name="New Character").click()
    page.get_by_role("link", name="Dolmenwood").click()
    expect(page).to_have_url(re.compile(r"/abilities$"))

    # The rules tab: Customise, then Other Combat Matters (DPB p168).
    page.goto(page.url.replace("/abilities", "/preset"))
    page.get_by_text("Customise", exact=True).click()
    expect(page.get_by_role("radio", name=re.compile(r"^Customise"))).to_be_checked()
    page.get_by_role("button", name=re.compile(r"^Customise the rules")).click()
    expect(page.get_by_role("heading", name="Optional Rules")).to_be_visible()
    combat = page.get_by_role("group", name="Other Combat Matters")
    for rule in ("Attacking with Two Weapons", "Death’s Door", "Non-Lethal Attacks"):
        expect(combat.get_by_role("checkbox", name=re.compile(rf"^{rule}"))).to_be_visible()
    combat.get_by_role("checkbox", name=re.compile(r"^Death’s Door")).check()
    page.get_by_role("checkbox", name=re.compile(r"^Training")).check()
    page.get_by_role("button", name=re.compile(r"^Continue: Roll Abilities")).click()

    expect(page).to_have_url(re.compile(r"/abilities$"))
    for ability in ABILITIES:
        page.get_by_role("button", name=f"Roll {ability}").click()
    page.get_by_role("button", name=re.compile(r"^Continue")).click()
    page.get_by_text("Kindred and class", exact=True).click()
    page.get_by_role("button", name=re.compile(r"^Next: Kindred")).click()
    _pick(page, "Breggle")
    page.get_by_role("button", name=re.compile(r"^Next: Class")).click()
    _pick(page, "Fighter")
    page.get_by_role("button", name=re.compile(r"^Next")).click()
    expect(page.get_by_role("heading", name="Ability Score Adjustments")).to_be_visible()
    page.get_by_role("button", name=re.compile(r"^Next: HP")).click()
    page.get_by_role("button", name="Roll HP").click()
    page.get_by_role("button", name=re.compile(r"^Next: Identity")).click()

    # Identity: the breggle's own table, "Background" (DPB p19, p34).
    page.get_by_role("textbox", name="Character Name").fill("Hobb")
    page.get_by_role("button", name=re.compile(r"^Roll age")).click()
    expect(page.get_by_role("button", name=re.compile(r"^Re-roll age"))).to_be_visible()
    page.get_by_role("button", name=re.compile(r"^Roll lifespan")).click()
    expect(page.get_by_role("button", name=re.compile(r"^Re-roll lifespan"))).to_be_visible()
    background = page.get_by_role("group", name="Background")
    with page.expect_response(lambda r: r.url.endswith("/identity/skill-roll")):
        background.get_by_role("button", name="Roll background").click()
    expect(background).to_contain_text(rolled[-1]["name"])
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

    stored = load_character(page.url.rstrip("/").rsplit("/", 1)[1], tmp_path / "characters")
    assert stored.ruleset.deaths_door and stored.ruleset.training
    breggle = [e.name for e in DW.races["breggle"].backgrounds.entries]
    (name,) = stored.secondary_skills
    assert name in breggle and name == rolled[-1]["name"]
    page.get_by_role("tab", name=re.compile("Particulars")).press("Enter")
    particulars = page.get_by_role("tabpanel", name=re.compile("Particulars"))
    expect(particulars).to_contain_text(f"Background:{name}")
    assert not errors, errors


def test_deaths_door_round_and_revival(live_server, browser, tmp_path, monkeypatch):
    """At 375px. The d6s are fixed at 3: the Round passes (3 > 2), and the
    revival's ability die picks the third ability, WIS."""
    from aose.engine import dice
    seen = []

    def three(expr, rng=None):
        seen.append(expr)
        return 3
    monkeypatch.setattr(dice, "roll", three)
    save_character("hobb", _breggle_fighter(deaths_door=True), tmp_path / "characters")
    page, errors = _new_page(browser, viewport={"width": 375, "height": 812})
    page.goto(f"{live_server}/character/hobb")

    record = page.get_by_role("tabpanel", name="I The Record")
    record.get_by_role("button", name="8 /8 Hit points").click()
    pop = page.get_by_role("dialog", name="Hit points")
    pop.get_by_role("spinbutton").first.fill("20")
    _act(page, "pop-hp", pop.get_by_role("button", name="Damage", exact=True), "/hp/damage")
    record.get_by_role("button", name="0 /8 Hit points").click()
    expect(pop).to_contain_text("Unconscious — 0 hp")
    expect(pop).to_contain_text("Each round: 2-in-6 chance of dying.")
    expect(pop.get_by_role("button", name="Bind wounds")).to_have_count(0)
    _act(page, "pop-hp", pop.get_by_role("button", name="Next round"), "/death/next-round")
    assert load_character("hobb", tmp_path / "characters").death_state == "dying"   # 3 > 2
    record.get_by_role("button", name="0 /8 Hit points").click()
    expect(pop).to_contain_text("Unconscious — 0 hp")

    pop.get_by_role("checkbox", name="Magical").check()
    _act(page, "pop-hp", pop.get_by_role("button", name="Heal", exact=True), "/hp/heal")
    stored = load_character("hobb", tmp_path / "characters")
    assert stored.death_state == "alive" and not stored.weakened
    assert stored.ability_losses == {Ability.WIS: 1}
    assert seen == ["1d6", "1d6"]
    expect(record.get_by_role("button", name="1 /8 Hit points")).to_be_visible()
    # the score rolls a check; its label opens the breakdown
    expect(record.get_by_role("button", name="Roll a WIS check (9)")).to_be_visible()
    record.get_by_role("button", name="WIS — breakdown").click()
    wis = page.get_by_role("dialog", name="WIS")
    expect(wis).to_contain_text("Base 9")
    expect(wis).to_contain_text("Back from death's door: −1")
    assert not errors, errors


def test_train_alone_for_a_week(live_server, browser, tmp_path):
    """A Level 1 fighter with the XP for Level 2 and 100gp: the modal offers
    250gp a week with a mentor, 62.5gp alone; one week alone costs 62.5gp."""
    spec = dw_fighter(DW, level=1, gp=100)
    save_character("wendel", spec, tmp_path / "characters")
    page, errors = _new_page(browser)
    page.goto(f"{live_server}/character/wendel")

    record = page.get_by_role("tabpanel", name="I The Record")
    record.get_by_role("button", name=re.compile(r"Train → 2")).click()
    modal = page.get_by_role("dialog", name="Training: Fighter")
    expect(modal.get_by_role("radio", name=re.compile(r"^With a mentor"))).to_have_accessible_name(
        re.compile(r"1d4 weeks at 250gp a week"))
    alone = modal.get_by_role("radio", name=re.compile(r"^Alone"))
    expect(alone).to_have_accessible_name(re.compile(r"twice the weeks at 62\.5gp a week"))
    alone.check()
    modal.get_by_role("spinbutton", name="Weeks").fill("1")
    _act(page, "modal-training-fighter", modal.get_by_role("button", name="Start training"), "/start")
    record.get_by_role("button", name=re.compile(r"Training 0\/2 wk")).click()   # doubled
    expect(modal).to_contain_text(re.compile(r"Training alone:\s*week\s*0\s*of 2"))
    _act(page, "modal-training-fighter", modal.get_by_role("button", name="Train a week (62.5gp)"), "/week")
    record.get_by_role("button", name=re.compile(r"Training 1\/2 wk")).click()
    expect(modal).to_contain_text("Paid so far: 62.5gp.")

    stored = load_character("wendel", tmp_path / "characters")
    training = stored.classes[0].training
    assert (training.weeks_done, training.cp_paid) == (1, 6250)
    assert total_value_cp(stored) == 10000 - 6250                      # 100gp less 62.5gp
    assert not errors, errors


def test_simple_spell_book_takes_a_fourth_spell(live_server, browser, tmp_path):
    """A magician's premade book holds three spells (DPB p72); under Simple
    Spell Books the Mentor's spell is copied into it with no book to pick."""
    cls = DW.classes["magician"]
    book = starting_book_source(cls, 0, DW)
    spec = pinned_spec(CharacterSpec(
        name="Morwen", abilities={a.value: 10 for a in Ability},
        race_id="human", race_method="race_and_class", alignment="neutral",
        classes=[ClassEntry(class_id="magician", level=1, hp_rolls=[4],
                            spellbook=[e.spell_id for e in book.entries])],
        spell_sources=[book],
        ruleset=RuleSet(game="dolmenwood", simple_spell_books=True)), DW)
    save_character("morwen", spec, tmp_path / "characters")
    page, errors = _new_page(browser)
    page.goto(f"{live_server}/character/morwen")
    page.get_by_role("tab", name=re.compile("Grimoire")).press("Enter")
    grimoire = page.get_by_role("tabpanel", name=re.compile("Grimoire"))
    grimoire.get_by_role("button", name="Memorise", exact=True).click()
    drawer = page.get_by_role("dialog", name="Manage spells")
    expect(drawer).to_contain_text(f"Written into {book.name}, the character's spell book.")
    expect(drawer.get_by_label("Write it into")).to_have_count(0)
    spell_id = drawer.get_by_label("Mentor").input_value()
    with page.expect_response(lambda r: r.url.endswith("/spells/learn")):
        drawer.get_by_role("button", name="Learn from mentor").click()

    stored = load_character("morwen", tmp_path / "characters")
    (source,) = stored.spell_sources
    assert len(source.entries) == 4 and source.entries[-1].spell_id == spell_id
    assert spell_id in stored.classes[0].spellbook
    page.keyboard.press("Escape")
    carried = grimoire.get_by_label("Carried books and scrolls")
    expect(carried).to_contain_text(re.compile(rf"{re.escape(book.name)}\s*carried · 4 spells"))
    assert not errors, errors
