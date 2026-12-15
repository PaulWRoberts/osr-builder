"""Normal Human (RB p97): a monster stat block, not a class. A retainer can be
one; on gaining XP it selects a class and becomes a level-1 human of it."""
import random

import pytest

from aose.data.loader import GameData
from aose.engine import hp, monster_stats, retainers, saves
from aose.engine.attack_bonus import thac0
from aose.models import CharacterSpec, MonsterEntry
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))
ABILITIES = {a: 10 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")}


def _nh_spec(hp_roll=2):
    return CharacterSpec(name="Linkboy", abilities=ABILITIES, race_id="human",
                         monster=MonsterEntry(monster_id="normal_human", hp_roll=hp_roll),
                         alignment="neutral")


def test_stat_block_matches_the_book():
    nh = DATA.monsters["normal_human"]
    assert (nh.ac, nh.hd, nh.hp, nh.morale, nh.xp, nh.race_id) == (9, "½", 2, 6, 5, "human")
    assert nh.retainer and nh.gains_class_on_xp
    assert [a.name for a in nh.abilities] == ["Gaining XP", "Hit points"]
    assert "normal_human" not in DATA.classes


def test_fights_and_saves_as_nh_from_the_monster_tables():
    spec = _nh_spec()
    assert thac0(spec, DATA) == monster_stats.attack_for_hd("NH", DATA).thac0 == 20
    assert saves.saving_throws(spec, DATA) == monster_stats.saves_for_hd("NH", DATA) == {
        "death": 14, "wands": 15, "paralysis": 16, "breath": 17, "spells": 18}


def test_hit_points_are_the_half_hd_roll_plus_con():
    """A hired normal human rolls 1d4 hit points and adds its CON modifier
    (its stat block's ``hp_con_bonus``), never dropping below 1."""
    assert monster_stats.monster_hit_dice("½") == "1d4"
    assert monster_stats.monster_hit_dice("3+1") == "3d8+1"
    spec = _nh_spec(hp_roll=3)
    spec.abilities["CON"] = 18
    assert hp.max_hp(spec, DATA) == 6
    spec.abilities["CON"] = 3
    assert hp.max_hp(spec, DATA) == 1
    spec.abilities["CON"] = 10
    assert hp.max_hp(spec, DATA) == 3


def test_a_hired_normal_humans_dex_still_moves_its_ac():
    """OSE: a hired normal human is a level-0 retainer with ability scores
    (PB p116 "effectively of level 0"), so DEX adjusts its AC 9 [10] as a
    character's, unlike DPB p134's townsfolk (its ``ac_dex_bonus``)."""
    from aose.engine.armor_class import armor_class
    spec = _nh_spec()
    assert armor_class(spec, DATA) == (9, 10)
    spec.abilities["DEX"] = 16
    assert armor_class(spec, DATA) == (7, 12)
    spec.abilities["DEX"] = 5
    assert armor_class(spec, DATA) == (11, 8)


def test_sheet_shows_the_stat_block_abilities_and_no_race_features():
    from aose.sheet.view import build_sheet
    sheet = build_sheet(_nh_spec(), DATA)
    assert sheet.thac0 == 20
    assert [f.name for f in sheet.class_features] == ["Gaining XP", "Hit points"]
    assert sheet.race_features == []


def test_a_character_has_classes_or_is_a_monster():
    with pytest.raises(ValueError):
        CharacterSpec(name="X", abilities=ABILITIES, race_id="human", alignment="neutral")
    with pytest.raises(ValueError):
        CharacterSpec(name="X", abilities=ABILITIES, race_id="human", alignment="neutral",
                      classes=[{"class_id": "fighter", "level": 1}],
                      monster=MonsterEntry(monster_id="normal_human", hp_roll=1))


def test_hire_form_offers_it_only_under_human():
    from aose.sheet.view import build_sheet
    pc = CharacterSpec(name="Boss", abilities=ABILITIES, race_id="human",
                       classes=[{"class_id": "fighter", "level": 2}], alignment="neutral")
    sheet = build_sheet(pc, DATA)
    opts = {o["id"]: o for o in sheet.retainer_class_options}
    assert opts["normal_human"]["monster"] and not opts["fighter"]["monster"]
    by_race = {r["id"]: r["allowed"] for r in sheet.retainer_race_options}
    assert "normal_human" in by_race["human"]
    assert "normal_human" not in by_race["dwarf"]


def test_retainer_card_promotes_into_human_classes():
    from aose.sheet.view import build_sheet
    pc = CharacterSpec(name="Boss", abilities=ABILITIES, race_id="human",
                       classes=[{"class_id": "fighter", "level": 2}], alignment="neutral")
    pc.retainers.append(retainers.generate_monster_retainer(
        name="Pell", monster_id="normal_human", alignment="law", hiring_spec=pc,
        data=DATA, rng=random.Random(1)))
    card = build_sheet(pc, DATA).companions.retainers[0]
    assert card.monster and card.descriptor == "Normal Human" and card.thac0 == 20
    names = {o["id"] for o in card.promote_options}
    assert "fighter" in names and "dwarf" not in names
