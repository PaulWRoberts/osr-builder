"""Shared acquisition engine: validate / apply / price / buy."""
import dataclasses
import json
import random

import pytest
from pydantic import ValidationError

from aose.data.loader import GameData
from aose.engine import identify, magic
from aose.engine.enchant import is_compatible
from aose.engine.acquire import (
    AcquisitionContext, AcquisitionDisabled, AcquisitionError,
    apply, buy, default_count, price_cp, validate,
)
from aose.models import (
    AcquisitionLine, Ammunition, Armor, CharacterSpec, ClassEntry, CoinStack, PartyStash, RuleSet, Weapon,
)
from tests.content_helpers import ALL_SOURCES, sources_except
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))
MAGIC_NEEDS_INSTANCE = next(i.id for i in DATA.items.values()
                            if magic.needs_instance(i) and i.source == "ose_core")
IDENTIFIABLE_STACKABLE = "crystal_ball"
MU_SPELLS = ["magic_user_charm_person", "magic_user_detect_magic"]


@pytest.fixture
def data():
    return DATA


@pytest.fixture
def spec():
    return CharacterSpec(
        name="T",
        abilities={"STR": 12, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 13},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
    )


def _gp(spec):
    return sum(c.count for c in spec.coins if c.denom == "gp")


def _ctx(**kw):
    base = dict(ruleset=RuleSet(), allow_magic=False, allow_companions=True,
                modes=frozenset({"buy"}), tabs=("shop",), allowed_weapons=None,
                allowed_armor="all", allow_shields=True)
    base.update(kw)
    return AcquisitionContext(**base)


def test_catalog_default_count_is_bundle(data):
    assert default_count(data.items["arrow"]) == 20
    assert default_count(data.items["torch"]) == data.items["torch"].bundle_count
    assert default_count(data.items["sword"]) == 1


def test_apply_arrows_line_gives_twenty(spec, data):
    apply(spec, AcquisitionLine(kind="catalog", catalog_id="arrow", count=20), data)
    assert [(i.catalog_id, i.count) for i in spec.items] == [("arrow", 20)]


def test_apply_merges_into_existing_stack(spec, data):
    apply(spec, AcquisitionLine(kind="catalog", catalog_id="arrow", count=5), data)
    apply(spec, AcquisitionLine(kind="catalog", catalog_id="arrow", count=20), data)
    assert [(i.catalog_id, i.count) for i in spec.items] == [("arrow", 25)]


def test_apply_non_stackable_count_makes_instances(spec, data):
    apply(spec, AcquisitionLine(kind="catalog", catalog_id="sword", count=2), data)
    assert [i.count for i in spec.items if i.catalog_id == "sword"] == [1, 1]


def test_enchanted_ammo_default_count_and_no_merge(spec, data):
    apply(spec, AcquisitionLine(kind="catalog", catalog_id="arrow", count=20), data)
    apply(spec, AcquisitionLine(kind="enchanted", catalog_id="arrow",
                                enchantment_id="arrows_plus_1", count=20), data)
    ench = [i for i in spec.items if i.enchantment_id == "arrows_plus_1"]
    assert len(ench) == 1 and ench[0].count == 20
    assert next(i for i in spec.items if i.enchantment_id is None).count == 20


def test_enchanted_weapon_count_two_makes_two_instances(spec, data):
    apply(spec, AcquisitionLine(kind="enchanted", catalog_id="sword",
                                enchantment_id="sword_plus_1", count=2), data)
    assert [(i.count, i.enchantment_id) for i in spec.items] == [
        (1, "sword_plus_1"), (1, "sword_plus_1")]
    assert len({i.instance_id for i in spec.items}) == 2


def test_magic_item_needing_instance_goes_to_magic_items(spec, data):
    apply(spec, AcquisitionLine(kind="catalog", catalog_id=MAGIC_NEEDS_INSTANCE, count=2,
                                identified=False, appearance="a strange thing"), data)
    assert spec.items == []
    assert [m.catalog_id for m in spec.magic_items] == [MAGIC_NEEDS_INSTANCE] * 2
    assert all(not m.identified and m.appearance == "a strange thing"
               for m in spec.magic_items)


def test_identifiable_catalog_honours_identified_flag(spec, data):
    assert identify.is_identifiable_catalog(data.items[IDENTIFIABLE_STACKABLE])
    assert not magic.needs_instance(data.items[IDENTIFIABLE_STACKABLE])
    apply(spec, AcquisitionLine(kind="catalog", catalog_id=IDENTIFIABLE_STACKABLE,
                                identified=False, appearance="a blue vial"), data)
    (inst,) = spec.items
    assert inst.identified is False and inst.appearance == "a blue vial"


def test_plain_item_ignores_identified_flag(spec, data):
    apply(spec, AcquisitionLine(kind="catalog", catalog_id="arrow", count=20,
                                identified=False, appearance="x"), data)
    assert spec.items[0].identified is True and spec.items[0].appearance == ""


