
import pytest

from aose.engine.materials import (available_materials, default_material, dominant,
                                   fits, nature, price_factor)
from aose.models import RuleSet
from aose.paths import game_dir

CC5 = ["carcass_crawler_5"]


@pytest.fixture(scope="module")
def game_data():
    from aose.data.loader import GameData
    return GameData.load(game_dir("ose"))


def test_silver_fits_only_dagger_and_arrow_by_default(game_data):
    r = RuleSet()
    silver = game_data.materials["silver"]
    assert fits(game_data.items["dagger"], silver, r)
    assert fits(game_data.items["arrow"], silver, r)
    assert not fits(game_data.items["sword"], silver, r)


def test_silver_fits_sword_with_enhanced(game_data):
    assert fits(game_data.items["sword"], game_data.materials["silver"],
                RuleSet(enhanced_materials=True, content_sources=CC5))


def test_silver_extension_needs_the_book(game_data):
    silver = game_data.materials["silver"]
    r = RuleSet(enhanced_materials=True)
    assert not fits(game_data.items["sword"], silver, r)
    assert not fits(game_data.items["crossbow_bolt"], silver, r)
    assert fits(game_data.items["dagger"], silver, r)
    assert fits(game_data.items["arrow"], silver, r)


def test_stone_never_fits_armour(game_data):
    assert not fits(game_data.items["chain_mail"], game_data.materials["stone"],
                    RuleSet(weaker_materials=True, content_sources=CC5))


def test_weaker_excludes_unaffected(game_data):
    r = RuleSet(weaker_materials=True, content_sources=CC5)
    for item_id in ("leather_armor", "shield", "short_bow", "club", "crossbow", "sling", "staff"):
        assert not any(m.rule == "weaker_materials"
                       for m in available_materials(game_data.items[item_id], r, game_data))


def test_weaker_offers_bone_bronze_stone_for_sword(game_data):
    r = RuleSet(weaker_materials=True, content_sources=CC5)
    ids = [m.id for m in available_materials(game_data.items["sword"], r, game_data)]
    assert ids == ["bone", "bronze", "stone"]
    ids = [m.id for m in available_materials(game_data.items["chain_mail"], r, game_data)]
    assert ids == ["bone", "bronze"]


def test_enhanced_allows_shield_and_bolts_not_leather(game_data):
    r = RuleSet(enhanced_materials=True, content_sources=CC5)
    shield = [m.id for m in available_materials(game_data.items["shield"], r, game_data)]
    assert shield == ["adamantine", "mithral"]
    bolt = [m.id for m in available_materials(game_data.items["crossbow_bolt"], r, game_data)]
    assert bolt == ["adamantine", "mithral", "silver"]
    assert available_materials(game_data.items["leather_armor"], r, game_data) == []


def test_enhanced_needs_the_source(game_data):
    r = RuleSet(enhanced_materials=True)
    assert [m.id for m in available_materials(game_data.items["sword"], r, game_data)] == []
    assert [m.id for m in available_materials(game_data.items["dagger"], r, game_data)] == ["silver"]


def test_disabled_rule_offers_nothing_but_core_silver(game_data):
    assert [m.id for m in available_materials(game_data.items["dagger"], RuleSet(), game_data)] == ["silver"]



def test_nature(game_data):
    assert nature(game_data.items["sword"]) == "weapon"
    assert nature(game_data.items["chain_mail"]) == "armor"
    assert nature(game_data.items["shield"]) == "shield"
    assert nature(game_data.items["arrow"]) == "ammunition"
    assert nature(game_data.items["torch"]) is None


def test_default_material_follows_dominant(game_data):
    r = RuleSet(weaker_materials=True, dominant_material="bronze", content_sources=CC5)
    assert dominant(r, game_data) == "bronze"
    assert default_material(game_data.items["sword"], r, game_data) == "bronze"
    assert default_material(game_data.items["staff"], r, game_data) is None
    assert default_material(game_data.items["sword"], RuleSet(), game_data) is None
    assert dominant(RuleSet(dominant_material="bone"), game_data) == "steel"


def test_dominant_needs_the_book(game_data):
    r = RuleSet(weaker_materials=True, dominant_material="bronze")
    assert dominant(r, game_data) == "steel"
    assert default_material(game_data.items["sword"], r, game_data) is None
    assert price_factor(None, r, game_data) == 1
    assert [m.id for m in available_materials(game_data.items["sword"], r, game_data)] == []


def test_price_factor_bronze_dominant(game_data):
    r = RuleSet(weaker_materials=True, dominant_material="bronze", content_sources=CC5)
    assert price_factor(None, r, game_data) == 5
    assert price_factor("bronze", r, game_data) == 1
    assert price_factor("adamantine", r, game_data) == 500


def test_price_factor_exact_fractions(game_data):
    from fractions import Fraction
    r = RuleSet()
    assert price_factor("bronze", r, game_data) == Fraction(3, 4)
    assert price_factor("silver", r, game_data) == 10
    assert price_factor("mithral", r, game_data) == 50


def test_ammo_unit_names_and_prices(game_data):
    assert game_data.items["arrow"].unit_name == "Arrow"
    assert game_data.items["crossbow_bolt"].unit_name == "Crossbow Bolt"
    assert game_data.items["sling_stone"].unit_name == "Sling Stone"
    assert game_data.materials["silver"].price.unit_prices == {"arrow": 5, "crossbow_bolt": 6.6}


def test_price_table_complete(game_data):
    for row in ("bone", "stone", "bronze", "steel"):
        assert set(game_data.material_price_table[row]) == {"bone", "stone", "bronze", "steel"}


def _write_materials(tmp_path, game_data, ammo_effect):
    import yaml
    src = (game_dir("ose") / "materials.yaml").read_text(encoding="utf-8")
    raw = yaml.safe_load(src)
    mat = next(m for m in raw["materials"] if m["id"] == "adamantine")
    mat["effects"]["ammunition"] = ammo_effect
    (tmp_path / "materials.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")


@pytest.mark.parametrize("effect", [{"halve_damage": True}])
def test_loader_rejects_ammunition_damage_effects(tmp_path, game_data, effect):
    """Halving is a weapon's condition; an ammunition damage_adjust is allowed
    since Ruling A64 (Dolmenwood's cold iron arrows, -1 damage)."""
    from aose.data.loader import _load_materials
    _write_materials(tmp_path, game_data, effect)
    with pytest.raises(ValueError, match="ammunition effect cannot set halve_damage"):
        _load_materials(tmp_path, game_data.items)


def test_loader_accepts_plain_ammunition_effects(tmp_path, game_data):
    from aose.data.loader import _load_materials
    _write_materials(tmp_path, game_data, {"attack_adjust": 1})
    materials, _ = _load_materials(tmp_path, game_data.items)
    assert materials["adamantine"].effects["ammunition"].attack_adjust == 1
