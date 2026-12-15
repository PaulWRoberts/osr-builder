from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from starlette.requests import Request

from aose.web.auth.identity import safe_uid
from aose.characters.database import HostedCharacters
from aose.data.games import mapping_game_id
from aose.models.game import DEFAULT_GAME_ID
from aose.characters.storage import load_character, new_character_id, save_character


@dataclass(frozen=True)
class Workspace:
    """Owner-scoped character storage and the remaining workspace paths."""

    characters_dir: Path | HostedCharacters
    drafts_dir: Path
    settings_path: Path


def resolve_workspace(request: Request) -> Workspace:
    """Resolve the per-request workspace.

    Auth off (``app.state.auth_config is None``): mirror the global dirs.
    Auth on: use SQLite characters and ``users/<uid>/`` drafts/settings.
    """
    state = request.app.state
    config = getattr(state, "auth_config", None)
    if config is None:
        return Workspace(
            characters_dir=state.characters_dir,
            drafts_dir=state.drafts_dir,
            settings_path=state.settings_path,
        )
    uid = safe_uid(request.session["uid"])  # gate guarantees presence when auth on
    user_base = config.users_root / uid
    games = getattr(request.state, "games", None) or getattr(state, "games", None)
    characters_dir = HostedCharacters(state.database, uid, games)
    drafts_dir = user_base / "drafts"
    settings_path = user_base / "settings.json"
    seed_user_workspace(user_base, characters_dir, getattr(state, "examples_dir", None))
    return Workspace(
        characters_dir=characters_dir,
        drafts_dir=drafts_dir,
        settings_path=settings_path,
    )


def examples_by_game(examples_dir: Path) -> dict[str, list[Path]]:
    """The example character files under ``examples_dir``, sorted, by each
    file's ``ruleset.game`` (a file without one is the default game's)."""
    by_game: dict[str, list[Path]] = {}
    for path in sorted(Path(examples_dir).glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        by_game.setdefault(mapping_game_id(raw), []).append(path)
    return by_game


def _unseeded(conn, uid: str, game_ids) -> list[str]:
    """The games of ``game_ids`` whose examples ``uid`` has not been given.

    A ``hosted_users`` row with no ``seeded_games`` row is a user an older
    build seeded (with the default game's examples) after this database's
    backfill ran; they count as seeded for the default game."""
    seeded = {r[0] for r in conn.execute("SELECT game FROM seeded_games WHERE uid = ?", (uid,))}
    if not seeded and conn.execute("SELECT 1 FROM hosted_users WHERE uid = ?", (uid,)).fetchone():
        seeded = {DEFAULT_GAME_ID}
    return [g for g in game_ids if g not in seeded]


def seed_user_workspace(user_base: Path, characters: HostedCharacters, examples_dir) -> None:
    """Give a hosted user each available game's examples, once per game.

    A game switched on later seeds its own examples on the user's next
    request. The games are those ``characters.games`` makes available (the
    default game when it has none). The check is a plain read first, so an
    already-seeded user needs no write lock, then repeated under the write
    transaction that saves the examples and records each game."""
    (user_base / "drafts").mkdir(parents=True, exist_ok=True)
    games = characters.games
    game_ids = games.available_ids if games is not None else (DEFAULT_GAME_ID,)
    uid = characters.uid
    with characters.database.connect() as conn:
        if not _unseeded(conn, uid, game_ids):
            return
    examples = (examples_by_game(Path(examples_dir))
                if examples_dir is not None and Path(examples_dir).exists() else {})
    with characters.database.transaction() as conn:
        for game_id in _unseeded(conn, uid, game_ids):
            for example in examples.get(game_id, []):
                save_character(new_character_id(), load_character(example.stem, example.parent),
                               characters)
            conn.execute("INSERT OR IGNORE INTO seeded_games(uid, game) VALUES (?, ?)",
                         (uid, game_id))
        conn.execute("INSERT OR IGNORE INTO hosted_users(uid) VALUES (?)", (uid,))


def current_uid(request: Request) -> str | None:
    """The signed-in user's uid, or ``None`` when auth is off.

    ``None`` is the auth-off answer, not an error: local single-user mode has no
    user identity, and identity-keyed features (sharing) are inert there.
    """
    if getattr(request.app.state, "auth_config", None) is None:
        return None
    uid = request.session.get("uid")
    return safe_uid(uid) if uid else None
