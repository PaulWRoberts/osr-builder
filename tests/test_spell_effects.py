"""Spell dice and active effects (aose/engine/effects.py): a spell's rolls at
its caster level, durations parsed from the spell text, spells, conditions and
custom effects changing the sheet's numbers until they run out, and the routes
that put them on, take them off and let time pass."""
import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.loader import GameData
from aose.engine import death, effects, hp
from aose.engine.armor_class import armor_class
from aose.engine.attacks import attack_profiles
from aose.engine.magic import effective_abilities
from aose.engine.saves import saving_throws
from aose.models import Ability, ActiveEffect, CharacterSpec, ClassEntry, Modifier, SpellRoll
from aose.models.character import SpellSlot
from aose.paths import game_dir
from aose.sheet.view import build_sheet
from aose.web.app import create_app

SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}


@pytest.fixture(scope="module")
def ose():
    return GameData.load(game_dir("ose"))


@pytest.fixture(scope="module")
def dolmenwood():
    return GameData.load(game_dir("dolmenwood"))


def mage(level=5, spells=("magic_user_fire_ball",)) -> CharacterSpec:
    slots = [SpellSlot(level=3, spell_id=s) for s in spells]
    return CharacterSpec(
        name="Mage",
        abilities={"STR": 10, "INT": 16, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="magic_user", level=level, hp_rolls=[3] * level,
                            spellbook=list(spells), slots=slots)],
        alignment="neutral",
    )


def fighter() -> CharacterSpec:
    return CharacterSpec(
        name="Fighter",
        abilities={"STR": 13, "INT": 10, "WIS": 10, "DEX": 10, "CON": 12, "CHA": 9},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=3, hp_rolls=[8, 5, 5])],
        alignment="law",
    )


# ── durations and dice ──────────────────────────────────────────────────────

@pytest.mark.parametrize("text, level, expr", [
    ("6 turns", 5, "6 turns"),
    ("1 round per level", 5, "5 rounds"),
    ("1 Round per 2 Levels", 5, "2 rounds"),
    ("1d6 turns +1 per level", 4, "1d6+4 turns"),
    ("4 turns +4 per level", 2, "12 turns"),
    ("1d4+1 rounds", 9, "1d4+1 rounds"),
    ("Concentration (up to 6 rounds)", 1, "up to 6 rounds"),
    ("12 hours + 1 hour per level", 3, "15 hours"),
    ("1 turn", 1, "1 turn"),
])
def test_parse_duration(text, level, expr):
    assert effects.parse_duration(text).expr(level) == expr


@pytest.mark.parametrize("text", ["instant", "Permanent", "Concentration", "Special",
                                  "One or more days (see below)", "See below"])
def test_untimed_durations_last_until_removed(text):
    assert effects.parse_duration(text) is None


def test_duration_rolls_into_rounds():
    d = effects.parse_duration("1d6 turns +1 per level")
    rounds = d.roll(3, random.Random(1))
    assert rounds % 60 == 0 and 4 * 60 <= rounds <= 9 * 60


def test_every_pack_spell_roll_resolves(ose, dolmenwood):
    for data in (ose, dolmenwood):
        for spell in data.spells.values():
            for roll in spell.rolls:
                for level in (1, 5, 14):
                    effects.roll_expr(roll, level)     # raises on a bad shape


def test_roll_scaling():
    fire = SpellRoll(label="Damage", kind="damage", dice="1d6", per_levels=1)
    assert [effects.roll_expr(fire, n) for n in (1, 5, 10)] == ["1d6", "5d6", "10d6"]
    capped = SpellRoll(label="D", kind="damage", dice="1d6", per_levels=1, max_dice=10)
    assert effects.roll_expr(capped, 14) == "10d6"
    grasp = SpellRoll(label="D", kind="damage", dice="1d8", bonus_per_level=1)
    assert effects.roll_expr(grasp, 6) == "1d8+6"
    banded = SpellRoll(label="D", kind="count", dice="1d6", count_by_level={1: 1, 6: 3, 11: 5})
    assert [effects.roll_expr(banded, n) for n in (5, 6, 12)] == ["1d6", "3d6", "5d6"]
    assert effects.roll_expr(SpellRoll(label="HP", kind="count", dice="5"), 3) == "5"
    with pytest.raises(ValueError):
        SpellRoll(label="D", kind="damage", dice="lots")


def test_spell_row_carries_dice_at_caster_level(ose):
    sheet = build_sheet(mage(level=7), ose)
    row = next(r for b in sheet.spell_lists for lv in b.levels for r in lv.rows
               if r.spell_id == "magic_user_fire_ball")
    assert row.caster_level == 7
    (dmg,) = row.dice
    assert (dmg.label, dmg.expr, dmg.note) == ("Damage", "7d6", "save versus spells for half")


# ── effects on the sheet's numbers ──────────────────────────────────────────

