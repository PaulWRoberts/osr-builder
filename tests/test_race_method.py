"""Every character records its demihuman method (CharacterSpec.race_method)."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from aose.models import CharacterSpec, RuleSet
from aose.paths import game_dir

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "thorin.json"


@pytest.fixture
def spec_factory():
    base = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    base.pop("race_method", None)

    def make(**overrides):
        d = dict(base, **{k: v for k, v in overrides.items() if k != "ruleset"})
        if "ruleset" in overrides:
            d["ruleset"] = overrides["ruleset"]
        return CharacterSpec.model_validate(d)

    return make


def test_race_method_inferred_when_fixed(spec_factory):
    assert spec_factory(ruleset=RuleSet(demihumans="demihuman_classes")).race_method == "demihuman_class"
    assert spec_factory(ruleset=RuleSet(demihumans="race_and_class")).race_method == "race_and_class"


def test_race_method_default_ruleset(spec_factory):
    assert spec_factory(ruleset=RuleSet()).race_method == "race_and_class"


def test_race_method_required_under_both(spec_factory):
    with pytest.raises(ValidationError):
        spec_factory(ruleset=RuleSet(demihumans="both"))


def test_race_method_given_under_both(spec_factory):
    spec = spec_factory(ruleset=RuleSet(demihumans="both"), race_method="demihuman_class")
    assert spec.race_method == "demihuman_class"


def test_race_method_explicit_kept_under_fixed_ruleset(spec_factory):
    # A grandfathered campaign character may differ from the canonical policy.
    spec = spec_factory(ruleset=RuleSet(demihumans="race_and_class"), race_method="demihuman_class")
    assert spec.race_method == "demihuman_class"


def test_ruleset_new_fields_defaults():
    rs = RuleSet()
    assert rs.ac_system == "descending_thac0"
    assert rs.demihumans == "race_and_class"
    assert "ascending_ac" not in RuleSet.model_fields
    assert "separate_race_class" not in RuleSet.model_fields


def test_separate_race_helper(spec_factory):
    from aose.engine.sources import separate_race
    assert separate_race(spec_factory(ruleset=RuleSet())) is True
    assert separate_race(spec_factory(ruleset=RuleSet(demihumans="demihuman_classes"))) is False


def test_class_available_by_race_method():
    from aose.engine.sources import class_available
    from aose.data.loader import GameData
    data = GameData.load(game_dir("ose"))
    locked = next(c for c in data.classes.values() if c.race_locked)
    both = RuleSet(demihumans="both", content_sources=[locked.source])
    assert class_available(locked, both, "demihuman_class") is True
    assert class_available(locked, both, "race_and_class") is False
    assert class_available(locked, both, None) is True  # catalogue listing
    assert class_available(locked, RuleSet(), None) is False
    assert class_available(locked, RuleSet(demihumans="demihuman_classes", content_sources=[locked.source]), None) is True


def test_wizard_race_method_helpers():
    from aose.web.wizard import _race_method, _separate_race
    assert _race_method({"ruleset": {"demihumans": "demihuman_classes"}}) == "demihuman_class"
    assert _race_method({"ruleset": {}}) == "race_and_class"
    assert _race_method({"ruleset": {"demihumans": "both"}}) is None
    assert _race_method({"ruleset": {"demihumans": "both"}, "race_method": "demihuman_class"}) == "demihuman_class"
    assert _separate_race({"ruleset": {}}) is True
    assert _separate_race({"ruleset": {"demihumans": "both"}}) is False


def test_changing_demihumans_drops_draft_race_method():
    from aose.web.wizard import _apply_rule_changes
    draft = {"ruleset": {"demihumans": "both"}, "race_method": "demihuman_class"}
    _apply_rule_changes(draft, RuleSet(demihumans="both"), RuleSet(demihumans="race_and_class"))
    assert "race_method" not in draft


def test_retainer_follows_hiring_race_method(spec_factory):
    from aose.data.loader import GameData
    from aose.engine.retainers import generate_retainer
    data = GameData.load(game_dir("ose"))
    hirer = spec_factory(ruleset=RuleSet(demihumans="both"), race_method="demihuman_class")
    hired = generate_retainer(name="Hob", class_ids=["fighter"], level=1, race_id="human",
                              alignment="neutral", hiring_spec=hirer, data=data)
    assert hired.spec.race_method == "demihuman_class"
