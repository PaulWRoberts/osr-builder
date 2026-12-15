"""The Dolmenwood fighter, hunter, knight and thief, imported from the
Dolmenwood Player's Book (book pp64-75; plan 2a Task 11). Spot values are
checked against the book; sheet values come through ``build_sheet``.

Save keys are the profile's save keys (``death``…``spells``); the labels (Doom,
Ray, Hold, Blast, Spell) come from the profile.

Gear: the tests use the pack's own weapons and armour (2a Task 9). Until those
land, any missing one is borrowed from OSE under its Dolmenwood id and size
(DW p118), so the allowance checks run either way."""
import copy

import pytest

from aose.data.games import Games, pinned_spec
from aose.engine.equip import equip
from aose.engine.features import kindred_bar
from aose.engine.proficiency import (
    allowed_armor_ids, allowed_weapon_ids, equipment_profiles, shields_allowed)
from aose.engine.skills import expertise_earned, spend_point
from aose.models import CharacterSpec, ClassEntry, ItemInstance, RuleSet
from aose.paths import DATA_ROOT
from aose.sheet.view import build_sheet

# Dolmenwood id -> (OSE stand-in, DW size or None for armour); DW p118-119.
_GEAR = {
    "dagger": ("dagger", "small"),
    "lance": ("lance", "large"),
    "longbow": ("long_bow", "large"),
    "shortbow": ("short_bow", "medium"),
    "longsword": ("sword", "medium"),
    "leather_armour": ("leather_armor", None),
    "chainmail": ("chain_mail", None),
}
ABILITIES = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10}


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


@pytest.fixture(scope="module")
def dw_gear(games, dw):
    """The pack, with any of ``_GEAR`` it lacks borrowed from OSE."""
    data = copy.copy(dw)
    items = dict(dw.items)
    ose = games.get("ose").items
    for dw_id, (ose_id, size) in _GEAR.items():
        if dw_id not in items:
            update = {"id": dw_id} | ({"size": size} if size else {})
            items[dw_id] = ose[ose_id].model_copy(update=update)
    data.items = items
    return data


def _spec(data, class_id, level=1, *, items=(), rules=None, **kw):
    base = dict(
        name="T", abilities=dict(ABILITIES), race_id="human", alignment="neutral",
        classes=[ClassEntry(class_id=class_id, level=level,
                            hp_rolls=([8] + [5] * 9)[:min(level, 10)])],
        ruleset=RuleSet(game="dolmenwood", **(rules or {})),
        items=[ItemInstance(instance_id=f"i_{cid}", catalog_id=cid, equip=slot)
               for cid, slot in items],
    )
    base.update(kw)
    return pinned_spec(CharacterSpec(**base), data)


def _attack(sheet, weapon_id):
    return next(p for p in sheet.attacks if p.weapon_id == weapon_id).to_hit_ascending


# --- the pack ---------------------------------------------------------------

def test_four_classes_load(dw):
    assert {"fighter", "hunter", "knight", "thief"} <= set(dw.classes)
    for cls in (dw.classes[c] for c in ("fighter", "hunter", "knight", "thief")):
        assert (cls.max_level, cls.name_level, cls.source) == (15, 10, "dpb")
        assert sorted(cls.progression) == list(range(1, 16))


def test_fighter(dw):
    f = dw.classes["fighter"]
    assert (f.hit_die, f.max_level, f.name_level, f.hp_after_name_level) == ("1d8", 15, 10, 2)
    assert (f.progression[2].xp_required, f.progression[15].xp_required) == (2000, 980000)
    assert (19 - f.progression[1].thac0, 19 - f.progression[15].thac0) == (1, 10)
    assert f.progression[1].saves == {"death": 12, "wands": 13, "paralysis": 14, "breath": 15, "spells": 16}
    assert f.progression[15].saves == {"death": 3, "wands": 4, "paralysis": 5, "breath": 6, "spells": 7}
    talents = f.feature_choices[0]
    assert talents.pick_by_level == {2: 1, 6: 2, 10: 3, 14: 4} and talents.requires_rule is None
    assert len(talents.options) == 8
    assert {o.id for o in talents.options if o.repeatable} == {"slayer", "weapon_specialist"}


