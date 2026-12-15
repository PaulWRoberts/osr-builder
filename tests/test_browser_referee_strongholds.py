"""The referee's stronghold and specialist controls in a real browser, in a
Strict Mode campaign (OSE Advanced pp120-124).

Eve plans a small stone building and hires an armourer. Her sheet waits for
the referee; Bob approves the plan with a month of delivery from the campaign
character page; Eve begins it (hiring the engineer); Bob advances the delivery
month and the building month, and sets the armourer's negotiated wage. The
coins, wages and statuses are checked in the saved character.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from tests.test_browser_award_picker import _campaign  # noqa: E402
from tests.test_browser_party_stash import _signed_in, live  # noqa: E402,F401


def _characters(app):
    from aose.characters.database import HostedCharacters
    return HostedCharacters(app.state.database, "uid-eve", app.state.games)


def _eve(app, character):
    from aose.characters.storage import load_character
    return load_character(character, _characters(app))


def _gp(spec):
    return sum(c.count for c in spec.coins if c.denom == "gp" and c.location.kind in ("carried", "stashed"))


def _prepare(app, cid, character):
    """A Strict Mode campaign; Eve has a plan, an armourer and 5,000gp stashed."""
    from aose.characters.storage import save_character
    from aose.engine import specialists as sp
    from aose.engine import strongholds as sh
    from aose.models import CoinStack, StorageLocation
    data = app.state.games.get("ose")
    with app.state.database.transaction() as conn:
        conn.execute("UPDATE campaigns SET strict_mode=1 WHERE id=?", (cid,))
    spec = _eve(app, character)
    st = sh.new_plan(spec, "Stone hall")
    sh.add_line(spec, st.instance_id, {"kind": "structure", "structure_id": "civilian_stone"}, data)
    sh.update_settings(spec, st.instance_id, interior="none")
    sp.hire(spec, data, "armourer")
    spec.coins = [c for c in spec.coins if c.denom != "gp"] + [
        CoinStack(denom="gp", count=5_000, location=StorageLocation(kind="stashed"))]
    save_character(character, spec, _characters(app))
    return st.instance_id, _gp(spec)


def _open_hall(page, url, character):
    """Turn to the sheet page holding Company, then open the stronghold."""
    page.goto(f"{url}/character/{character}")
    button = page.get_by_role("button", name="Stone hall")
    index = button.evaluate("el => el.closest('[data-sheet-index]').dataset.sheetIndex")
    page.goto(f"{url}/character/{character}#sheet-{index}")
    page.reload()
    button.click()
    page.get_by_role("heading", name="Stone hall").wait_for()


def _row(page, name):
    return page.locator(".campaign-strongholds tr").filter(has_text=name)


def test_referee_approves_and_runs_a_build_and_sets_a_wage(live, browser):
    app, url = live
    bob, eve = (_signed_in(browser, url, n) for n in ("bob", "eve"))
    cid, aid, character = _campaign(app)
    sid, start = _prepare(app, cid, character)
    errors = []

    # Eve's sheet waits for the referee: no Begin or Buy under Strict Mode.
    player = eve.new_page()
    player.on("pageerror", lambda exc: errors.append(str(exc)))
    _open_hall(player, url, character)
    build = player.get_by_test_id("stronghold-construction")
    expect(build).to_contain_text("Waiting for the referee's approval")
    expect(player.get_by_role("button", name="Begin construction")).to_have_count(0)

    # Bob approves with a month of delivery.
    referee = bob.new_page()
    referee.on("pageerror", lambda exc: errors.append(str(exc)))
    sheet = f"{url}/campaigns/{cid}/characters/{aid}"
    referee.goto(sheet)
    row = _row(referee, "Stone hall")
    row.get_by_label("Delivery (months)").fill("1")
    row.get_by_role("button", name="Approve").click()
    expect(referee.get_by_role("heading", name="Stronghold receipt")).to_be_visible()
    st = _eve(app, character).strongholds[0]
    assert st.status == "approved" and st.approval.by == "Bob" and st.approval.delivery_months == 1
    assert st.approval.price_gp == 3_000 and not st.approval.buy

    # Eve begins: the price leaves her stash and the engineer is hired.
    _open_hall(player, url, character)
    expect(player.get_by_role("button", name="Buy outright", exact=False)).to_have_count(0)
    player.get_by_label("Hire 1 engineer", exact=False).check()
    player.get_by_role("button", name="Begin construction").click()
    player.get_by_test_id("stronghold-days").wait_for()
    expect(player.get_by_role("button", name="Abandon")).to_have_count(0)     # the referee's call
    spec = _eve(app, character)
    assert spec.strongholds[0].status == "building" and _gp(spec) == start - 3_000
    assert [h.specialist_id for h in spec.specialists] == ["armourer", "engineer"]

    # Bob advances the delivery month (free), then the building month.
    referee.goto(sheet)
    _row(referee, "Stone hall").get_by_role("button", name="Advance a month (delivery)").click()
    expect(referee.get_by_role("heading", name="Stronghold receipt")).to_be_visible()
    assert _gp(_eve(app, character)) == start - 3_000
    referee.goto(sheet)
    _row(referee, "Stone hall").get_by_role("button", name="Advance a month (pays wages)").click()
    expect(referee.get_by_role("heading", name="Stronghold receipt")).to_be_visible()
    spec = _eve(app, character)
    st = spec.strongholds[0]
    assert st.status == "complete" and st.construction.wages_paid_gp == 750
    assert _gp(spec) == start - 3_000 - 750
    assert [h.specialist_id for h in spec.specialists] == ["armourer"]     # the engineer has gone

    # Bob negotiates the armourer's wage.
    referee.goto(sheet)
    armourer = referee.locator(".campaign-specialists tr").filter(has_text="Armourer")
    armourer.get_by_label("Wage each (gp)").fill("80")
    armourer.get_by_role("button", name="Set wage").click()
    expect(referee.get_by_role("heading", name="Specialist receipt")).to_be_visible()
    assert _eve(app, character).specialists[0].wage_gp == 80

    _open_hall(player, url, character)
    expect(player.get_by_test_id("stronghold-total")).to_contain_text("3,750")
    assert errors == []
