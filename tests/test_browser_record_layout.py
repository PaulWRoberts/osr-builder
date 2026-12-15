"""The Record keeps its fixed height and shows the weapon table its AC system needs.

* Ascending AC and THAC0: Weapon · Dmg · Hit · Range · Notes, no per-AC grid
  (the owner's call: Hit already gives the roll).
* The attack matrix: Weapon · Dmg · Hit · AC 9 … −3, and on a phone a strip of
  the rolls under each weapon.
* Every AC system's Record fits its 850 px folio without scrolling.

See docs/ARCHITECTURE.md, "The Record's layout". Needs Playwright's Chromium;
skips when it is missing.
"""
from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from aose.characters import save_character  # noqa: E402
from aose.models import CharacterSpec, ClassEntry, ItemInstance, RuleSet  # noqa: E402
from tests.test_browser_party_stash import _free_port  # noqa: E402,F401
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401

PHONE = {"viewport": {"width": 390, "height": 844}, "has_touch": True, "is_mobile": True}
SYSTEMS = ("ascending", "descending_thac0", "descending_matrix")


def _fighter(tmp_path, ac_system):
    """STR 16 (+2 to hit): a Spear in hand, so Spear and Unarmed rows."""
    def item(i, c, eq=None):
        return ItemInstance(instance_id=i, catalog_id=c, equip=eq)
    spec = CharacterSpec(
        name="Aldric Vane", abilities={"STR": 16, "INT": 9, "WIS": 10, "DEX": 13, "CON": 14, "CHA": 11},
        race_id="human", alignment="law",
        classes=[ClassEntry(class_id="fighter", level=3, xp=4500, hp_rolls=[8, 5, 6])],
        items=[item("sp", "spear", "main_hand"), item("sh", "shield", "off_hand"),
               item("cm", "chain_mail", "armor"), item("sw", "sword")],
        ruleset=RuleSet(ac_system=ac_system))
    save_character(ac_system, spec, tmp_path / "characters")


def _row(page, name):
    return page.locator(".sheaf .leaf.top table.weap tr.w").filter(
        has=page.locator("td.l", has_text=name)).first


def test_the_record_fits_and_drops_the_grid_without_the_matrix(local_live, browser, tmp_path):
    _app, url = local_live
    for system in SYSTEMS:
        _fighter(tmp_path, system)
    context = browser.new_context(reduced_motion="reduce", viewport={"width": 1440, "height": 900})
    context.add_init_script("localStorage.setItem('aose.dice', 'off')")
    for system in SYSTEMS:
        page = context.new_page()
        page.goto(f"{url}/character/{system}")
        table = page.locator(".sheaf .leaf.top table.weap")
        expect(table).to_be_visible()
        # The folio is 850 px and The Record never scrolls inside it.
        fit = page.evaluate("""() => { const f = document.querySelector('.sheaf .leaf.top .folio');
            return [f.scrollHeight, f.clientHeight]; }""")
        assert fit[0] <= fit[1], f"{system}: {fit}"

        spear = _row(page, "Spear")
        # Hit is the +2 STR bonus in every system (a fighter 1-3 adds nothing).
        expect(spear.get_by_role("button", name="Roll Spear attack")).to_have_text("+2")
        if system == "descending_matrix":
            expect(table.locator("th.acn")).to_have_count(13)
            # THAC0 19 needs 10 against AC 9; +2 STR makes it 8.
            expect(spear.locator("td.acn").first).to_have_text("8")
            expect(spear.locator("td.l")).to_contain_text("brace")
            expect(table.get_by_role("columnheader", name="Notes")).to_have_count(0)
        else:
            expect(table.locator("th.acn")).to_have_count(0)
            expect(table.get_by_role("columnheader", name="Range")).to_be_visible()
            # the spear's thrown range and its brace quality
            expect(spear.locator("td.rng")).to_have_text("20/40/60′")
            expect(spear.locator("td.nts")).to_contain_text("brace")
        # The attack line names the system's base figure: no per-weapon repeat.
        line = page.get_by_test_id("attack-line")
        expect(line).to_have_text(re.compile({
            "ascending": r"^Attack\s*\+0\s*· Missile",
            "descending_thac0": r"^THAC0\s*19\s*· Missile",
            "descending_matrix": r"^Matrix row\s*THAC0 19\s*· Missile"}[system]))
        page.close()


def test_phone_shows_the_matrix_as_a_strip_and_notes_under_the_name(local_live, browser, tmp_path):
    _app, url = local_live
    _fighter(tmp_path, "descending_matrix")
    _fighter(tmp_path, "ascending")
    page = browser.new_context(reduced_motion="reduce", **PHONE).new_page()
    page.add_init_script("localStorage.setItem('aose.dice', 'off')")

    page.goto(f"{url}/character/descending_matrix")
    spear = _row(page, "Spear")
    expect(spear.locator("td.acn").first).to_be_hidden()
    strip = spear.locator("xpath=following-sibling::tr[1]").locator(".mxstrip > span")
    expect(strip).to_have_count(13)
    expect(strip.first).to_have_text("8")
    expect(strip.first).to_be_visible()

    page.goto(f"{url}/character/ascending")
    spear = _row(page, "Spear")
    expect(spear.locator("td.nts")).to_be_hidden()
    expect(spear.locator(".pnotes")).to_be_visible()
    expect(spear.locator(".pnotes")).to_contain_text("brace")
    expect(spear.locator(".pnotes")).to_contain_text("20/40/60′")


def test_phone_name_frame_spans_the_leaf(local_live, browser, tmp_path):
    """The name frame is a size container, so it has no width of its own: on a
    phone it must stretch across the leaf, not shrink to its padding (it did,
    and set the name one letter per line)."""
    _app, url = local_live
    _fighter(tmp_path, "ascending")
    page = browser.new_context(reduced_motion="reduce", **PHONE).new_page()
    page.add_init_script("localStorage.setItem('aose.dice', 'off')")
    page.goto(f"{url}/character/ascending")
    frame = page.locator(".sheaf .leaf.top .namebox")
    name = frame.locator(".cname")
    expect(name).to_be_visible()
    folio = page.locator(".sheaf .leaf.top .folio").bounding_box()
    box = frame.bounding_box()
    assert box["width"] > folio["width"] * 0.8, (box, folio)
    # "Aldric Vane" on one line: no taller than its own line height allows
    line = name.evaluate("e => parseFloat(getComputedStyle(e).lineHeight)")
    assert name.bounding_box()["height"] < 2 * line
