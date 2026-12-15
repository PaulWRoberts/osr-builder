"""Stronghold planner engine (OSE Advanced, *Strongholds*, pp123-127)."""
from pathlib import Path

import pytest

from aose.data.loader import GameData
from aose.engine import strongholds as sh
from aose.models import CharacterSpec, ClassEntry, RuleSet

from aose.paths import game_dir

DATA_DIR = game_dir("ose")
ABILITIES = {"STR": 12, "INT": 12, "WIS": 14, "DEX": 12, "CON": 12, "CHA": 10}


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def spec(class_id="cleric", level=9):
    return CharacterSpec(name="Builder", abilities=dict(ABILITIES), race_id="human",
                         alignment="law", ruleset=RuleSet(),
                         classes=[ClassEntry(class_id=class_id, level=level, hp_rolls=[6] * level)])


def plan(s, data, *lines, site="wilderness", **settings):
    st = sh.new_plan(s, "Keep", site)
    for fields in lines:
        sh.add_line(s, st.instance_id, fields, data)
    if settings:
        sh.update_settings(s, st.instance_id, **settings)
    return sh.get(s, st.instance_id)


P123 = (
    {"kind": "structure", "structure_id": "barbican", "count": 1},
    {"kind": "structure", "structure_id": "bastion", "count": 2},
    {"kind": "run", "structure_id": "wall_castle", "length_ft": 200, "height_ft": 20},
    {"kind": "delving", "sections": 200},
)


def test_p123_worked_example(data):
    s = spec()
    est = sh.estimate(plan(s, data, *P123), s, data)
    assert est.structures_gp == 165_000 and est.value_gp == 206_250
    assert est.price_gp == 206_250 and not est.in_favour_applies
    assert (est.days, est.engineers, est.months, est.engineer_wages_gp) == (412, 3, 14, 31_500)
    st = sh.update_settings(s, s.strongholds[0].instance_id, in_favour=True)
    est = sh.estimate(st, s, data)
    assert est.in_favour_applies and est.price_gp == 103_125
    # Time and engineers still follow the full value.
    assert (est.days, est.engineers, est.engineer_wages_gp, est.outlay_gp) == (412, 3, 31_500, 134_625)


def test_towers_and_bastions(data):
    r = sh.rules(data)
    assert sh.tower_cost(40, 60, False, r) == 64_000                  # p126 example
    assert sh.tower_cost(30, 40, False, r) == 30_000 == r.structure("tower_large").cost_gp
    assert sh.tower_cost(20, 30, False, r) == 16_000                  # designed small tower
    assert r.structure("tower_small").cost_gp == 15_000               # the table price stands
    assert sh.tower_cost(30, 30, True, r) == 9_000 == r.structure("bastion").cost_gp
    for d, h in ((20, 50), (25, 30), (20, 35), (0, 10)):
        with pytest.raises(sh.StrongholdError):
            sh.tower_cost(d, h, False, r)


def test_walls_by_height_and_length(data):
    r = sh.rules(data)
    assert sh.wall_cost_per_100ft(20, r) == 5_000
    assert sh.wall_cost_per_100ft(30, r) == 7_500
    assert sh.wall_cost_per_100ft(60, r) == 22_500
    for h in (70, 25, 0):
        with pytest.raises(sh.StrongholdError):
            sh.wall_cost_per_100ft(h, r)
    s = spec()
    st = plan(s, data, {"kind": "run", "structure_id": "wall_castle", "length_ft": 150, "height_ft": 30})
    assert sh.estimate(st, s, data).structures_gp == 11_250
    with pytest.raises(sh.StrongholdError):     # a wall needs its height
        sh.add_line(s, st.instance_id, {"kind": "run", "structure_id": "wall_castle", "length_ft": 100}, data)
    with pytest.raises(sh.StrongholdError):     # a moat has none
        sh.add_line(s, st.instance_id, {"kind": "run", "structure_id": "moat", "length_ft": 100, "height_ft": 20}, data)
    with pytest.raises(sh.StrongholdError):
        sh.add_line(s, st.instance_id, {"kind": "structure", "structure_id": "dragon_roost"}, data)
    with pytest.raises(sh.StrongholdError):     # runs aren't counted structures
        sh.add_line(s, st.instance_id, {"kind": "structure", "structure_id": "moat"}, data)


def test_town_discount_by_material(data):
    s = spec("fighter")
    st = plan(s, data,
              {"kind": "structure", "structure_id": "civilian_stone"},     # 3000 stone
              {"kind": "structure", "structure_id": "civilian_wood"},      # 1500 wood
              {"kind": "run", "structure_id": "moat", "length_ft": 100},   # 400 stone
              {"kind": "other", "label": "Statue", "cost_gp": 1000},
              site="town", interior="none")
    est = sh.estimate(st, s, data)
    assert est.structures_gp == 4_900
    assert est.structures_net_gp == 1_200 + 300 + 160     # stone pays 40%, wood 20%
    assert est.other_gp == 1_000 and est.value_gp == 2_660   # other lines: no town discount


