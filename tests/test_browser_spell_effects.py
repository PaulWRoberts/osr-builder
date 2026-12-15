"""Spell dice and active effects in a real browser (aose/engine/effects.py,
EffectsStrip / EffectModals / SpellModal): a spell's dice roll at the caster's
level, and applying Shield changes the AC until time runs it out.

Needs Playwright's Chromium; skips when it is missing. Desktop Chromium only.
"""
from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from aose.characters import save_character  # noqa: E402
from aose.models import CharacterSpec, ClassEntry  # noqa: E402
from aose.models.character import SpellSlot  # noqa: E402
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401


def _mage():
    return CharacterSpec(
        name="Mira", alignment="neutral", race_id="human",
        abilities={"STR": 10, "INT": 16, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        classes=[ClassEntry(class_id="magic_user", level=5, hp_rolls=[3] * 5,
                            spellbook=["magic_user_shield", "magic_user_fire_ball"],
                            slots=[SpellSlot(level=1, spell_id="magic_user_shield"),
                                   SpellSlot(level=3, spell_id="magic_user_fire_ball")])])


def _open(page, url, sheet):
    page.add_init_script("localStorage.setItem('aose.dice', 'off')")
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/character/mira#sheet-{sheet}")
    return errors


def test_fire_ball_rolls_a_d6_per_caster_level(local_live, browser, tmp_path):
    _app, url = local_live
    save_character("mira", _mage(), tmp_path / "characters")
    page = browser.new_context().new_page()
    errors = _open(page, url, 4)
    page.locator(".spell", has_text="Fire Ball").first.click()
    modal = page.locator("#modal-spell-magic_user-magic_user_fire_ball-n")
    expect(modal).to_have_class(re.compile(r"\bon\b"))
    modal.get_by_role("button", name="Roll Damage (5d6)").click()
    toast = page.locator(".app-toast.roll", has_text="Fire Ball: Damage:").last
    toast.wait_for()
    m = re.search(r"5d6 → (\d+)", toast.inner_text())
    assert m and 5 <= int(m.group(1)) <= 30
    assert not errors


def test_shield_sets_ac_until_time_runs_out(local_live, browser, tmp_path):
    _app, url = local_live
    save_character("mira", _mage(), tmp_path / "characters")
    page = browser.new_context().new_page()
    errors = _open(page, url, 4)
    page.locator(".spell", has_text="Shield").first.click()
    modal = page.locator("#modal-spell-magic_user-magic_user_shield-n")
    expect(modal).to_have_class(re.compile(r"\bon\b"))
    modal.get_by_role("button", name="Apply Shield").click()

    page.get_by_role("tab", name=re.compile("The Record")).click()
    ac = page.locator(".acshield .num")
    expect(ac).to_have_text("4")                 # Shield: AC 4 [15] (PB p199)
    chip = page.locator(".effect-chip", has_text="Shield")
    expect(chip).to_contain_text("2 turns")

    # two turns pass: Shield ends and the AC is back to unarmoured 9
    page.locator(".effect-add").click()
    effects = page.locator("#modal-effects")
    expect(effects).to_have_class(re.compile(r"\bon\b"))
    effects.get_by_label("How much time passes").fill("2")
    effects.get_by_role("button", name="Pass time").click()
    expect(chip).to_have_count(0)
    expect(ac).to_have_text("9")
    assert not errors
