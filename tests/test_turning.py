"""Turning the undead (PB p50 cleric, p62 paladin): the printed table as pack
data, the sheet's row at the character's Level, and the roll (2d6 against the
cell, then 2d6 for the Hit Dice affected)."""
import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.data.loader import GameData
from aose.engine import checks
from aose.engine.turning import turning_views
from aose.models import CharacterSpec
from aose.models.turning import TurningTable
from aose.paths import game_dir
from aose.web.app import create_app
from tests.test_checks import Fixed

ROOT = Path(__file__).resolve().parents[1]
SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}


@pytest.fixture(scope="module")
def ose():
    return GameData.load(game_dir("ose"))


def _spec(class_id, level):
    raw = json.loads((ROOT / "examples" / "thorin.json").read_text())
    raw["classes"] = [{**raw["classes"][0], "class_id": class_id, "level": level}]
    return CharacterSpec.model_validate(raw)


# ── the table, checked against the book ─────────────────────────────────────

def test_cleric_table_matches_pb_p50(ose):
    t = ose.classes["cleric"].turning
    assert [c.label for c in t.columns] == ["1", "2", "2*", "3", "4", "5", "6", "7-9"]
    assert t.row(1) == ["7", "9", "11", "–", "–", "–", "–", "–"]
    assert t.row(4) == ["D", "T", "T", "7", "9", "11", "–", "–"]
    assert t.row(10) == ["D", "D", "D", "D", "D", "D", "D", "T"]
    # "11+": the last row holds through high-level play
    assert t.row(20) == ["D"] * 8


def test_paladin_turns_from_3rd_as_a_cleric_two_levels_lower(ose):
    pal, cle = ose.classes["paladin"].turning, ose.classes["cleric"].turning
    assert pal.row(2) is None
    for level in range(3, 16):
        assert pal.row(level) == cle.row(level - 2)


def test_table_refuses_a_bad_cell():
    with pytest.raises(ValueError):
        TurningTable(columns=[{"id": "1", "label": "1"}], levels={1: ["13"]})
    with pytest.raises(ValueError):
        TurningTable(columns=[{"id": "1", "label": "1"}], levels={1: ["7", "9"]})


# ── the sheet's row ─────────────────────────────────────────────────────────

def test_view_shows_the_row_at_the_level(ose):
    (view,) = turning_views(_spec("cleric", 3), ose)
    assert view.level == 3 and view.feature == "Turning the Undead"
    assert [c.result for c in view.cells] == ["T", "T", "7", "9", "11", "–", "–", "–"]
    assert [c.rollable for c in view.cells][4:6] == [True, False]
    assert turning_views(_spec("paladin", 2), ose) == []
    assert turning_views(_spec("fighter", 5), ose) == []


# ── the roll ────────────────────────────────────────────────────────────────

def test_a_number_needs_2d6_at_or_over_it_then_rolls_the_hd():
    r = checks.turning_roll("x", "2", "9", rng=Fixed(4, 5, 3, 6))
    assert (r.success, r.dice, r.extra["hd"], r.extra["destroy"]) == (True, [4, 5], 9, False)
    r = checks.turning_roll("x", "2", "9", rng=Fixed(4, 4))
    assert (r.success, "hd" in r.extra) == (False, False)


def test_t_and_d_skip_the_turning_roll():
    r = checks.turning_roll("x", "1", "T", rng=Fixed(2, 3))
    assert (r.dice, r.total, r.extra["destroy"]) == ([2, 3], 5, False)
    assert r.outcome == "turned 5 HD (T, no roll needed)"
    r = checks.turning_roll("x", "1", "D", rng=Fixed(6, 6))
    assert (r.total, r.extra["destroy"], r.outcome) == (12, True, "destroyed 12 HD (D, no roll needed)")


def test_turn_undead_check_reads_the_outcome():
    r = checks.turning_roll("Turn undead (2* HD)", "2*", "11", rng=Fixed(6, 5, 1, 2))
    assert (r.notation, r.total, r.success) == ("2d6", 11, True)
    assert r.outcome == "turned 3 HD (needs 11; 2d6: 1 · 2)"
    r = checks.turning_roll("x", "3", "7", rng=Fixed(3, 3))
    assert (r.success, r.outcome) == (False, "fails (needs 7)")
    with pytest.raises(checks.CheckError):
        checks.turning_roll("x", "6", "–")


# ── over HTTP ───────────────────────────────────────────────────────────────

@pytest.fixture
def local(tmp_path):
    chars = tmp_path / "characters"
    chars.mkdir()
    raw = json.loads((ROOT / "examples" / "thorin.json").read_text())
    raw["classes"] = [{**raw["classes"][0], "class_id": "cleric", "level": 4}]
    (chars / "thorin.json").write_text(json.dumps(raw))
    (tmp_path / "examples").mkdir()
    app = create_app(data_dir=game_dir("ose"), characters_dir=chars,
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=tmp_path / "settings.json")
    return TestClient(app, follow_redirects=False)


