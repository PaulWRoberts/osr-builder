"""Fighter combat dominance (PB p54): an AD&D-tagged rule that only adds the
fighter's Combat Dominance ability (from 2nd level) while it is on."""

import pytest

from aose.data.loader import GameData
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.sheet.view import build_sheet
from aose.web.book import class_entry
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
RULE = "fighter_combat_dominance"


@pytest.fixture(scope="module")
def game_data():
    return GameData.load(DATA_DIR)


def _fighter(level: int, on: bool) -> CharacterSpec:
    return CharacterSpec(
        name="Bran",
        abilities={"STR": 13, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=level, hp_rolls=[8] * level)],
        alignment="neutral",
        ruleset=RuleSet(fighter_combat_dominance=on),
    )


def _names(sheet):
    return {f.name for f in sheet.class_features}


def test_rule_bound_in_catalogue(game_data):
    assert game_data.optional_rules.setting_names()[RULE] == "Fighter combat dominance"


def test_sheet_shows_ability_only_with_rule_from_2nd_level(game_data):
    assert "Combat Dominance" in _names(build_sheet(_fighter(2, True), game_data))
    assert "Combat Dominance" not in _names(build_sheet(_fighter(2, False), game_data))
    assert "Combat Dominance" not in _names(build_sheet(_fighter(1, True), game_data))


def test_wizard_book_entry_follows_ruleset(game_data):
    cls = game_data.classes["fighter"]
    names = lambda e: {f["name"] for f in e["features"]}
    assert "Combat Dominance" in names(class_entry(cls, RuleSet(fighter_combat_dominance=True)))
    assert "Combat Dominance" not in names(class_entry(cls, RuleSet()))
