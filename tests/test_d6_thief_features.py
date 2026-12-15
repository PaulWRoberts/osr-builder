import pytest
from pydantic import ValidationError

from aose.campaigns.policy import derive_effective_rules
from aose.engine.features import feature_applies
from aose.models import CharacterSpec, ClassEntry, ClassFeature, RuleSet
from aose.sheet.view import build_sheet
from aose.web.book import class_entry
from tests.settings_helpers import ose_data

PERCENTILE = {"Thief Skills", "Read Languages", "Rolling Skill Checks"}
D6 = "D6 Thief Skills (Optional Rule)"
ABILS = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 14, "CON": 10, "CHA": 10}


def _spec(class_id="thief", level=4, on=True):
    return CharacterSpec(name="Nim", abilities=ABILS, race_id="human",
                         classes=[ClassEntry(class_id=class_id, level=level)],
                         alignment="neutral", ruleset=RuleSet(d6_thief_skills=on))


def _sheet_names(spec):
    return {f.name for f in build_sheet(spec, ose_data()).class_features}


def test_cc1_swaps_the_percentile_features():
    on, off = _sheet_names(_spec(on=True)), _sheet_names(_spec(on=False))
    assert D6 in on and not on & PERCENTILE
    assert PERCENTILE <= off and D6 not in off
    assert on - {D6} == off - PERCENTILE


@pytest.mark.parametrize("class_id", sorted(set(ose_data().classes) - {"thief"}))
def test_no_other_class_changes_under_the_rule(class_id):
    cls = ose_data().classes[class_id]
    assert cls.skills is None
    applying = lambda on: [f.id for f in cls.features if feature_applies(f, _spec(class_id, on=on))]
    assert applying(True) == applying(False)


def test_class_book_follows_the_draft_rules():
    thief = ose_data().classes["thief"]
    names = lambda rs: {f["name"] for f in class_entry(thief, rs)["features"]}
    on, off = names(RuleSet(d6_thief_skills=True)), names(RuleSet())
    assert D6 in on and not on & PERCENTILE
    assert PERCENTILE <= off and D6 not in off
    assert PERCENTILE | {D6} <= names(None)          # the rule-less reference book shows all


def test_thief_block_is_cc1s_eight_skills():
    block = ose_data().classes["thief"].skills
    assert block.requires_rule == "d6_thief_skills" and block.targets == {}
    assert [s.id for s in block.skills] == [
        "climb_sheer_surfaces", "find_remove_traps", "hear_noise", "hide_in_shadows",
        "move_silently", "open_locks", "pick_pockets", "read_languages"]
    e = block.expertise
    assert (e.start, e.per_level, e.floor, e.requires_rule) == (4, 2, 2, None)


def test_excluded_when_rule_must_name_a_flag():
    with pytest.raises(ValidationError, match="nope"):
        ClassFeature(id="x", name="X", text="", excluded_when_rule="nope")


def test_campaign_keeps_the_rule_for_a_thief_who_has_it():
    thief = _spec(level=1)
    assert derive_effective_rules(thief, thief.ruleset, RuleSet(), ose_data()).d6_thief_skills
    fighter = _spec("fighter", level=1)
    assert not derive_effective_rules(fighter, fighter.ruleset, RuleSet(), ose_data()).d6_thief_skills
