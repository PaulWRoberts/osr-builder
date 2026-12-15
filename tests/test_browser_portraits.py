"""Portraits in a real browser (Chromium): picked at the wizard's identity step
and shown on the sheet; changed from the sheet's portrait frame. Skips when
Playwright's Chromium is missing."""
from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")

from fastapi.testclient import TestClient  # noqa: E402
from playwright.sync_api import expect  # noqa: E402

from aose.characters.drafts import load_draft, save_draft  # noqa: E402
from aose.characters.storage import load_character, save_character  # noqa: E402
from tests.test_browser_party_stash import _free_port  # noqa: E402,F401
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401
from tests.twin import EXAMPLES_DIR  # noqa: E402


def _page(browser):
    page = browser.new_context(reduced_motion="reduce").new_page()
    page.errors = []
    page.on("pageerror", lambda exc: page.errors.append(str(exc)))
    return page


def _dwarf_at_identity(client, drafts):
    draft_id = client.get("/wizard/new").headers["location"].strip("/").split("/")[1]
    draft = load_draft(draft_id, drafts)
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, drafts)
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    client.post(f"/wizard/{draft_id}/hp/roll")
    client.post(f"/wizard/{draft_id}/hp")
    return draft_id


def test_a_portrait_picked_in_the_wizard_is_on_the_new_sheet(local_live, browser, tmp_path):
    app, url = local_live
    client = TestClient(app, follow_redirects=False)
    draft_id = _dwarf_at_identity(client, tmp_path / "drafts")
    page = _page(browser)
    page.goto(f"{url}/wizard/{draft_id}/identity")
    # the race's first portrait is picked until the player picks another
    expect(page.get_by_role("radio", name="Dwarf, male")).to_be_checked()
    page.get_by_role("radio", name="Dwarf, female, bearded").check()
    expect(page.get_by_test_id("portrait-preview")).to_have_text("Dwarf, female, bearded")
    # another race's portraits wait behind "More portraits"
    expect(page.get_by_role("radio", name="Gnome, female")).to_be_hidden()
    page.get_by_text("More portraits").click()
    expect(page.get_by_role("radio", name="Gnome, female")).to_be_visible()
    page.get_by_role("radio", name="Dwarf, female, bearded").check()
    page.get_by_label("Character Name").fill("Dís")
    page.get_by_role("radio", name="Lawful").check()
    page.get_by_role("button", name=re.compile(r"^Next")).click()
    expect(page).to_have_url(re.compile(r"/equipment$"))

    client.post(f"/wizard/{draft_id}/equipment/roll-gold")
    client.post(f"/wizard/{draft_id}/equipment")
    location = client.post(f"/wizard/{draft_id}/finalize").headers["location"]
    character_id = location.rsplit("/", 1)[1]
    assert load_character(character_id, tmp_path / "characters").portrait == "dwarf-female-bearded"
    page.goto(f"{url}{location}")
    page.get_by_role("tab", name="Particulars").click()
    portrait = page.get_by_role("img", name="Portrait: Dwarf, female, bearded")
    expect(portrait).to_be_visible()
    assert re.search(r"/portraits/ose/dwarf-female-bearded\.webp\?v=", portrait.get_attribute("src"))
    assert page.errors == []


def test_changing_the_portrait_from_the_sheet(local_live, browser, tmp_path):
    app, url = local_live
    save_character("thorin", load_character("thorin", EXAMPLES_DIR), tmp_path / "characters")
    page = _page(browser)
    page.goto(f"{url}/character/thorin")
    page.get_by_role("tab", name="Particulars").click()
    expect(page.get_by_role("img", name="Portrait: Dwarf, male")).to_be_visible()
    page.get_by_role("button", name="Change portrait (Dwarf, male)").click()
    dialog = page.get_by_role("dialog", name="Choose a portrait")
    expect(dialog).to_be_visible()
    dialog.get_by_role("radio", name="Dwarf, female", exact=True).check()
    dialog.get_by_role("button", name="Use this portrait").click()
    expect(dialog).not_to_have_class(re.compile(r"\bon\b"))   # closed (overlays stay in the DOM)
    expect(page.get_by_role("img", name="Portrait: Dwarf, female")).to_be_visible()
    assert load_character("thorin", tmp_path / "characters").portrait == "dwarf-female"
    assert page.errors == []


def test_a_pick_closed_without_saving_is_forgotten(local_live, browser, tmp_path):
    app, url = local_live
    save_character("thorin", load_character("thorin", EXAMPLES_DIR), tmp_path / "characters")
    page = _page(browser)
    page.goto(f"{url}/character/thorin")
    page.get_by_role("tab", name="Particulars").click()
    page.get_by_role("button", name="Change portrait (Dwarf, male)").click()
    dialog = page.get_by_role("dialog", name="Choose a portrait")
    dialog.get_by_role("radio", name="Dwarf, female", exact=True).check()
    expect(page.get_by_test_id("portrait-preview")).to_have_text("Dwarf, female")
    dialog.get_by_role("button", name="×").click()
    expect(dialog).not_to_have_class(re.compile(r"\bon\b"))
    page.get_by_role("button", name="Change portrait (Dwarf, male)").click()
    expect(dialog.get_by_role("radio", name="Dwarf, male", exact=True)).to_be_checked()
    expect(page.get_by_test_id("portrait-preview")).to_have_text("Dwarf, male")
    assert load_character("thorin", tmp_path / "characters").portrait is None
    assert page.errors == []
