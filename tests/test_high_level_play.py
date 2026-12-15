"""High-level play (PB p93): advancement past 14th level, up to 36th."""
import pytest

from aose.data.loader import GameData
from aose.engine import attack_bonus, high_level, hp, leveling, proficiency, saves
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import game_dir
from aose.sheet.view import build_sheet

DATA_DIR = game_dir("ose")
ABILITIES = {"STR": 12, "INT": 12, "WIS": 12, "DEX": 12, "CON": 12, "CHA": 12}
ON = RuleSet(high_level_play=True)

# PB p93 High-Level Advancement table.
BOOK = {
    "acrobat": (120000, 2), "assassin": (125000, 2), "barbarian": (130000, 3),
    "bard": (120000, 2), "cleric": (100000, 1), "druid": (150000, 1),
    "fighter": (120000, 2), "illusionist": (150000, 1), "knight": (130000, 2),
    "magic_user": (150000, 1), "paladin": (150000, 2), "ranger": (125000, 2),
    "thief": (120000, 2),
}

# PB p93 High-Level Attack Table, "hit AC 0" column → THAC0, by level band.
ATTACK = {
    "martial": [(range(1, 4), 19), (range(4, 7), 17), (range(7, 10), 14), (range(10, 13), 12),
                (range(13, 16), 10), (range(16, 19), 8), (range(19, 22), 6),
                (range(22, 25), 4), (range(25, 37), 2)],
    "semi_martial": [(range(1, 5), 19), (range(5, 9), 17), (range(9, 13), 14),
                     (range(13, 17), 12), (range(17, 21), 10), (range(21, 25), 8),
                     (range(25, 29), 6), (range(29, 33), 4), (range(33, 37), 2)],
    "non_martial": [(range(1, 6), 19), (range(6, 11), 17), (range(11, 16), 14),
                    (range(16, 21), 12), (range(21, 26), 10), (range(26, 31), 8),
                    (range(31, 36), 6), (range(36, 37), 4)],
}


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def _spec(class_id, level, ruleset=ON, race_id="human", xp=0, method="race_and_class"):
    return CharacterSpec(name="Hob", abilities=ABILITIES, race_id=race_id, alignment="law",
                         race_method=method,
                         classes=[ClassEntry(class_id=class_id, level=level,
                                             hp_rolls=[4] * min(level, 9), xp=xp)],
                         ruleset=ruleset)


def test_book_table_is_data(data):
    got = {cid: (c.high_level.xp_per_level, c.high_level.hp_per_level)
           for cid, c in data.classes.items() if c.high_level}
    assert got == BOOK


def test_derived_rule_matches_book_except_druid(data):
    """The derivation (last XP step, post-name HP) reproduces the table."""
    for cid, expected in BOOK.items():
        cls = data.classes[cid].model_copy(update={"high_level": None})
        derived = (high_level.xp_per_level(cls), high_level.hp_per_level(cls))
        assert (derived == expected) == (cid != "druid"), cid


def test_derived_values_for_unlisted_classes(data):
    expected = {"acolyte": (100000, 1), "arcane_bard": (120000, 2), "beast_master": (120000, 2),
                "chaos_knight": (150000, 2), "cultist": (110000, 1), "demon_hunter": (150000, 2),
                "kineticist": (120000, 2), "mage": (160000, 1)}
    for cid, pair in expected.items():
        cls = data.classes[cid]
        assert high_level.extends(cls)
        assert (high_level.xp_per_level(cls), high_level.hp_per_level(cls)) == pair


def test_only_fourteenth_level_classes_extend(data):
    for cls in data.classes.values():
        assert high_level.extends(cls) == (cls.max_level == 14 and cls.race_locked is None)
    assert not high_level.extends(data.classes["elf"])


