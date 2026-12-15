"""Every rule is offered (bound by the pack's catalogue) or pinned (game.yaml),
and a ruleset records its game."""
import dataclasses
import json

import pytest

from aose.data.games import GameChangeError, apply_pins, ensure_same_game
from aose.data.loader import GameData
from aose.engine.presets import builtin_presets
from aose.models import RuleSet
from aose.models.optional_rules import validate_catalogue
from aose.paths import PROJECT_ROOT, game_dir


@pytest.fixture(scope="module")
def data():
    return GameData.load(game_dir("ose"))


def test_ruleset_without_game_reads_as_ose():
    assert RuleSet.model_validate({}).game == "ose"
    thorin = json.loads((PROJECT_ROOT / "examples" / "thorin.json").read_text(encoding="utf-8"))
    assert RuleSet.model_validate(thorin["ruleset"]).game == "ose"


def test_unbound_unpinned_field_fails_load(data):
    cat = data.optional_rules.model_copy(deep=True)
    cat.groups = [g for g in cat.groups if g.setting != "ac_system"]
    cat.presets = []
    with pytest.raises(ValueError, match="not pinned.*ac_system"):
        validate_catalogue(cat, sources=set(data.sources))


def test_pinned_choose_one_field_is_covered(data):
    cat = data.optional_rules.model_copy(deep=True)
    cat.groups = [g for g in cat.groups if g.setting != "ac_system"]
    cat.presets = []
    validate_catalogue(cat, pinned={**data.game.pinned_rules, "ac_system": "ascending"},
                       sources=set(data.sources))


def test_bound_and_pinned_field_fails_load(data):
    with pytest.raises(ValueError, match="bound and pinned"):
        validate_catalogue(data.optional_rules, pinned={"ac_system": "ascending"},
                           sources=set(data.sources))


def test_pinned_value_must_be_valid(data):
    cat = data.optional_rules.model_copy(deep=True)
    cat.groups = [g for g in cat.groups if g.setting != "ac_system"]
    cat.presets = []
    with pytest.raises(ValueError, match="ac_system"):
        validate_catalogue(cat, pinned={"ac_system": "sideways"}, sources=set(data.sources))


def test_pinned_key_must_be_a_field(data):
    with pytest.raises(ValueError, match="not a RuleSet field"):
        validate_catalogue(data.optional_rules, pinned={"nonsense": True},
                           sources=set(data.sources))


def test_supplement_rule_unbound_without_its_source(data):
    sources = set(data.sources) - {"carcass_crawler_1"}
    with pytest.raises(ValueError, match="combat_talents"):
        validate_catalogue(data.optional_rules, sources=sources)
    validate_catalogue(data.optional_rules, sources=sources,
                       pinned={**data.game.pinned_rules, "combat_talents": False, "black_powder_firearms": False,
                               "firearms_for_clerics": False,
                               "firearm_armour_penetration": False,
                               "d6_thief_skills": False})


def test_apply_pins_sets_values_and_keeps_the_game(data):
    pinned = dataclasses.replace(
        data, game=data.game.model_copy(update={"id": "dolmenwood",
                                                "pinned_rules": {"ac_system": "ascending"}}))
    out = apply_pins(RuleSet(game="dolmenwood"), pinned)
    assert out.game == "dolmenwood" and out.ac_system == "ascending"
    assert apply_pins(RuleSet(), data) == RuleSet()


def test_apply_pins_refuses_a_ruleset_of_another_game(data):
    """Characters never mix: a ruleset is never moved to the pack's game."""
    other = dataclasses.replace(data, game=data.game.model_copy(update={"id": "dolmenwood"}))
    with pytest.raises(GameChangeError):
        apply_pins(RuleSet(), other)
    with pytest.raises(GameChangeError):
        apply_pins(RuleSet(game="dolmenwood"), data)


def test_ensure_same_game_raises_on_change():
    ensure_same_game(RuleSet(), RuleSet())
    with pytest.raises(GameChangeError):
        ensure_same_game(RuleSet(), RuleSet(game="dolmenwood"))


def test_builtin_presets_carry_pack_game(data):
    pinned = dataclasses.replace(
        data, game=data.game.model_copy(update={"id": "dolmenwood"}))
    assert {p.ruleset.game for p in builtin_presets(pinned)} == {"dolmenwood"}
    assert {p.ruleset.game for p in builtin_presets(data)} == {"ose"}


def test_builtin_presets_apply_pins(data):
    pinned = dataclasses.replace(
        data, game=data.game.model_copy(update={"pinned_rules": {"ac_system": "ascending"}}))
    presets = builtin_presets(pinned)
    assert presets and {p.ruleset.ac_system for p in presets} == {"ascending"}
    assert {p.ruleset.ac_system for p in builtin_presets(data)} != {"ascending"}
