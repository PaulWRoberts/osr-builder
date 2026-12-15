import random
from aose.data.loader import GameData
from aose.engine import retainers
from aose.models import CharacterSpec, RuleSet
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))


def _pc(level=5, cha=13):
    return CharacterSpec(
        name="Boss", abilities={"STR": 12, "INT": 10, "WIS": 10, "DEX": 10,
                                "CON": 10, "CHA": cha},
        race_id="human", classes=[{"class_id": "fighter", "level": level}],
        alignment="neutral")


def test_generate_fighter_retainer():
    pc = _pc(level=3, cha=13)
    ret = retainers.generate_retainer(
        name="Sten", class_ids=["fighter"], level=2, race_id="human",
        alignment="neutral", hiring_spec=pc, data=DATA, rng=random.Random(1))
    assert ret.spec.classes[0].class_id == "fighter"
    assert ret.spec.classes[0].level == 2
    assert len(ret.spec.classes[0].hp_rolls) == 2     # one per level
    assert all(3 <= v <= 18 for v in ret.spec.abilities.values())   # 3d6 each
    assert ret.spec.items or ret.spec.containers       # quick-equipment kit applied
    assert ret.loyalty == 8                            # human CHA13 base 8
    assert ret.spec.ruleset == pc.ruleset             # inherited snapshot
    # Leadership (+1) is a human racial ability: only with that rule.
    pc.ruleset = RuleSet(lift_demihuman_restrictions=True, human_racial_abilities=True)
    led = retainers.generate_retainer(
        name="Sten", class_ids=["fighter"], level=2, race_id="human",
        alignment="neutral", hiring_spec=pc, data=DATA, rng=random.Random(1))
    assert led.loyalty == 9


def test_generate_meets_class_requirements():
    pc = _pc()
    # a class with an ability requirement raises that score to the minimum
    cls = next(c for c in DATA.classes.values() if c.ability_requirements)
    req_ab, req_val = next(iter(cls.ability_requirements.items()))
    ret = retainers.generate_retainer(
        name="Req", class_ids=[cls.id], level=1, race_id="human",
        alignment="neutral", hiring_spec=pc, data=DATA, rng=random.Random(2))
    assert ret.spec.abilities[req_ab.value] >= req_val


def test_normal_human_retainer_is_a_monster():
    """RB p97: a normal human is a monster with no class — HD ½ (1d4 hp),
    always a human, with no racial modifiers."""
    pc = _pc()
    ret = retainers.generate_monster_retainer(
        name="Boy", monster_id="normal_human", alignment="neutral",
        hiring_spec=pc, data=DATA, rng=random.Random(3))
    assert ret.spec.classes == [] and ret.spec.monster.monster_id == "normal_human"
    assert 1 <= ret.spec.monster.hp_roll <= 4 and ret.spec.monster.xp == 0
    assert ret.spec.race_id == "human"
    assert all(3 <= v <= 18 for v in ret.spec.abilities.values())   # rolled, no minimums


def _human_pc(ruleset):
    return CharacterSpec(
        name="PC",
        abilities={"STR": 12, "INT": 12, "WIS": 10, "DEX": 12, "CON": 10, "CHA": 12},
        race_id="human",
        classes=[{"class_id": "fighter", "level": 3}],
        alignment="neutral",
        ruleset=ruleset,
    )


def test_human_benefits_applied_in_advanced():
    rs = RuleSet(demihumans="race_and_class", human_racial_abilities=True)
    base = retainers.generate_retainer(
        name="H", class_ids=["fighter"], level=1, race_id="human",
        alignment="neutral", hiring_spec=_human_pc(rs), data=DATA,
        rng=random.Random(1))
    rs2 = RuleSet(demihumans="race_and_class", human_racial_abilities=False)
    plain = retainers.generate_retainer(
        name="H", class_ids=["fighter"], level=1, race_id="human",
        alignment="neutral", hiring_spec=_human_pc(rs2), data=DATA,
        rng=random.Random(1))
    human = DATA.races["human"]
    if human.optional_ability_modifiers:
        assert base.spec.abilities != plain.spec.abilities