def test_container_animal_vehicle_spell_source_gem_jewellery_possession(spec, data):
    apply(spec, AcquisitionLine(kind="catalog", catalog_id="backpack"), data)
    assert [c.catalog_id for c in spec.containers] == ["backpack"]
    apply(spec, AcquisitionLine(kind="catalog", catalog_id="mule", count=2), data)
    assert [a.catalog_id for a in spec.animals] == ["mule", "mule"]
    apply(spec, AcquisitionLine(kind="catalog", catalog_id="cart"), data)
    assert [v.catalog_id for v in spec.vehicles] == ["cart"]
    assert spec.vehicles[0].hull_max > 0
    apply(spec, AcquisitionLine(kind="spell_source", source_kind="spellbook",
                                spell_ids=MU_SPELLS, name="Tome"), data)
    (src,) = spec.spell_sources
    assert (src.kind, src.caster_type, src.name) == ("spellbook", "arcane", "Tome")
    assert [e.spell_id for e in src.entries] == MU_SPELLS
    apply(spec, AcquisitionLine(kind="gem", value=50, count=3), data)
    apply(spec, AcquisitionLine(kind="gem", value=50, count=2), data)
    assert [(g.value, g.count) for g in spec.gems] == [(50, 5)]
    apply(spec, AcquisitionLine(kind="jewellery", value=400, count=2, damaged=True,
                                label="ring"), data)
    apply(spec, AcquisitionLine(kind="jewellery", count=3), data, rng=random.Random(1))
    assert len(spec.jewellery) == 5
    assert [j.value for j in spec.jewellery[:2]] == [400, 400]
    assert all(300 <= j.value <= 1800 and j.value % 100 == 0 for j in spec.jewellery[2:])
    assert spec.jewellery[0].damaged and spec.jewellery[0].label == "ring"
    apply(spec, AcquisitionLine(kind="possession", text="a bronze key", count=2), data)
    assert spec.other_possessions == ["a bronze key"] * 2


def test_bad_spell_source_is_acquisition_error(spec, data):
    with pytest.raises(AcquisitionError):
        apply(spec, AcquisitionLine(kind="spell_source", spell_ids=["nope"]), data)
    with pytest.raises(AcquisitionError):
        apply(spec, AcquisitionLine(kind="gem", value=0), data)
    with pytest.raises(AcquisitionError):
        apply(spec, AcquisitionLine(kind="catalog", catalog_id="nope"), data)


def test_apply_to_party_stash_rejects_companions_but_takes_possessions(data):
    stash = PartyStash()
    apply(stash, AcquisitionLine(kind="catalog", catalog_id="arrow", count=20), data)
    assert stash.items[0].count == 20
    assert stash.items[0].location.kind == "stashed"
    for line in (AcquisitionLine(kind="catalog", catalog_id="mule"),
                 AcquisitionLine(kind="catalog", catalog_id="cart")):
        with pytest.raises(AcquisitionError):
            apply(stash, line, data)
    apply(stash, AcquisitionLine(kind="possession", text="a key"), data)
    assert stash.other_possessions == ["a key"]


def test_validate_context_filters(data):
    creation = _ctx()
    award = dataclasses.replace(
        creation, allow_magic=True, allow_companions=False, modes=frozenset({"add"}),
        tabs=("shop", "enchant", "scribe", "treasure"))
    magic_line = AcquisitionLine(kind="catalog", catalog_id=MAGIC_NEEDS_INSTANCE)
    ench_line = AcquisitionLine(kind="enchanted", catalog_id="sword",
                                enchantment_id="sword_plus_1")
    arrow = AcquisitionLine(kind="catalog", catalog_id="arrow", count=20)
    validate(arrow, data, creation, "buy")
    validate(arrow, data, award, "add")
    validate(magic_line, data, award, "add")
    validate(ench_line, data, award, "add")
    with pytest.raises(AcquisitionError):
        validate(magic_line, data, creation, "buy")
    with pytest.raises(AcquisitionError):
        validate(ench_line, data, creation, "buy")
    with pytest.raises(AcquisitionError):
        validate(AcquisitionLine(kind="catalog", catalog_id="mule"), data, award, "add")
    validate(AcquisitionLine(kind="catalog", catalog_id="mule"), data, creation, "buy")
    with pytest.raises(AcquisitionError):
        validate(arrow, data, award, "buy")  # mode not offered
    with pytest.raises(AcquisitionError):
        validate(AcquisitionLine(kind="catalog", catalog_id="nope"), data, award, "add")
    bad = AcquisitionLine(kind="enchanted", catalog_id="arrow",
                          enchantment_id="sword_plus_1")
    with pytest.raises(AcquisitionError):
        validate(bad, data, award, "add")
    with pytest.raises(AcquisitionError):
        validate(AcquisitionLine(kind="enchanted", catalog_id="sword",
                                 enchantment_id="nope"), data, award, "add")


