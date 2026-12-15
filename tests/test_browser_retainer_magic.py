"""The employer rolls a hired enchanter's level-up choices on the retainer's
own sheet (two games, Phase 4a Task 7): a glamour and a Rune Granted roll,
posted to the retainer twins.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import threading
import time

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402
from aose.characters import load_character  # noqa: E402
from aose.data.games import Games  # noqa: E402
from aose.paths import DATA_ROOT  # noqa: E402
from tests.test_browser_party_stash import _free_port  # noqa: E402,F401
from tests.test_retainer_magic import _employ, _hire  # noqa: E402


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture
def live_dw(tmp_path, games):
    import uvicorn
    from fastapi.testclient import TestClient

    from aose.web.app import create_app
    from tests.twin import EXAMPLES_DIR
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    client = TestClient(app, follow_redirects=False)
    client.characters_dir = tmp_path / "characters"
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    yield client, f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


def test_employer_rolls_a_hired_enchanters_level_up(live_dw, browser, games):
    client, url = live_dw
    dw = games.get("dolmenwood")
    npc = _hire(dw, "enchanter", race="elf", level=2, seed=1)
    npc.name = "Ysolde"
    rid = _employ(client, dw, npc, xp_for=3)
    assert client.post(f"/character/pc/retainer/{rid}/levelup",
                       data={"class_id": "enchanter"}).status_code == 303

    page = browser.new_context().new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{url}/character/pc")
    page.get_by_role("tab", name="Possessions").click()
    page.get_by_role("listitem").filter(has_text="Ysolde").first.click()
    page.get_by_role("button", name="Full sheet").click()
    choices = page.get_by_test_id("retainer-level-choices")
    expect(choices).to_contain_text("Glamours (1 to choose)")
    expect(choices).to_contain_text("Rune Granted (1 to roll)")

    choices.get_by_role("button", name="Roll d20").click()
    expect(choices).not_to_contain_text("Glamours (1 to choose)")
    choices.get_by_role("button", name="Roll", exact=True).click()
    expect(choices).not_to_contain_text("Rune Granted (1 to roll)")
    expect(choices).to_contain_text("Level 3:")

    ret = next(r for r in load_character("pc", client.characters_dir).retainers if r.id == rid)
    assert len(ret.spec.feature_choices["glamours"]) == 3
    assert set(ret.spec.grant_rolls["rune_granted"]) == {2, 3}
    assert not errors, errors
