"""Profile parameters a second real pack needs (two games, Phase 2a Task 1).

Each defaults to OSE's value, so OSE plays exactly as before; the twin pack
changes them to show the engine reads the profile.
"""
from dataclasses import replace

import pytest

from aose.data.loader import GameData
from aose.engine.encumbrance import equipment_weight_cn
from aose.engine.languages import broken_speech, literacy
from aose.models import CharacterSpec, ClassEntry, ContainerInstance, RuleSet, StorageLocation
from aose.models.character import ItemInstance
from aose.models.optional_rules import RuleCatalogue, validate_catalogue
from aose.paths import game_dir
from tests.twin import TWIN_ID, twin_games


@pytest.fixture(scope="module")
def ose():
    return GameData.load(game_dir("ose"))


def _without_none(catalogue: RuleCatalogue) -> RuleCatalogue:
    """A copy of ``catalogue`` whose encumbrance choice offers no "none" (and
    whose presets no longer choose it)."""
    raw = catalogue.model_dump()

    def prune(rows):
        for row in rows:
            if row.get("setting") == "encumbrance" and "options" in row:
                row["options"] = [o for o in row["options"] if o["id"] != "none"]
            prune(row.get("children", []))

    for group in raw["groups"]:
        prune(group["rules"])
    for preset in raw["presets"]:
        if preset["choices"].get("encumbrance") == "none":
            del preset["choices"]["encumbrance"]
    return RuleCatalogue.model_validate(raw)


def _validate(catalogue, ose):
    validate_catalogue(catalogue, pinned=ose.game.pinned_rules, sources=set(ose.sources))


def test_ose_profile_keeps_ose_values(ose):
    p = ose.game
    assert (p.movement_display, p.misc_gear_cn, p.broken_speech_at) == ("feet", 80, 3)
    assert p.literacy == {3: "illiterate", 6: "basic", 9: "literate"}
    assert p.terms.a_race == "a race" and p.terms.xp_adjustment == "prime req."
    assert p.terms.prime_short == "Prime"
    assert p.brand_name == "OSE" and p.payload()["short_name"] == "OSE"
    assert ose.has_bx_content is True


def test_brand_name_falls_back_to_the_name(ose):
    p = ose.game.model_copy(update={"short_name": None})
    assert p.brand_name == "Old-School Essentials"
    assert p.payload()["short_name"] == "Old-School Essentials"


def test_payload_lists_ability_columns_by_id(ose):
    payload = ose.game.payload()
    cols = payload["ability_columns"]
    assert [c["id"] for c in cols["DEX"]] == ["ac", "missile", "initiative"]
    assert cols["STR"][0] == {"id": "melee", "label": "Melee", "short": None}
    assert payload["movement_display"] == "feet"


def test_unoffered_value_passes_validation_only_when_listed(ose):
    without_none = _without_none(ose.optional_rules)
    with pytest.raises(ValueError, match="has no option for 'encumbrance' values \\['none'\\]"):
        _validate(without_none, ose)
    _validate(without_none.model_copy(update={"unoffered": {"encumbrance": ["none"]}}), ose)


def test_unoffered_must_name_a_real_unoffered_value(ose):
    without_none = _without_none(ose.optional_rules)
    # an offered value, a value outside the Literal, a field no choose-one rule binds
    for unoffered, message in [
            ({"encumbrance": ["none", "basic"]}, "offers 'basic'"),
            ({"encumbrance": ["none", "heavy"]}, "'heavy' is not a value of 'encumbrance'"),
            ({"encumbrance": ["none"], "training": ["x"]},
             "unoffered names 'training', which is not a choose-one rule")]:
        with pytest.raises(ValueError, match=message):
            _validate(without_none.model_copy(update={"unoffered": unoffered}), ose)


def test_unoffered_values_names_the_ruleset_fields(ose):
    cat = _without_none(ose.optional_rules).model_copy(
        update={"unoffered": {"encumbrance": ["none"]}})
    assert cat.unoffered_values(RuleSet(encumbrance="none")) == ["encumbrance=none"]
    assert cat.unoffered_values(RuleSet(encumbrance="detailed")) == []
    assert ose.optional_rules.unoffered_values(RuleSet(encumbrance="none")) == []


def _twin(**profile):
    twin = twin_games().get(TWIN_ID)
    return replace(twin, game=twin.game.model_copy(update=profile))


def _spec(int_score=12, **kw):
    return CharacterSpec(
        name="P", abilities={"STR": 10, "INT": int_score, "WIS": 10, "DEX": 10, "CON": 10,
                             "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral", ruleset=RuleSet(game=TWIN_ID, encumbrance="detailed"), **kw)


def test_misc_gear_none_counts_each_item_weight():
    # twin pack, a carried backpack (50) and a loose lantern (20): 70 with
    # misc_gear_cn=None, 130 with the OSE default 80
    weighted = _twin()
    items = {**weighted.items,
             "backpack": weighted.items["backpack"].model_copy(update={"weight_cn": 50}),
             "lantern": weighted.items["lantern"].model_copy(update={"weight_cn": 20})}
    carried = StorageLocation(kind="carried")
    spec = _spec(
        containers=[ContainerInstance(instance_id="c1", catalog_id="backpack", location=carried)],
        items=[ItemInstance(instance_id="l1", catalog_id="lantern", location=carried)])
    per_item = replace(weighted, items=items,
                       game=weighted.game.model_copy(update={"misc_gear_cn": None}))
    assert equipment_weight_cn(spec, per_item) == 70
    assert equipment_weight_cn(spec, replace(weighted, items=items)) == 130


def test_literacy_and_broken_speech_follow_the_profile(ose):
    twin = _twin(literacy={3: "basic", 6: "literate"}, broken_speech_at=None)
    assert literacy(_spec(int_score=3), twin) == "basic"
    assert literacy(_spec(int_score=6), twin) == "literate"
    assert broken_speech(3, twin.game) is False
    # OSE's bands and INT 3
    assert broken_speech(3, ose.game) is True and broken_speech(4, ose.game) is False
    ose_spec = _spec(int_score=5).model_copy(update={"ruleset": RuleSet()})
    assert literacy(ose_spec, ose) == "illiterate"
