"""The twin game: OSE's data under the id ``dolmenwood``, with changed labels;
and the fixture pack, a small pack on disk with ids of its own.

Test-only. Routes must use the subject's own game: a twin character, draft,
preset or campaign should resolve only the twin pack (watch it with
:func:`spy`), and labels should come from its profile (Kindred, Doom, no
electrum) rather than OSE's. The twin shares OSE's catalogues, so every OSE
fixture works on it.

* :func:`twin_games` -- a registry holding OSE and the twin;
* :func:`offered_only` -- a catalogue with the pinned fields taken out;
* :func:`spy` -- records every id the registry is asked for;
* :func:`twin_client` -- a local-mode client with one thorin per game;
* :func:`twin_hosted_app` / :func:`dev_client` -- auth on, dev sign-in;
* :func:`fixture_games` -- OSE and the fixture pack (``tests/fixtures/packs/``),
  loaded from disk. The twin shares OSE's ids, so a route that reads the wrong
  pack still finds them; the fixture pack's ``fx_`` ids are in no OSE file, so
  there a leak shows up as a missing or foreign id.

Build first, then spy on the app's registry (the route-isolation pattern;
routes resolve their subject's game from Task 7 on)::

    client = twin_client(tmp_path)
    calls = spy(client.app.state.games)
    client.get(f"/character/{client.twin_id}")
    assert set(calls) == {TWIN_ID}
"""
from __future__ import annotations

import shutil
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from aose.characters.storage import load_character, new_character_id, save_character
from aose.data.games import Games
from aose.data.loader import GameData
from aose.models.game import SlotRules
from aose.models.optional_rules import RuleCatalogue, validate_catalogue
from aose.paths import PROJECT_ROOT, game_dir
from aose.web.app import create_app
from aose.web.auth import dev_login
from aose.web.auth.config import AuthConfig
from aose.web.auth.verify import FakeVerifier

TWIN_ID = "dolmenwood"
EXAMPLES_DIR = PROJECT_ROOT / "examples"
# A test fixture, not Dolmenwood: the only other GameId is its folder name.
FIXTURE_PACK = PROJECT_ROOT / "tests" / "fixtures" / "packs" / TWIN_ID


def _twin_save(save):
    """The twin names its death save Doom and its wands save Ray (R)."""
    if save.key == "death":
        return save.model_copy(update={"label": "Doom"})
    if save.key == "wands":
        return save.model_copy(update={"label": "Ray", "short": "R"})
    return save


# Dungeon-crawl-style slot table (opt-in: ``twin_games(dw_slots=True)``).
DW_SLOTS = {"page": "DW p149", "equipped_bands": [3, 5, 7, 10], "packed_bands": [10, 12, 14, 16],
            "movement": [120, 90, 60, 30], "armour": {"light": 1, "medium": 2, "heavy": 3},
            "bundle_size": None, "held_containers_fill_hand": True}
DW_ITEMS = {"backpack": {"slot_capacity": 10}, "sack_small": {"slot_capacity": 10},
            "sack_large": {"slot_capacity": 10}, "banded_mail": {"movement_impact": "medium"}}


