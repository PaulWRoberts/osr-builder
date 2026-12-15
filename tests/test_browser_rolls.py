"""On-sheet dice in a real browser: the big figures roll (aose/web/roll_routes.py,
frontend/src/lib/rolls.svelte.js) and the dice box rolls any dice.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing. Desktop Chromium only.
"""
from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from aose.characters import save_character  # noqa: E402
from aose.models import CharacterSpec, ClassEntry, ItemInstance, RuleSet  # noqa: E402
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401

ABILS = {"STR": 13, "INT": 10, "WIS": 10, "DEX": 14, "CON": 10, "CHA": 10}
READOUT = re.compile(r"(?P<label>[^:]+): (?P<notation>\S+) → (?P<total>-?\d+)"
                     r"(?: \((?P<dice>[\d · ]+)\))?(?: — (?P<outcome>.+))?")


def _thief():
    return CharacterSpec(name="Nim", abilities=ABILS, race_id="human", alignment="neutral",
                         classes=[ClassEntry(class_id="thief", level=1, hp_rolls=[3])],
                         ruleset=RuleSet(d6_thief_skills=True),
                         expertise_points={"thief": {"open_locks": 2}},
                         items=[ItemInstance(instance_id="dag", catalog_id="dagger", equip="main_hand")])


def _open(page, url, sheet):
    # no 3D dice: the readout comes as soon as the server answers
    page.add_init_script("localStorage.setItem('aose.dice', 'off')")
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/character/nim#sheet-{sheet}")
    return errors


def _last_roll(page, label):
    toast = page.locator(".app-toast.roll", has_text=f"{label}:").last
    toast.wait_for()
    match = READOUT.search(toast.inner_text())
    assert match, toast.inner_text()
    return match


def test_scores_saves_and_weapons_roll_from_the_sheet(local_live, browser, tmp_path):
    _app, url = local_live
    save_character("nim", _thief(), tmp_path / "characters")
    page = browser.new_context().new_page()
    errors = _open(page, url, 1)

    # STR 13: an OSE ability check is 1d20 at or under the score (PB p222)
    page.get_by_role("button", name="Roll a STR check (13)").click()
    roll = _last_roll(page, "STR check")
    die = int(roll["total"])
    assert roll["notation"] == "1d20"
    assert roll["outcome"].startswith("success" if die == 1 or (die != 20 and die <= 13) else "failure")
    # the label beside the score still opens its breakdown
    page.get_by_role("button", name="STR — breakdown").click()
    expect(page.locator("#modal-ability-STR")).to_have_class(re.compile(r"\bon\b"))
    page.keyboard.press("Escape")

    # a save: 1d20 at or over the circle's figure (PB p223)
    circle = page.get_by_role("button", name=re.compile(r"^Roll a save vs Death"))
    target = int(circle.inner_text())
    circle.click()
    roll = _last_roll(page, "Save vs Death / Poison")
    assert roll["outcome"] == f"{'saved' if int(roll['total']) >= target else 'failed'} (needs {target})"

    # the dagger's hit and damage figures are separate rolls, and neither
    # opens the weapon's card
    page.get_by_role("button", name="Roll Dagger attack").click()
    roll = _last_roll(page, "Dagger attack")
    assert roll["notation"].startswith("1d20")
    damage = page.get_by_role("button", name="Roll Dagger damage")
    printed = damage.inner_text()      # 1d6+1: STR 13 (PB p239), 1d6 by the book
    assert printed == "1d6+1"
    damage.click()
    roll = _last_roll(page, "Dagger damage")
    assert roll["notation"] == printed and 2 <= int(roll["total"]) <= 7
    expect(page.locator(".overlay.on")).to_have_count(0)
    assert not errors, errors


def test_a_skill_rolls_against_its_target(local_live, browser, tmp_path):
    _app, url = local_live
    save_character("nim", _thief(), tmp_path / "characters")
    page = browser.new_context().new_page()
    errors = _open(page, url, 2)
    # two expertise points: Open locks is 3-in-6, a d6 at or over 4 (CC1 p29)
    page.get_by_role("button", name="Roll Open locks (3-in-6)").click()
    roll = _last_roll(page, "Open locks")
    die = int(roll["total"])
    assert roll["outcome"] == f"{'success' if die >= 4 else 'failure'} (needs 4)"
    assert not errors, errors


