"""Cult engine: who may worship, the spell swap, marks of servitude and the
demon lord weapon doctrine (DG p15)."""

import pytest

from aose.data.loader import GameData
from aose.engine import cults, spells
from aose.engine.proficiency import allowed_weapon_ids, equipment_profiles
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
DG = "ose_demonic_grimoire"


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def rules(**over):
    base = dict(content_sources=[DG, "carcass_crawler_4", "carcass_crawler_6", "carcass_crawler_3"],
                cults_demonic_grimoire=True, cults_carcass_crawler_4=True,
                cults_carcass_crawler_6=True)
    base.update(over)
    return RuleSet(**base)


def spec(class_id="cleric", level=2, alignment="chaos", cult="avaraz", ruleset=None, classes=None):
    return CharacterSpec(
        name="Vel", race_id="human", alignment=alignment,
        abilities={s: 12 for s in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
        classes=classes or [ClassEntry(class_id=class_id, level=level, hp_rolls=[4] * level)],
        ruleset=ruleset or rules(), cult=cult)


def known_ids(s, data, idx=0):
    entry = s.classes[idx]
    cls = data.classes[entry.class_id]
    return {sp.id for sp in spells.known_spells(entry, cls, data, s.ruleset,
                                                cult=cults.active_cult(s, data))}


def test_known_spells_swap_for_avaraz(data):
    s = spec(level=2)
    ids = known_ids(s, data)
    assert "avaraz_frozen_heart" in ids
    assert "purify_food_and_water" not in ids
    assert "cleric_cure_light_wounds" in ids
    assert not known_ids(spec(level=1), data)          # a 1st-level cleric casts nothing


def test_known_spells_unchanged_without_cult(data):
    ids = known_ids(spec(cult=None), data)
    assert "purify_food_and_water" in ids
    assert not any(data.spells[i].cult for i in ids)


def test_assign_slot_accepts_cult_spell_and_rejects_replaced(data):
    s = spec(level=2)
    entry, cls, cult = s.classes[0], data.classes["cleric"], cults.active_cult(s, data)
    new = spells.assign_slot(entry, cls, data, 1, "avaraz_frozen_heart", ruleset=s.ruleset, cult=cult)
    assert new.slots[-1].spell_id == "avaraz_frozen_heart"
    with pytest.raises(spells.SpellError):
        spells.assign_slot(entry, cls, data, 1, "purify_food_and_water", ruleset=s.ruleset, cult=cult)


def test_active_cult_none_when_rule_off_but_kept(data):
    s = spec(ruleset=rules(cults_demonic_grimoire=False))
    assert cults.active_cult(s, data) is None
    assert s.cult == "avaraz"


def test_cults_come_with_their_rule_not_the_books_content(data):
    # Cults are bundled with the book's cult rule (like CC5 cantrips): the
    # content switch neither brings nor hides them.
    assert cults.active_cult(spec(ruleset=rules(content_sources=[])), data).id == "avaraz"
    ids = {c.id for c in cults.available_cults(RuleSet(cults_carcass_crawler_4=True), data)}
    assert ids and all(data.cults[i].source == "carcass_crawler_4" for i in ids)
    assert not cults.available_cults(RuleSet(content_sources=[DG]), data)


def test_active_cult_none_for_wrong_alignment(data):
    assert cults.active_cult(spec(alignment="law"), data) is None


def test_active_cult_none_for_acolyte(data):
    assert cults.active_cult(spec(class_id="acolyte"), data) is None
    assert not cults.is_clerical_caster(data.classes["acolyte"])
    assert cults.is_clerical_caster(data.classes["paladin"])


def test_cult_alignment_block(data):
    klath, austerus, moumb = (data.cults[c] for c in ("klath_karnath", "austerus", "moumb"))
    reason = cults.cult_alignment_block(klath, [data.classes["paladin"]])
    assert reason and "Lawful" in reason
    assert cults.cult_alignment_block(austerus, [data.classes["cultist"]])
    assert cults.cult_alignment_block(moumb, [data.classes["cleric"]]) is None


def test_available_cults_follow_rules(data):
    ids = {c.id for c in cults.available_cults(rules(cults_carcass_crawler_6=False), data)}
    assert "avaraz" in ids and "moumb" in ids and "barg" not in ids


def test_marks_earned_by_spell_level(data):
    s = spec(level=4)          # cleric 4: 1st and 2nd level spells
    marks = cults.marks_earned(s, data, data.cults["avaraz"])
    assert marks == [(1, "Chill skin."), (2, "Exhaled breath is no longer visible in the cold.")]
    assert cults.marks_earned(spec(level=1), data, data.cults["avaraz"]) == []


def test_doctrine_cleric_avaraz_allows_spear_not_mace(data):
    s = spec()
    allowed = allowed_weapon_ids(equipment_profiles(s, data), data, s.ruleset).listed
    assert "spear" in allowed and "mace" not in allowed
    plain = spec(cult=None)
    allowed = allowed_weapon_ids(equipment_profiles(plain, data), data, plain.ruleset).listed
    assert "mace" in allowed and "spear" not in allowed


def test_doctrine_only_touches_flagged_class(data):
    knight = spec(class_id="chaos_knight", level=9)
    assert allowed_weapon_ids(equipment_profiles(knight, data), data, knight.ruleset).listed == "all"
    cultist = spec(class_id="cultist")
    assert equipment_profiles(cultist, data)[0].weapons_allowed == data.classes["cultist"].weapons_allowed


def test_cult_spells_not_offered_generally(data):
    from aose.sheet.view import spell_source_add_options
    opts = spell_source_add_options(data, rules())
    offered = {s.id for s in opts.divine_spells} | {s.id for s in opts.arcane_spells}
    assert not any(data.spells[i].cult for i in offered if i in data.spells)
