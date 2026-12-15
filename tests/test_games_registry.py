"""The ``Games`` registry: every loaded pack, and the games offered for new work."""
from pathlib import Path

import pytest

from aose.data.games import Games, UnknownGameError
from aose.data.loader import GameData
from aose.models import RuleSet
from aose.paths import DATA_ROOT, game_dir
from aose.web.app import create_app
from tests.twin import TWIN_ID, spy, twin_games


def _bare_pack(root: Path, folder: str, game_id: str, order: int) -> Path:
    """A pack folder holding only its ``game.yaml`` (every catalogue empty)."""
    pack = root / folder
    pack.mkdir(parents=True)
    (pack / "game.yaml").write_text(f"id: {game_id}\ncore_source: {game_id}_core\norder: {order}\n", encoding="utf-8")
    return pack


def _two_pack_root(tmp_path: Path) -> Path:
    root = tmp_path / "packs"
    _bare_pack(root, "ose", "ose", 1)
    _bare_pack(root, "dolmenwood", "dolmenwood", 2)
    (root / "not_a_pack").mkdir()  # no game.yaml: ignored
    return root


def test_games_load_discovers_ose_and_dolmenwood():
    games = Games.load(DATA_ROOT)
    assert games.available_ids == ("ose", "dolmenwood")
    assert games.default_id == "ose"
    assert games.is_available("ose") and games.is_available("dolmenwood")
    assert games.get("ose").game.id == "ose"
    assert games.get("ose").classes  # the real pack, not a bare folder
    # the real pack, not the test fixture that shares its id
    assert games.get("dolmenwood").game.core_source == "dpb"


def test_aose_games_unknown_id_fails_startup(monkeypatch):
    monkeypatch.setenv("AOSE_GAMES", "ose,narnia")
    with pytest.raises(ValueError, match="narnia"):
        Games.load(DATA_ROOT)
    with pytest.raises(ValueError, match="narnia"):
        create_app(games_root=DATA_ROOT, seed_from_examples=False)


def test_pack_id_must_match_folder(tmp_path):
    _bare_pack(tmp_path, "x", "ose", 1)
    with pytest.raises(ValueError, match="folder name 'x'"):
        Games.load(tmp_path)


def test_pack_id_outside_game_ids_names_the_pack(tmp_path):
    _bare_pack(tmp_path, "narnia", "narnia", 3)
    with pytest.raises(ValueError, match="narnia") as raised:
        Games.load(tmp_path)
    message = str(raised.value)
    assert str(tmp_path / "narnia") in message
    assert "game.yaml" in message


def test_unavailable_pack_still_loads(tmp_path, monkeypatch):
    root = _two_pack_root(tmp_path)
    monkeypatch.setenv("AOSE_GAMES", "ose")
    games = Games.load(root)
    assert games.available_ids == ("ose",)
    assert not games.is_available("dolmenwood")
    assert games.get("dolmenwood").game.id == "dolmenwood"


def test_available_defaults_to_every_pack_by_order(tmp_path):
    games = Games.load(_two_pack_root(tmp_path))
    assert games.available_ids == ("ose", "dolmenwood")
    assert games.default_id == "ose"


def test_aose_games_order_picks_the_default(tmp_path, monkeypatch):
    monkeypatch.setenv("AOSE_GAMES", " dolmenwood , ose ")
    games = Games.load(_two_pack_root(tmp_path))
    assert games.available_ids == ("dolmenwood", "ose")
    assert games.default_id == "dolmenwood"


def test_explicit_available_wins_over_env(tmp_path, monkeypatch):
    monkeypatch.setenv("AOSE_GAMES", "ose")
    games = Games.load(_two_pack_root(tmp_path), available=["dolmenwood"])
    assert games.available_ids == ("dolmenwood",)


def test_no_packs_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="game pack"):
        Games.load(tmp_path)


def test_from_packs_ignores_aose_games(monkeypatch):
    monkeypatch.setenv("AOSE_GAMES", "narnia")
    games = twin_games()
    assert games.available_ids == ("ose", TWIN_ID)


def test_from_packs_refuses_unknown_available_and_mismatched_keys():
    ose = GameData.load(game_dir("ose"))
    with pytest.raises(ValueError, match="narnia"):
        Games.from_packs({"ose": ose}, available=["narnia"])
    with pytest.raises(ValueError, match="dolmenwood"):
        Games.from_packs({"dolmenwood": ose})
    with pytest.raises(ValueError):
        Games.from_packs({})


def test_get_unknown_game_raises_lookup_error():
    games = twin_games()
    with pytest.raises(UnknownGameError, match="narnia"):
        games.get("narnia")
    assert issubclass(UnknownGameError, LookupError)


def test_for_ruleset_goes_through_get():
    games = twin_games()
    calls = spy(games)
    assert games.for_ruleset(RuleSet(game=TWIN_ID)) is games.get(TWIN_ID)
    assert games.for_ruleset(RuleSet()).game.id == "ose"
    assert calls == [TWIN_ID, TWIN_ID, "ose"]


def test_create_app_data_dir_is_one_pack():
    app = create_app(data_dir=game_dir("ose"), seed_from_examples=False)
    games = app.state.games
    assert games.available_ids == ("ose",)
    assert not hasattr(app.state, "game_data")


def test_create_app_takes_a_registry_or_a_root(tmp_path):
    games = twin_games()
    app = create_app(games=games, data_dir=game_dir("ose"), seed_from_examples=False)
    assert app.state.games is games
    assert not hasattr(app.state, "game_data")

    app = create_app(games_root=_two_pack_root(tmp_path), seed_from_examples=False)
    assert app.state.games.available_ids == ("ose", "dolmenwood")
