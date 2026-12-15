"""Hiring tables (DPB p134; two games, Phase 4a Task 5): an applicant is of
the dominant kindred on 4-in-6, else rolled on the d12 Adventurer Kindred
table, and their class is rolled on the d20 Adventurer Class by Kindred row. A
result the campaign, kindred or content bars is re-rolled. OSE has no tables
and keeps the uniform pick."""
import random
import shutil

import pytest
import yaml

from aose.data.games import Games, pinned_spec
from aose.data.loader import GameData
from aose.engine.retainers import random_class_and_race
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT
from tests.twin import FIXTURE_PACK


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


@pytest.fixture(scope="module")
def ose(games):
    return games.get("ose")


def _ruleset(data, game):
    spec = CharacterSpec(name="Wren", abilities={k: 10 for k in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
                         race_id="human", alignment="neutral",
                         classes=[ClassEntry(class_id="fighter", level=3, hp_rolls=[8, 5, 5])],
                         ruleset=RuleSet(game=game))
    return pinned_spec(spec, data).ruleset


def _all(data):
    return {c for c, cls in data.classes.items() if cls.race_locked is None}


def roll(data, *, class_id="random", race_id="random", candidates=None, rng, game="dolmenwood"):
    return random_class_and_race(
        class_id=class_id, race_id=race_id, candidates=_all(data) if candidates is None else candidates,
        ruleset=_ruleset(data, game), race_method="race_and_class", data=data, rng=rng)


def test_hiring_tables_load(dw):
    h = dw.hiring
    assert (h.page, h.dominant_chance, h.dominant_die, h.kindred_die, h.class_die) == ("DPB p134", 4, 6, 12, 20)
    assert {w.race: w.weight for w in h.kindred} == {
        "breggle": 3, "elf": 1, "grimalkin": 1, "human": 4, "mossling": 2, "woodgrue": 1}
    assert sum(w.weight for w in h.kindred) == 12
    assert all(sum(w.weight for w in row) == 20 for row in h.classes_by_kindred.values())
    assert {w.class_id: w.weight for w in h.classes_by_kindred["breggle"]} == {
        "bard": 1, "cleric": 1, "enchanter": 1, "fighter": 5, "friar": 1, "hunter": 2,
        "knight": 4, "magician": 3, "thief": 2}


def _write(pack, tables):
    (pack / "retainers.yaml").write_text(yaml.safe_dump(tables), encoding="utf-8")


def test_loader_rejects_bad_hiring_tables(tmp_path):
    pack = tmp_path / "pack"
    shutil.copytree(FIXTURE_PACK, pack)
    good = yaml.safe_load((pack / "retainers.yaml").read_text(encoding="utf-8"))
    assert GameData.load(pack).hiring.kindred_die == 2
    _write(pack, {**good, "kindred_die": 3})
    with pytest.raises(ValueError, match="sum"):
        GameData.load(pack)
    bad_class = {**good, "classes_by_kindred": {**good["classes_by_kindred"],
                 "fx_kin": [{"class_id": "fx_nobody", "weight": 4}]}}
    _write(pack, bad_class)
    with pytest.raises(ValueError, match="fx_nobody"):
        GameData.load(pack)
    _write(pack, {**good, "kindred": [{"race": "fx_ghost", "weight": 2}]})
    with pytest.raises(ValueError, match="fx_ghost"):
        GameData.load(pack)


def test_random_race_is_mostly_the_dominant_kindred(dw):
    races = [roll(dw, rng=random.Random(i))[1] for i in range(2000)]
    assert 0.74 <= races.count("human") / 2000 <= 0.82     # 4/6 + 2/6 × 4/12 ≈ 0.78
    assert {"breggle", "mossling"} <= set(races)


def test_random_hire_never_lands_on_a_barred_class(dw):     # Review Focus 4 (audit 4a-5.1)
    for i in range(500):
        cls, race = roll(dw, race_id="elf", candidates=_all(dw) - {"enchanter"}, rng=random.Random(i))
        assert race == "elf" and cls not in {"enchanter", "cleric", "friar", "knight"}
        cls, _ = roll(dw, race_id="breggle", candidates=_all(dw) - {"knight"}, rng=random.Random(i))
        assert cls != "knight"


def test_class_follows_the_kindred_row(dw):
    classes = [roll(dw, race_id="mossling", rng=random.Random(i))[0] for i in range(2000)]
    assert abs(classes.count("fighter") / 2000 - 0.30) <= 0.04
    assert "cleric" not in classes and "knight" not in classes


def test_a_fixed_class_re_rolls_the_kindred(dw):
    from aose.engine.sources import class_allowed_for_race
    rs = _ruleset(dw, "dolmenwood")
    open_to = {r for r in dw.races if class_allowed_for_race("cleric", dw.races[r], rs)}
    assert "elf" not in open_to                                   # fairy kindreds bar holy classes (DPB p37)
    races = [roll(dw, class_id="cleric", rng=random.Random(i)) for i in range(400)]
    assert all(cls == "cleric" and race in open_to for cls, race in races)
    assert [r for _, r in races].count("human") / 400 > 0.7        # still mostly the dominant kindred


def test_ose_has_no_hiring_tables(ose):
    assert ose.hiring is None
    races = {roll(ose, rng=random.Random(i), game="ose")[1] for i in range(300)}
    assert len(races) > 3                                       # the uniform pick


def test_wording_uses_terms(dw, ose):
    with pytest.raises(ValueError) as e:
        roll(dw, class_id="cleric", candidates=_all(dw) - {"cleric"}, rng=random.Random(1))
    assert str(e.value) == "No kindred may take that class."
    with pytest.raises(ValueError) as e:
        roll(ose, class_id="cleric", candidates=_all(ose) - {"cleric"}, rng=random.Random(1), game="ose")
    assert str(e.value) == "No race may take that class."
