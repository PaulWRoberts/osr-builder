"""The wizard resolves each draft's own game (Phase 0, Task 9)."""
import json
import re

import pytest

from aose.campaigns.service import CampaignService
from aose.characters import load_draft, save_draft
from aose.characters.settings import (
    UserPreset, UserSettings, all_presets, save_user_settings)
from aose.data.games import Games, mapping_game_id
from aose.models import RuleSet
from tests.conftest import create_campaign_as, page_markup
from tests.twin import (
    TWIN_ID, dev_client, spy, twin_client, twin_games, twin_hosted_app)
from tests.wizard_helpers import drive_wizard_to_equipment

SPA = {"X-AOSE-SPA": "1"}


def _payload(html):
    marker = '<script id="aose-initial" type="application/json">'
    start = html.index(marker) + len(marker)
    return json.loads(html[start:html.index("</script>", start)])


def _draft_id(response):
    """The draft id in a ``/wizard/<id>/...`` redirect."""
    assert response.status_code == 303, response.text
    return response.headers["location"].strip("/").split("/")[1]


@pytest.fixture
def twin(tmp_path):
    client = twin_client(tmp_path)
    client.drafts = tmp_path / "drafts"
    return client


def _new_draft(client, game=None):
    url = "/wizard/new" + (f"?game={game}" if game else "")
    return _draft_id(client.get(url, follow_redirects=False))


def test_twin_wizard_end_to_end(twin, tmp_path):
    calls = spy(twin.app.state.games)
    draft_id = drive_wizard_to_equipment(twin, tmp_path, game=TWIN_ID)
    assert twin.get(f"/wizard/{draft_id}/equipment", follow_redirects=False).status_code == 200
    assert twin.get(f"/wizard/{draft_id}/review", follow_redirects=False).status_code == 200
    r = twin.post(f"/wizard/{draft_id}/finalize", follow_redirects=False)
    assert r.status_code == 303
    assert set(calls) == {TWIN_ID}
    char_id = r.headers["location"].rsplit("/", 1)[1]
    saved = json.loads((tmp_path / "characters" / f"{char_id}.json").read_text())
    assert saved["ruleset"]["game"] == TWIN_ID


def test_new_wizard_unknown_game_404(twin):
    assert twin.get("/wizard/new?game=nowhere", follow_redirects=False).status_code == 404


@pytest.mark.parametrize("game, settings", [(TWIN_ID, f"/settings?game={TWIN_ID}"),
                                            ("ose", "/settings")])
