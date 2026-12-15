"""Phone layout in a real browser: full-screen layers must escape the leaf.

A ``position:fixed`` layer only covers the screen when nothing above it is a
scroll container, transformed, filtered, clipped or paint-contained. Chromium
forgives some of these; iOS WebKit (every iPhone browser) does not: a fixed box
inside a scrolled overflow box is laid against that box's content, which hid
the "… n more ☞" slip's × off-screen and left the slip over the bottom tabs.

So rather than trust one engine's rendering, this checks the rule itself on the
live app at phone size: open every "… more ☞" list from a scrolled leaf, climb
from the slip to the page, and fail on any ancestor that would capture it. It
also taps the × and a bottom tab the way a thumb would (hit-testing first).

Needs Playwright's browsers (``python -m playwright install chromium webkit``);
skips when they are missing.
"""
from __future__ import annotations

import socket
import threading
import time
import uuid
from pathlib import Path

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

from aose.characters.storage import save_character  # noqa: E402
from aose.models.character import CharacterSpec, ClassEntry, ItemInstance  # noqa: E402
from aose.models.ruleset import RuleSet  # noqa: E402
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")

GEAR = ["torch", "iron_rations", "crowbar", "garlic", "grappling_hook", "hammer_small",
        "holy_symbol", "iron_spike", "lantern", "mirror_small", "flask_of_oil",
        "stakes_and_mallet", "tinder_box", "waterskin", "wine_pint", "standard_rations"]

# Climbs from the slip's parent to <body>; the viewport (html) is the one
# scroller allowed to hold a fixed box.
CAPTORS_JS = """
(el) => {
  const bad = [];
  for (let e = el.parentElement; e && e !== document.documentElement; e = e.parentElement) {
    if (e === document.body) continue;
    const s = getComputedStyle(e);
    const why = [];
    if (s.overflowY !== 'visible' || s.overflowX !== 'visible') why.push(`overflow ${s.overflowX}/${s.overflowY}`);
    if (s.transform !== 'none') why.push('transform');
    if (s.filter !== 'none') why.push('filter');
    if (s.backdropFilter && s.backdropFilter !== 'none') why.push('backdrop-filter');
    if (s.clipPath !== 'none') why.push('clip-path');
    if (s.perspective !== 'none') why.push('perspective');
    if (/paint|layout|strict|content/.test(s.contain)) why.push(`contain ${s.contain}`);
    if (/transform|filter|perspective/.test(s.willChange)) why.push(`will-change ${s.willChange}`);
    if (why.length) bad.push(`${e.tagName.toLowerCase()}.${[...e.classList].join('.')}: ${why.join(', ')}`);
  }
  return bad;
}
"""

# True when a tap at the centre of `el` lands on it (or inside it).
TAPPABLE_JS = """
(el) => {
  const r = el.getBoundingClientRect();
  if (r.bottom <= 0 || r.top >= innerHeight || r.right <= 0 || r.left >= innerWidth) return false;
  const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return !!hit && (hit === el || el.contains(hit));
}
"""


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _spec() -> CharacterSpec:
    items = [ItemInstance(instance_id=uuid.uuid4().hex, catalog_id=c) for c in GEAR]
    return CharacterSpec(
        name="Pack Mule", race_id="human",
        abilities={"STR": 18, "INT": 16, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10},
        alignment="law", classes=[ClassEntry(class_id="magic_user", level=1, hp_rolls=[4])],
        # Human racial abilities on: their four features overflow the phone list.
        ruleset=RuleSet(lift_demihuman_restrictions=True, human_racial_abilities=True),
        items=items,
    )


@pytest.fixture(scope="module")
def live_url(tmp_path_factory):
    import uvicorn

    from aose.web.app import create_app

    root = tmp_path_factory.mktemp("phone")
    chars = root / "characters"
    chars.mkdir()
    save_character("mule", _spec(), chars)
    app = create_app(data_dir=DATA_DIR, characters_dir=chars, drafts_dir=root / "drafts",
                     examples_dir=root / "examples", settings_path=root / "settings.json")
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def phone(request, playwright):
    engine = getattr(playwright, request.param)
    try:
        browser = engine.launch()
    except Exception as exc:  # browsers not downloaded
        pytest.skip(f"Playwright {request.param} unavailable: {exc}")
    device = playwright.devices["iPhone 13"] if request.param == "webkit" else {
        "viewport": {"width": 390, "height": 844}, "has_touch": True, "is_mobile": True}
    context = browser.new_context(**device)
    yield context.new_page()
    context.close()
    browser.close()


def _lay(page, leaf_id):
    """Bring a sheet to the top by its bottom tab and wait for the shuffle."""
    page.click(f"#{leaf_id}-tab")
    page.wait_for_function(f"document.querySelector('#{leaf_id}').classList.contains('top')")
    page.wait_for_timeout(700)  # the pull-out / lay-down animation


def test_every_full_list_covers_the_screen_and_closes(live_url, phone):
    page = phone
    page.goto(f"{live_url}/character/mule")
    page.wait_for_selector(".sheaf .leaf.top")
    leaves = page.eval_on_selector_all(".sheaf .leaf", "els => els.map(e => e.id)")
    opened = 0
    for leaf in leaves:
        _lay(page, leaf)
        for i in range(page.locator(f"#{leaf} .sa.capped > .more").count()):
            # open it the way a reader does: scrolled down the leaf to reach it
            page.eval_on_selector(f"#{leaf} > .folio", "f => { f.scrollTop = f.scrollHeight; }")
            more = page.locator(f"#{leaf} .sa.capped > .more").nth(i)
            more.scroll_into_view_if_needed()
            more.click()
            slip = page.locator(".sa.open")
            slip.wait_for()
            label = slip.get_attribute("aria-label")
            where = f"{leaf} · {label}"

            assert slip.evaluate(CAPTORS_JS) == [], f"{where}: an ancestor captures the fixed slip"
            box = slip.bounding_box()
            vp = page.viewport_size
            assert box and abs(box["x"]) < 1 and abs(box["y"]) < 1, f"{where}: slip not at the screen's corner"
            assert abs(box["width"] - vp["width"]) < 1 and abs(box["height"] - vp["height"]) < 1, \
                f"{where}: slip does not fill the screen"

            close = slip.locator(".sa-head .x")
            assert close.evaluate(TAPPABLE_JS), f"{where}: the × is off-screen or covered"
            close.click()
            page.wait_for_selector(".sa.open", state="detached")
            opened += 1

            # the bottom tabs answer a tap again
            other = next(lf for lf in leaves if lf != leaf)
            tab = page.locator(f"#{other}-tab")
            assert tab.evaluate(TAPPABLE_JS), f"{where}: after closing, tab {other} is covered"
            _lay(page, other)
            _lay(page, leaf)
    assert opened >= 2, "the test character should overflow at least two lists"
