"""Ruling A57: a demihuman thief's Hear noise is the better of the d6 skill and
the race's 2-in-6 listening at doors. Data only: a race ``set_max`` on
``skill:hear_noise``."""
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.sheet.view import build_sheet
from tests.settings_helpers import ose_data

ABILS = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 14, "CON": 10, "CHA": 10}


def _spec(race="dwarf", cls="thief", on=True, points=None):
    return CharacterSpec(name="Nim", abilities=ABILS, race_id=race, alignment="neutral",
                         classes=[ClassEntry(class_id=cls, level=1)],
                         ruleset=RuleSet(d6_thief_skills=on), expertise_points=points or {})


def _hear(spec):
    sheet = build_sheet(spec, ose_data())
    return next(r for r in sheet.skills if r.id == "hear_noise")


def test_dwarf_thief_hears_at_the_racial_value():
    row = _hear(_spec())
    assert row.display == "2-in-6"
    assert [(l.source, l.effect) for l in row.lines] == [("Listening at Doors", "2-in-6 or better")]


def test_human_thief_stays_at_one_in_six():
    row = _hear(_spec(race="human"))
    assert row.display == "1-in-6" and row.lines == []


def test_one_point_does_not_pass_the_racial_value_two_points_do():
    assert _hear(_spec(points={"thief": {"hear_noise": 1}})).display == "2-in-6"
    assert _hear(_spec(points={"thief": {"hear_noise": 2}})).display == "3-in-6"


def test_rule_off_leaves_only_the_general_chances():
    # a percentile thief's Hear noise is its table's HN column, so the general
    # row gives way; points spent under the rule change nothing while it is off
    off = build_sheet(_spec(on=False), ose_data())
    assert [r.id for r in off.skills] == ["find_secret_doors", "find_room_traps",
                                          "detect_construction"]
    assert off.model_dump() == build_sheet(_spec(on=False, points={"thief": {"hear_noise": 2}}),
                                           ose_data()).model_dump()


def test_race_as_class_carries_its_own_grant():
    # the dwarf class skips its linked race, so the class feature grants it
    sheet = build_sheet(_spec(race="dwarf", cls="dwarf"), ose_data())
    row = next(r for r in sheet.skills if r.id == "hear_noise")
    assert row.display == "2-in-6"
    assert [l.source for l in row.lines] == ["Listening at Doors"]


def test_every_listening_race_that_may_be_a_thief_has_the_grant():
    """The changeling, hephaestan, ratling and wood elf (CC1, A57) hear at the
    racial 2-in-6 as thieves, like the dwarf."""
    for race in ("changeling", "hephaestan", "ratling", "wood_elf"):
        assert _hear(_spec(race=race)).display == "2-in-6", race
