"""Built-in presets computed from the optional-rules catalogue."""
import dataclasses

import pytest

from aose.data.loader import GameData
from aose.engine.presets import builtin_presets, preset_summary
from aose.models.optional_rules import iter_rules
from aose.paths import game_dir

DATA_DIR = game_dir("ose")


@pytest.fixture(scope="module")
def game_data():
    return GameData.load(DATA_DIR)


@pytest.fixture(scope="module")
def presets(game_data):
    return {p.id: p for p in builtin_presets(game_data)}


def ON(rs):
    return {f for f, v in rs.model_dump().items() if v is True}


def find_rule(cat, rule_id):
    return next(r for g in cat.groups for r in iter_rules(g.rules) if r.id == rule_id)


def test_order_and_names(game_data):
    ps = builtin_presets(game_data)
    assert [p.id for p in ps] == ["beginner", "pure_bx", "adnd_hybrid"]
    assert all(p.builtin for p in ps)
    assert ps[0].name == "Beginner"


def test_beginner(presets):
    rs = presets["beginner"].ruleset
    assert ON(rs) == {"variable_weapon_damage"}
    assert (rs.ac_system, rs.demihumans, rs.encumbrance) == ("ascending", "race_and_class", "none")


def test_pure_bx(presets):
    """Pure B/X is the B/X game itself: no optional rule is on (a `bx` tag marks
    a rule that suits B/X, not one B/X uses), not even encumbrance."""
    rs = presets["pure_bx"].ruleset
    assert presets["pure_bx"].name == "Pure B/X"
    assert ON(rs) == set()
    assert (rs.ac_system, rs.demihumans, rs.encumbrance) == (
        "descending_matrix", "demihuman_classes", "none")
    assert rs.core_content == "bx" and not rs.bx_rules_only


def test_adnd_hybrid(presets):
    rs = presets["adnd_hybrid"].ruleset
    assert ON(rs) == {"reroll_1s_2s_hp_l1", "individual_initiative", "variable_weapon_damage", "subduing",
        "secondary_skills", "weapon_proficiency", "non_proficient_attacks",
        "weapon_specialisation", "multiclassing", "advanced_spell_books",
        "optional_staves", "two_weapon_fighting", "advanced_hit_dice", "deaths_door",
        "resurrection_limits", "increasing_backstab_damage",
        "fighter_combat_dominance", "limits_on_turning_undead", "age_lifespan", "training", "high_level_play"}
    assert not rs.lift_demihuman_restrictions and not rs.human_racial_abilities
    assert (rs.ac_system, rs.demihumans, rs.encumbrance) == ("descending_matrix", "race_and_class", "detailed")


def test_presets_take_core_content_and_no_books(presets):
    for p in presets.values():
        assert not p.ruleset.combat_talents and not p.ruleset.cantrips
        assert p.ruleset.content_sources == []
    assert presets["beginner"].ruleset.core_content == "all"
    assert presets["adnd_hybrid"].ruleset.core_content == "all"
    assert presets["pure_bx"].ruleset.core_content == "bx"


def test_new_bx_rule_joins_presets_automatically(game_data):
    cat = game_data.optional_rules.model_copy(deep=True)
    find_rule(cat, "morale").setting = "cantrips"   # stand-in bool field, test-only
    ps = {p.id: p for p in builtin_presets(dataclasses.replace(game_data, optional_rules=cat))}
    assert ps["adnd_hybrid"].ruleset.cantrips
    assert not ps["beginner"].ruleset.cantrips and not ps["pure_bx"].ruleset.cantrips


def test_summary(game_data, presets):
    cat = game_data
    assert preset_summary(presets["beginner"].ruleset, cat) == (
        "All core content · Ascending AC and attack bonus · Race + class only · 1 more rule")
    assert preset_summary(presets["pure_bx"].ruleset, cat) == (
        "B/X content only · Descending AC and attack matrix · Demihuman classes only")
    books = presets["beginner"].ruleset.model_copy(update={"content_sources": [
        "carcass_crawler_3", "ose_demonic_grimoire", "carcass_crawler_1"]})
    assert preset_summary(books, cat).startswith(
        "All core content + Demonic Grimoire, Carcass Crawler 1, 3 · ")
    text = preset_summary(presets["adnd_hybrid"].ruleset, cat)
    assert "· Encumbrance (detailed) ·" in text
    assert text.endswith("· 21 more rules")
    assert "bx" not in text.split() and "adnd" not in text
    with_talents = presets["beginner"].ruleset.model_copy(update={"combat_talents": True})
    assert preset_summary(with_talents, cat).endswith("· 2 more rules")   # book rules count
