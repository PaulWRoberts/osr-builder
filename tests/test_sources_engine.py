
from aose.engine.sources import (
    class_spell_list_enabled,
    content_available,
    source_enabled,
    source_content_categories,
    class_available,
    race_available,
    class_allowed_for_race,
    class_level_cap,
)
from aose.data.loader import GameData
from aose.models import RuleSet
from tests.content_helpers import ALL_SOURCES, sources_except
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
DATA = GameData.load(DATA_DIR)


def _cls(cid):
    return DATA.classes[cid]


def _race(rid):
    return DATA.races[rid]


def test_core_is_always_enabled():
    assert source_enabled(_cls("fighter"), RuleSet()) is True
    assert source_enabled(_cls("fighter"), RuleSet(core_content="bx")) is True


def test_books_are_opt_in():
    book = next(c for c in DATA.classes.values() if c.source == "carcass_crawler_3")
    assert source_enabled(book, RuleSet()) is False
    assert source_enabled(book, RuleSet(content_sources=["carcass_crawler_3"])) is True


def test_one_switch_covers_every_kind_of_content():
    on = RuleSet(content_sources=["carcass_crawler_3"])
    off = RuleSet()
    barrel = next(i for i in DATA.items.values() if i.source == "carcass_crawler_3")
    for obj in (_cls("dragonborn"), _race("dragonborn"), barrel):
        assert content_available(obj, on) is True
        assert content_available(obj, off) is False


def test_bx_core_content_keeps_only_bx_objects():
    bx = RuleSet(core_content="bx")
    assert content_available(_cls("fighter"), bx) is True
    assert content_available(_cls("elf"), bx) is True
    assert content_available(_cls("druid"), bx) is False
    assert content_available(_race("human"), bx) is True
    assert content_available(_race("elf"), bx) is False   # B/X elves are a class
    assert content_available(DATA.items["sword"], bx) is True
    assert content_available(DATA.items["war_dog"], bx) is False   # PB p254: no dogs
    assert content_available(DATA.items["potion_healing"], bx) is True
    assert content_available(DATA.items["bag_of_transformation"], bx) is False
    assert content_available(DATA.enchantments["sword_flaming"], bx) is True
    assert content_available(DATA.enchantments["sword_vorpal"], bx) is False
    assert content_available(_cls("druid"), RuleSet()) is True


def test_bx_does_not_narrow_books():
    rs = RuleSet(core_content="bx", content_sources=["carcass_crawler_1"])
    assert content_available(_cls("acolyte"), rs) is True


def test_reprint_is_available_through_either_source():
    chalk = DATA.items["chalk"]   # CC3, reprinted in the Demonic Grimoire
    assert content_available(chalk, RuleSet(content_sources=["ose_demonic_grimoire"])) is True
    assert content_available(chalk, RuleSet(content_sources=["carcass_crawler_3"])) is True
    assert content_available(chalk, RuleSet()) is False


def test_class_spell_lists_ignore_bx_narrowing():
    # A book's class may cast from a core list that is not B/X.
    rs = RuleSet(core_content="bx")
    assert content_available(DATA.spell_lists["druid"], rs) is False
    assert class_spell_list_enabled(DATA.spell_lists["druid"], rs) is True


def test_source_content_categories_matches_data():
    data = GameData.load(DATA_DIR)
    cats = source_content_categories(data)
    assert cats["ose_core"] == ["classes", "equipment", "magic_items"]
    assert cats["carcass_crawler_1"] == ["classes"]
    assert cats["carcass_crawler_3"] == ["classes", "equipment"]


def test_class_available_hides_race_as_class_in_advanced():
    rs = RuleSet(demihumans="race_and_class")
    assert class_available(_cls("fighter"), rs) is True
    assert class_available(_cls("elf"), rs) is False  # race-locked, hidden


def test_class_available_shows_race_as_class_in_basic():
    rs = RuleSet(demihumans="demihuman_classes")
    assert class_available(_cls("elf"), rs) is True


def test_class_available_respects_content_sources():
    rs = RuleSet(content_sources=sources_except("carcass_crawler_1"))
    assert class_available(_cls("acolyte"), rs) is False
    assert class_available(_cls("acolyte"), RuleSet(content_sources=ALL_SOURCES)) is True
    assert class_available(_cls("fighter"), rs) is True


def test_class_allowed_for_race_enforces_allowed_classes():
    rs = RuleSet()
    assert class_allowed_for_race("fighter", _race("dwarf"), rs) is True
    assert class_allowed_for_race("magic_user", _race("dwarf"), rs) is False


def test_class_allowed_for_race_lifted():
    rs = RuleSet(lift_demihuman_restrictions=True)
    assert class_allowed_for_race("magic_user", _race("dwarf"), rs) is True


def test_class_level_cap_lookup_and_lift():
    rs = RuleSet()
    assert class_level_cap(_race("dwarf"), "fighter", rs) == 10
    assert class_level_cap(_race("human"), "fighter", rs) is None
    assert class_level_cap(_race("dwarf"), "fighter",
                           RuleSet(lift_demihuman_restrictions=True)) is None


def test_race_available_respects_content_sources():
    rs = RuleSet(content_sources=sources_except("carcass_crawler_3"))
    assert race_available(_race("dragonborn"), rs) is False
    assert race_available(_race("dragonborn"), RuleSet(content_sources=ALL_SOURCES)) is True
    assert race_available(_race("human"), rs) is True