def test_bless_raises_attack_and_damage_until_it_runs_out(ose):
    spec = fighter()
    before = attack_profiles(spec, ose)[0]
    eff = effects.apply_spell(spec, ose, "bless", level=1, rng=random.Random(1))
    assert eff.rounds_left == 6 * 60 and eff.name == "Bless"
    after = attack_profiles(spec, ose)[0]
    assert after.to_hit_thac0 == before.to_hit_thac0 - 1   # THAC0 to hit: lower is better
    sheet = build_sheet(spec, ose)
    assert [ln.text for ln in sheet.effects.active[0].lines] == ["+1 attack", "+1 damage"]
    assert effects.advance(spec, 5 * 60) == []
    assert effects.advance(spec, 60) == ["Bless"]
    assert spec.active_effects == []
    assert attack_profiles(spec, ose)[0].to_hit_thac0 == before.to_hit_thac0


def test_blight_is_the_reversed_effect(ose):
    spec = fighter()
    before = attack_profiles(spec, ose)[0].to_hit_thac0
    effects.apply_spell(spec, ose, "bless", level=1, reversed=True)
    assert spec.active_effects[0].name == "Blight"
    assert attack_profiles(spec, ose)[0].to_hit_thac0 == before + 1


def test_same_spell_replaces_itself(ose):
    spec = fighter()
    effects.apply_spell(spec, ose, "bless", level=1)
    effects.apply_spell(spec, ose, "bless", level=1)
    assert len(spec.active_effects) == 1


def test_condition_changes_ac_attack_and_saves(ose):
    spec = fighter()
    ac, saves = armor_class(spec, ose), saving_throws(spec, ose)
    effects.apply_condition(spec, ose, "overheated", rounds=3)
    assert armor_class(spec, ose)[0] == ac[0] + 2
    assert all(v == saves[k] + 2 for k, v in saving_throws(spec, ose).items())


def test_shield_sets_ac(ose):
    spec = mage()
    effects.apply_spell(spec, ose, "magic_user_shield", level=5)
    assert armor_class(spec, ose)[0] == 4


def test_situational_effect_stays_out_of_the_headline(ose):
    spec = fighter()
    ac = armor_class(spec, ose)[0]
    effects.apply_spell(spec, ose, "protection_from_evil", level=1)
    assert armor_class(spec, ose)[0] == ac


def test_conditioned_ability_modifier_never_changes_the_score(ose):
    spec = fighter()
    spec.active_effects = [ActiveEffect(id="x", name="Odd", source="custom", modifiers=[
        Modifier(target="ability:STR", op="add", value=3, condition="at_night")])]
    assert effective_abilities(spec, ose)[Ability.STR] == 13
    spec.active_effects[0].modifiers[0].condition = None
    assert effective_abilities(spec, ose)[Ability.STR] == 16


def test_named_effects_and_flat_bonus_hp(ose):
    spell = ose.spells["emotion"]
    names = [n for _, n, _ in effects.effect_choices(spell)]
    assert names == ["Emotion: Hate", "Emotion: Rage"]
    spec = fighter()
    rage = next(i for i, n, _ in effects.effect_choices(spell) if n.endswith("Rage"))
    effects.apply_spell(spec, ose, "emotion", level=5, effect=rage)
    assert spec.active_effects[0].bonus_hp_left == 5


def test_effect_bonus_hp_sit_above_max_and_soak_damage(ose):
    spec = fighter()
    effects.apply_spell(spec, ose, "klath_karnath_defy_death", level=3, rng=random.Random(2))
    bonus = spec.active_effects[0].bonus_hp_left
    assert 3 <= bonus <= 12
    assert hp.current_hp(spec, ose) == hp.max_hp(spec, ose) + bonus
    death.take_damage(spec, ose, bonus + 1)
    assert spec.active_effects[0].bonus_hp_left == 0 and spec.damage_taken == 1


def test_custom_effect_and_remove(ose):
    spec = fighter()
    eff = effects.apply_custom(spec, "Potion of heroism", target="attack", value=2, rounds=60)
    before = attack_profiles(spec, ose)[0].to_hit_thac0
    effects.remove_effect(spec, eff.id)
    assert attack_profiles(spec, ose)[0].to_hit_thac0 == before + 2
    with pytest.raises(effects.EffectError):
        effects.apply_custom(spec, "Bad", target="xp_bonus", value=50)
    with pytest.raises(effects.EffectError):
        effects.apply_custom(spec, "  ")


def test_no_effects_dump_as_before():
    assert "active_effects" not in fighter().model_dump()


def test_dolmenwood_effects_and_conditions(dolmenwood):
    assert {"dazzled", "paralysed"} <= set(dolmenwood.conditions)
    assert effects.roll_expr(dolmenwood.spells["fireball"].rolls[0], 6) == "6d6"
    assert dolmenwood.spells["bless"].effects


