"""Increasing back-stab damage (PB p44, p66, p84; DG p120): an AD&D-tagged rule
that only adds copy to the back-stab / assassination abilities while it is on."""

import pytest
from pydantic import ValidationError

from aose.data.loader import GameData
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.models.character_class import ClassFeature
from aose.sheet.view import build_sheet
from aose.web.book import class_entry
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
RULE = "increasing_backstab_damage"


@pytest.fixture(scope="module")
def game_data():
    return GameData.load(DATA_DIR)


def _feature(sheet, name):
    return next(f for f in sheet.class_features if f.name == name)


def _thief(on: bool) -> CharacterSpec:
    return CharacterSpec(
        name="Nim",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 13, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="thief", level=1, hp_rolls=[4])],
        alignment="neutral",
        ruleset=RuleSet(increasing_backstab_damage=on),
    )


def test_rule_bound_in_catalogue(game_data):
    assert game_data.optional_rules.setting_names()[RULE] == "Increasing back-stab damage"


@pytest.mark.parametrize("class_id,feature_id,phrase", [
    ("thief", "back_stab", "quadruple damage at 11th level"),
    ("assassin", "assassination", "Assassination attacks inflict triple damage"),
    ("half_orc", "back_stab", "triple damage at 6th level and above"),
    ("cultist", "back_stab", "quadruple damage at 11th level"),
    ("changeling", "back_stab", "triple damage at 6th level and above"),
])
def test_copy_only_while_rule_on(game_data, class_id, feature_id, phrase):
    feat = next(f for f in game_data.classes[class_id].features if f.id == feature_id)
    assert phrase not in feat.text
    assert phrase in feat.text_under(lambda r: r == RULE)
    assert feat.text_under(lambda r: False) == feat.text


def test_sheet_shows_copy_when_on(game_data):
    on = _feature(build_sheet(_thief(True), game_data), "Back-stab").text
    off = _feature(build_sheet(_thief(False), game_data), "Back-stab").text
    assert "Increasing damage" in on and "quadruple" in on
    assert "Increasing damage" not in off and off.startswith("When attacking")


def test_wizard_book_entry_follows_ruleset(game_data):
    cls = game_data.classes["thief"]
    text = lambda e: next(f["text"] for f in e["features"] if f["name"] == "Back-stab")
    assert "quadruple" in text(class_entry(cls, RuleSet(increasing_backstab_damage=True)))
    assert "quadruple" not in text(class_entry(cls, RuleSet()))
    assert "quadruple" not in text(class_entry(cls))


def test_assassination_uses_2026_wording(game_data):
    """PB p44: assassination doubles damage (the base the optional rule
    multiplies further) and is its own ability, not a skill bullet."""
    feats = {f.id: f for f in game_data.classes["assassin"].features}
    assert "doubles any damage dealt" in feats["assassination"].text
    assert "normal damage" not in feats["assassination"].text
    assert "Assassination" not in feats["assassin_skills"].text.split("###")[0]


def test_rule_text_must_name_a_rule():
    with pytest.raises(ValidationError):
        ClassFeature(id="x", name="X", text="t", rule_text={"no_such_rule": "y"})
    with pytest.raises(ValidationError):
        ClassFeature(id="x", name="X", text="t", rule_text={"encumbrance": "y"})
