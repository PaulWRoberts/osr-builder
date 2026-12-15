"""Advanced Hit Dice (PB p13, DG p118): an optional higher Hit Die per class,
used for every HP roll while the rule is on."""

import pytest

from aose.data.loader import GameData
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
ABILITIES = {"STR": 15, "INT": 13, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
ADV = RuleSet(advanced_hit_dice=True)

# Verified against the 2026 Player's Book and the Demonic Grimoire.
EXPECTED = {
    "acrobat": "1d6", "assassin": "1d6", "thief": "1d6", "gnome": "1d6",
    "cleric": "1d8", "druid": "1d8", "drow": "1d8", "duergar": "1d8",
    "elf": "1d8", "half_elf": "1d8", "half_orc": "1d8",
    "barbarian": "1d10", "fighter": "1d10", "knight": "1d10", "paladin": "1d10",
    "ranger": "1d10", "dwarf": "1d10",
    "cultist": "1d6", "chaos_knight": "1d10", "demon_hunter": "1d10",
}


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def _capture(monkeypatch, module):
    dice: list[str] = []

    def fake(hit_die, rng=None, **_):
        dice.append(hit_die)
        return 1
    monkeypatch.setattr(f"{module}.roll_hp", fake)
    return dice


def test_advanced_dice_table(data):
    got = {cid: c.advanced_hit_die for cid, c in data.classes.items() if c.advanced_hit_die}
    assert got == EXPECTED


def test_rolled_hit_die(data):
    fighter, bard = data.classes["fighter"], data.classes["bard"]
    assert fighter.rolled_hit_die(RuleSet()) == "1d8"
    assert fighter.rolled_hit_die(ADV) == "1d10"
    assert bard.rolled_hit_die(RuleSet()) == bard.rolled_hit_die(ADV) == "1d6"


def test_dg_text_feature_removed(data):
    assert not any(f.id == "advanced_hit_dice" for c in data.classes.values() for f in c.features)


def _fighter(ruleset):
    return CharacterSpec(name="Hob", abilities=ABILITIES, race_id="human", alignment="law",
                         classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8], xp=2500)],
                         ruleset=ruleset)


def test_level_up_rolls_advanced_die(data, monkeypatch):
    from aose.engine.leveling import roll_pending_hp
    from aose.sheet.view import build_sheet
    dice = _capture(monkeypatch, "aose.engine.leveling")
    roll_pending_hp(_fighter(ADV), data, "fighter")
    roll_pending_hp(_fighter(RuleSet()), data, "fighter")
    assert dice == ["1d10", "1d8"]
    modal = build_sheet(_fighter(ADV), data).level_up_modals[0]
    assert modal.hit_die == "1d10"


def test_retainer_hire_and_promote_use_rule(data, monkeypatch):
    from aose.engine.retainers import (
        generate_monster_retainer, generate_retainer, promote_to_class)
    dice = _capture(monkeypatch, "aose.engine.retainers")
    hired = generate_retainer(name="Hal", class_ids=["fighter"], level=1, race_id="human",
                              alignment="law", hiring_spec=_fighter(ADV), data=data)
    assert dice == ["1d10"]
    human = generate_monster_retainer(name="Joe", monster_id="normal_human",
                                      alignment="law", hiring_spec=_fighter(ADV), data=data)
    dice.clear()
    promote_to_class(human, "cleric", data)
    assert dice == ["1d8"]
    assert hired.spec.ruleset.advanced_hit_dice


def test_wizard_hp_plan_mixes_dice(data):
    from aose.web.wizard import _hp_plan
    draft = {"ruleset": ADV.model_dump(), "race_id": "elf", "race_method": "race_and_class",
             "class_ids": ["fighter", "magic_user"], "abilities": ABILITIES}
    hit_dice, _, _ = _hp_plan(draft, data)
    assert hit_dice == ["1d10", "1d4"]


def test_wizard_rule_toggle_clears_hp():
    from aose.web.wizard import _apply_rule_changes
    draft = {"ruleset": {}, "abilities": ABILITIES, "class_id": "fighter",
             "hp_roll": 7, "hp_sets": [[[7]]]}
    _apply_rule_changes(draft, RuleSet(), ADV)
    assert "hp_roll" not in draft and "hp_sets" not in draft


def test_book_shows_both_dice(data):
    from aose.web.book import class_entry

    def hd(cid):
        return next(s["value"] for s in class_entry(data.classes[cid])["stats"]
                    if s["label"] == "Hit Dice")
    assert hd("fighter") == "1d8 (Advanced 1d10)"
    assert hd("bard") == "1d6"
