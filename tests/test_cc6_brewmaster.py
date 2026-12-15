"""Carcass Crawler 6 Dwarf Brewmaster (CC6 pp4–5): a dwarf demihuman class.
Pins the stat block, the CON/STR XP-bonus tiers, the weapon/armour lists, and
the situational Drunken Fighting / Ingested Poison Resistance grants."""

import pytest

from aose.data.loader import GameData
from aose.engine import sources
from aose.engine.attacks import attack_modifiers_detail
from aose.engine.features import all_modifiers, is_race_as_class
from aose.engine.leveling import prime_req_bonus_pct
from aose.engine.proficiency import allowed_armor_ids, allowed_weapon_ids
from aose.engine.saves import saving_throws, saving_throws_detail, situational_save_bonuses
from aose.models import CharacterSpec, RuleSet
from aose.models.character import ClassEntry
from aose.paths import game_dir

DATA_DIR = game_dir("ose")


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def _spec(level: int = 1) -> CharacterSpec:
    return CharacterSpec(
        name="Brew",
        abilities={"STR": 13, "INT": 10, "WIS": 10, "DEX": 10, "CON": 14, "CHA": 9},
        race_id="dwarf",
        classes=[ClassEntry(class_id="dwarf_brewmaster", level=level, hp_rolls=[5] * level)],
        alignment="neutral",
        ruleset=RuleSet(demihumans="demihuman_classes",
                        content_sources=["carcass_crawler_6"]),
    )


def test_stat_block(data):
    c = data.classes["dwarf_brewmaster"]
    assert c.source == "carcass_crawler_6"
    assert c.race_locked == "dwarf"
    assert c.ability_requirements == {"CON": 9}
    assert c.hit_die == "1d8" and c.max_level == 10
    assert (c.name_level, c.hp_after_name_level) == (9, 3)
    assert sorted(c.progression) == list(range(1, 11))
    assert c.progression[10].xp_required == 400000
    assert c.progression[10].thac0 == 12
    assert c.progression[7].saves == {"death": 4, "wands": 5, "paralysis": 6,
                                      "breath": 7, "spells": 8}
    assert c.spell_lists == []


def test_weapons_and_armour(data):
    c = data.classes["dwarf_brewmaster"]
    assert allowed_weapon_ids([c], data, RuleSet()).listed == {
        "battle_axe", "dagger", "hand_axe", "mace", "short_sword", "war_hammer"}
    assert allowed_armor_ids([c], data) == {"leather_armor", "chain_mail"}
    assert c.shields_allowed


def test_xp_bonus_tiers(data):
    c = data.classes["dwarf_brewmaster"]
    assert prime_req_bonus_pct(c, {"STR": 9, "CON": 12}) == 0
    assert prime_req_bonus_pct(c, {"STR": 13, "CON": 9}) == 5
    assert prime_req_bonus_pct(c, {"STR": 9, "CON": 13}) == 5
    assert prime_req_bonus_pct(c, {"STR": 16, "CON": 15}) == 5
    assert prime_req_bonus_pct(c, {"STR": 16, "CON": 16}) == 10


def test_offered_only_as_demihuman_class_with_issue_6(data):
    c = data.classes["dwarf_brewmaster"]
    on = RuleSet(demihumans="demihuman_classes", content_sources=["carcass_crawler_6"])
    assert sources.class_available(c, on)
    assert not sources.class_available(c, RuleSet(demihumans="demihuman_classes"))
    assert not sources.class_available(
        c, RuleSet(demihumans="race_and_class", content_sources=["carcass_crawler_6"]))


def test_drunken_fighting_is_situational(data):
    spec = _spec(level=4)
    assert is_race_as_class(spec, data)
    # Penalties never reach the headline numbers…
    assert saving_throws(spec, data)["death"] == 6
    # …but surface as "while drunk" breakdown lines.
    atk = {l.note: l.bonus for l in attack_modifiers_detail(spec, data).lines if l.conditional}
    assert atk.get("while drunk") == -1
    death = saving_throws_detail(spec, data)["death"]
    assert any(l.conditional and l.bonus == -1 and l.note == "while drunk"
               for l in death.lines)


@pytest.mark.parametrize("level,bonus", [(1, 1), (3, 1), (4, 2), (7, 2), (8, 3), (10, 3)])
def test_drunken_damage_scales(data, level, bonus):
    dmg = [m for m in all_modifiers(_spec(level), data)
           if m.target == "damage" and m.condition == "drunk"]
    assert [m.value for m in dmg] == [bonus]


def test_ingested_poison_resistance(data):
    notes = situational_save_bonuses(_spec(), data)
    assert any(n.bonus == 2 and "ingested poisons" in n.things for n in notes)
