from aose.data.loader import GameData
from aose.engine import retainers
from aose.models import CharacterSpec, RuleSet
from aose.sheet.view import _retainer_race_options
from tests.content_helpers import ALL_SOURCES, sources_except
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))


def _pc(cls, level):
    return CharacterSpec(
        name="PC", abilities={"STR": 12, "INT": 12, "WIS": 10, "DEX": 12,
                              "CON": 10, "CHA": 10},
        race_id="human", classes=[{"class_id": cls, "level": level}],
        alignment="neutral")


def test_fighter_unrestricted():
    assert retainers.allowed_retainer_classes(_pc("fighter", 1), DATA) == "any"


def test_assassin_tiers():
    assert retainers.allowed_retainer_classes(_pc("assassin", 2), DATA) == set()
    assert retainers.allowed_retainer_classes(_pc("assassin", 5), DATA) == {"assassin"}
    assert retainers.allowed_retainer_classes(_pc("assassin", 9), DATA) == {"assassin", "thief"}
    assert retainers.allowed_retainer_classes(_pc("assassin", 12), DATA) == "any"


def _pc_rs(cls, level, ruleset):
    return CharacterSpec(
        name="PC", abilities={"STR": 12, "INT": 12, "WIS": 10, "DEX": 12,
                              "CON": 10, "CHA": 10},
        race_id="human", classes=[{"class_id": cls, "level": level}],
        alignment="neutral", ruleset=ruleset)


def test_normal_human_is_a_hireable_monster_not_a_class():
    pc = _pc_rs("fighter", 1, RuleSet())
    assert "normal_human" not in retainers.retainer_class_ids(pc, DATA)
    assert "normal_human" not in DATA.classes
    assert retainers.retainer_monster_ids(DATA) == {"normal_human"}


def test_class_ids_exclude_disabled_content():
    pc = _pc_rs("fighter", 1, RuleSet(content_sources=sources_except("carcass_crawler_1")))
    assert "acolyte" not in retainers.retainer_class_ids(pc, DATA)


def test_class_ids_exclude_race_as_class_in_advanced():
    pc = _pc_rs("fighter", 1, RuleSet(demihumans="race_and_class"))
    ids = retainers.retainer_class_ids(pc, DATA)
    assert "elf" not in ids
    assert "fighter" in ids


def test_class_ids_include_race_as_class_in_basic():
    pc = _pc_rs("fighter", 1, RuleSet(demihumans="demihuman_classes"))
    assert "elf" in retainers.retainer_class_ids(pc, DATA)


def test_class_ids_intersect_allowed_retainer_classes():
    # An assassin L5 PC may only hire assassins (per allowed_retainer_classes);
    # a normal human (a monster) stays hireable regardless.
    pc = _pc_rs("assassin", 5, RuleSet())
    ids = retainers.retainer_class_ids(pc, DATA)
    assert ids == {"assassin"}


def test_race_options_empty_in_basic():
    pc = _pc_rs("fighter", 1, RuleSet(demihumans="demihuman_classes"))
    assert _retainer_race_options(pc, DATA) == []


def test_race_options_filtered_by_content():
    pc = _pc_rs("fighter", 1, RuleSet(content_sources=ALL_SOURCES))
    ids = {r["id"] for r in _retainer_race_options(pc, DATA)}
    assert "human" in ids and "dragonborn" in ids
    pc2 = _pc_rs("fighter", 1, RuleSet(content_sources=sources_except("carcass_crawler_3")))
    ids2 = {r["id"] for r in _retainer_race_options(pc2, DATA)}
    assert "dragonborn" not in ids2
    assert "human" in ids2 and "dwarf" in ids2
