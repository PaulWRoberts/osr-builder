"""The sheet stays readable at a common laptop size and in a fight on a phone.

* At 1280 × 720 the sheaf is scaled to its 0.8 floor (``fitScale``); no text a
  player reads may render under the spec's 10 px caption floor.
* On a phone, AC, HP and initiative sit on the first screen of The Record and
  stay pinned while the leaf scrolls (``.glance``), without moving Combat from
  its place after the saves; the dice box's die sits in the divider-tab bar,
  clear of every tab and figure.

Needs Playwright's Chromium; skips when it is missing.
"""
from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from aose.characters import save_character  # noqa: E402
from aose.models import CharacterSpec, ClassEntry, ItemInstance  # noqa: E402
from tests.test_browser_party_stash import _free_port  # noqa: E402,F401
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401

PHONE = {"viewport": {"width": 390, "height": 844}, "has_touch": True, "is_mobile": True}

# Every visible text run on the top sheet: its rendered size (computed size
# times every transformed ancestor's scale).
SMALLEST = """() => {
  const top = document.querySelector('.sheaf .leaf.top .folio');
  const out = [];
  const walk = document.createTreeWalker(top, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = walk.nextNode())) {
    const text = n.textContent.trim();
    const el = n.parentElement;
    if (!text || el.closest('.overlay, [inert], [hidden]')) continue;
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    if (!r.width || !r.height || cs.visibility === 'hidden') continue;
    let scale = 1;
    for (let a = el; a; a = a.parentElement) {
      const t = getComputedStyle(a).transform;
      if (t && t !== 'none') { const m = new DOMMatrix(t); scale *= Math.hypot(m.a, m.b); }
    }
    out.push([parseFloat(cs.fontSize) * scale, text.slice(0, 30), el.className]);
  }
  return out;
}"""


def _mage(tmp_path, hp=3):
    spec = CharacterSpec(
        name="Mirel", abilities={"STR": 9, "INT": 15, "WIS": 10, "DEX": 12, "CON": 10, "CHA": 9},
        race_id="human", alignment="neutral",
        classes=[ClassEntry(class_id="magic_user", level=1, hp_rolls=[hp])],
        items=[ItemInstance(instance_id="dag", catalog_id="dagger", equip="main_hand")])
    save_character("mirel", spec, tmp_path / "characters")


def test_no_sheet_text_under_the_caption_floor_at_1280x720(local_live, browser, tmp_path):
    _app, url = local_live
    _mage(tmp_path)
    context = browser.new_context(reduced_motion="reduce", viewport={"width": 1280, "height": 720})
    context.add_init_script("localStorage.setItem('aose.dice', 'off')")
    for sheet in (1, 2, 3, 4):
        page = context.new_page()
        page.goto(f"{url}/character/mirel#sheet-{sheet}")
        expect(page.locator(f'.sheaf .leaf.top[data-sheet-index="{sheet}"]')).to_have_count(1)
        scale = page.evaluate("new DOMMatrix(getComputedStyle(document.querySelector('.stage')).transform).a")
        assert scale == pytest.approx(0.8)          # the clamp: the worst case
        runs = page.evaluate(SMALLEST)
        assert len(runs) > 20
        small = [r for r in runs if r[0] < 10 - 0.05]
        assert small == [], f"sheet {sheet}: {small}"
        page.close()