def test_hunter_skills_and_expertise(dw):
    h = dw.classes["hunter"]
    assert h.skills.targets[1] == {"alertness": 6, "stalking": 6, "survival": 5, "tracking": 5}
    assert set(h.skills.targets[15].values()) == {2}
    assert (h.skills.expertise.start, h.skills.expertise.per_level,
            h.skills.expertise.requires_rule) == (2, 1, "skill_expertise")
    assert h.progression[2].xp_required == 2250
    assert h.progression[15].xp_required == 1070000
    assert (h.prime_requisites, h.armor_allowed, h.shields_allowed) == (
        ["CON", "DEX"], ["Light armour"], True)


def test_knight(dw):
    k = dw.classes["knight"]
    assert k.missile_weapons is False
    assert k.progression[1].saves == {"death": 12, "wands": 13, "paralysis": 12, "breath": 15, "spells": 15}
    assert k.progression[15].saves == {"death": 3, "wands": 4, "paralysis": 3, "breath": 6, "spells": 6}
    assert (k.weapons_allowed, k.armor_allowed) == (["Melee weapons"], ["Medium armour", "Heavy armour"])


def test_thief(dw):
    t = dw.classes["thief"]
    assert (t.hit_die, t.hp_after_name_level, t.shields_allowed) == ("1d4", 1, False)
    assert t.skills.targets[1]["climb_wall"] == 4 and t.skills.targets[1]["pick_lock"] == 5
    assert t.skills.targets[14] == {"climb_wall": 2, "decipher_document": 3, "disarm_mechanism": 2,
                                    "legerdemain": 3, "listen": 2, "pick_lock": 2, "search": 2,
                                    "stealth": 2}
    assert (t.skills.expertise.start, t.skills.expertise.per_level,
            t.skills.expertise.requires_rule) == (4, 2, "skill_expertise")
    assert (19 - t.progression[1].thac0, 19 - t.progression[15].thac0) == (0, 7)
    assert t.progression[1].saves == {"death": 13, "wands": 14, "paralysis": 13, "breath": 15, "spells": 15}
    assert t.weapons_allowed == ["Small weapons", "Medium weapons"]


# --- the sheet --------------------------------------------------------------

def test_fighter_level_1_and_15_attack_and_hp(dw):
    one = build_sheet(_spec(dw, "fighter", 1), dw)
    assert (one.attack_bonus, one.max_hp) == (1, 8)
    assert [s.label for s in one.saves] == ["Doom", "Ray", "Hold", "Blast", "Spell"]
    assert [s.modified for s in one.saves] == [12, 13, 14, 15, 16]
    top = build_sheet(_spec(dw, "fighter", 15), dw)
    # rolls 8 + 9 x 5 to Level 10 (CON 10), then +2 a Level for 11-15, no CON
    assert (top.attack_bonus, top.max_hp) == (10, 8 + 9 * 5 + 5 * 2)
    assert [s.modified for s in top.saves] == [3, 4, 5, 6, 7]


def test_weapon_specialist_gives_plus_one_plus_one(dw_gear):
    sword = [("longsword", "main_hand")]
    base = build_sheet(_spec(dw_gear, "fighter", 2, items=sword), dw_gear)
    spec = _spec(dw_gear, "fighter", 2, items=sword,
                 feature_choices={"combat_talents": ["weapon_specialist"]},
                 choice_params={"weapon_specialist": "longsword"},
                 weapon_specialisations=["longsword"])
    row = next(p for p in build_sheet(spec, dw_gear).attacks if p.weapon_id == "longsword")
    plain = next(p for p in base.attacks if p.weapon_id == "longsword")
    assert row.specialised and not plain.specialised
    assert row.to_hit_ascending == plain.to_hit_ascending + 1 == 2
    assert (row.damage, plain.damage) == ("1d8+1", "1d8")


