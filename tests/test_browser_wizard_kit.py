"""The kit-or-buy choice and the kit panel in a real browser (Chromium; WebKit
is not run). Needs Playwright's Chromium; skips when it is missing."""
from __future__ import annotations

import re
import threading
import time

import pytest

pytest.importorskip("playwright.sync_api")

from fastapi.testclient import TestClient  # noqa: E402
from playwright.sync_api import expect  # noqa: E402

from aose.characters.drafts import load_draft, save_draft  # noqa: E402
from tests.test_browser_party_stash import _free_port  # noqa: E402,F401
from tests.test_browser_wizard_companions import local_live  # noqa: E402,F401
from tests.test_wizard_kit import _fixture_draft  # noqa: E402
from tests.twin import EXAMPLES_DIR, fixture_games  # noqa: E402
from tests.wizard_helpers import drive_wizard_to_equipment  # noqa: E402

SPA = {"X-AOSE-SPA": "1"}


def _rule_on_draft(app, tmp_path):
    """A human fighter at the equipment step, Quick equipment on, nothing rolled."""
    drafts = tmp_path / "drafts"
    draft_id = drive_wizard_to_equipment(TestClient(app, follow_redirects=False), tmp_path)
    draft = load_draft(draft_id, drafts)
    draft["ruleset"]["quick_equipment"] = True
    for key in ("gold", "gold_locked", "change"):
        draft.pop(key, None)
    save_draft(draft_id, draft, drafts)
    return draft_id


def _torches(draft):
    return sum(i["count"] for i in draft["items"] if i["catalog_id"] == "torch")


def test_choosing_quick_equipment_then_rolling_and_applying_it(local_live, browser, tmp_path):
    app, url = local_live
    draft_id = _rule_on_draft(app, tmp_path)
    page = browser.new_context(reduced_motion="reduce").new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/wizard/{draft_id}/equipment")
    # Kit or buy are two choices up front; buying is the pack's default.
    choice = page.get_by_role("group", name="Starting equipment")
    expect(choice.get_by_role("button", name=re.compile(r"^Buy equipment"))).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_role("button", name="Roll starting gold")).to_be_visible()
    choice.get_by_role("button", name=re.compile(r"^Quick equipment")).click()
    expect(choice.get_by_role("button", name=re.compile(r"^Quick equipment"))).to_have_attribute("aria-pressed", "true")
    rolls = page.get_by_role("button", name=re.compile(r"^Roll "))
    expect(rolls).to_have_count(5)
    for left in range(4, -1, -1):
        rolls.first.click()
        expect(rolls).to_have_count(left)
    # A Roll button hides while its roll is out: wait for the last answer.
    expect(page.get_by_role("button", name="Apply kit")).to_be_visible()
    gold = int(page.get_by_test_id("kit-gold").inner_text())
    stored = load_draft(draft_id, tmp_path / "drafts")["kit"]["parts"]
    for key in ("class.fighter.weapons", "pack.gear"):          # each result shows once
        if stored[key]["grants"]:
            expect(page.get_by_test_id(f"kit-part-{key}").get_by_role("listitem")).to_have_count(
                len(stored[key]["grants"]))
    found = re.search(r"Torch(?: ×(\d+))?", page.get_by_test_id("kit-part-pack.basic").inner_text())
    torches = int(found.group(1) or 1)
    page.get_by_role("button", name="Apply kit").click()
    expect(page.get_by_role("button", name=re.compile(r"^Next"))).to_be_visible()
    expect(page.get_by_role("button", name="Apply kit")).to_have_count(0)
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert draft["gear_method"] == "kit" and draft["gold"] == gold
    assert _torches(draft) == torches
    # A rolled sack (CC2 p17, adventuring gear rows 9-10) is a container too.
    sacks = [g["id"] for g in draft["kit"]["parts"]["pack.gear"]["grants"]
             if (g.get("id") or "").startswith("sack_")]
    assert sorted(c["catalog_id"] for c in draft["containers"]) == sorted(["backpack", *sacks])
    assert errors == []


def test_the_shop_spends_the_kit_gold_after_apply(local_live, browser, tmp_path):
    app, url = local_live
    draft_id = _rule_on_draft(app, tmp_path)
    client = TestClient(app, follow_redirects=False)
    assert client.post(f"/wizard/{draft_id}/gear-method", data={"method": "kit"}).status_code == 303
    for part in client.get(f"/wizard/{draft_id}/equipment", headers=SPA).json()["data"]["kit"]["parts"]:
        if part["can_roll"] and not part["rolled"]:
            assert client.post(f"/wizard/{draft_id}/kit/roll", data={"part": part["key"]}).status_code == 303
    assert client.post(f"/wizard/{draft_id}/kit/apply").status_code == 303
    before = load_draft(draft_id, tmp_path / "drafts")
    page = browser.new_context(reduced_motion="reduce").new_page()
    page.goto(f"{url}/wizard/{draft_id}/equipment")
    expect(page.get_by_role("group", name="Starting equipment").get_by_role(
        "button", name=re.compile(r"^Quick equipment"))).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_role("button", name=re.compile(r"^(Re-)?[Rr]oll "))).to_have_count(0)
    page.get_by_label("Search items").fill("torch")
    with page.expect_response(lambda r: r.url.endswith("/acquire")):
        # The shop's Buy buttons carry no per-item label: data-pick/data-item is
        # the existing fallback (test_browser_award_picker.py).
        page.locator('button[data-pick="buy"][data-item="torch"]').click()
    after = load_draft(draft_id, tmp_path / "drafts")
    assert after["gold"] == before["gold"] - 1
    assert _torches(after) == _torches(before) + 6


