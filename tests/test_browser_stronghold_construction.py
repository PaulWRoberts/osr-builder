"""Building a stronghold month by month in a real browser (OSE Advanced p123).

A cleric with coin in the Stash begins a small stone building with one month
for delivery, hires the engineer it needs, advances through the delivery month
(no wages) and the building month (one engineer's wage), and ends with the
building complete, the engineer gone and the coins and total matching.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from aose.characters import load_character, save_character  # noqa: E402
from aose.models import CoinStack, StorageLocation  # noqa: E402
from tests.test_browser_strongholds import _add, _cleric, _start_plan  # noqa: E402
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401


def _gp(spec, kind):
    return sum(c.count for c in spec.coins if c.denom == "gp" and c.location.kind == kind)


def test_cleric_builds_a_stone_hall_month_by_month(local_live, browser, tmp_path):
    _, url = local_live
    spec = _cleric()
    spec.coins = [CoinStack(denom="gp", count=3_500, location=StorageLocation(kind="stashed")),
                  CoinStack(denom="gp", count=1_000)]
    save_character("anselm", spec, tmp_path / "characters")
    page = browser.new_context().new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/character/anselm#sheet-3")
    _start_plan(page, "Stone hall")
    _add(page, "structure", Structure="civilian_stone")
    settings = page.locator("form.sh-settings")
    settings.get_by_label("Interior").select_option("none")
    settings.get_by_role("button", name="Save").click()
    page.wait_for_function("() => document.querySelector('[data-testid=stronghold-price]')"
                           ".textContent.includes('3,000')")

    build = page.get_by_test_id("stronghold-construction")
    assert "from Stashed 3,000gp" in build.text_content().replace("\xa0", " ").replace(" gp", "gp")
    build.get_by_label("Hire 1 engineer", exact=False).check()
    build.get_by_label("Delivery (months)").fill("1")
    build.get_by_role("button", name="Begin construction").click()
    page.get_by_test_id("stronghold-days").wait_for()
    progress = page.get_by_label("Construction progress")
    assert "1 hired · 1 needed" in progress.text_content()

    page.get_by_role("button", name="Advance a month (delivery: no wages)").click()
    page.get_by_role("button", name="Advance a month (pay 750gp)").click()
    page.get_by_test_id("stronghold-total").wait_for()
    assert "3,750" in page.get_by_test_id("stronghold-total").text_content()

    spec = load_character("anselm", tmp_path / "characters")
    st = spec.strongholds[0]
    assert st.status == "complete" and st.construction.wages_paid_gp == 750
    assert spec.specialists == []                       # the engineer leaves with the job
    assert _gp(spec, "stashed") + _gp(spec, "carried") == 4_500 - 3_750
    assert errors == []