def test_detailed_interior_with_secret_door(data):
    s = spec("fighter")
    st = plan(s, data,
              {"kind": "structure", "structure_id": "gatehouse"},
              {"kind": "interior", "feature_id": "door_iron", "count": 2},
              {"kind": "interior", "feature_id": "door_wood", "count": 1, "secret": True},
              interior="detailed")
    est = sh.estimate(st, s, data)
    assert est.interior_gp == 100 + 50 and est.value_gp == 6_650
    with pytest.raises(sh.StrongholdError):     # windows can't be secret
        sh.add_line(s, st.instance_id, {"kind": "interior", "feature_id": "window", "secret": True}, data)
    sh.update_settings(s, st.instance_id, interior="simple")   # itemised lines stop counting
    assert sh.estimate(sh.get(s, st.instance_id), s, data).value_gp == 6_500 + 1_625


def test_half_price_needs_a_reached_grant(data):
    fighter = spec("fighter")
    est = sh.estimate(plan(fighter, data, *P123, in_favour=True), fighter, data)
    assert not est.in_favour_applies and est.price_gp == 206_250
    young = spec("cleric", 5)
    est = sh.estimate(plan(young, data, *P123, in_favour=True), young, data)
    assert not est.in_favour_applies and est.price_gp == 206_250
    note = sh.below_level_note(young, data)
    assert "9th level" in note and "p123" in note
    assert sh.below_level_note(spec("cleric", 9), data) == ""


def test_town_house_engineers_and_waiver(data):
    s = spec("fighter")
    st = plan(s, data, {"kind": "structure", "structure_id": "civilian_stone"}, site="town", interior="none")
    est = sh.estimate(st, s, data)
    assert (est.value_gp, est.days, est.engineers, est.months) == (1_200, 2, 1, 1)
    assert est.outlay_gp == 1_200 + 750
    sh.set_waiver(s, st.instance_id, True, data)
    with pytest.raises(sh.StrongholdError):     # already waived
        sh.set_waiver(s, st.instance_id, True, data)
    est = sh.estimate(sh.get(s, st.instance_id), s, data)
    assert est.engineers == 0 and est.outlay_gp == 1_200


def test_changing_the_plan_clears_the_waiver(data):
    s = spec("fighter")
    st = plan(s, data, {"kind": "structure", "structure_id": "civilian_stone"}, interior="none")
    sid, line = st.instance_id, st.lines[0]
    waived = lambda: sh.get(s, sid).engineers_waived       # noqa: E731

    def waive():
        sh.set_waiver(s, sid, True, data)

    waive()
    sh.update_settings(s, sid, name="Hall", notes="n", in_favour=True)   # the same job
    assert waived()
    sh.update_line(s, sid, line.line_id, {"count": 1}, data)            # unchanged line
    assert waived()
    sh.update_line(s, sid, line.line_id, {"count": 2}, data)
    assert not waived()
    waive()
    sh.add_line(s, sid, {"kind": "delving", "sections": 1}, data)
    assert not waived()
    waive()
    sh.remove_line(s, sid, sh.get(s, sid).lines[-1].line_id)
    assert not waived()
    waive()
    sh.update_settings(s, sid, site="town", engineers_waived=True)      # a ticked box doesn't keep it
    assert not waived()
    waive()
    sh.update_settings(s, sid, interior="simple")
    assert not waived()
    sh.update_settings(s, sid, interior="none", engineers_waived=True)   # ticked in this save
    assert waived()


def test_edit_lines_then_record_freezes_the_plan(data):
    s = spec()
    st = plan(s, data, {"kind": "structure", "structure_id": "keep"})
    line = st.lines[0]
    sh.update_line(s, st.instance_id, line.line_id, {"count": 2}, data)
    assert sh.estimate(sh.get(s, st.instance_id), s, data).structures_gp == 150_000
    sh.remove_line(s, st.instance_id, line.line_id)
    assert sh.get(s, st.instance_id).lines == []
    with pytest.raises(sh.StrongholdError):
        sh.remove_line(s, st.instance_id, line.line_id)
    with pytest.raises(sh.StrongholdError):     # nothing to record
        sh.record_built(s, st.instance_id)
    sh.add_line(s, st.instance_id, {"kind": "other", "label": "The old mill", "cost_gp": 900}, data)
    sh.record_built(s, st.instance_id)
    with pytest.raises(sh.StrongholdError):     # a built stronghold keeps its engineers
        sh.set_waiver(s, st.instance_id, True, data)
    with pytest.raises(sh.StrongholdError):
        sh.record_built(s, st.instance_id)
    with pytest.raises(sh.StrongholdError):
        sh.add_line(s, st.instance_id, {"kind": "delving", "sections": 1}, data)
    with pytest.raises(sh.StrongholdError):
        sh.update_settings(s, st.instance_id, site="town")
    assert sh.update_settings(s, st.instance_id, name="Old Keep", notes="Ours").name == "Old Keep"
    with pytest.raises(sh.StrongholdError):
        sh.update_settings(s, st.instance_id, colour="blue")
    sh.remove_stronghold(s, st.instance_id)
    assert s.strongholds == []