def test_the_choice_is_hidden_with_the_rule_off(local_live, browser, tmp_path):
    app, url = local_live
    draft_id = drive_wizard_to_equipment(TestClient(app, follow_redirects=False), tmp_path)
    page = browser.new_context(reduced_motion="reduce").new_page()
    page.goto(f"{url}/wizard/{draft_id}/equipment")
    expect(page.get_by_role("heading", name="Equipment")).to_be_visible()
    expect(page.get_by_role("group", name="Starting equipment")).to_have_count(0)
    # Today's buy flow: the rolled 3d6 x 10 gp, re-rollable until a purchase.
    expect(page.get_by_text("Your starting gold can still be re-rolled")).to_be_visible()
    expect(page.get_by_role("button", name="Re-roll gold")).to_be_visible()
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert "gear_method" not in draft and "kit" not in draft and 30 <= draft["gold"] <= 180


@pytest.fixture
def fixture_live(tmp_path):
    """The local app over OSE and the DW-shaped fixture pack, on a real port,
    with a fixture warden draft at the equipment step."""
    import uvicorn

    from aose.web.app import create_app
    _client, draft_id = _fixture_draft(tmp_path)
    app = create_app(games=fixture_games(tmp_path / "packs"), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}", draft_id
    server.should_exit = True
    thread.join(timeout=5)


def test_a_choice_part_rolls_or_takes_one_pick_at_a_time(fixture_live, browser, tmp_path):
    url, draft_id = fixture_live
    page = browser.new_context(reduced_motion="reduce").new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/wizard/{draft_id}/equipment")
    page.get_by_role("group", name="Starting equipment").get_by_role(
        "button", name=re.compile(r"^Fixture kit")).click()
    part = page.get_by_test_id("kit-part-pack.adventuring")
    roll = page.get_by_role("button", name="Roll a pick for Adventuring items")
    roll.click()
    expect(part.get_by_role("listitem")).to_have_count(1)
    expect(roll).to_have_text("Roll a pick")                     # still adds a pick, never re-rolls
    page.get_by_label("Adventuring items", exact=True).select_option(label="Knife")
    page.get_by_role("button", name="Take a pick for Adventuring items").click()
    expect(part.get_by_role("listitem")).to_have_count(2)        # each pick once, no doubled lines
    picks = load_draft(draft_id, tmp_path / "drafts")["kit"]["parts"]["pack.adventuring"]["picks"]
    assert [p["rolled"] for p in picks] == [True, False] and picks[1]["row"] == 2
    expect(part.get_by_role("listitem").nth(1)).to_contain_text("Knife")
    assert errors == []


def test_with_buying_off_the_kit_is_the_only_method(browser, tmp_path):
    """Buying off (DW p19's optional rule): no choice, the kit's name, no gold
    roll; rolling and applying the kit gives its 3d6 gp."""
    import uvicorn

    from aose.web.app import create_app
    from tests.test_buy_equipment_rule import _client, _offering_pack, _to_equipment
    games = _offering_pack(tmp_path / "packs")
    draft_id = _to_equipment(_client(tmp_path, games), tmp_path, buy_equipment=False)
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    try:
        page = browser.new_context(reduced_motion="reduce").new_page()
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"http://127.0.0.1:{port}/wizard/{draft_id}/equipment")
        expect(page.get_by_text("Starting equipment: Fixture kit")).to_be_visible()
        expect(page.get_by_role("group", name="Starting equipment")).to_have_count(0)
        expect(page.get_by_role("button", name="Roll starting gold")).to_have_count(0)
        rolls = page.get_by_role("button", name=re.compile(r"^Roll "))
        expect(rolls.first).to_be_visible()
        page.get_by_role("button", name="Roll Belt pouch").click()
        expect(page.get_by_role("button", name="Re-roll Belt pouch")).to_be_visible()
        gold = int(page.get_by_test_id("kit-gold").inner_text())
        assert 3 <= gold <= 18
        stored = load_draft(draft_id, tmp_path / "drafts")
        assert stored["kit"]["parts"]["pack.gold"]["gold"] == gold
        assert "gear_method" not in stored and "gold" not in stored
        assert errors == []
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_strict_mode_asks_for_a_choice_then_locks_the_other_card(local_live, browser, tmp_path, strict):
    """Under Strict Mode neither card is chosen until the player picks; once a
    kit part is rolled the other card is locked (the old select was disabled)."""
    app, url = local_live
    draft_id = _rule_on_draft(app, tmp_path)
    page = browser.new_context(reduced_motion="reduce").new_page()
    page.goto(f"{url}/wizard/{draft_id}/equipment")
    choice = page.get_by_role("group", name="Starting equipment")
    buy = choice.get_by_role("button", name=re.compile(r"^Buy equipment"))
    kit = choice.get_by_role("button", name=re.compile(r"^Quick equipment"))
    expect(buy).to_have_attribute("aria-pressed", "false")
    expect(kit).to_have_attribute("aria-pressed", "false")
    expect(page.get_by_text("Choose one to begin.")).to_be_visible()
    kit.click()
    expect(kit).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name=re.compile(r"^Roll ")).first.click()
    expect(buy).to_be_disabled()
    expect(page.get_by_text("Locked in Strict Mode.")).to_be_visible()
    assert load_draft(draft_id, tmp_path / "drafts")["gear_method"] == "kit"