def test_human_benefits_ignored_in_basic(monkeypatch):
    monkeypatch.setattr(retainers, "roll_abilities", lambda rng: {a: 10 for a in retainers._ABILITIES})
    rs = RuleSet(demihumans="demihuman_classes", human_racial_abilities=True)
    ret = retainers.generate_retainer(
        name="H", class_ids=["fighter"], level=1, race_id="human",
        alignment="neutral", hiring_spec=_human_pc(rs), data=DATA,
        rng=random.Random(1))
    # Basic mode applies no racial modifiers at all: the rolled scores stand.
    assert ret.spec.abilities["CHA"] == 10


def test_retainer_is_single_class_even_with_multiclassing():
    rs = RuleSet(multiclassing=True, demihumans="race_and_class")
    ret = retainers.generate_retainer(
        name="H", class_ids=["fighter"], level=1, race_id="human",
        alignment="neutral", hiring_spec=_human_pc(rs), data=DATA)
    assert len(ret.spec.classes) == 1


def _arrays(monkeypatch, *arrays):
    """Make roll_abilities hand out these arrays in turn (STR..CHA lists)."""
    it = iter(arrays)
    names = retainers._ABILITIES
    calls = []

    def fake(rng):
        calls.append(1)
        return dict(zip(names, next(it)))
    monkeypatch.setattr(retainers, "roll_abilities", fake)
    return calls


def test_an_array_missing_the_class_minimums_is_rolled_again(monkeypatch):
    """The whole array is thrown away and rolled again until it qualifies:
    the kept scores are a rolled array, never one bumped up to a minimum."""
    cls = next(c for c in DATA.classes.values()
               if c.ability_requirements and c.race_locked is None)
    ab, need = next(iter(cls.ability_requirements.items()))
    low = [9] * 6
    low[retainers._ABILITIES.index(ab.value)] = need - 1
    good = [18, 17, 16, 15, 14, 13]
    calls = _arrays(monkeypatch, low, low, good)
    rs = RuleSet(demihumans="demihuman_classes")
    ret = retainers.generate_retainer(
        name="R", class_ids=[cls.id], level=1, race_id="human", alignment=retainers.random_alignment(cls.id, DATA, random.Random(0)),
        hiring_spec=_human_pc(rs), data=DATA, rng=random.Random(4))
    assert len(calls) == 3
    assert ret.spec.abilities == dict(zip(retainers._ABILITIES, good))


def test_race_minimums_are_checked_on_the_rolled_array(monkeypatch):
    """Race and class: the race's minimums apply to the rolled scores, then
    its modifiers, then the class's minimums (as the wizard checks them)."""
    race = next(r for r in DATA.races.values() if r.ability_requirements)
    ab, need = next(iter(race.ability_requirements.items()))
    low = [12] * 6
    low[retainers._ABILITIES.index(ab.value)] = need - 1
    good = [12] * 6
    calls = _arrays(monkeypatch, low, good)
    rs = RuleSet(demihumans="race_and_class")
    scores = retainers.qualifying_abilities(["fighter"], race.id, ruleset=rs,
                                            race_method="race_and_class", data=DATA,
                                            rng=random.Random(0))
    assert len(calls) == 2
    from aose.engine.ability_mods import apply_racial_modifiers
    assert scores == apply_racial_modifiers(dict(zip(retainers._ABILITIES, good)), race)