def test_describe_rounds():
    assert effects.describe_rounds(None) == "until removed"
    assert effects.describe_rounds(360) == "6 turns"
    assert effects.describe_rounds(3 * 360) == "3 hours"
    assert effects.describe_rounds(8640) == "1 day"
    assert effects.describe_rounds(65) == "1 turn 5 rounds"
    assert effects.describe_rounds(1) == "1 round"


# ── routes ──────────────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path):
    (tmp_path / "examples").mkdir()
    app = create_app(data_dir=game_dir("ose"), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=tmp_path / "settings.json")
    c = TestClient(app, follow_redirects=False)
    c.characters = tmp_path / "characters"
    return c


def test_effect_routes(client):
    save_character("m1", mage(), client.characters)
    r = client.post("/character/m1/effects/add",
                    data={"spell_id": "magic_user_shield", "class_id": "magic_user"})
    assert r.status_code == 303
    spec = load_character("m1", client.characters)
    (eff,) = spec.active_effects
    assert eff.rounds_left == 120 and "cast at level 5" in eff.note
    client.post("/character/m1/effects/add", data={"condition_id": "stunned"})
    client.post("/character/m1/effects/add",
                data={"name": "Blessed by the abbot", "target": "save:all", "value": "1",
                      "amount": "2", "unit": "turns"})
    spec = load_character("m1", client.characters)
    assert [e.name for e in spec.active_effects] == ["Shield", "Stunned", "Blessed by the abbot"]
    r = client.post("/character/m1/effects/advance", data={"amount": "1", "unit": "turns"},
                    headers=SPA)
    assert r.status_code == 200 and "Stunned" in r.json().get("notice", "")
    spec = load_character("m1", client.characters)
    assert [e.rounds_left for e in spec.active_effects] == [60, 60]
    client.post("/character/m1/effects/remove", data={"effect_id": spec.active_effects[0].id})
    assert [e.name for e in load_character("m1", client.characters).active_effects] == \
        ["Blessed by the abbot"]
    assert client.post("/character/m1/effects/add", data={"condition_id": "nope"}).status_code == 400
    assert client.post("/character/m1/effects/remove", data={"effect_id": "gone"}).status_code == 400


def test_rest_lets_effects_run_out(client):
    spec = mage()
    effects.apply_custom(spec, "Short", rounds=60)
    effects.apply_custom(spec, "Long", rounds=effects.to_rounds(2, "days"))
    save_character("m2", spec, client.characters)
    assert client.post("/character/m2/rest/night", data={"mode": "keep"}).status_code == 303
    spec = load_character("m2", client.characters)
    assert [e.name for e in spec.active_effects] == ["Long"]
    assert spec.active_effects[0].rounds_left == effects.to_rounds(40, "hours")


def test_spell_roll_route_rolls_the_sheets_dice(client):
    save_character("m3", mage(level=6), client.characters)
    sheet = client.get("/character/m3", headers=SPA).json()["data"]["sheet"]
    row = next(r for b in sheet["spell_lists"] for lv in b["levels"] for r in lv["rows"]
               if r["spell_id"] == "magic_user_fire_ball")
    key = row["dice"][0]["key"]
    body = client.post("/character/m3/roll", data={"kind": "spell", "key": key},
                       headers=SPA).json()
    assert len(body["dice"]) == 6 and all(d["sides"] == 6 for d in body["dice"])
    total = sum(d["value"] for d in body["dice"])
    assert body["rolled"].startswith(f"Fire Ball: Damage: 6d6 → {total}")
    assert client.post("/character/m3/roll", data={"kind": "spell", "key": "nope:0"},
                       headers=SPA).status_code == 400


def test_shield_is_a_flat_ac_dex_does_not_add(ose):
    spec = mage()
    spec.abilities["DEX"] = 16                    # +2 AC normally
    assert armor_class(spec, ose)[0] == 7
    effects.apply_spell(spec, ose, "magic_user_shield", level=5)
    assert armor_class(spec, ose)[0] == 4         # "the caster's AC is 4 [15]"


def test_reversible_spell_rows_show_their_own_form_dice(ose):
    from aose.sheet.view import _spell_extras
    spell = ose.spells["cleric_cure_light_wounds"]
    assert [d.label for d in _spell_extras(spell, "m", 1)["dice"]] == ["Healing"]
    assert [d.label for d in _spell_extras(spell, "m", 1, rev=True)["dice"]] == ["Cause Light Wounds"]


def test_ascending_effect_lines_read_ascending(dolmenwood):
    from aose.models import Modifier as M
    from aose.sheet.view import _mod_text
    assert _mod_text(M(target="ac", op="set_max", value=4), ascending=True) == "AC 15 (flat)"
    assert _mod_text(M(target="ac", op="add", value=1)) == "+1 AC"