def test_dice_box_and_the_next_rolls_modifier(local_live, browser, tmp_path):
    _app, url = local_live
    save_character("nim", _thief(), tmp_path / "characters")
    page = browser.new_context().new_page()
    errors = _open(page, url, 1)
    page.get_by_role("button", name="Dice box").click()
    box = page.locator("#pop-dicebox")
    box.get_by_role("button", name="Add a d6").click()
    box.get_by_role("button", name="Add a d6").click()
    box.get_by_role("button", name="Raise the bonus").click()
    expect(box.get_by_test_id("dicebox-expr")).to_have_text("2d6+1")
    box.get_by_role("button", name="Roll", exact=True).click()
    recent = box.get_by_test_id("recent-rolls").locator("li").first
    expect(recent).to_contain_text("Dice: 2d6+1 → ")
    roll = READOUT.search(recent.inner_text())
    faces = [int(v) for v in roll["dice"].split(" · ")]
    assert len(faces) == 2 and int(roll["total"]) == sum(faces) + 1
    # the box stays open for another throw
    expect(page.locator("#pop-dicebox")).to_have_class(re.compile(r"\bon\b"))

    # +2 on the next sheet roll, then back to +0
    box.get_by_role("button", name="Raise the next roll's modifier").click()
    box.get_by_role("button", name="Raise the next roll's modifier").click()
    expect(box.get_by_test_id("next-modifier")).to_have_text("+2")
    page.keyboard.press("Escape")
    page.get_by_role("button", name=re.compile(r"^Roll a save vs Death")).click()
    roll = _last_roll(page, "Save vs Death / Poison")
    assert roll["notation"] == "1d20+2"
    page.get_by_role("button", name="Dice box").click()
    expect(page.locator("#pop-dicebox").get_by_test_id("next-modifier")).to_have_text("+0")
    assert not errors, errors


def test_the_thief_skills_table_reads_and_rolls_like_the_book(local_live, browser, tmp_path):
    _app, url = local_live
    spec = _thief().model_copy(update={"ruleset": RuleSet(), "expertise_points": {}})
    save_character("nim", spec, tmp_path / "characters")
    page = browser.new_context().new_page()
    errors = _open(page, url, 2)
    table = page.get_by_test_id("skill-table-thief")
    # PB p66, 1st level: CS 87, HN 1–2
    expect(table).to_contain_text("87")
    expect(table).to_contain_text("1–2")
    page.get_by_role("button", name="Roll Climb sheer surfaces (87%)").click()
    roll = _last_roll(page, "Climb sheer surfaces")
    die = int(roll["total"])
    assert roll["notation"] == "1d100"
    assert roll["outcome"] == f"{'success' if die <= 87 else 'failure'} (needs 87 or less)"
    page.get_by_role("button", name="Roll Hear noise (1–2)").click()
    roll = _last_roll(page, "Hear noise")
    die = int(roll["total"])
    assert roll["notation"] == "1d6" and 1 <= die <= 6
    assert roll["outcome"] == f"{'success' if die <= 2 else 'failure'} (needs 1–2)"
    assert not errors, errors


def test_a_cleric_turns_the_undead_from_the_sheet(local_live, browser, tmp_path):
    _app, url = local_live
    spec = CharacterSpec(name="Nim", abilities=ABILS, race_id="human", alignment="law",
                         classes=[ClassEntry(class_id="cleric", level=2, hp_rolls=[3, 4])])
    save_character("nim", spec, tmp_path / "characters")
    page = browser.new_context().new_page()
    errors = _open(page, url, 2)
    table = page.get_by_test_id("turning-cleric")
    # PB p50, 2nd level: 1 HD T, 2 HD 7, 2* HD 9, 3 HD 11, 4 HD can't
    expect(table).to_contain_text("T")
    expect(table.get_by_role("button")).to_have_count(5)   # Lvl + 4 rollable cells
    page.get_by_role("button", name="Turn 2* HD undead (needs 9+ on 2d6)").click()
    roll = _last_roll(page, "Turn undead (2* HD)")
    total = int(roll["total"])
    assert roll["notation"] == "2d6" and 2 <= total <= 12
    if total >= 9:
        assert roll["outcome"].startswith("success (needs 9); Hit Dice turned: 2d6 → ")
    else:
        assert roll["outcome"].startswith("fails (needs 9)")
    # T: no turning roll, straight to the Hit Dice
    page.get_by_role("button", name="Turn 1 HD undead (turned, no roll)").click()
    roll = _last_roll(page, "Turn undead (1 HD)")
    assert re.fullmatch(r"turned \d+ HD \(T, no roll needed\)", roll["outcome"])
    assert not errors, errors