def test_wizard_settings_links_open_the_drafts_game(twin, game, settings):
    """The preset and rules steps link to the settings page of the draft's
    own game (no ``?game=`` for the default game, as ``game_url`` builds it)."""
    draft_id = _new_draft(twin, game)
    r = twin.post(f"/wizard/{draft_id}/preset", data={"preset_id": "custom"},
                  follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/rules")
    for step in ("preset", "rules"):
        markup = page_markup(twin.get(f"/wizard/{draft_id}/{step}").text)
        links = re.findall(r'href="(/settings[^"]*)"', markup)
        assert links and set(links) == {settings}, (step, links)


NO_GAME = "This character belongs to a game this site doesn't have."


def test_a_draft_whose_pack_is_gone_is_404(tmp_path):
    """A twin draft on a site that no longer loads the twin: every step is a
    404 with the unloaded-game message (as a character's sheet is), and the
    draft can still be cancelled."""
    twin = twin_client(tmp_path)
    draft_id = _new_draft(twin, TWIN_ID)
    games = twin_games()
    ose_only = twin_client(tmp_path / "ose-only", games=Games.from_packs({"ose": games.get("ose")}))
    drafts = tmp_path / "ose-only" / "drafts"
    save_draft(draft_id, load_draft(draft_id, tmp_path / "drafts"), drafts)
    for step in ("abilities", "preset", "review"):
        r = ose_only.get(f"/wizard/{draft_id}/{step}", follow_redirects=False)
        assert r.status_code == 404, step
        assert NO_GAME in r.text, step
    r = ose_only.post(f"/wizard/{draft_id}/abilities/roll", follow_redirects=False)
    assert r.status_code == 404 and NO_GAME in r.text
    r = ose_only.post(f"/wizard/{draft_id}/finalize", follow_redirects=False)
    assert r.status_code == 404 and NO_GAME in r.text
    assert ose_only.post(f"/wizard/{draft_id}/cancel", follow_redirects=False).status_code == 303
    assert not (drafts / f"{draft_id}.json").exists()


def test_new_wizard_unavailable_game_404(tmp_path):
    games = twin_games()
    client = twin_client(tmp_path, games=Games.from_packs(
        {gid: games.get(gid) for gid in ("ose", TWIN_ID)}, available=["ose"]))
    assert client.get(f"/wizard/new?game={TWIN_ID}", follow_redirects=False).status_code == 404
    assert client.get("/wizard/new", follow_redirects=False).status_code == 303


def test_new_wizard_defaults_to_ose(twin):
    draft_id = _new_draft(twin)
    ruleset = load_draft(draft_id, twin.drafts)["ruleset"]
    assert "game" not in ruleset   # OSE rulesets are stored without a game key
    assert mapping_game_id({"ruleset": ruleset}) == "ose"


def test_old_draft_without_game_resumes_as_ose(twin):
    draft_id = _new_draft(twin)
    draft = load_draft(draft_id, twin.drafts)
    draft["ruleset"].pop("game", None)
    save_draft(draft_id, draft, twin.drafts)
    r = twin.get(f"/wizard/{draft_id}/abilities")
    assert r.status_code == 200
    assert _payload(r.text)["game"]["id"] == "ose"


def test_twin_draft_rules_post_keeps_game(twin):
    draft_id = _new_draft(twin, TWIN_ID)
    first = twin.app.state.games.get(TWIN_ID).game.first_preset
    r = twin.post(f"/wizard/{draft_id}/preset", data={"preset_id": first}, follow_redirects=False)
    assert r.status_code == 303
    assert load_draft(draft_id, twin.drafts)["ruleset"]["game"] == TWIN_ID
    r = twin.post(f"/wizard/{draft_id}/preset", data={"preset_id": "custom"}, follow_redirects=False)
    assert r.status_code == 303
    r = twin.post(f"/wizard/{draft_id}/rules", data={}, follow_redirects=False)
    assert r.status_code == 303
    assert load_draft(draft_id, twin.drafts)["ruleset"]["game"] == TWIN_ID
    page = twin.get(f"/wizard/{draft_id}/rules", follow_redirects=False)
    assert page.status_code == 200
    assert _payload(page.text)["game"]["id"] == TWIN_ID


def test_wizard_pages_record_the_drafts_game(twin):
    """An ungated page that reads no data of its own, and a gated one."""
    draft_id = _new_draft(twin, TWIN_ID)
    draft = load_draft(draft_id, twin.drafts)
    draft["ruleset"]["demihumans"] = "both"
    draft["abilities"] = {a: 12 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")}
    draft["abilities_confirmed"] = True
    save_draft(draft_id, draft, twin.drafts)
    for step in ("abilities", "method"):
        calls = spy(twin.app.state.games)
        r = twin.get(f"/wizard/{draft_id}/{step}", follow_redirects=False)
        assert r.status_code == 200, step
        assert set(calls) == {TWIN_ID}, step
        payload = _payload(r.text)
        assert payload["game"]["id"] == TWIN_ID
        assert payload["data"]["current_step"] == step
        del twin.app.state.games.get   # drop the instance spy before the next round


def test_new_twin_draft_applies_pins(tmp_path):
    client = twin_client(tmp_path, games=twin_games(pinned_rules={"ac_system": "ascending"}))
    ruleset = load_draft(_new_draft(client, TWIN_ID), tmp_path / "drafts")["ruleset"]
    assert ruleset["game"] == TWIN_ID and ruleset["ac_system"] == "ascending"


def test_user_presets_are_pinned_when_listed():
    data = twin_games(pinned_rules={"ac_system": "ascending"}).get(TWIN_ID)
    stored = RuleSet(game=TWIN_ID, ac_system="descending_thac0")
    settings = UserSettings(presets=[UserPreset(id="mine", name="Mine", ruleset=stored)])
    mine = [p for p in all_presets(data, settings) if p.id == "mine"]
    assert mine[0].ruleset.ac_system == "ascending"


def test_settings_page_shows_user_presets_pinned(tmp_path):
    client = twin_client(tmp_path, games=twin_games(pinned_rules={"ac_system": "ascending"}))
    stored = RuleSet(game=TWIN_ID, ac_system="descending_thac0")
    save_user_settings(tmp_path / "settings.json", UserSettings(
        presets=[UserPreset(id="mine", name="Mine", ruleset=stored)]))
    listing = client.get(f"/settings?game={TWIN_ID}", headers=SPA).json()
    summary = next(p["summary"] for p in listing["data"]["mine"] if p["id"] == "mine")
    # The twin pins the AC system, so it offers no AC choice to summarise: the
    # stored descending AC is not listed.
    assert "Descending AC" not in summary and "Ascending AC" not in summary
    editor = client.get(f"/settings?game={TWIN_ID}&edit=mine", headers=SPA).json()
    assert editor["data"]["ruleset"]["ac_system"] == "ascending"


# ── Campaign drafts take the campaign's game ──────────────────────────────

def _hosted_campaign(tmp_path, monkeypatch, ruleset=None):
    app = twin_hosted_app(tmp_path)
    client = dev_client(app, monkeypatch, "Referee")
    service = CampaignService(app.state.database, app.state.games)
    campaign = create_campaign_as(service, "dev-referee", "Wood", "Referee", ruleset=ruleset)
    return app, client, campaign["id"]


def _start_campaign_draft(client, campaign_id, query="", games=None):
    """A fresh CSRF start (its session token is spent by every GET), then the
    wizard's ``/new`` with ``query`` appended."""
    page = client.get("/campaigns")
    csrf = re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)
    r = client.post(f"/campaigns/{campaign_id}/characters/new", data={"csrf": csrf},
                    follow_redirects=False)
    assert r.status_code == 303, r.text
    if games is not None:
        games.calls = spy(games)     # only the wizard's own request is watched
    return client.get(r.headers["location"] + query, follow_redirects=False)


def test_campaign_draft_takes_the_campaigns_game(tmp_path, monkeypatch):
    app, client, campaign_id = _hosted_campaign(
        tmp_path, monkeypatch, RuleSet(game=TWIN_ID))
    drafts = tmp_path / "users" / "dev-referee" / "drafts"
    before = set(drafts.glob("*.json")) if drafts.exists() else set()

    r = _start_campaign_draft(client, campaign_id, "&game=ose")
    assert r.status_code == 400
    assert (set(drafts.glob("*.json")) if drafts.exists() else set()) == before
    r = _start_campaign_draft(client, campaign_id, "&game=")   # empty = absent
    assert r.status_code == 303
    r = _start_campaign_draft(client, campaign_id, f"&game={TWIN_ID}")
    assert r.status_code == 303

    r = _start_campaign_draft(client, campaign_id, games=app.state.games)
    calls = app.state.games.calls
    draft_id = _draft_id(r)
    assert load_draft(draft_id, drafts)["ruleset"]["game"] == TWIN_ID
    assert set(calls) == {TWIN_ID}
