"""Example characters seed once per game (Phase 4c Task 5).

A hosted user is seeded with each available game's examples once; a game
switched on later seeds its own examples on the user's next request. Users
seeded before ``seeded_games`` existed are backfilled as seeded for OSE.
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from aose.characters.database import Database, HostedCharacters
from aose.characters.storage import list_character_ids, load_character
from aose.data.games import Games
from aose.paths import DATA_ROOT, PROJECT_ROOT
from aose.sheet.view import build_sheet
from aose.web.app import _bootstrap_characters
from aose.web.auth.workspace import examples_by_game, seed_user_workspace

EXAMPLES_DIR = PROJECT_ROOT / "examples"


@pytest.fixture(scope="module")
def packs():
    every = Games.load(DATA_ROOT, available=["ose", "dolmenwood"])
    return {g: every.get(g) for g in every.available_ids}


def available(packs, *ids) -> Games:
    return Games.from_packs(packs, list(ids))


def legacy_database(path, *uids) -> Database:
    """A database an older build made: ``hosted_users`` rows, no ``seeded_games``."""
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE hosted_users (uid TEXT PRIMARY KEY)")
        conn.executemany("INSERT INTO hosted_users(uid) VALUES (?)", [(u,) for u in uids])
    conn.close()
    return Database(path)


def seed(tmp_path, db, uid, games) -> None:
    seed_user_workspace(tmp_path / "users" / uid, HostedCharacters(db, uid, games), EXAMPLES_DIR)


def names(db, uid) -> list[str]:
    with db.connect() as conn:
        rows = conn.execute("SELECT spec FROM characters WHERE owner_uid = ?", (uid,)).fetchall()
    return sorted(json.loads(r["spec"])["name"] for r in rows)


def seeded(db, uid) -> list[str]:
    with db.connect() as conn:
        return sorted(r["game"] for r in conn.execute(
            "SELECT game FROM seeded_games WHERE uid = ?", (uid,)))


def test_examples_by_game_reads_each_files_game():
    by_game = examples_by_game(EXAMPLES_DIR)
    assert [p.stem for p in by_game["ose"]] == ["thorin"]
    assert [p.stem for p in by_game["dolmenwood"]] == ["ysolde_fennick"]


def test_examples_seed_once_per_game(tmp_path, packs):
    db = legacy_database(tmp_path / "aose.sqlite3", "u1")
    assert seeded(db, "u1") == ["ose"]                   # backfilled on open
    seed(tmp_path, db, "u1", available(packs, "ose"))
    assert names(db, "u1") == []                         # OSE was seeded by the old build
    seed(tmp_path, db, "u1", available(packs, "ose", "dolmenwood"))
    assert names(db, "u1") == ["Ysolde Fennick"]
    seed(tmp_path, db, "u1", available(packs, "ose", "dolmenwood"))
    assert names(db, "u1") == ["Ysolde Fennick"]
    assert seeded(db, "u1") == ["dolmenwood", "ose"]


def test_new_user_gets_each_available_games_examples(tmp_path, packs):
    db = Database(tmp_path / "aose.sqlite3")
    seed(tmp_path, db, "u1", available(packs, "ose"))
    assert names(db, "u1") == ["Thorin"]
    assert seeded(db, "u1") == ["ose"]
    with db.connect() as conn:
        assert conn.execute("SELECT 1 FROM hosted_users WHERE uid = 'u1'").fetchone()
    seed(tmp_path, db, "u2", available(packs, "ose", "dolmenwood"))
    assert names(db, "u2") == ["Thorin", "Ysolde Fennick"]


def test_backfill_is_idempotent_and_spares_users_seeded_per_game(tmp_path, packs):
    path = tmp_path / "aose.sqlite3"
    db = legacy_database(path, "old")
    seed(tmp_path, db, "new", available(packs, "dolmenwood"))     # never seeded with OSE
    db = Database(path)                                            # a second start
    assert seeded(db, "old") == ["ose"]
    assert seeded(db, "new") == ["dolmenwood"]
    # An older build, still in use, adds a user it seeds with OSE only.
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO hosted_users(uid) VALUES ('later')")
    conn.close()
    db = Database(path)
    assert seeded(db, "later") == ["ose"]


def test_dolmenwood_example_builds(packs):
    spec = load_character("ysolde_fennick", EXAMPLES_DIR)
    assert spec.ruleset.game == "dolmenwood"
    assert (spec.name, spec.race_id, spec.classes[0].class_id, spec.classes[0].level) == (
        "Ysolde Fennick", "human", "fighter", 1)
    sheet = build_sheet(spec, packs["dolmenwood"])
    assert sheet.name == "Ysolde Fennick"


def test_local_bootstrap_skips_unavailable_games(tmp_path, packs):
    only_ose = tmp_path / "ose"
    _bootstrap_characters(only_ose, EXAMPLES_DIR, available(packs, "ose"))
    assert [load_character(i, only_ose).name for i in list_character_ids(only_ose)] == ["Thorin"]
    both = tmp_path / "both"
    _bootstrap_characters(both, EXAMPLES_DIR, available(packs, "ose", "dolmenwood"))
    assert sorted(load_character(i, both).name for i in list_character_ids(both)) == [
        "Thorin", "Ysolde Fennick"]
