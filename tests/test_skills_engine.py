"""The d6 skills engine (aose/engine/skills.py): CC1 p29 on OSE's thief, and
the Dolmenwood shape (general skills, a printed table, gated expertise and
kindred grants) on the fixture pack's invented numbers."""
import pytest

from aose.data.loader import GameData
from aose.engine.skills import expertise_earned, format_target, skills_detail
from aose.models import CharacterSpec, ClassEntry, RuleSet
from tests.settings_helpers import ose_data
from tests.twin import FIXTURE_PACK, TWIN_ID

ABILS = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 14, "CON": 10, "CHA": 10}


@pytest.fixture(scope="module")
def fx():
    return GameData.load(FIXTURE_PACK)


def _thief(level=1, on=True, points=None, classes=None):
    return CharacterSpec(name="Nim", abilities=ABILS, race_id="human", alignment="neutral",
                         classes=classes or [ClassEntry(class_id="thief", level=level)],
                         ruleset=RuleSet(d6_thief_skills=on), expertise_points=points or {})


def _fx(fx, class_id="fx_prowler", level=2, expertise=False, points=None):
    # variable_weapon_damage stands in for Phase 2's skill_expertise (Call 2);
    # fx_standard turns it on, so the table-only prowler sets it False here.
    rules = RuleSet(game=TWIN_ID, **{**fx.game.pinned_rules, "variable_weapon_damage": expertise})
    return CharacterSpec(name="Wren", abilities=ABILS, race_id="fx_kin", alignment="neutral",
                         classes=[ClassEntry(class_id=class_id, level=level)],
                         ruleset=rules, expertise_points=points or {})


def _by_id(rows):
    return {r.id: r for r in rows}


@pytest.mark.parametrize("target,style,text", [
    (6, "chance", "1-in-6"), (4, "chance", "3-in-6"), (2, "chance", "5-in-6"),
    (7, "chance", "0-in-6"), (4, "target", "Target 4")])
def test_format_target(target, style, text):
    assert format_target(target, style) == text


def _ids(rows):
    return [r.id for r in rows or []]


def test_only_the_general_chances_without_the_rule_or_a_block():
    # PB p228-229: everyone hears and searches at 1-in-6; a percentile thief's
    # Hear noise is its table's HN, so that general row gives way
    assert _ids(skills_detail(_thief(on=False), ose_data())) == ["find_secret_doors", "find_room_traps"]
    assert _ids(skills_detail(_thief(classes=[ClassEntry(class_id="fighter", level=3)]),
                              ose_data())) == ["hear_noise", "find_secret_doors", "find_room_traps"]


def test_new_cc1_thief_starts_every_skill_at_1_in_6():
    rows = [r for r in skills_detail(_thief(), ose_data()) if r.class_id]
    assert [r.display for r in rows] == ["1-in-6"] * 8
    assert (rows[0].name, rows[-1].id) == ("Climb sheer surfaces", "read_languages")
    assert {r.class_id for r in rows} == {"thief"} and {r.next_display for r in rows} == {"2-in-6"}


def test_points_raise_the_chance_up_to_5_in_6():
    rows = _by_id(skills_detail(_thief(points={"thief": {"open_locks": 2, "climb_sheer_surfaces": 4}}),
                                ose_data()))
    lock = rows["open_locks"]
    assert (lock.target, lock.display, lock.points, lock.next_display) == (4, "3-in-6", 2, "4-in-6")
    assert rows["climb_sheer_surfaces"].display == "5-in-6"
    assert rows["climb_sheer_surfaces"].next_display is None      # CC1 p29: no skill above 5-in-6


@pytest.mark.parametrize("level,earned", [(1, 4), (2, 6), (14, 30), (15, 32), (20, 32)])
def test_expertise_earned(level, earned):
    assert expertise_earned(ose_data().classes["thief"].skills, level, base_target=6) == earned