def twin_games(pinned_rules: dict[str, Any] | None = None, *, dw_slots: bool = False) -> Games:
    """OSE under ``ose`` and its twin under ``dolmenwood``.

    The twin is a separate ``GameData`` sharing OSE's catalogues, with its own
    profile: named ``Twin``, ordered second, ``Kindred(s)`` for race, ``Speed``
    for movement, ``Prime ability`` for prime requisite, a death save called
    ``Doom``, a wands save called ``Ray`` (``R``), no electrum, and
    ``pinned_rules`` as given. With ``dw_slots`` it also has its own slot table
    (:data:`DW_SLOTS`), the terms Stowed / slot(s) and :data:`DW_ITEMS` applied
    to a copy of OSE's items. Like a real pack it is valid: its rules
    catalogue offers no pinned field (:func:`offered_only`) and is checked with
    ``validate_catalogue`` as ``GameData.load`` checks a pack on disk.
    """
    ose = GameData.load(game_dir("ose"))
    # OSE's own pins (rules OSE doesn't offer) stay pinned, with the given ones on top.
    pins = {**ose.game.pinned_rules, **(pinned_rules or {})}
    catalogue = offered_only(ose.optional_rules, pins)
    validate_catalogue(catalogue, pinned=pins, sources=set(ose.sources))
    profile = ose.game
    terms = {"race": "Kindred", "races": "Kindreds", "a_race": "a kindred", "movement": "Speed",
             "prime_requisite": "Prime ability", "prime_short": "Prime ab.",
             "xp_adjustment": "XP"}
    extra: dict[str, Any] = {}
    items = ose.items
    if dw_slots:
        terms.update(packed="Stowed", slot="slot", slots="slots")
        extra["slot_encumbrance"] = SlotRules(**DW_SLOTS)
        items = {**ose.items}
        for item_id, change in DW_ITEMS.items():
            items[item_id] = ose.items[item_id].model_copy(update=change)
    twin = replace(ose, optional_rules=catalogue, items=items, game=profile.model_copy(update={
        "id": TWIN_ID,
        "name": "Twin",
        "short_name": "Twin",
        "order": 2,
        "terms": profile.terms.model_copy(update=terms),
        **extra,
        "saves": [_twin_save(s) for s in profile.saves],
        "currency": [d for d in profile.currency if d.id != "ep"],
        "pinned_rules": pins,
    }))
    return Games.from_packs({"ose": ose, TWIN_ID: twin})


def offered_only(catalogue: RuleCatalogue, pinned: Mapping[str, Any]) -> RuleCatalogue:
    """A copy of ``catalogue`` that offers none of the ``pinned`` fields, as a
    pack that pins them is written: a choose-one group or a row bound to a
    pinned field goes (a row with everything nested under it), and presets,
    ``covered_by`` links and preset rule lists stop naming what went. A
    pinned bool rule's children go with it, so ``validate_catalogue`` refuses
    the result unless they are pinned too."""
    raw = catalogue.model_dump()
    removed: set[str] = set()

    def drop(row):
        removed.add(row["id"])
        for child in row.get("children", []):
            drop(child)

    def keep(rows):
        kept = []
        for row in rows:
            if row.get("setting") in pinned:
                drop(row)
                continue
            if "children" in row:
                row["children"] = keep(row["children"])
            kept.append(row)
        return kept

    groups = []
    for group in raw["groups"]:
        if group["kind"] == "choose_one" and group.get("setting") in pinned:
            continue
        group["rules"] = keep(group["rules"])
        groups.append(group)

    def uncover(rows):
        for row in rows:
            if row.get("covered_by") in removed:
                row["covered_by"] = None
            uncover(row.get("children", []))

    for group in groups:
        uncover(group["rules"])
    for preset in raw["presets"]:
        preset["choices"] = {f: v for f, v in preset["choices"].items() if f not in pinned}
        preset["rules"] = [r for r in preset["rules"] if r not in removed]
    return RuleCatalogue.model_validate({**raw, "groups": groups})


def fixture_games(root: Path) -> Games:
    """OSE and the fixture pack, loaded by ``Games.load`` over ``root``.

    ``data/ose`` and :data:`FIXTURE_PACK` are copied under ``root`` (once:
    a module-scoped temp folder can serve several tests), so the registry is
    built exactly as the app builds it from ``data/``. Both are available
    (``conftest`` removes ``AOSE_GAMES``); OSE is the default.
    """
    for game_id, source in (("ose", game_dir("ose")), (TWIN_ID, FIXTURE_PACK)):
        if not (root / game_id).exists():
            shutil.copytree(source, root / game_id)
    return Games.load(root)


