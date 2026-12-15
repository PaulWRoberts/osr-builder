import random

import pytest
from aose.data.loader import GameData
from aose.engine import retainers
from aose.models import CharacterSpec
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))


def _pc():
    return CharacterSpec(
        name="Boss", abilities={"STR": 12, "INT": 10, "WIS": 10, "DEX": 10,
                                "CON": 10, "CHA": 13},
        race_id="human", classes=[{"class_id": "fighter", "level": 5}],
        alignment="neutral")


def test_grant_retainer_xp_halves_awards():
    ret = retainers.generate_retainer(
        name="X", class_ids=["fighter"], level=1, race_id="human",
        alignment="neutral", hiring_spec=_pc(), data=DATA, rng=random.Random(1))
    ret.spec.abilities["STR"] = 10                   # rolled: pin the prime requisite
    before = ret.spec.classes[0].xp
    retainers.grant_retainer_xp(ret, DATA, 1000)     # fighter prime-req mult 1.0
    assert ret.spec.classes[0].xp == before + 500    # -50% penalty


def _human(pc=None, seed=2):
    return retainers.generate_monster_retainer(
        name="Boy", monster_id="normal_human", alignment="neutral",
        hiring_spec=pc or _pc(), data=DATA, rng=random.Random(seed))


def test_normal_human_banks_halved_xp_unscaled():
    ret = _human()
    retainers.grant_retainer_xp(ret, DATA, 301)
    assert ret.spec.monster.xp == 150


def test_promote_makes_a_level_one_human_keeping_xp():
    ret = _human()
    ret.spec.monster.xp = 300
    retainers.promote_to_class(ret, "fighter", DATA, rng=random.Random(2))
    entry = ret.spec.classes[0]
    assert (entry.class_id, entry.level, entry.xp) == ("fighter", 1, 300)
    assert ret.spec.monster is None and ret.spec.race_id == "human"


def test_promotion_offers_only_classes_open_to_a_human():
    from aose.models import RuleSet
    split = _human()                                # race and class chosen apart
    ids = retainers.promotion_class_ids(split, _pc(), DATA)
    assert "fighter" in ids and "dwarf" not in ids
    pc = CharacterSpec(
        name="Boss", abilities=_pc().abilities, race_id="human",
        classes=[{"class_id": "fighter", "level": 5}], alignment="neutral",
        ruleset=RuleSet(demihumans="demihuman_classes"))
    by_class = _human(pc)                           # demihuman classes
    ids = retainers.promotion_class_ids(by_class, pc, DATA)
    assert "fighter" in ids and "dwarf" in retainers.retainer_class_ids(pc, DATA)
    assert "dwarf" not in ids                       # a normal human cannot become a dwarf
    with pytest.raises(ValueError):
        retainers.promote_to_class(by_class, "dwarf", DATA)


def test_only_a_monster_that_gains_a_class_can_be_promoted():
    ret = retainers.generate_retainer(
        name="X", class_ids=["fighter"], level=1, race_id="human",
        alignment="neutral", hiring_spec=_pc(), data=DATA, rng=random.Random(1))
    assert retainers.promotion_class_ids(ret, _pc(), DATA) == set()
    with pytest.raises(ValueError):
        retainers.promote_to_class(ret, "thief", DATA)


def test_promotion_needs_the_scores_for_the_class_and_never_raises_them():
    """A normal human may take only a class whose minimums its own (rolled)
    scores meet; the scores are never bumped to fit."""
    cls = next(c for c in DATA.classes.values()
               if c.ability_requirements and c.race_locked is None
               and c.id in retainers.retainer_class_ids(_pc(), DATA))
    ab, need = next(iter(cls.ability_requirements.items()))
    ret = _human()
    ret.spec.abilities[ab.value] = need - 1
    assert cls.id not in retainers.promotion_class_ids(ret, _pc(), DATA)
    with pytest.raises(ValueError, match="minimums"):
        retainers.promote_to_class(ret, cls.id, DATA)
    assert ret.spec.monster is not None and ret.spec.abilities[ab.value] == need - 1
    ret.spec.abilities.update({a.value: v for a, v in cls.ability_requirements.items()})
    assert cls.id in retainers.promotion_class_ids(ret, _pc(), DATA)
    before = dict(ret.spec.abilities)
    retainers.promote_to_class(ret, cls.id, DATA, rng=random.Random(3))
    assert ret.spec.classes[0].class_id == cls.id and ret.spec.abilities == before
