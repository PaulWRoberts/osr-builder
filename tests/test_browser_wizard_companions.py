"""Wizard companions in a real browser: a mule bought at creation is shown on
the equipment step, carries gear moved onto it, and sells back with its load
returning to Carried.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")

from fastapi.testclient import TestClient  # noqa: E402

from aose.characters.drafts import load_draft, save_draft  # noqa: E402
from tests.wizard_helpers import drive_wizard_to_equipment  # noqa: E402
from tests.test_browser_party_stash import _free_port  # noqa: E402,F401
from aose.paths import game_dir

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def local_live(tmp_path):
    """The local (no sign-in) app on a real port."""
    import uvicorn

    from tests.settings_helpers import use_ruleset
    from aose.models import RuleSet
    from aose.web.app import create_app
    (tmp_path / "examples").mkdir()
    use_ruleset(tmp_path / "settings.json", RuleSet())
    app = create_app(data_dir=game_dir("ose"), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=tmp_path / "settings.json")
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    yield app, f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


ANIMALS = "details[data-pane-kind=animal]"


def test_wizard_mule_is_shown_loaded_and_sold_back(local_live, browser, tmp_path):
    app, url = local_live
    drafts = tmp_path / "drafts"
    draft_id = drive_wizard_to_equipment(TestClient(app, follow_redirects=False), tmp_path)
    draft = load_draft(draft_id, drafts)
    draft["gold"] = 100
    save_draft(draft_id, draft, drafts)

    page = browser.new_context().new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/wizard/{draft_id}/equipment")

    # Two mules: two panes (keyed by kind and id, so they never collide).
    page.fill("#shop-search", "mule")
    for n in (1, 2):
        page.click("button[data-pick=buy][data-item=mule]")
        page.wait_for_function(f"document.querySelectorAll('{ANIMALS}').length === {n}")
    page.fill("#shop-search", "torch")
    page.click("button[data-pick=buy][data-item=torch]")
    page.wait_for_selector("details[data-pane-kind=carried] li[data-modal^='modal-item-carried-']")
    draft = load_draft(draft_id, drafts)
    assert draft["gold"] == 100 - 60 - 1
    mule = draft["animals"][0]["instance_id"]
    torch = next(i["instance_id"] for i in draft["items"] if i["catalog_id"] == "torch")
    assert page.locator(f"{ANIMALS} .inv-pane-name").all_text_contents() == ["Mule", "Mule"]

    # Move the torches onto the first mule: they show under it.
    page.click(f"li[data-modal='modal-item-carried-{torch}']")
    modal = f"#modal-item-carried-{torch}"
    page.wait_for_selector(f"{modal}.on")
    option = page.locator(f"{modal} select.move-dest option[data-id='{mule}']").get_attribute("value")
    page.select_option(f"{modal} select.move-dest", option)
    page.wait_for_selector(f"{ANIMALS} li[data-modal='modal-item-animal-{mule}-{torch}']")
    assert page.locator(f"li[data-modal='modal-item-carried-{torch}']").count() == 0
    assert load_draft(draft_id, drafts)["items"][0]["location"] == {"kind": "animal", "id": mule}

    # Sell that mule back: half price, one mule left, the torches carried again.
    page.click(f"form[data-companion='{mule}'] button[value=sell]")
    page.wait_for_function(f"document.querySelectorAll('{ANIMALS}').length === 1")
    page.wait_for_selector(f"li[data-modal='modal-item-carried-{torch}']")
    draft = load_draft(draft_id, drafts)
    assert draft["gold"] == 39 + 15
    assert [a["instance_id"] for a in draft["animals"]] != [mule] and len(draft["animals"]) == 1
    (back,) = draft["items"]
    assert back["location"] == {"kind": "carried", "id": None} and back["count"] == 6
    assert not errors, errors
