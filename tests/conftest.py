"""Test-session setup for the Svelte front end.

Pages are Svelte components now. With ``AOSE_SSR=1`` every page response a test
client receives carries the components server-rendered (through Node) for the
exact payload the route built, so HTML assertions check the real UI.

The SSR bundle is rebuilt automatically when any front-end source is newer.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

os.environ.setdefault("AOSE_SSR", "1")

# Tests that leave a path argument out of create_app() fall back to the state
# root, which defaults to the project root -- the developer's own characters/,
# drafts/ and settings.json. Point it at a throwaway directory per process (and
# so per xdist worker). Tests that care about it still set it via monkeypatch.
os.environ["AOSE_STATE_DIR"] = tempfile.mkdtemp(prefix="aose-test-state-")

# A developer's AOSE_GAMES would narrow the games every create_app() offers
# (Games.load reads it). Tests that care set it via monkeypatch.
os.environ.pop("AOSE_GAMES", None)
# Request limits would trip the suite's many sign-ins from one client; the
# tests that check them build their own limiter.
os.environ["AOSE_RATE_LIMIT"] = "0"
os.environ.pop("AOSE_PUBLIC_OPEN", None)
# Likewise the host -> game map and the always-admin list (aose.web.sites,
# aose.characters.access): tests pass what they need explicitly.
os.environ.pop("AOSE_SITES", None)
os.environ.pop("AOSE_ADMIN_EMAILS", None)
os.environ.pop("AOSE_PUBLIC_TIER", None)

# The public copy of the app (tools/export_public.py) ships the safe view of
# the public packs only, so tests that need a private pack (Dolmenwood) or the
# books' text can't pass there. Its tests/private_only.txt (written from
# tools/public/tests/, so only the copy has it) names them: a file is left
# uncollected, a test (every parametrization of it) is skipped.
_PRIVATE_ONLY = Path(__file__).with_name("private_only.txt")


def _private_only() -> tuple[set[str], set[str]]:
    files, tests = set(), set()
    if _PRIVATE_ONLY.is_file():
        for line in _PRIVATE_ONLY.read_text(encoding="utf-8").splitlines():
            entry = line.split("#", 1)[0].strip()
            if entry:
                (tests if "::" in entry else files).add(entry)
    return files, tests


_PRIVATE_FILES, _PRIVATE_TESTS = _private_only()
collect_ignore = [name.removeprefix("tests/") for name in _PRIVATE_FILES]


def pytest_collection_modifyitems(config, items):
    if not _PRIVATE_TESTS:
        return
    skip = pytest.mark.skip(reason="needs the private game data (see tests/private_only.txt)")
    for item in items:
        if item.nodeid.split("[", 1)[0] in _PRIVATE_TESTS:
            item.add_marker(skip)


def _cache_game_data_loads() -> None:
    """Parse each data directory once per process; hand every caller a fresh copy.

    create_app() and most ``data`` fixtures call GameData.load, ~1200 times a
    run -- over half the suite's time. Unpickling a cached snapshot is ~10x
    cheaper than a load (and ~2x cheaper than copy.deepcopy), and gives every
    caller its own objects, so tests that add or replace catalog entries stay
    isolated. The key fingerprints every file under the directory (path,
    mtime, size), so a test that writes its own YAML still gets a real load.
    """
    import pickle
    from pathlib import Path

    from aose.data.loader import GameData

    original = GameData.load.__func__
    cache: dict = {}

    def fingerprint(data_dir) -> tuple:
        root = Path(data_dir).resolve()
        files = []
        for path in root.rglob("*"):
            if path.is_file():
                stat = path.stat()
                files.append((str(path.relative_to(root)), stat.st_mtime_ns, stat.st_size))
        return str(root), tuple(sorted(files))

    def load(cls, data_dir):
        key = (cls, fingerprint(data_dir))
        if key not in cache:
            cache[key] = pickle.dumps(original(cls, data_dir), pickle.HIGHEST_PROTOCOL)
        return pickle.loads(cache[key])

    GameData.load = classmethod(load)


_cache_game_data_loads()


def _share_route_setup_between_apps() -> None:
    """Analyse each route's parameters once per process, not once per app.

    The suite builds a fresh app for most tests (create_app() in a fixture).
    FastAPI analyses an included router's routes on the app's first request:
    ~600 parameters and their pydantic adapters, about a quarter of a second
    per app and over a third of the suite's time. Every app includes the same
    module-level routers the same way, so the result is identical: build it
    once and hand each app the same one.

    Safe because nothing in the app or the tests uses ``dependency_overrides``
    (the one per-app input). If FastAPI renames these internals the cache just
    stays off and the suite runs at the old speed.
    """
    try:
        from fastapi.routing import _EffectiveRouteContext
    except ImportError:
        return
    original = _EffectiveRouteContext.__dict__.get("from_api_route")
    if not isinstance(original, classmethod):
        return
    build = original.__func__
    cache: dict = {}

    def from_api_route(cls, *, original_route, include_context):
        provider = getattr(include_context, "dependency_overrides_provider", None)
        if getattr(provider, "dependency_overrides", None):
            return build(cls, original_route=original_route, include_context=include_context)
        try:
            # Routes aren't hashable; the module-level routers keep them alive,
            # and the cached entry holds the route too, so its id stays unique.
            key = (id(original_route), include_context.path_for(original_route),
                   tuple(map(id, include_context.dependencies)),
                   tuple(include_context.tags))
        except Exception:  # an include we don't recognise: build it as usual
            return build(cls, original_route=original_route, include_context=include_context)
        if key not in cache:
            cache[key] = (original_route, build(cls, original_route=original_route,
                                                include_context=include_context))
        return cache[key][1]

    _EffectiveRouteContext.from_api_route = classmethod(from_api_route)


_share_route_setup_between_apps()


def pytest_sessionstart(session):
    if os.environ.get("AOSE_SSR") != "1":
        return
    if hasattr(session.config, "workerinput"):
        return  # xdist worker: the controller already rebuilt the bundle
    from aose.web import ssr

    if not ssr.bundle_is_stale():
        return
    npm = shutil.which("npm")
    if npm is None:
        raise RuntimeError("AOSE_SSR=1 needs npm to build the Svelte SSR bundle.")
    if not (ssr.FRONTEND_DIR / "node_modules").exists():
        subprocess.run([npm, "install"], cwd=ssr.FRONTEND_DIR, check=True)
    subprocess.run([npm, "run", "build"], cwd=ssr.FRONTEND_DIR, check=True)


def page_markup(html: str) -> str:
    """A page's rendered markup without the payload JSON embedded after it
    (``<script id="aose-initial">``), so "not in the page" assertions check
    what is shown, not the payload's data or ``game`` block."""
    return html.split('<script id="aose-initial"', 1)[0]


