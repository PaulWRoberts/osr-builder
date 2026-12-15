import inspect
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from starlette.types import Scope

from aose.data.games import GameChangeError, Games, UnknownGameError
from aose.characters.access import import_whitelist
from aose.data.loader import GameData
from aose.characters.database import Database
from aose.characters.storage import new_character_id
from aose.paths import DATA_ROOT, PROJECT_ROOT, state_dir

from .auth.config import AuthConfig
from .sites import SITES_ENV, CrossSiteRedirect, public_sites_from_env, sites_from_env
from aose.data.games import GAMES_ENV
from .auth.middleware import WorkspaceAuthMiddleware
from .auth.routes import router as auth_router
from .auth.verify import build_verifier
from .ops_routes import router as ops_router
from .routes import router
from .security_headers import SecurityHeadersMiddleware
from .settings_routes import router as settings_router
from .spa import SpaRedirectMiddleware
from .share_routes import router as share_router
from .specialist_routes import router as specialist_router
from .research_routes import router as research_router
from .portrait_routes import router as portrait_router
from .roll_routes import router as roll_router
from .effect_routes import router as effect_router
from .stronghold_routes import router as stronghold_router
from .wizard import router as wizard_router


class NoCacheStaticFiles(StaticFiles):
    """Serve static files with ``Cache-Control: no-cache``.

    This is a local-only single-user dev app run with ``uvicorn --reload``;
    CSS/JS change often. ``no-cache`` forces the browser to revalidate on each
    load, so an edited stylesheet is picked up on a normal refresh instead of
    being served stale from the disk cache (which previously required a manual
    hard-refresh to see overlay/CSS fixes).
    """

    async def get_response(self, path: str, scope: Scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response

# FastAPI 0.137+ ships native OpenTelemetry instrumentation that runs on every
# request. The app doesn't use OpenTelemetry, and some fastapi/opentelemetry-api
# pairings crash inside it (fastapi 0.165 passes get_logger() positional args
# that opentelemetry-api 1.46 made keyword-only), so switch it off. Older
# FastAPI has no ``telemetry`` parameter, so only pass it where it exists.
_TELEMETRY_OFF = {"tracing": False, "metrics": False, "logs": False}


def _fastapi_kwargs() -> dict:
    if "telemetry" in inspect.signature(FastAPI.__init__).parameters:
        return {"telemetry": _TELEMETRY_OFF}
    return {}


# data/ and examples/ are read-only content that ships with the code, so they
# stay anchored to the source tree. Everything mutable moves with AOSE_STATE_DIR.
DEFAULT_EXAMPLES_DIR = PROJECT_ROOT / "examples"


def _bootstrap_characters(characters_dir: Path, examples_dir: Path,
                          games: Games | None = None) -> None:
    """If characters/ is empty, seed it from examples/ so the app has demo
    content: the examples of the games ``games`` makes available (every
    example without a registry)."""
    from aose.web.auth.workspace import examples_by_game

    characters_dir.mkdir(parents=True, exist_ok=True)
    if any(characters_dir.glob("*.json")):
        return
    if not examples_dir.exists():
        return
    by_game = examples_by_game(examples_dir)
    game_ids = games.available_ids if games is not None else list(by_game)
    for example in sorted(p for g in game_ids for p in by_game.get(g, [])):
        (characters_dir / f"{new_character_id()}.json").write_bytes(example.read_bytes())


def _games(games: Games | None, data_dir: Path | None, games_root: Path | None) -> Games:
    """The registry: ``games`` as given; else ``data_dir`` as the one pack;
    else every pack under ``games_root`` (default ``data/``)."""
    if games is not None:
        return games
    if data_dir is not None:
        pack = GameData.load(data_dir)
        return Games.from_packs({pack.game.id: pack})
    return Games.load(games_root if games_root is not None else DATA_ROOT)


def create_app(
    data_dir: Path | None = None,
    characters_dir: Path | None = None,
    drafts_dir: Path | None = None,
    examples_dir: Path | None = None,
    settings_path: Path | None = None,
    seed_from_examples: bool = True,
    auth_config: "AuthConfig | None" = None,
    auth_verifier=None,
    database_path: Path | None = None,
    games: Games | None = None,
    games_root: Path | None = None,
    sites: dict[str, str] | None = None,
    public_sites=None,
) -> FastAPI:
    # None means "derive from the environment"; explicit arguments always win,
    # which is what lets tests inject tmp_path.
    state_root = state_dir()
    games = _games(games, data_dir, games_root)
    examples_dir = examples_dir if examples_dir is not None else DEFAULT_EXAMPLES_DIR
    characters_dir = characters_dir if characters_dir is not None else state_root / "characters"
    drafts_dir = drafts_dir if drafts_dir is not None else state_root / "drafts"
    settings_path = settings_path if settings_path is not None else state_root / "settings.json"

    app = FastAPI(title="OSE Character Builder", **_fastapi_kwargs())
    app.state.characters_dir = characters_dir
    app.state.drafts_dir = drafts_dir
    app.state.examples_dir = examples_dir
    app.state.settings_path = settings_path
    # Every game pack; a route reaches one through aose.web.game_context.
    app.state.games = games
    injected_auth_config = auth_config is not None
    if auth_config is None:
        auth_config = AuthConfig.from_env(state_root)
    app.state.auth_config = auth_config
    app.state.database = None
    # Host -> game (AOSE_SITES). Read only for environment-configured apps;
    # tests pass ``sites`` explicitly.
    app.state.sites = dict(sites) if sites is not None else sites_from_env(games)
    # The hosts marked ``:public`` (always the public view; the rest full-only).
    app.state.public_sites = (frozenset(public_sites or ()) if sites is not None
                              else public_sites_from_env())
    # Build the public view now rather than on the first request that needs it
    # (a public site's /login): it takes several seconds on a small instance,
    # longer than the deploy's smoke check waits. Environment-configured apps
    # only; tests build it when they use it.
    if sites is None and (app.state.public_sites
                          or (auth_config is not None and auth_config.public_tier)):
        games.public_registry()
    if (auth_config is not None and not injected_auth_config and not app.state.sites
            and not os.environ.get(GAMES_ENV, "").strip()):
        raise ValueError(
            f"With sign-in on, set {SITES_ENV} (host=game,...) or {GAMES_ENV}, so the "
            "site never offers every game pack by default.")

    if auth_config is not None:
        # Injected configs keep test/custom repositories beside their workspace;
        # environment-configured deployments always keep the DB at the state
        # root so the standard backup includes it even with AOSE_USERS_DIR set.
        database_root = auth_config.users_root.parent if injected_auth_config else state_root
        app.state.database = Database(database_path or database_root / "aose.sqlite3",
                                      users_root=auth_config.users_root)
        # Live campaign events: services publish through the database they
        # already hold, after their transaction commits (aose/web/live.py).
        from .live import hub_of
        app.state.database.live_hub = hub_of(app)
        # whitelist.txt is imported into the access table once, then no
        # longer read (aose.characters.access).
        import_whitelist(app.state.database, auth_config.whitelist_path, games.available_ids)
        app.state.auth_verifier = auth_verifier or build_verifier(auth_config)
        # Per-client request limits for the hosted site (aose/web/ratelimit.py).
        from .ratelimit import limiter_from_env
        app.state.rate_limiter = limiter_from_env()

    if seed_from_examples and auth_config is None:
        _bootstrap_characters(characters_dir, examples_dir, games)

    static_dir = Path(__file__).parent / "static"
    app.mount("/static", NoCacheStaticFiles(directory=str(static_dir)), name="static")
    app.add_middleware(WorkspaceAuthMiddleware)

    if auth_config is not None:
        app.add_middleware(
            SessionMiddleware,
            secret_key=auth_config.session_secret,
            https_only=auth_config.cookie_secure,
            same_site="lax",
        )
        app.include_router(auth_router)
        # Sharing needs a stable uid to own a link, so it exists only with auth on.
        app.include_router(share_router)
        from .campaign_routes import router as campaign_router
        app.include_router(campaign_router)
        from .encounter_routes import router as encounter_router
        app.include_router(encounter_router)
        from .turn_clock_routes import router as turn_clock_router
        app.include_router(turn_clock_router)
        from .table_routes import router as table_router
        app.include_router(table_router)
        from .session_routes import router as session_router
        app.include_router(session_router)
        if auth_config.dev_login:
            from .auth.dev_login import router as dev_login_router
            app.include_router(dev_login_router)

    # Outside session + auth so the Svelte app sees every redirect (including the
    # auth gate's /login) as JSON, with any session cookie preserved.
    app.add_middleware(SpaRedirectMiddleware)
    # Registered last => outermost, so it also stamps auth redirects and /static.
    app.add_middleware(SecurityHeadersMiddleware)

    # Browsers ask for /favicon.ico on their own, with or without the shell's
    # <link rel="icon">: answer with the sheaf's wax-seal SVG, never a 404.
    favicon = static_dir / "favicon.svg"

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon_ico() -> FileResponse:
        return FileResponse(favicon, media_type="image/svg+xml",
                            headers={"Cache-Control": "public, max-age=86400"})

    @app.exception_handler(CrossSiteRedirect)
    async def cross_site(request, exc: CrossSiteRedirect):
        # A character or campaign of the game another host serves.
        from fastapi.responses import RedirectResponse
        return RedirectResponse(exc.url, status_code=303)

    @app.exception_handler(UnknownGameError)
    async def unknown_game(request, exc: UnknownGameError) -> JSONResponse:
        # A pack this request may not reach (another site's game, a game the
        # user's grant doesn't cover, or one this site doesn't offer).
        from .game_context import NO_GAME_MESSAGE
        return JSONResponse({"detail": NO_GAME_MESSAGE}, status_code=404,
                            headers={"Cache-Control": "private, no-store"})

    @app.exception_handler(GameChangeError)
    async def game_change_refused(request, exc: GameChangeError) -> JSONResponse:
        # A ruleset never moves to another game. Answered (not raised) so the
        # hosted middleware sees a 4xx and rolls the transaction back.
        return JSONResponse({"detail": str(exc)}, status_code=409)
    # A for-hire character out on hire is locked, and one for hire may hold no
    # companions (spec 2026-12-11-hireable-characters): every route's save
    # goes through the storage guard, answered here.

    from aose.characters.storage import CharacterEmployed, ForHireRule, NotInView

    @app.exception_handler(NotInView)
    async def _not_in_view(request, exc: NotInView):
        # A character using content the user's public view lacks: refused
        # whole, never shown in part (aose/data/games.py view_lacks).
        from .auth.middleware import not_in_view
        return not_in_view(request, exc)

    @app.exception_handler(CharacterEmployed)
    async def _employed(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=409,
                            headers={"Cache-Control": "private, no-store"})

    @app.exception_handler(ForHireRule)
    async def _for_hire_rule(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400,
                            headers={"Cache-Control": "private, no-store"})

    app.include_router(ops_router)
    app.include_router(router)
    app.include_router(stronghold_router)
    app.include_router(specialist_router)
    app.include_router(research_router)
    app.include_router(roll_router)
    app.include_router(portrait_router)
    app.include_router(effect_router)
    app.include_router(wizard_router)
    app.include_router(settings_router)
    return app


app = create_app()