def test_thief_skills_by_table_and_by_expertise(dw):
    by_table = build_sheet(_spec(dw, "thief", 1), dw)
    targets = {r.id: r.target for r in by_table.skills}
    assert (targets["climb_wall"], targets["pick_lock"], targets["stealth"]) == (4, 5, 5)
    assert (targets["listen"], targets["search"], targets["survival"]) == (6, 6, 6)

    spec = _spec(dw, "thief", 1, rules={"skill_expertise": True})
    assert spec.ruleset.skill_expertise
    fresh = {r.id: r.target for r in build_sheet(spec, dw).skills}
    assert fresh["climb_wall"] == 6 and fresh["pick_lock"] == 6      # every skill starts at 6
    for sid in ("climb_wall", "climb_wall", "pick_lock", "stealth"):
        spend_point(spec, dw, "thief", sid)
    with pytest.raises(ValueError):
        spend_point(spec, dw, "thief", "search")                    # 4 points at Level 1
    spent = {r.id: r.target for r in build_sheet(spec, dw).skills}
    assert (spent["climb_wall"], spent["pick_lock"], spent["stealth"], spent["search"]) == (4, 5, 5, 6)
    block = dw.classes["thief"].skills
    assert [expertise_earned(block, lvl, 6) for lvl in (1, 2, 3)] == [4, 6, 8]
    assert [expertise_earned(dw.classes["hunter"].skills, lvl, 6) for lvl in (1, 2, 3)] == [2, 3, 4]


def test_hunter_missile_bonus_is_in_the_headline(dw_gear):
    spec = _spec(dw_gear, "hunter", 1, items=[("shortbow", "main_hand")])
    bow = _attack(build_sheet(spec, dw_gear), "shortbow")
    sword = _attack(build_sheet(_spec(dw_gear, "hunter", 1, items=[("longsword", "main_hand")]),
                                dw_gear), "longsword")
    assert (bow, sword) == (2, 1)                   # DEX 10, STR 10, Attack +1
    sheet = build_sheet(spec, dw_gear)
    assert sheet.attack_bonus == 1
    notes = {line.note for line in sheet.attack_lines if line.conditional}
    assert notes == {"vs trophy creatures"}         # missile +1 is per weapon, not a line
    assert any("trophy creatures' special attacks" in s.vs for s in sheet.situational_saves)
    assert {r.id: r.target for r in sheet.skills}["survival"] == 5


def test_knight_situational_grants(dw):
    one = build_sheet(_spec(dw, "knight", 1), dw)
    assert one.attack_bonus == 1
    assert {(l.note, l.bonus) for l in one.attack_lines if l.conditional} == {("while mounted", 1)}
    vs = " ".join(s.vs for s in one.situational_saves if s.bonus == 2)
    assert "fairy magic" in vs and "fear" in vs
    assert [s.modified for s in one.saves] == [12, 13, 12, 15, 15]
    five = build_sheet(_spec(dw, "knight", 5), dw)
    assert five.attack_bonus == 3
    assert {(l.note, l.bonus) for l in five.attack_lines if l.conditional} == {
        ("while mounted", 1), ("vs large creatures", 2)}


# --- allowances (Task 8's size and bulk words) ------------------------------

def _try_equip(data, class_id, item_id):
    spec = _spec(data, class_id, 1, items=[(item_id, None)])
    profiles = equipment_profiles(spec, data)
    try:
        equip(spec, f"i_{item_id}", data=data,
              allowed_weapons=allowed_weapon_ids(profiles, data, spec.ruleset,
                                                 bar=kindred_bar(spec, data)),
              allowed_armor=allowed_armor_ids(profiles, data),
              allow_shields=shields_allowed(profiles))
    except ValueError:
        return False
    return True


@pytest.mark.parametrize("class_id,item_id,ok", [
    ("thief", "dagger", True), ("thief", "longsword", True), ("thief", "lance", False),
    ("thief", "longbow", False), ("thief", "leather_armour", True), ("thief", "chainmail", False),
    ("hunter", "leather_armour", True), ("hunter", "chainmail", False), ("hunter", "longbow", True),
    ("knight", "chainmail", True), ("knight", "leather_armour", False),
    ("knight", "longbow", False), ("knight", "lance", True),
    ("fighter", "lance", True), ("fighter", "chainmail", True),
])
def test_allowances(dw_gear, class_id, item_id, ok):
    assert _try_equip(dw_gear, class_id, item_id) is ok
