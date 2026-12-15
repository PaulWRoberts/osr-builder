"""Closed overlays are out of the keyboard's reach, and an open one keeps it.

A closed drawer, modal or popover is only faded out, so ``Overlay.svelte`` makes
it ``inert``; without that, Tab reached the wizard's hidden "Discard draft"
button and Enter deleted the draft. An open modal keeps Tab inside itself
(``lib/events.js``). Needs Playwright's Chromium; skips when it is missing.
"""
from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")

from fastapi.testclient import TestClient  # noqa: E402
from playwright.sync_api import expect  # noqa: E402

from aose.characters import save_character  # noqa: E402
from aose.characters.drafts import load_draft  # noqa: E402
from aose.models import CharacterSpec, ClassEntry, ItemInstance  # noqa: E402
from tests.test_browser_party_stash import _free_port  # noqa: E402,F401
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401
from tests.wizard_helpers import drive_wizard_to_equipment  # noqa: E402

# Where focus is, and whether it sits inside a closed overlay.
FOCUS = """() => {
  const el = document.activeElement;
  const closed = el && el.closest('.overlay:not(.on)');
  return {tag: el ? el.tagName : null, text: el ? (el.textContent || el.value || '').trim() : '',
          hidden: !!closed, overlay: closed ? closed.id : null};
}"""


def _tab_walk(page, presses):
    """Press Tab ``presses`` times; every stop that landed in a closed overlay."""
    page.locator("body").focus()
    hidden = []
    for _ in range(presses):
        page.keyboard.press("Tab")
        where = page.evaluate(FOCUS)
        if where["hidden"]:
            hidden.append(where)
    return hidden


def test_tab_never_reaches_the_hidden_discard_draft_button(local_live, browser, tmp_path):
    app, url = local_live
    draft_id = drive_wizard_to_equipment(TestClient(app, follow_redirects=False), tmp_path)
    page = browser.new_context(reduced_motion="reduce").new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/wizard/{draft_id}/equipment")

    discard = page.get_by_role("button", name="Discard draft", exact=True)
    # Closed: inert, so it can't take focus even when asked, and no Tab stop
    # lands in it.
    expect(page.locator("#modal-discard-draft")).to_have_attribute("inert", "")
    discard.evaluate("el => el.focus()")
    assert page.evaluate(FOCUS)["text"] != "Discard draft"
    stops = page.locator("a[href],button,input:not([type=hidden]),select,textarea,summary").count()
    assert _tab_walk(page, stops + 5) == []

    # Pressing Enter wherever Tab lands never deletes the draft.
    page.locator("body").focus()
    for _ in range(15):
        page.keyboard.press("Tab")
    assert page.evaluate(FOCUS)["text"] != "Discard draft"
    assert load_draft(draft_id, tmp_path / "drafts") is not None

    # Opened from the keyboard, the modal takes focus and keeps it.
    page.get_by_role("button", name="Cancel and discard draft").focus()
    page.keyboard.press("Enter")
    expect(discard).to_be_visible()
    keep = page.get_by_role("button", name="Keep writing")
    expect(keep).to_be_focused()
    texts = set()
    for _ in range(6):
        page.keyboard.press("Tab")
        where = page.evaluate("() => !!document.activeElement.closest('#modal-discard-draft')")
        assert where, "Tab left the open modal"
        texts.add(page.evaluate(FOCUS)["text"])
    assert {"Keep writing", "Discard draft"} <= texts
    # Esc closes it and hands focus back to the trigger; the draft is untouched.
    page.keyboard.press("Escape")
    expect(page.locator("#modal-discard-draft")).to_have_attribute("inert", "")
    expect(page.get_by_role("button", name="Cancel and discard draft")).to_be_focused()
    assert load_draft(draft_id, tmp_path / "drafts") is not None
    assert errors == []


def test_tab_on_the_sheet_skips_every_closed_overlay(local_live, browser, tmp_path):
    _app, url = local_live
    spec = CharacterSpec(
        name="Wren", abilities={"STR": 13, "INT": 15, "WIS": 10, "DEX": 12, "CON": 10, "CHA": 9},
        race_id="human", alignment="neutral",
        classes=[ClassEntry(class_id="magic_user", level=1, hp_rolls=[3])],
        items=[ItemInstance(instance_id="dag", catalog_id="dagger", equip="main_hand")])
    save_character("wren", spec, tmp_path / "characters")
    page = browser.new_context(reduced_motion="reduce", viewport={"width": 1440, "height": 900}).new_page()
    page.add_init_script("localStorage.setItem('aose.dice', 'off')")
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/character/wren")
    expect(page.get_by_role("button", name=re.compile(r"^Roll a STR check"))).to_be_visible()
    closed = page.locator(".overlay:not(.on)")
    assert closed.count() > 10        # the sheet keeps many panels mounted
    assert page.locator(".overlay:not(.on):not([inert])").count() == 0
    assert _tab_walk(page, 150) == []
    assert errors == []


def test_opening_focus_never_pulls_back_from_a_field_already_chosen(local_live, browser, tmp_path):
    """A modal focuses its first field a moment after it opens; a player (or a
    quick test) who has already moved to a later field keeps it. Before, the
    late focus landed on Retainer name and the Fee typed next went into the name.
    """
    _, url = local_live
    save_character("wyn", CharacterSpec(
        name="Wyn", abilities={k: 13 for k in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
        race_id="human", alignment="law",
        classes=[ClassEntry(class_id="fighter", level=4, hp_rolls=[8] * 4)]), tmp_path / "characters")
    page = browser.new_context(reduced_motion="reduce").new_page()
    page.goto(f"{url}/character/wyn#sheet-3")

    hire = page.locator("#modal-hire")
    # open, then move to Fee a task later (once the modal is no longer inert),
    # well inside the opening focus's delay
    page.get_by_role("button", name="Hire retainer").evaluate("""el => new Promise(r => {
      el.click();
      setTimeout(() => { document.querySelector('#modal-hire input[name=wage_gp]').focus(); r(); }, 0);
    })""")
    assert page.evaluate("() => document.activeElement.name") == "wage_gp"
    expect(hire).to_have_class(re.compile(r"\bon\b"))
    # a page timer set after the opening one, and longer, runs after it
    assert page.evaluate(
        "() => new Promise(r => setTimeout(() => r(document.activeElement.name), 120))") == "wage_gp"