def test_phone_record_shows_ac_and_hp_first_and_keeps_them_pinned(local_live, browser, tmp_path):
    _app, url = local_live
    _mage(tmp_path, hp=3)
    page = browser.new_context(reduced_motion="reduce", **PHONE).new_page()
    page.add_init_script("localStorage.setItem('aose.dice', 'off')")
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/character/mirel")

    glance = page.get_by_role("group", name="Combat at a glance")
    ac = glance.get_by_role("button", name="AC 9: armour class breakdown")   # PB: unarmoured AC 9
    hp = glance.get_by_role("button", name="HP 3 of 3: wound or heal")
    for fig in (ac, hp, glance.get_by_role("button", name="Roll party initiative (d6), at a glance")):
        expect(fig).to_be_in_viewport(ratio=1)
    # The sections keep the order the owner approved: Combat after the saves.
    order = page.evaluate("""() => ['.sheaf .leaf.top .core', '.sheaf .leaf.top .combat']
        .map((s) => document.querySelector(s).getBoundingClientRect().top)""")
    saves_top = page.get_by_role("button", name=re.compile(r"^Roll a save vs Death")).bounding_box()["y"]
    assert order[0] < saves_top < order[1]

    # Pinned while the leaf scrolls down to the weapons.
    page.evaluate("document.querySelector('.sheaf .leaf.top .folio').scrollTop = 900")
    expect(hp).to_be_in_viewport(ratio=1)
    # A press opens the same HP popover as the trapezoid in Combat.
    # Under a loaded suite the first press can land while the leaf is still
    # settling from the scroll; press again (at most twice more) until it opens.
    pop = page.locator("#pop-hp")
    for attempt in range(3):
        hp.click()
        try:
            expect(pop).to_have_class(re.compile(r"\bon\b"), timeout=2000)
            break
        except AssertionError:
            if attempt == 2:
                raise
    page.keyboard.press("Escape")

    # The die sits in the tab bar, beside the tabs and over no figure.
    die = page.locator(".dicedock .dd-die").bounding_box()
    tabs = [t.bounding_box() for t in page.locator(".sheaf .leaf .ltab").all()]
    assert all(t["x"] + t["width"] <= die["x"] for t in tabs)
    assert die["y"] >= min(t["y"] for t in tabs) - 2
    # Below the leaf's own edge, so no figure ever scrolls under it (it used to
    # cover the Death / Poison save circle).
    folio = page.locator(".sheaf .leaf.top .folio").bounding_box()
    assert die["y"] >= folio["y"] + folio["height"] - 1
    assert errors == []


def test_glance_strip_is_phone_only(local_live, browser, tmp_path):
    _app, url = local_live
    _mage(tmp_path)
    page = browser.new_context(reduced_motion="reduce", viewport={"width": 1440, "height": 900}).new_page()
    page.goto(f"{url}/character/mirel")
    expect(page.get_by_role("button", name="3 /3 Hit points")).to_be_visible()
    expect(page.get_by_role("group", name="Combat at a glance")).to_be_hidden()


@pytest.fixture
def both_games_live(tmp_path):
    """OSE and Dolmenwood, local mode, on a real port."""
    import threading
    import time

    import uvicorn

    from tests.test_game_picker import _app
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


# A thief (skills), a Dolmenwood hunter (skills, kindred) and a Dolmenwood
# enchanter on slot encumbrance (spells, slots): sheets the mage doesn't show.
@pytest.mark.parametrize("game,race_id,class_id,rules", [
    ("ose", "human", "thief", None),
    ("dolmenwood", "grimalkin", "hunter", None),
    ("dolmenwood", "elf", "enchanter", {"encumbrance": "slots"}),
])
def test_other_classes_and_dolmenwood_keep_the_caption_floor(both_games_live, browser, tmp_path,
                                                            game, race_id, class_id, rules):
    from aose.data.loader import GameData
    from aose.paths import game_dir
    from tests.golden_specs import _dw_spec
    data = GameData.load(game_dir(game))
    if game == "dolmenwood":
        spec = _dw_spec("who", race_id, data.classes[class_id], 1, data, rules=rules)
    else:
        spec = CharacterSpec(
            name="who", abilities={a: 13 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
            race_id=race_id, alignment="neutral",
            classes=[ClassEntry(class_id=class_id, level=1, hp_rolls=[4])])
    save_character("who", spec, tmp_path / "characters")
    context = browser.new_context(reduced_motion="reduce", viewport={"width": 1280, "height": 720})
    context.add_init_script("localStorage.setItem('aose.dice', 'off')")
    first = context.new_page()
    first.goto(f"{both_games_live}/character/who")
    expect(first.locator(".sheaf .leaf.top")).to_have_count(1)
    sheets = first.locator(".sheaf .leaf").count()      # a sheet with no spells has three
    first.close()
    assert sheets >= 3
    for sheet in range(1, sheets + 1):
        page = context.new_page()
        page.goto(f"{both_games_live}/character/who#sheet-{sheet}")
        expect(page.locator(f'.sheaf .leaf.top[data-sheet-index="{sheet}"]')).to_have_count(1)
        runs = page.evaluate(SMALLEST)
        assert len(runs) > 20
        small = [r for r in runs if r[0] < 10 - 0.05]
        assert small == [], f"{game} {class_id} sheet {sheet}: {small}"
        page.close()