def test_fixture_table_merges_with_general_skills_and_kindred(fx):
    rows = skills_detail(_fx(fx, level=2), fx)
    assert [(r.id, r.display) for r in rows] == [
        ("fx_climb", "Target 4"), ("fx_listen", "Target 4"), ("fx_pick_lock", "Target 5"),
        ("fx_search", "Target 6"), ("fx_survival", "Target 6")]
    by = _by_id(rows)
    assert (by["fx_listen"].base, by["fx_listen"].target) == (5, 4)  # kindred set_max beats the table
    assert [(l.effect, l.conditional, l.note) for l in by["fx_search"].lines] == [("Target −1", True, "in woods")]
    assert by["fx_climb"].class_id is None and by["fx_climb"].next_display is None


def test_fixture_expertise_replaces_the_table(fx):
    spec = _fx(fx, expertise=True, points={"fx_prowler": {"fx_climb": 3, "fx_pick_lock": 1}})
    by = _by_id(skills_detail(spec, fx))
    assert [by[i].display for i in ("fx_climb", "fx_listen", "fx_pick_lock", "fx_search", "fx_survival")] == [
        "Target 3", "Target 4", "Target 5", "Target 6", "Target 6"]
    assert by["fx_climb"].class_id == "fx_prowler" and by["fx_survival"].class_id is None
    assert by["fx_listen"].next_display == "Target 4"    # 6 -> 5 still loses to the kindred's 4


def test_every_modifier_kind_is_a_breakdown_line(fx):  # 1c review I1
    """A kindred's best-of (``set_max``) and a conditional target (Dolmenwood's
    "Survival 5 when foraging") are lines too, not only ``add``; a
    conditional line never moves the headline."""
    by = _by_id(skills_detail(_fx(fx, level=2), fx))
    line = lambda l: (l.source, l.effect, l.conditional, l.note)  # noqa: E731
    assert [line(l) for l in by["fx_listen"].lines] == [("Keen Ears", "Target 4 or better", False, "")]
    assert [line(l) for l in by["fx_survival"].lines] == [("Keen Ears", "Target 5 or better", True, "foraging")]
    assert (by["fx_survival"].target, by["fx_survival"].display) == (6, "Target 6")


@pytest.mark.parametrize("op,value,style,effect", [
    ("add", 1, "chance", "+1-in-6"), ("add", 2, "target", "Target −2"),
    ("add", -1, "chance", "−1-in-6"), ("add", -1, "target", "Target +1"),
    ("set", 5, "target", "Target 5"), ("set", 4, "chance", "3-in-6"),
    ("set_max", 4, "chance", "3-in-6 or better"), ("set_min", 3, "target", "Target 3 at best")])
def test_line_effects_read_in_the_packs_display(op, value, style, effect):
    from aose.engine.skills import line_effect
    assert line_effect(op, value, style) == effect


def test_expertise_rows_carry_the_unimproved_start():  # 1c review M5
    by = _by_id(skills_detail(_thief(points={"thief": {"open_locks": 2}}), ose_data()))
    assert (by["open_locks"].start_display, by["open_locks"].points, by["open_locks"].display) == (
        "1-in-6", 2, "3-in-6")


def test_a_class_without_skills_still_has_the_general_ones(fx):
    rows = skills_detail(_fx(fx, class_id="fx_warden"), fx)
    assert [(r.id, r.display) for r in rows] == [
        ("fx_listen", "Target 4"), ("fx_search", "Target 6"), ("fx_survival", "Target 6")]


def test_rule_off_keeps_points_dormant():
    spec = _thief(on=False, points={"thief": {"open_locks": 2}})
    assert _ids(skills_detail(spec, ose_data())) == ["find_secret_doors", "find_room_traps"]
    spec.ruleset = RuleSet(d6_thief_skills=True)
    assert _by_id(skills_detail(spec, ose_data()))["open_locks"].display == "3-in-6"