def test_validate_tab_gating_and_buy_limits(data):
    ctx = _ctx(allow_magic=True, modes=frozenset({"buy", "add"}), tabs=("shop",))
    with pytest.raises(AcquisitionError):
        validate(AcquisitionLine(kind="gem", value=10), data, ctx, "add")
    ctx = dataclasses.replace(ctx, tabs=("shop", "treasure"))
    validate(AcquisitionLine(kind="gem", value=10), data, ctx, "add")
    with pytest.raises(AcquisitionError):  # only catalog lines can be bought
        validate(AcquisitionLine(kind="gem", value=10), data, ctx, "buy")
    with pytest.raises(AcquisitionError):  # buy is one bundle
        validate(AcquisitionLine(kind="catalog", catalog_id="arrow", count=7),
                 data, ctx, "buy")
    validate(AcquisitionLine(kind="catalog", catalog_id="arrow", count=7),
             data, ctx, "add")


def test_validate_disabled_source_raises_disabled(data):
    cc = next(i for i in data.items.values()
              if i.source == "carcass_crawler_3" and not getattr(i, "magic", False))
    rs = RuleSet(content_sources=sources_except("carcass_crawler_3"))
    line = AcquisitionLine(kind="catalog", catalog_id=cc.id)
    validate(line, data, _ctx(ruleset=RuleSet(content_sources=ALL_SOURCES)), "buy")
    with pytest.raises(AcquisitionDisabled):
        validate(line, data, _ctx(ruleset=rs), "buy")
    assert issubclass(AcquisitionDisabled, AcquisitionError)


def test_validate_disabled_magic_source_and_enchantment(data):
    ench = next(e for e in data.enchantments.values()
                if e.source != "ose_core")
    base = next(b for b in data.items.values()
                if isinstance(b, (Weapon, Armor, Ammunition)) and is_compatible(b, ench))
    rs = RuleSet(content_sources=sources_except(ench.source))
    line = AcquisitionLine(kind="enchanted", catalog_id=base.id, enchantment_id=ench.id)
    ctx = _ctx(allow_magic=True, tabs=("enchant",), modes=frozenset({"add"}),
               ruleset=RuleSet(content_sources=ALL_SOURCES))
    validate(line, data, ctx, "add")
    with pytest.raises(AcquisitionDisabled):
        validate(line, data, dataclasses.replace(ctx, ruleset=rs), "add")


def test_buy_requires_one_bundle_and_charges_cost(spec, data):
    spec.coins = [CoinStack(denom="gp", count=10)]
    buy(spec, AcquisitionLine(kind="catalog", catalog_id="arrow", count=20), data, spec.ruleset)
    assert _gp(spec) == 5
    assert spec.items[0].count == 20
    with pytest.raises(AcquisitionError):
        buy(spec, AcquisitionLine(kind="catalog", catalog_id="arrow", count=7), data, spec.ruleset)
    assert _gp(spec) == 5


def test_buy_insufficient_funds_changes_nothing(spec, data):
    spec.coins = [CoinStack(denom="gp", count=2)]
    with pytest.raises(ValueError):
        buy(spec, AcquisitionLine(kind="catalog", catalog_id="arrow", count=20), data, spec.ruleset)
    assert spec.items == [] and _gp(spec) == 2


def test_price_cp(data):
    assert price_cp(AcquisitionLine(kind="catalog", catalog_id="arrow", count=20), data,
                    RuleSet()) == 500
    with pytest.raises(AcquisitionError, match="Only catalog items can be bought."):
        price_cp(AcquisitionLine(kind="gem", value=5), data, RuleSet())


def test_old_grant_shape_is_rejected():
    with pytest.raises(ValidationError):
        AcquisitionLine.model_validate(
            {"kind": "item", "catalog_id": "arrow", "quantity": 1, "bundles": True})


@pytest.mark.parametrize("field", ["identified", "damaged"])
@pytest.mark.parametrize("value", ["yes", "true", 1, 0])
def test_flags_must_be_real_booleans(field, value):
    # "identified" decides whether a player learns a true name: never coerce it
    with pytest.raises(ValidationError):
        AcquisitionLine.model_validate({"kind": "jewellery", field: value})
    with pytest.raises(ValidationError):
        AcquisitionLine.model_validate_json(json.dumps({"kind": "jewellery", field: value}))
    assert AcquisitionLine.model_validate({"kind": "jewellery", field: False}).model_dump()[field] is False


def test_enchanted_lines_honour_identified_and_appearance(spec, data):
    apply(spec, AcquisitionLine(kind="enchanted", catalog_id="sword",
                                enchantment_id="sword_plus_1", count=2,
                                identified=False, appearance="a notched blade"), data)
    apply(spec, AcquisitionLine(kind="enchanted", catalog_id="arrow",
                                enchantment_id="arrows_plus_1", count=20,
                                identified=False, appearance="a notched blade"), data)
    assert len(spec.items) == 3
    assert all(i.identified is False and i.appearance == "a notched blade"
               for i in spec.items)


def test_validate_refuses_a_spell_source_count_other_than_one(data):
    ctx = _ctx(tabs=("scribe",), modes=frozenset({"add"}))
    line = AcquisitionLine(kind="spell_source", source_kind="spellbook", spell_ids=MU_SPELLS)
    validate(line, data, ctx, "add")
    for count in (2, 5):
        with pytest.raises(AcquisitionError, match="one at a time"):
            validate(line.model_copy(update={"count": count}), data, ctx, "add")
