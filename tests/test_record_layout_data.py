"""Data behind The Record's weapon table and the Particulars sheet's abilities
(docs/ARCHITECTURE.md, "The Record's layout")."""
from __future__ import annotations

import pytest

from aose.data.games import pinned_spec
from aose.data.loader import GameData
from aose.engine.attacks import attack_profiles
from aose.models import CharacterSpec, ClassEntry, ItemInstance, RuleSet
from aose.paths import game_dir
from aose.sheet.view import build_sheet

ABIL = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10}


@pytest.fixture(scope="module")
def ose():
    return GameData.load(game_dir("ose"))


@pytest.fixture(scope="module")
def dolmenwood():
    return GameData.load(game_dir("dolmenwood"))


def test_each_attack_carries_its_weapons_qualities(ose):
    spec = CharacterSpec(
        name="T", abilities=ABIL, race_id="human", alignment="law",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        items=[ItemInstance(instance_id="sp", catalog_id="spear", equip="main_hand")])
    by_name = {a.name: a for a in attack_profiles(spec, ose)}
    assert by_name["Spear"].qualities == ["brace", "melee", "missile"]
    assert by_name["Unarmed"].qualities == []


def test_creation_notes_stay_off_the_sheet(dolmenwood):
    """Height and weight and the class advice are for building a character;
    the sheet lists only what the kindred does in play."""
    race = dolmenwood.races["breggle"]
    hidden = {f.name for f in race.features if not f.sheet}
    assert hidden == {"Height and Weight", "Choosing a Class"}
    spec = pinned_spec(CharacterSpec(
        name="T", abilities=ABIL, race_id="breggle", race_method="race_and_class",
        alignment="neutral", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        ruleset=RuleSet(game="dolmenwood")), dolmenwood)
    names = [f.name for f in build_sheet(spec, dolmenwood).race_features]
    assert names and not hidden & set(names)
    assert "Fur" in names


def test_only_creation_notes_are_hidden(ose, dolmenwood):
    allowed = {"Height and Weight", "Choosing a Class", "Starting Equipment"}
    for data in (ose, dolmenwood):
        for race in data.races.values():
            assert {f.name for f in race.features if not f.sheet} <= allowed, race.id
