"""Which game a request is about, and that game's data.

Every route reaches game data through :func:`game_data`, naming the subject it
works on (a character, a draft, a ruleset or a game id); the subject's ruleset
says which pack to use. A request is about one game: the first lookup records
it on ``request.state.game_id`` and a lookup for another game raises
:class:`MixedGamesError`, a programming error left to fail loudly (500). The
page payload's ``game`` block reads the recorded game (:func:`request_game_id`).
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlencode

from fastapi import HTTPException
from starlette.requests import Request

from aose.data.games import NO_SUCH_GAME_MESSAGE, Games, mapping_game_id
from aose.data.loader import GameData
from aose.models import CharacterSpec, RuleSet

GameSubject = str | RuleSet | CharacterSpec | Mapping[str, Any]

# What a character (or a wizard draft) of a game with no pack here answers (a 404).
NO_GAME_MESSAGE = "This character belongs to a game this site doesn't have."

class MixedGamesError(RuntimeError):
    """One request asked for two different games."""


def request_games(request: Request) -> Games:
    """This request's game registry: the packs its site and the signed-in
    user's grant allow (set by the auth middleware, see aose.web.sites), else
    the app's registry (auth off, or a public page)."""
    games = getattr(request.state, "games", None)
    return games if games is not None else request.app.state.games


def subject_game_id(subject: GameSubject) -> str:
    """The game ``subject`` belongs to. A draft dict reads
    ``draft["ruleset"]["game"]``. Only a missing key means OSE (an old draft);
    a ``None`` or empty value is passed on, so the lookup fails loudly."""
    if isinstance(subject, str):
        return subject
    if isinstance(subject, RuleSet):
        return subject.game
    if isinstance(subject, CharacterSpec):
        return subject.ruleset.game
    if isinstance(subject, Mapping):
        return mapping_game_id(subject)
    raise TypeError(f"cannot tell the game of {type(subject).__name__}")


def game_data(request: Request, subject: GameSubject) -> GameData:
    """The data pack of ``subject``'s game, recorded as this request's game."""
    game_id = subject_game_id(subject)
    recorded = getattr(request.state, "game_id", None)
    if recorded is not None and recorded != game_id:
        raise MixedGamesError(
            f"this request already uses game {recorded!r}; it cannot also use {game_id!r}")
    data = request_games(request).get(game_id)
    request.state.game_id = game_id
    return data


def query_game(request: Request) -> str:
    """The ``?game=`` of a URL (default: the default game); 404 for a game
    this site doesn't offer."""
    games = request_games(request)
    game_id = request.query_params.get("game") or games.default_id
    if not games.is_available(game_id):
        raise HTTPException(404, NO_SUCH_GAME_MESSAGE)
    return game_id


def request_game_id(request: Request) -> str:
    """The game this request recorded, else the default game."""
    recorded = getattr(request.state, "game_id", None)
    return recorded if recorded is not None else request_games(request).default_id


def listed_game_id(request: Request, game_id: str) -> str:
    """``game_id`` if this site offers it, else the default game: the game a
    link to game pages (settings, the campaign create form) should name, since
    a page of a game that isn't offered answers 404 (a stored preset, draft,
    character or campaign can outlive its game's availability)."""
    games = request_games(request)
    return game_id if games.is_available(game_id) else games.default_id


def game_url(request: Request, path: str, game_id: str, **params) -> str:
    """``path`` with ``params``, qualified by ``game=<id>`` (first) only for a
    game other than the default, so the default game's URLs stay as they were."""
    query = [("game", game_id)] if game_id != request_games(request).default_id else []
    query.extend(params.items())
    return f"{path}?{urlencode(query)}" if query else path


def game_choices(request: Request) -> list[dict] | None:
    """The games a person can pick between, for the new-character menu and the
    settings switch: ``[{id, name, new_url, settings_url}]`` in the site's
    order, or ``None`` when only one game is offered (no picker then)."""
    games = request_games(request)
    if len(games.available_ids) < 2:
        return None
    return [{"id": game_id, "name": name,
             "new_url": f"/wizard/new?{urlencode({'game': game_id})}",
             "settings_url": game_url(request, "/settings", game_id)}
            for game_id, name in games.names().items()]


def unoffered_message(data: GameData, values: list[str]) -> str:
    """The 400 a ruleset holding rule values ``data``'s pack doesn't offer
    gets (``values`` as ``RuleCatalogue.unoffered_values`` gives them)."""
    return (f"This character uses rules {data.game.name} doesn't offer: "
            f"{', '.join(values)}.")