def test_limited_turning_closes_after_a_failure_until_a_new_encounter(local_live, browser, tmp_path):
    _app, url = local_live
    spec = CharacterSpec(name="Nim", abilities=ABILS, race_id="human", alignment="law",
                         classes=[ClassEntry(class_id="cleric", level=1, hp_rolls=[3])],
                         ruleset=RuleSet(limits_on_turning_undead=True),
                         turning={"class_id": "cleric", "last": "2s", "outcome": "failed"})
    save_character("nim", spec, tmp_path / "characters")
    page = browser.new_context().new_page()
    errors = _open(page, url, 2)
    # PB p135: a failed attempt ends turning for the encounter
    expect(page.get_by_test_id("turning-state-cleric")).to_contain_text("no more attempts")
    turn_1hd = page.get_by_role("button", name=re.compile(r"^Turn 1 HD undead"))
    expect(turn_1hd).to_be_disabled()
    page.get_by_role("button", name="New encounter").click()
    expect(page.get_by_test_id("turning-state-cleric")).to_have_count(0)
    expect(turn_1hd).to_be_enabled()
    turn_1hd.click()
    roll = _last_roll(page, "Turn undead (1 HD)")
    total = int(roll["total"])
    state = page.get_by_test_id("turning-state-cleric")
    if total >= 7:
        assert "for 1 turn" in roll["outcome"]
        expect(state).to_contain_text("Turned 1 HD")
        expect(page.get_by_role("button", name=re.compile(r"^Turn 2\* HD undead"))).to_be_enabled()
    else:
        expect(state).to_contain_text("no more attempts")
        expect(turn_1hd).to_be_disabled()
    assert not errors, errors


def test_a_dwarfs_chances_and_open_doors_roll(local_live, browser, tmp_path):
    _app, url = local_live
    spec = CharacterSpec(name="Nim", abilities={**ABILS, "STR": 16}, race_id="dwarf",
                         alignment="neutral",
                         classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])])
    save_character("nim", spec, tmp_path / "characters")
    page = browser.new_context().new_page()
    errors = _open(page, url, 2)
    # PB p228-229 and the dwarf's own: room traps and construction at 2-in-6
    page.get_by_role("button", name="Roll Detect construction tricks (2-in-6)").click()
    roll = _last_roll(page, "Detect construction tricks")
    die = int(roll["total"])
    assert roll["outcome"] == f"{'success' if die >= 5 else 'failure'} (needs 5)"
    # STR 16 opens doors 4-in-6 (PB p20), rolled from the STR breakdown
    assert not errors, errors
    page = browser.new_context().new_page()
    errors = _open(page, url, 1)
    page.get_by_role("button", name="STR — breakdown").click()
    page.get_by_role("button", name="Roll Open Doors (4-in-6)").click()
    roll = _last_roll(page, "Open Doors")
    die = int(roll["total"])
    assert roll["outcome"] == f"{'success' if die <= 4 else 'failure'} (needs 1–4)"
    assert not errors, errors


def test_a_bow_spends_arrows_and_says_when_it_is_empty(local_live, browser, tmp_path):
    """Rolling to hit with a launcher spends its loaded ammo (aose/engine/ammo.py
    ``fire``); an empty one refuses with why, and the weapon's card switches to
    the permissive way, where it rolls regardless."""
    _app, url = local_live
    archer = _thief()
    archer.items = [ItemInstance(instance_id="bow", catalog_id="short_bow", equip="main_hand",
                                 loaded_ammo_id="arr"),
                    ItemInstance(instance_id="arr", catalog_id="arrow", count=2)]
    save_character("nim", archer, tmp_path / "characters")
    page = browser.new_context().new_page()
    errors = _open(page, url, 1)

    bow_row = page.get_by_role("row", name=re.compile("Short Bow")).first
    expect(bow_row).to_contain_text("2 left")
    hit = page.get_by_role("button", name="Roll Short Bow attack")
    hit.click()
    assert _last_roll(page, "Short Bow attack (1 arrow left)")["notation"].startswith("1d20")
    expect(bow_row).to_contain_text("1 left")
    hit.click()
    _last_roll(page, "Short Bow attack (no arrows left)")
    # empty: the figure says it can't roll, and pressing it says why
    expect(hit).to_have_attribute("title", "Can't roll: no ammunition loaded")
    hit.click()
    expect(page.locator(".app-toast", has_text="Short Bow is out of ammunition")).to_be_visible()

    # the bow's card keeps the permissive way: rolls neither need nor spend ammo
    bow_row.click()
    page.get_by_role("button", name="Stop tracking ammunition").click()
    expect(page.get_by_text("Attack rolls neither spend nor need ammunition.")).to_be_visible()
    page.keyboard.press("Escape")
    expect(hit).to_have_attribute("title", "Roll to hit")
    hit.click()
    _last_roll(page, "Short Bow attack")
    assert not errors