def spy(games: Games) -> list[str]:
    """Record every game id ``games.get`` is asked for, in order.

    Everything that reaches a pack (``for_ruleset``, the request resolver, the
    payload's ``game`` block) goes through ``get``, so this sees every lookup.

    Spy *after* building the app, on the app's own registry
    (``spy(client.app.state.games)``, ``spy(app.state.games)``), so the spy
    records only the requests under test, never a lookup made while the app
    and its fixtures are set up. :func:`twin_client` and
    :func:`twin_hosted_app` refuse a registry that is already spied on.
    """
    calls: list[str] = []
    real_get = games.get

    def get(game_id: str) -> GameData:
        calls.append(game_id)
        return real_get(game_id)

    games.get = get  # instance attribute: shadows the method for this registry only
    return calls


def _registry(games: Games | None) -> Games:
    """``games`` (default: a fresh :func:`twin_games`), refused if spied on."""
    if games is None:
        return twin_games()
    if "get" in vars(games):
        raise ValueError("spy after building the app: spy(client.app.state.games), "
                         "so the spy records only the requests under test")
    return games


def twin_spec(spec):
    """``spec`` moved to the twin game (nothing else changes)."""
    return spec.model_copy(update={"ruleset": spec.ruleset.model_copy(update={"game": TWIN_ID})})


def twin_client(tmp_path: Path, games: Games | None = None) -> TestClient:
    """A local-mode client on the twin registry with two characters.

    ``client.ose_id`` is ``examples/thorin.json`` as saved; ``client.twin_id``
    is the same spec in the twin game. ``examples/`` is not seeded, so these
    are the only characters. The registry is ``client.app.state.games``: spy
    on it after this returns.
    """
    games = _registry(games)
    characters = tmp_path / "characters"
    app = create_app(games=games, characters_dir=characters,
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    thorin = load_character("thorin", EXAMPLES_DIR)
    ose_id, twin_id = new_character_id(), new_character_id()
    save_character(ose_id, thorin, characters)
    save_character(twin_id, twin_spec(thorin), characters)
    client = TestClient(app)
    client.ose_id = ose_id
    client.twin_id = twin_id
    return client


def twin_hosted_app(tmp_path: Path, games: Games | None = None) -> FastAPI:
    """An auth-on app with dev sign-in, on the twin registry.

    State lives under ``tmp_path`` (``users/``, ``aose.sqlite3``). A user who
    signs in is seeded with ``examples/``'s OSE characters, as on the real
    site (the twin's id is ``dolmenwood``, so the real Dolmenwood example is
    left out: it would seed into the twin). Sign in with :func:`dev_client`;
    spy on ``app.state.games``.
    """
    from aose.web.auth.workspace import examples_by_game
    examples = tmp_path / "examples"
    examples.mkdir(exist_ok=True)
    for path in examples_by_game(EXAMPLES_DIR)["ose"]:
        (examples / path.name).write_bytes(path.read_bytes())
    whitelist = tmp_path / "whitelist.txt"
    whitelist.write_text("", encoding="utf-8")
    config = AuthConfig(
        session_secret="test-session-secret",
        whitelist_path=whitelist,
        users_root=tmp_path / "users",
        firebase_project_id="demo", firebase_api_key="k",
        firebase_auth_domain="demo.firebaseapp.com",
        use_emulator=True, emulator_host="localhost:9099", cookie_secure=False,
        dev_login=True,
    )
    return create_app(games=_registry(games), auth_config=config,
                      auth_verifier=FakeVerifier({}), examples_dir=examples)


def dev_client(app: FastAPI, monkeypatch, name: str | None = None) -> TestClient:
    """A client for a dev-sign-in app, signed in as ``name`` if given
    (``/dev/login?as=<name>``; uid ``dev-<name lowercased>``).

    ``/dev/login`` answers loopback clients only, and TestClient reports its
    host as ``"testclient"``, so this adds that host to ``LOOPBACK_HOSTS``
    with ``monkeypatch`` (undone when the test ends).
    """
    monkeypatch.setattr(dev_login, "LOOPBACK_HOSTS", dev_login.LOOPBACK_HOSTS | {"testclient"})
    client = TestClient(app)
    if name is not None:
        response = client.get(f"/dev/login?as={name}", follow_redirects=False)
        assert response.status_code == 303, response.text
    return client
