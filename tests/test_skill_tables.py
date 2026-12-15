"""Printed class skill tables (``skill_table`` on a class; aose/models/skill.py)
read the way the book prints them: one row per Level, a column per skill,
d% at or under the value, Hear noise as "1–N" on a d6 (PB p66–67)."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from aose.engine import checks
from aose.engine.skills import skill_tables, table_display
from aose.models import RuleSet
from aose.models.character import CharacterSpec
from aose.models.skill import SkillTable
from tests.settings_helpers import ose_data
from tests.test_checks import Fixed

ROOT = Path(__file__).resolve().parents[1]


def _spec(class_id, level, **rules):
    raw = json.loads((ROOT / "examples" / "thorin.json").read_text())
    raw["classes"] = [{"class_id": class_id, "level": level, "xp": 0, "hp_rolls": [3] * level}]
    spec = CharacterSpec.model_validate(raw)
    if rules:
        spec = spec.model_copy(update={"ruleset": RuleSet(**rules)})
    return spec


def _cells(view):
    return {c.short: (c.chance, c.display) for c in view.cells}


def test_thief_table_matches_the_book():
    (view,) = skill_tables(_spec("thief", 1), ose_data())
    assert (view.name, view.level) == ("Thief Skills", 1)
    assert _cells(view) == {"CS": (87, "87"), "TR": (10, "10"), "HN": (2, "1–2"),
                            "HS": (10, "10"), "MS": (20, "20"), "OL": (15, "15"),
                            "PP": (20, "20")}


def test_pick_pockets_prints_past_100_but_rolls_at_99():
    # PB p67: 125% at 14th level, yet a roll of 100 always fails
    cells = {c.short: c for c in skill_tables(_spec("thief", 14), ose_data())[0].cells}
    assert (cells["PP"].display, cells["PP"].chance) == ("125", 99)


def test_assassination_is_a_modifier_not_a_roll():
    cells = {c.short: c for c in skill_tables(_spec("assassin", 6), ose_data())[0].cells}
    assert (cells["AS"].roll, cells["AS"].display) == ("none", "−2")
    assert cells["HN"].display == "1–3"


def test_d6_thief_skills_rule_replaces_the_table():
    assert skill_tables(_spec("thief", 3, d6_thief_skills=True), ose_data()) == []
    # the acrobat's own table is not the thief's, so it stays
    assert skill_tables(_spec("acrobat", 3, d6_thief_skills=True), ose_data())


def test_classes_without_a_table_show_none():
    assert skill_tables(_spec("fighter", 5), ose_data()) == []


@pytest.mark.parametrize("roll,value,shown", [("in_six", 1, "1"), ("in_six", 0, "—"),
                                              ("none", 0, "0"), ("percent", 45, "45")])
def test_display(roll, value, shown):
    assert table_display(roll, value) == shown


def test_percent_and_in_six_rolls():
    hit = checks.table_skill_check("Climb sheer surfaces", 87, "percent", rng=Fixed(87))
    assert (hit.notation, hit.success, hit.outcome) == ("1d100", True, "success (needs 87 or less)")
    assert checks.table_skill_check("x", 87, "percent", rng=Fixed(88)).success is False
    hn = checks.table_skill_check("Hear noise", 2, "in_six", rng=Fixed(3))
    assert (hn.notation, hn.success, hn.outcome) == ("1d6", False, "failure (needs 1–2)")
    with pytest.raises(checks.CheckError):
        checks.table_skill_check("Assassination", -1, "none")


def test_a_table_must_list_every_skill_on_every_row():
    base = {"name": "T", "skills": [{"id": "a", "name": "A", "short": "A"}]}
    with pytest.raises(ValidationError):
        SkillTable.model_validate({**base, "levels": {2: {"a": 5}}})  # no level 1 row
    with pytest.raises(ValidationError):
        SkillTable.model_validate({**base, "levels": {1: {"a": 5, "b": 3}}})