@pytest.mark.parametrize("cid", sorted(BOOK))
def test_thac0_follows_the_attack_table(data, cid):
    cls = data.classes[cid]
    bands = ATTACK[proficiency.combat_category(cls)]
    for levels, thac0 in bands:
        for lvl in levels:
            assert high_level.level_row(cls, lvl).thac0 == thac0, (cid, lvl)


def test_synthesised_rows(data):
    fighter = data.classes["fighter"]
    top = fighter.progression[14]
    row = high_level.level_row(fighter, 17)
    assert row.xp_required == top.xp_required + 3 * 120000
    assert row.saves == top.saves
    assert high_level.level_row(fighter, 37) is None
    mu = data.classes["magic_user"]
    assert high_level.level_row(mu, 20).spell_slots == mu.progression[14].spell_slots
    assert high_level.level_row(data.classes["elf"], 11) is None


def test_cap_needs_the_rule(data):
    off = leveling.class_advancement(_spec("fighter", 14, RuleSet()), data, _spec("fighter", 14).classes[0])
    assert off.at_max
    spec = _spec("fighter", 14, xp=10**7)
    adv = leveling.class_advancement(spec, data, spec.classes[0])
    assert adv.next_level == 15 and adv.can_level
    assert adv.next_threshold == data.classes["fighter"].progression[14].xp_required + 120000
    spec36 = _spec("fighter", 36, xp=10**8)
    assert leveling.class_advancement(spec36, data, spec36.classes[0]).at_max


def test_level_up_past_fourteen(data):
    spec = _spec("fighter", 14, xp=10**7)
    leveling.level_up(spec, data, "fighter")
    assert spec.classes[0].level == 15


def test_demihuman_classes_stay_capped(data):
    spec = _spec("elf", 10, race_id="elf", xp=10**7, method="demihuman_class")
    assert leveling.class_advancement(spec, data, spec.classes[0]).at_max


def test_race_cap_holds_unless_lifted(data):
    race = data.races["dwarf"]
    cap = race.class_level_caps.get("fighter")
    assert cap is not None and cap < 14
    capped = _spec("fighter", cap, race_id="dwarf", xp=10**8)
    assert leveling.class_advancement(capped, data, capped.classes[0]).at_max
    lifted = _spec("fighter", 20, RuleSet(high_level_play=True, lift_demihuman_restrictions=True),
                   race_id="dwarf", xp=10**8)
    assert leveling.class_advancement(lifted, data, lifted.classes[0]).next_level == 21
    lifted_only = _spec("fighter", 14, RuleSet(lift_demihuman_restrictions=True),
                        race_id="dwarf", xp=10**8)
    assert leveling.class_advancement(lifted_only, data, lifted_only.classes[0]).at_max


def test_hit_points_past_fourteen(data):
    base = hp.max_hp(_spec("barbarian", 14), data)
    assert hp.max_hp(_spec("barbarian", 16), data) == base + 2 * 3
    base = hp.max_hp(_spec("mage", 14), data)
    assert hp.max_hp(_spec("mage", 20), data) == base + 6 * 1


def test_saves_and_thac0_on_the_sheet_engine(data):
    spec = _spec("cleric", 20)
    assert saves._base_saves(spec, data) == data.classes["cleric"].progression[14].saves
    assert attack_bonus.thac0(spec, data) == 10


def test_proficiency_slots_keep_growing(data):
    fighter = data.classes["fighter"]
    assert proficiency.proficiency_slots(fighter, 16) == proficiency.proficiency_slots(fighter, 15) + 1


def test_martial_attacks_per_round(data):
    fighter, cleric = data.classes["fighter"], data.classes["cleric"]
    assert [high_level.attacks_per_round(fighter, lvl) for lvl in (19, 20, 25, 30, 36)] == [1, 2, 3, 4, 4]
    assert high_level.attacks_per_round(cleric, 30) == 1
    assert build_sheet(_spec("fighter", 25), data).attacks_per_round == 3
    assert build_sheet(_spec("fighter", 9, RuleSet()), data).attacks_per_round == 1