def give_username(database, uid, username):
    """Give a hosted test user their username, so they pass the /welcome gate."""
    from aose.web.auth.usernames import claim_username

    return claim_username(database, uid, username)


def ensure_username(database, uid, name):
    # Normalises old free-text display names into valid usernames, for test convenience only.
    """Idempotent ``give_username`` for service-level campaign tests.

    ``name`` is coerced into a valid username (and made unique if another uid
    holds it), so old display-name fixtures like "Other Ref" still work.
    """
    import re

    from aose.web.auth.usernames import UsernameError, username_for

    existing = username_for(database, uid)
    if existing is not None:
        return existing
    base = re.sub(r"[^A-Za-z0-9_-]", "_", name)[:24].ljust(3, "_")
    try:
        return give_username(database, uid, base)
    except UsernameError:
        return give_username(database, uid, (base[:15] + "_" + re.sub(r"[^A-Za-z0-9_-]", "_", uid))[:24])


def create_campaign_as(service, uid, name, display_name, *args, **kwargs):
    """``CampaignService.create`` for a user whose username is ``display_name``."""
    ensure_username(service.database, uid, display_name)
    return service.create(uid, name, *args, **kwargs)


def request_join_as(service, token, uid, display_name):
    """``CampaignService.request_join`` for a user whose username is ``display_name``."""
    ensure_username(service.database, uid, display_name)
    return service.request_join(token, uid)


def set_strict(monkeypatch, strict=True):
    """Put every wizard draft and character sheet under (or out of) Strict Mode.

    Strict Mode is a campaign's live restriction; the web layer reads it
    through ``wizard._draft_strict`` and ``routes.character_strict``. Tests of
    what the locks *do* pin those two lookups here, so they can run on a local
    app; the real campaign lookup is covered by tests/test_campaign_strict.py.
    """
    monkeypatch.setattr("aose.web.wizard._draft_strict", lambda request, draft: strict)
    monkeypatch.setattr("aose.web.routes.character_strict", lambda request, character_id: strict)



@pytest.fixture
def strict(monkeypatch):
    """Strict Mode on for every draft and sheet (see :func:`set_strict`)."""
    set_strict(monkeypatch, True)


# ── Browser tests ───────────────────────────────────────────────────────────
# One Playwright and one Chromium per test process (so per xdist worker), not
# one per test: each test still gets fresh contexts, closed when it ends.
# Chromium runs with reduced motion forced, so the 3D dice never load (no test
# checks them), and a roll never waits for the physics to settle and fade.


@pytest.fixture(scope="session")
def playwright():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        yield p


@pytest.fixture(scope="session")
def _chromium(playwright):
    try:
        chromium = playwright.chromium.launch(args=["--force-prefers-reduced-motion"])
    except Exception as exc:  # browsers not downloaded
        pytest.skip(f"Playwright chromium unavailable: {exc}")
    yield chromium
    chromium.close()


class _ReducedMotionBrowser:
    """The shared Chromium, whose new contexts and pages ask for reduced
    motion: ``--force-prefers-reduced-motion`` alone doesn't reach
    ``matchMedia`` in every Chromium build, and then the 3D dice load and a
    roll waits for them to settle (several seconds on a busy runner, past an
    ``expect``'s 5s)."""

    def __init__(self, chromium):
        self._chromium = chromium

    def new_context(self, **kwargs):
        kwargs.setdefault("reduced_motion", "reduce")
        return self._chromium.new_context(**kwargs)

    def new_page(self, **kwargs):
        kwargs.setdefault("reduced_motion", "reduce")
        return self._chromium.new_page(**kwargs)

    def __getattr__(self, name):
        return getattr(self._chromium, name)


@pytest.fixture
def browser(_chromium):
    yield _ReducedMotionBrowser(_chromium)
    for context in _chromium.contexts:
        context.close()