def test_sheet_turning_cell_rolls_on_the_server(local):
    sheet = local.get("/character/thorin", headers=SPA).json()["data"]["sheet"]
    (view,) = sheet["turning"]
    assert view["level"] == 4 and view["cells"][3]["result"] == "7"
    body = local.post("/character/thorin/roll", data={"kind": "turn", "key": "cleric:3"},
                      headers=SPA).json()
    first = body["dice"][:2]
    assert all(d["sides"] == 6 for d in body["dice"])
    total = sum(d["value"] for d in first)
    assert body["rolled"].startswith(f"Turn undead (3 HD): 2d6 → {total}")
    assert len(body["dice"]) == (4 if total >= 7 else 2)
    refused = local.post("/character/thorin/roll", data={"kind": "turn", "key": "cleric:6"},
                         headers=SPA)
    assert refused.status_code == 400


# ── Limits on turning the undead (PB p135) ──────────────────────────────────

def _limited(level=4):
    spec = _spec("cleric", level)
    return spec.model_copy(update={"ruleset": spec.ruleset.model_copy(
        update={"limits_on_turning_undead": True})})


def test_without_the_limit_nothing_is_kept(ose):
    from aose.engine.turning import record_attempt
    spec = _spec("cleric", 4)
    assert record_attempt(spec, "cleric", "3", False) is None
    (view,) = turning_views(spec, ose)
    assert not view.limited and not any(c.blocked for c in view.cells)


def test_a_success_leaves_only_more_hd_open_and_a_failure_closes_all(ose):
    from aose.engine.turning import check_allowed, record_attempt
    spec = _limited()
    spec.turning = record_attempt(spec, "cleric", "2s", True)
    (view,) = turning_views(spec, ose)
    open_ = [c.label for c in view.cells if c.rollable and not c.blocked]
    # two undead types can share a column: 2* stays open (PB p135 counts types)
    assert open_ == ["2*", "3", "4", "5"] and view.state.startswith("Turned 2* HD")
    assert check_allowed(spec, ose, "cleric", "2")
    assert check_allowed(spec, ose, "cleric", "4") == ""
    spec.turning = record_attempt(spec, "cleric", "4", False)
    (view,) = turning_views(spec, ose)
    assert all(c.blocked for c in view.cells if c.rollable)
    assert "no more attempts" in view.state
    # a roll for the referee alone never reopens a failed encounter
    assert record_attempt(spec, "cleric", "5", None) == spec.turning
    spec.turning = None
    # ...and otherwise closes the columns to its left, like a success
    spec.turning = record_attempt(spec, "cleric", "3", None)
    (view,) = turning_views(spec, ose)
    assert [c.label for c in view.cells if c.blocked] == ["1", "2", "2*"]
    assert "referee" in view.state
    # one attempt per character: another turning class is closed too
    pal = turning_views(spec.model_copy(update={"classes": spec.classes + [
        spec.classes[0].model_copy(update={"class_id": "paladin", "level": 5})]}), ose)
    assert len(pal) == 2
    spec.turning = record_attempt(spec, "cleric", "4", False)
    both = turning_views(spec.model_copy(update={"classes": spec.classes + [
        spec.classes[0].model_copy(update={"class_id": "paladin", "level": 5})]}), ose)
    assert all(c.blocked for v in both for c in v.cells if c.rollable)


def test_a_roll_with_the_rule_off_clears_a_stale_state(ose):
    from aose.engine.turning import record_attempt
    from aose.models.turning import TurningUse
    spec = _spec("cleric", 4)
    spec.turning = TurningUse(class_id="cleric", last="3", outcome="failed")
    (view,) = turning_views(spec, ose)
    assert not any(c.blocked for c in view.cells) and view.state == ""
    assert record_attempt(spec, "cleric", "3", True) is None


def test_limited_turning_lasts_a_turn():
    r = checks.turning_roll("x", "3", "7", limited=True, rng=Fixed(4, 3, 2, 2))
    assert r.outcome == "turned 4 HD for 1 turn (needs 7; 2d6: 2 · 2)"
    r = checks.turning_roll("x", "1", "D", limited=True, rng=Fixed(2, 2))
    assert r.outcome == "destroyed 4 HD (D, no roll needed)"


def test_limit_over_http_saves_refuses_and_resets(tmp_path):
    chars = tmp_path / "characters"
    chars.mkdir()
    spec = _limited(level=1)
    (chars / "thorin.json").write_text(spec.model_dump_json())
    (tmp_path / "examples").mkdir()
    app = create_app(data_dir=game_dir("ose"), characters_dir=chars,
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=tmp_path / "settings.json")
    client = TestClient(app, follow_redirects=False)
    # a 1st level cleric vs 2* HD needs 11: keep trying until one fails
    for _ in range(50):
        body = client.post("/character/thorin/roll", data={"kind": "turn", "key": "cleric:2s"},
                           headers=SPA).json()
        if "fails" in body["rolled"]:
            break
        client.post("/character/thorin/turning/reset", headers=SPA)
    saved = json.loads((chars / "thorin.json").read_text())
    assert saved["turning"] == {"class_id": "cleric", "last": "2s", "outcome": "failed"}
    refused = client.post("/character/thorin/roll", data={"kind": "turn", "key": "cleric:1"},
                          headers=SPA)
    assert refused.status_code == 400 and "failed" in refused.json()["detail"]
    client.post("/character/thorin/turning/reset", headers=SPA)
    assert "turning" not in json.loads((chars / "thorin.json").read_text())
    ok = client.post("/character/thorin/roll", data={"kind": "turn", "key": "cleric:1"},
                     headers=SPA)
    assert ok.status_code == 200
