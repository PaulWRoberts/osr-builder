"""The shared old-shape -> new-shape converter (aose.models.upgrade)."""
import json
from pathlib import Path

import pytest

from aose.models import CharacterSpec
from aose.models.upgrade import upgrade_ruleset_dict, upgrade_spec_dict

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "thorin.json"


@pytest.fixture
def example_spec_dict():
    d = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    d.pop("race_method", None)
    d["ruleset"] = {}
    return d


def test_upgrade_bools():
    assert upgrade_ruleset_dict({"ascending_ac": True, "separate_race_class": False}) == \
        {"ac_system": "ascending", "demihumans": "demihuman_classes"}
    assert upgrade_ruleset_dict({"ascending_ac": False, "separate_race_class": True}) == \
        {"ac_system": "descending_thac0", "demihumans": "race_and_class"}


ALL_BOOKS = ["ose_demonic_grimoire", "carcass_crawler_1", "carcass_crawler_2",
             "carcass_crawler_3", "carcass_crawler_4", "carcass_crawler_5"]


def test_upgrade_turns_disabled_content_into_opt_in_books():
    # Old shape: every book on unless switched off. A book is on afterwards
    # unless its classes were off; retired core keys are ignored.
    d = upgrade_ruleset_dict({"disabled_content": ["ose_advanced_fantasy:classes",
        "ose_classic_fantasy:equipment", "carcass_crawler_1:classes",
        "carcass_crawler_3:equipment", "ose_demonic_grimoire:magic_items"]})
    assert d == {"content_sources": [s for s in ALL_BOOKS if s != "carcass_crawler_1"]}
    assert upgrade_ruleset_dict({"disabled_content": []}) == {"content_sources": ALL_BOOKS}
    assert upgrade_ruleset_dict(d) == d


def test_upgrade_leaves_partial_override_dicts_partial():
    # Assignment overrides hold only the fields they retain.
    assert upgrade_ruleset_dict({"cantrips": True}) == {"cantrips": True}


def test_upgrade_idempotent():
    once = upgrade_ruleset_dict({"ascending_ac": True})
    assert upgrade_ruleset_dict(once) == once


def test_upgrade_drops_strict_mode():
    # Strict Mode is a campaign-wide setting, never stored on a ruleset.
    for value in (True, False):
        once = upgrade_ruleset_dict({"strict_mode": value, "cantrips": True})
        assert once == {"cantrips": True}
        assert upgrade_ruleset_dict(once) == once
    spec = upgrade_spec_dict({"name": "X", "ruleset": {"strict_mode": True},
                              "retainers": [{"spec": {"ruleset": {"strict_mode": True}}}]})
    assert "strict_mode" not in json.dumps(spec)


def test_upgrade_leaves_new_shape_alone():
    new = {"ac_system": "descending_matrix", "demihumans": "both", "core_content": "bx",
           "content_sources": ["carcass_crawler_1"], "cantrips": True}
    assert upgrade_ruleset_dict(new) == new


def test_upgrade_does_not_mutate_input():
    d = {"ascending_ac": True, "disabled_content": ["ose_classic_fantasy:classes"]}
    upgrade_ruleset_dict(d)
    assert d == {"ascending_ac": True, "disabled_content": ["ose_classic_fantasy:classes"]}


def test_upgrade_spec_backfills_race_method_and_recurses(example_spec_dict):
    d = dict(example_spec_dict, ruleset={"separate_race_class": False})
    d["retainers"] = [{"id": "r1", "loyalty": 7, "role": "",
                       "spec": dict(example_spec_dict, ruleset={"separate_race_class": True})}]
    up = upgrade_spec_dict(d)
    assert up["race_method"] == "demihuman_class"
    assert up["retainers"][0]["spec"]["race_method"] == "race_and_class"
    assert "separate_race_class" not in up["retainers"][0]["spec"]["ruleset"]
    # The result validates as a current CharacterSpec.
    CharacterSpec.model_validate(up)


def test_upgrade_spec_keeps_existing_race_method(example_spec_dict):
    d = dict(example_spec_dict, race_method="demihuman_class",
             ruleset={"demihumans": "both"})
    assert upgrade_spec_dict(d)["race_method"] == "demihuman_class"


def test_upgrade_spec_without_old_bool_leaves_race_method_to_model(example_spec_dict):
    up = upgrade_spec_dict(dict(example_spec_dict, ruleset={"demihumans": "demihuman_classes"}))
    assert "race_method" not in up
    assert CharacterSpec.model_validate(up).race_method == "demihuman_class"


def test_upgrade_spec_renames_core_source_ids(example_spec_dict):
    d = dict(example_spec_dict, spell_sources=[{"source": "ose_advanced_fantasy", "x": ["ose_classic_fantasy"]}])
    dumped = json.dumps(upgrade_spec_dict(d))
    assert "ose_advanced_fantasy" not in dumped and "ose_classic_fantasy" not in dumped
    assert '"ose_core"' in dumped


def test_upgrade_spec_idempotent(example_spec_dict):
    d = dict(example_spec_dict, ruleset={"separate_race_class": False, "ascending_ac": True})
    once = upgrade_spec_dict(d)
    assert upgrade_spec_dict(once) == once
