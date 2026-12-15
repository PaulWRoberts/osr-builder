"""The per-request game resolver, the payload ``game`` block and the twin harness."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from aose.characters.storage import load_character
from aose.data.games import Games, UnknownGameError
from aose.models import RuleSet
from aose.paths import game_dir
from aose.web.app import create_app
from aose.web.game_context import (
    MixedGamesError,
    game_data,
    request_game_id,
)
from aose.web.spa import build_payload
from tests.twin import (
    EXAMPLES_DIR,
    TWIN_ID,
    dev_client,
    spy,
    twin_client,
    twin_games,
    twin_hosted_app,
)

SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}


def _request(games) -> Request:
    """A bare request on an app whose only state is the registry."""
    app = SimpleNamespace(state=SimpleNamespace(games=games, database=None))
    return Request({"type": "http", "app": app, "method": "GET", "path": "/",
                    "query_string": b"", "headers": [], "scheme": "http",
                    "server": ("testserver", 80)})


def test_resolver_reads_subject_game():
    games = twin_games()
    twin = games.get(TWIN_ID)
    thorin = load_character("thorin", EXAMPLES_DIR)
    twin_thorin = thorin.model_copy(update={"ruleset": RuleSet(game=TWIN_ID)})
    subjects = [
        TWIN_ID,
        RuleSet(game=TWIN_ID),
        twin_thorin,
        {"ruleset": {"game": TWIN_ID}},
        {"ruleset": RuleSet(game=TWIN_ID)},
    ]
    for subject in subjects:
        assert game_data(_request(games), subject) is twin, subject

    ose = games.get("ose")
    for subject in ["ose", RuleSet(), thorin, {"ruleset": {}}, {}]:
        assert game_data(_request(games), subject) is ose, subject


@pytest.mark.parametrize("draft, error", [
    ({"ruleset": {"game": None}}, UnknownGameError),
    ({"ruleset": {"game": ""}}, UnknownGameError),
    ({"ruleset": None}, TypeError),
])
def test_corrupt_draft_game_fails_loudly(draft, error):
    """Only a missing key means OSE; a corrupt value is never read as OSE."""
    request = _request(twin_games())
    with pytest.raises(error):
        game_data(request, draft)
    assert getattr(request.state, "game_id", None) is None


def test_resolver_records_the_request_game():
    games = twin_games()
    request = _request(games)
    assert request_game_id(request) == "ose"  # nothing recorded: the default
    game_data(request, TWIN_ID)
    assert request.state.game_id == TWIN_ID
    assert request_game_id(request) == TWIN_ID
    assert game_data(request, {"ruleset": {"game": TWIN_ID}}) is games.get(TWIN_ID)


def test_resolver_refuses_two_games_in_one_request():
    games = twin_games()
    request = _request(games)
    game_data(request, "ose")
    with pytest.raises(MixedGamesError):
        game_data(request, TWIN_ID)
    with pytest.raises(MixedGamesError):
        game_data(request, RuleSet(game=TWIN_ID))


def test_unknown_game_records_nothing():
    request = _request(twin_games())
    with pytest.raises(UnknownGameError):
        game_data(request, "narnia")
    assert request_game_id(request) == "ose"


def test_resolver_and_payload_go_through_get():
    games = twin_games()
    calls = spy(games)
    request = _request(games)
    game_data(request, TWIN_ID)
    payload = build_payload(request, "index", {})
    assert payload["game"]["terms"]["race"] == "Kindred"
    assert calls == [TWIN_ID, TWIN_ID]


def test_payload_carries_game_block(tmp_path):
    app = create_app(data_dir=game_dir("ose"), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     seed_from_examples=False)
    payload = TestClient(app).get("/", headers=SPA).json()
    game = payload["game"]
    assert game["id"] == "ose"
    assert game["terms"]["race"] == "Race"
    assert game == {**app.state.games.get("ose").game.payload(),
                    "urls": {"settings": "/settings", "campaigns": "/campaigns"}}


@pytest.mark.parametrize("available, urls", [
    (None, {"settings": f"/settings?game={TWIN_ID}", "campaigns": f"/campaigns?game={TWIN_ID}"}),
    (["ose"], {"settings": "/settings", "campaigns": "/campaigns"}),
], ids=["offered", "not offered"])
def test_payload_urls_name_the_pages_game(available, urls):
    """The game block's ``urls`` lead to the page's own game's settings and
    campaigns (``game_url``), or the default game's when the site doesn't
    offer it (its pages would 404)."""
    twin = twin_games()
    games = Games.from_packs({"ose": twin.get("ose"), TWIN_ID: twin.get(TWIN_ID)}, available)
    request = _request(games)
    game_data(request, TWIN_ID)
    assert build_payload(request, "index", {})["game"]["urls"] == urls
    assert build_payload(_request(games), "index", {})["game"]["urls"] == {
        "settings": "/settings", "campaigns": "/campaigns"}


def test_twin_games_profile():
    games = twin_games()
    ose, twin = games.get("ose"), games.get(TWIN_ID)
    assert twin is not ose
    assert twin.classes is ose.classes  # the same data, under another id
    profile = twin.game
    assert (profile.id, profile.name, profile.order) == (TWIN_ID, "Twin", 2)
    assert profile.terms.race == "Kindred"
    assert profile.save_label("death") == "Doom"
    assert [d.id for d in profile.currency] == ["pp", "gp", "sp", "cp"]
    assert profile.pinned_rules == ose.game.pinned_rules   # OSE's pins, nothing more
    assert ose.game.terms.race == "Race"  # OSE's own profile untouched
    assert ose.game.save_label("death") == "Death / Poison"

    pinned = twin_games(pinned_rules={"ac_system": "ascending"})
    assert pinned.get(TWIN_ID).game.pinned_rules == {**ose.game.pinned_rules,
                                                     "ac_system": "ascending"}
    assert pinned.get("ose").game.pinned_rules == ose.game.pinned_rules


def test_twin_client_has_one_character_per_game(tmp_path):
    client = twin_client(tmp_path)
    characters = tmp_path / "characters"
    assert load_character(client.ose_id, characters).ruleset.game == "ose"
    assert load_character(client.twin_id, characters).ruleset.game == TWIN_ID
    assert sorted(p.stem for p in characters.glob("*.json")) == sorted(
        [client.ose_id, client.twin_id])  # examples/ not seeded
    assert client.get("/").status_code == 200
    assert client.get(f"/character/{client.twin_id}").status_code == 200


def test_twin_client_takes_a_registry(tmp_path):
    games = twin_games(pinned_rules={"ac_system": "ascending"})
    client = twin_client(tmp_path, games=games)
    assert client.app.state.games is games


def test_spy_after_building_the_app(tmp_path):
    """The intended pattern: build, then spy on the app's own registry, so
    create_app's lookup of the default game is not recorded."""
    client = twin_client(tmp_path)
    calls = spy(client.app.state.games)
    assert calls == []
    client.get("/", headers=SPA)
    assert "ose" in calls  # the index payload's game block (the default game)


def test_twin_helpers_refuse_a_registry_spied_too_early(tmp_path):
    games = twin_games()
    spy(games)
    with pytest.raises(ValueError, match="spy after building"):
        twin_client(tmp_path, games=games)
    with pytest.raises(ValueError, match="spy after building"):
        twin_hosted_app(tmp_path, games=games)


def test_twin_hosted_app_signs_in_on_the_twin_registry(tmp_path, monkeypatch):
    games = twin_games()
    app = twin_hosted_app(tmp_path, games=games)
    assert app.state.games is games
    assert app.state.auth_config.dev_login
    client = dev_client(app, monkeypatch, "Referee")
    assert client.get("/campaigns", follow_redirects=False).status_code == 200
    assert client.get("/campaigns", headers=SPA).json()["session"]["username"] == "Referee"
