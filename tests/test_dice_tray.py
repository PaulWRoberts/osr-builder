"""The dice tray: every real die the server rolls during an app request is
reported back with the redirect so the front end can replay it in 3D."""
import random

import pytest
from fastapi.testclient import TestClient

from aose.characters.drafts import load_draft
from aose.engine.dice import (
    describe, labelled, roll, roll_3d6_in_order_detailed, roll_die, roll_hp, tray,
)
from aose.web.app import create_app
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}


def test_roll_records_each_die():
    with tray() as t:
        total = roll("3d6+2", random.Random(1))
    assert len(t) == 3
    assert all(d["sides"] == 6 for d in t)
    assert sum(d["value"] for d in t) + 2 == total


def test_odd_sided_table_dice_are_not_recorded():
    with tray() as t:
        roll("1d7", random.Random(1))
    assert t == []


def test_roll_hp_records_only_the_kept_value():
    rng = random.Random(4)
    with tray() as t:
        for _ in range(30):
            roll_hp("1d8", rng, min_die=3)
    assert len(t) == 30
    assert all(d["sides"] == 8 and 3 <= d["value"] <= 8 for d in t)


def test_detailed_abilities_are_recorded():
    with tray() as t:
        sets = roll_3d6_in_order_detailed(random.Random(2))
    assert [d["value"] for d in t] == [v for s in sets for v in s]


def test_nothing_recorded_outside_a_tray():
    with tray() as t:
        pass
    roll("2d6")
    assert t == []


def test_each_roll_call_is_kept_as_a_readable_group():
    with tray() as t:
        with labelled("Hit points"):
            hp = roll_hp("1d8", random.Random(3))
        total = roll("3d6+2", random.Random(1))
        roll("1d7", random.Random(1))                # a table pick: no dice, no group
    assert t.rolls[0] == {"label": "Hit points", "notation": "1d8", "dice": [hp], "total": hp}
    faces = [d["value"] for d in t[1:4]]
    assert t.rolls[1] == {"label": None, "notation": "3d6+2", "dice": faces, "total": total}
    assert len(t.rolls) == 2
    assert describe(t.rolls) == (f"Hit points: 1d8 → {hp}; 3d6+2 → {total} ("
                                 + " · ".join(map(str, faces)) + ")")


def test_single_die_and_detailed_scores_group():
    with tray() as t:
        roll_die(20, random.Random(5))
        roll_3d6_in_order_detailed(random.Random(2))
    assert [g["notation"] for g in t.rolls] == ["1d20"] + ["3d6"] * 6


@pytest.fixture
def client(tmp_path):
    (tmp_path / "examples").mkdir()
    app = create_app(
        data_dir=DATA_DIR,
        characters_dir=tmp_path / "characters",
        drafts_dir=tmp_path / "drafts",
        examples_dir=tmp_path / "examples",
    )
    c = TestClient(app, follow_redirects=False)
    c._drafts = tmp_path / "drafts"
    return c


def _new(client):
    return client.get("/wizard/new").headers["location"].split("/")[2]


def test_spa_roll_redirect_carries_the_dice(client):
    draft_id = _new(client)
    r = client.post(f"/wizard/{draft_id}/abilities/roll", headers=SPA)
    assert r.status_code == 200
    body = r.json()
    assert body["redirect"]
    assert len(body["dice"]) == 3                      # one score: STR's 3d6
    str_dice = load_draft(draft_id, client._drafts)["ability_dice"]["STR"]
    assert [d["value"] for d in body["dice"]] == str_dice
    assert all(d["sides"] == 6 for d in body["dice"])
    total = sum(str_dice)
    assert body["rolled"] == f"STR: 3d6 → {total} (" + " · ".join(map(str, str_dice)) + ")"


def test_spa_redirect_without_rolls_has_no_dice_key(client):
    r = client.get("/wizard/new", headers=SPA)
    assert "dice" not in r.json() and "rolled" not in r.json()


def test_plain_post_is_still_a_303(client):
    draft_id = _new(client)
    r = client.post(f"/wizard/{draft_id}/abilities/roll")
    assert r.status_code == 303