def test_retainer_hit_points_add_con():
    """Each level's hit die is rolled; the sheet adds the CON modifier."""
    from aose.engine import hp
    ret = retainers.generate_retainer(
        name="Sten", class_ids=["fighter"], level=3, race_id="human",
        alignment="neutral", hiring_spec=_pc(level=3), data=DATA, rng=random.Random(9))
    rolls = ret.spec.classes[0].hp_rolls
    assert len(rolls) == 3 and all(1 <= r <= 8 for r in rolls)
    ret.spec.abilities["CON"] = 16                          # +2
    assert hp.max_hp(ret.spec, DATA) == sum(r + 2 for r in rolls)


def test_normal_human_rolls_abilities_and_d4_plus_con():
    seen = set()
    for seed in range(40):
        ret = retainers.generate_monster_retainer(
            name="Boy", monster_id="normal_human", alignment="neutral",
            hiring_spec=_pc(), data=DATA, rng=random.Random(seed))
        assert 1 <= ret.spec.monster.hp_roll <= 4
        seen.add(tuple(ret.spec.abilities.values()))
        from aose.engine import hp
        from aose.engine.ability_mods import ability_modifier
        assert hp.max_hp(ret.spec, DATA) == max(
            1, ret.spec.monster.hp_roll + ability_modifier(ret.spec.abilities["CON"]))
    assert len(seen) > 30                                   # really rolled


def test_random_demihuman_class_is_its_own_race():
    rs = RuleSet(demihumans="demihuman_classes")
    pc = _human_pc(rs)
    picks = set()
    for seed in range(60):
        cid, rid = retainers.random_class_and_race(
            class_id=retainers.RANDOM, race_id=None,
            candidates=retainers.retainer_class_ids(pc, DATA), ruleset=rs,
            race_method="demihuman_class", data=DATA, rng=random.Random(seed))
        cls = DATA.classes[cid]
        assert rid == (cls.race_locked or DATA.default_race_id)
        picks.add(cid)
    assert any(DATA.classes[c].race_locked for c in picks)  # demihuman classes come up
    assert any(not DATA.classes[c].race_locked for c in picks)


def test_random_race_and_class_is_an_allowed_pair():
    from aose.engine.sources import class_allowed_for_race
    rs = RuleSet(demihumans="race_and_class")
    pc = _human_pc(rs)
    pc.race_method = "race_and_class"
    races = set()
    for seed in range(60):
        cid, rid = retainers.random_class_and_race(
            class_id=retainers.RANDOM, race_id=retainers.RANDOM,
            candidates=retainers.retainer_class_ids(pc, DATA), ruleset=rs,
            race_method="race_and_class", data=DATA, rng=random.Random(seed))
        assert DATA.classes[cid].race_locked is None
        assert class_allowed_for_race(cid, DATA.races[rid], rs)
        races.add(rid)
    assert len(races) > 2
    # a fixed race keeps it; a fixed class picks a race that may take it
    cid, rid = retainers.random_class_and_race(
        class_id="fighter", race_id=retainers.RANDOM,
        candidates={"fighter"}, ruleset=rs, race_method="race_and_class",
        data=DATA, rng=random.Random(1))
    assert cid == "fighter" and class_allowed_for_race("fighter", DATA.races[rid], rs)


def test_a_hired_npc_keeps_no_strongholds_or_specialists():
    """An offered NPC is a full character on the referee's sheet; once hired it
    is a retainer, and those belong to player characters only."""
    from aose.models.specialist import HiredSpecialist
    from aose.models.stronghold import Stronghold
    npc = retainers.build_retainer_spec(
        name="Sten", class_id="fighter", level=1, race_id="human",
        alignment="neutral", ruleset=RuleSet(), race_method=None, data=DATA,
        rng=random.Random(1))
    npc.strongholds = [Stronghold(instance_id="s1", name="Keep")]
    npc.specialists = [HiredSpecialist(instance_id="h1", specialist_id="sage")]
    ret = retainers.hire(npc, _pc(), DATA)
    assert ret.spec.strongholds == [] and ret.spec.specialists == []
    assert npc.strongholds and npc.specialists        # the original is untouched
