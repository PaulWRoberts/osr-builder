"""The game picker on the character list and the game switch on settings.

Both appear only when the site offers more than one game (``AOSE_GAMES``
limits it); with one game the pages are as they always were.
"""
import pytest
from fastapi.testclient import TestClient

from aose.data.games import Games
from aose.paths import DATA_ROOT
from aose.web.app import create_app
from tests.conftest import page_markup
from tests.twin import EXAMPLES_DIR

JSON = {"X-AOSE-SPA": "1"}


def _app(tmp_path, available=None):
    return create_app(games=Games.load(DATA_ROOT, available=available),
                      characters_dir=tmp_path / "characters", drafts_dir=tmp_path / "drafts",
                      settings_path=tmp_path / "settings.json",
                      examples_dir=EXAMPLES_DIR, seed_from_examples=False)


@pytest.fixture
def client(tmp_path):
    return TestClient(_app(tmp_path))


@pytest.fixture
def ose_only_client(tmp_path):
    return TestClient(_app(tmp_path, available=["ose"]))


def test_one_game_index_has_no_picker(ose_only_client):
    assert "games" not in ose_only_client.get("/", headers=JSON).json()["data"]


def test_two_game_index_lists_each_game(client):
    games = client.get("/", headers=JSON).json()["data"]["games"]
    assert [(g["id"], g["new_url"]) for g in games] == [
        ("ose", "/wizard/new?game=ose"), ("dolmenwood", "/wizard/new?game=dolmenwood")]
    assert [g["name"] for g in games] == ["Old-School Essentials", "Dolmenwood"]


def test_picker_urls_start_a_draft_of_that_game(client):
    from aose.characters.drafts import load_draft
    from aose.data.games import mapping_game_id
    games = client.get("/", headers=JSON).json()["data"]["games"]
    for game in games:
        started = client.get(game["new_url"], follow_redirects=False)
        assert started.status_code in (302, 303), game
        draft_id = started.headers["location"].strip("/").split("/")[1]
        draft = load_draft(draft_id, client.app.state.drafts_dir)
        assert mapping_game_id(draft) == game["id"]


def test_settings_carries_the_games_and_the_current_one(client, ose_only_client):
    ose = client.get("/settings", headers=JSON).json()["data"]
    assert ose["game_id"] == "ose"
    assert [(g["id"], g["settings_url"]) for g in ose["games"]] == [
        ("ose", "/settings"), ("dolmenwood", "/settings?game=dolmenwood")]
    dolmenwood = client.get("/settings?game=dolmenwood", headers=JSON).json()["data"]
    assert dolmenwood["game_id"] == "dolmenwood"
    assert [p["name"] for p in dolmenwood["builtin"]] == ["Dolmenwood (standard)"]
    single = ose_only_client.get("/settings", headers=JSON).json()["data"]
    assert single["game_id"] == "ose" and "games" not in single


def test_settings_switch_renders_links_per_game(client):
    html = page_markup(client.get("/settings").text)
    assert 'href="/settings?game=dolmenwood"' in html
    assert 'aria-current="true"' in html
