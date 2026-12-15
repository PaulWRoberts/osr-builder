"""Dolmenwood's death's door (DPB p168, Other Combat Matters) beside OSE's
(PB p224), one engine rule with GameProfile.deaths_door parameters (A85)."""
import random
from contextlib import contextmanager
from unittest.mock import patch

import pytest

from aose.data.games import Games, apply_pins
from aose.engine import hp
from aose.engine.death import (DeathError, bind_wounds, effective_state, heal,
                               next_round, permanent_con, take_damage)
from aose.engine.hp import current_hp
from aose.engine.magic import effective_abilities
from aose.models import Ability, CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT
from aose.sheet.view import build_sheet


GAMES = Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw_games():
    return GAMES


@pytest.fixture(scope="module")
def dw(dw_games):
    return dw_games.get("dolmenwood")


@pytest.fixture(scope="module")
def ose(dw_games):
    return dw_games.get("ose")


ABILITIES = {"STR": 12, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10}


def dw_fighter(max_hp=8, damage=0, deaths_door=True):
    return CharacterSpec(
        name="Wendel", race_id="human", alignment="neutral", abilities=dict(ABILITIES),
        race_method="race_and_class",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[max_hp])],
        damage_taken=damage,
        ruleset=apply_pins(RuleSet(game="dolmenwood", deaths_door=deaths_door),
                           GAMES.get("dolmenwood")))


def ose_fighter(max_hp=12, damage=0):
    return CharacterSpec(
        name="Bran", race_id="human", alignment="neutral", abilities=dict(ABILITIES),
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[max_hp])],
        damage_taken=damage, ruleset=RuleSet(deaths_door=True))


def dying_dw_fighter(dw):
    spec = dw_fighter(max_hp=8, damage=5)
    take_damage(spec, dw, 7)
    assert spec.death_state == "dying"
    return spec


@contextmanager
def fixed_d6(value):
    with patch("aose.engine.dice.roll", return_value=value):
        yield


def test_profile_defaults_are_oses_numbers(ose, dw):
    d = ose.game.deaths_door
    assert (d.dying_from, d.floor, d.each_round, d.revival, d.bind_wounds) == (
        -3, -10, "bleed", "weakened", True)
    w = dw.game.deaths_door
    assert (w.page, w.dying_from, w.floor, w.each_round, w.death_chance, w.death_die,
            w.revival, w.bind_wounds) == ("DPB p168", 0, 0, "roll", 2, 6, "ability_loss", False)


def test_hp_floor_reads_the_profile(ose, dw):
    assert hp.hp_floor(dw_fighter(), dw) == 0
    assert hp.hp_floor(ose_fighter(), ose) == -10
    assert hp.hp_floor(dw_fighter(deaths_door=False), dw) == 0


def test_dw_deaths_door_floor_and_roll(dw):                    # Review Focus 1
    spec = dw_fighter(max_hp=8, damage=5)                       # 3 HP
    take_damage(spec, dw, 7)
    assert current_hp(spec, dw) == 0 and effective_state(spec, dw) == "dying"
    with fixed_d6(3):
        assert next_round(spec, dw) == 3 and spec.death_state == "dying"
    with fixed_d6(2):
        assert next_round(spec, dw) == 2
    assert spec.death_state == "dead"


def test_dw_revival_costs_an_ability_point(dw):
    spec = dying_dw_fighter(dw)
    heal(spec, dw, 5, magical=True, rng=random.Random(1))
    assert current_hp(spec, dw) == 1 and not spec.weakened
    assert sum(spec.ability_losses.values()) == 1
    lost = next(iter(spec.ability_losses))
    assert effective_abilities(spec, dw)[lost] == spec.abilities[lost] - 1
    assert spec.death_state == "alive"


@pytest.mark.parametrize("con", [13, 9, 16, 6])
def test_dw_revival_losing_con_across_a_modifier_boundary_leaves_1_hp(dw, con):
    """Review I1: the point comes off first, so HP is set from the new max."""
    spec = dw_fighter(max_hp=8, damage=5)
    spec.abilities[Ability.CON] = con
    take_damage(spec, dw, 20)
    assert spec.death_state == "dying"
    con_face = list(Ability).index(Ability.CON) + 1
    with fixed_d6(con_face):
        heal(spec, dw, 5, magical=True)
    assert spec.ability_losses == {Ability.CON: 1}
    assert effective_abilities(spec, dw)[Ability.CON] == con - 1
    assert current_hp(spec, dw) == 1
    assert effective_state(spec, dw) == "alive" and spec.death_state == "alive"
    assert build_sheet(spec, dw).is_dying is False
    heal(spec, dw, 3, magical=True, rng=random.Random(1))   # a second heal: HP, no point
    assert spec.ability_losses == {Ability.CON: 1}
    assert current_hp(spec, dw) == 4


def test_ability_losses_stored_only_when_set(dw):
    spec = dw_fighter()
    assert "ability_losses" not in spec.model_dump()
    spec.ability_losses = {Ability.CON: 1}
    assert spec.model_dump(mode="json")["ability_losses"] == {"CON": 1}
    assert permanent_con(spec) == 9


def test_sheet_shows_the_lost_point(dw):
    spec = dw_fighter()
    spec.ability_losses = {Ability.STR: 1}
    sheet = build_sheet(spec, dw)
    row = next(r for r in sheet.abilities if r.ability == "STR")
    assert row.score == 11
    assert any(ln.source == "Back from death's door" and ln.effect == "−1" for ln in row.lines)


def test_dw_damage_at_deaths_door_kills_but_zero_does_not(dw):
    spec = dying_dw_fighter(dw)
    take_damage(spec, dw, 0)
    assert spec.death_state == "dying"
    take_damage(spec, dw, 1)
    assert spec.death_state == "dead"


def test_dw_refuses_bind_wounds(dw):
    spec = dying_dw_fighter(dw)
    with pytest.raises(DeathError, match="Only magical healing"):
        bind_wounds(spec, dw)
    assert spec.death_state == "dying"


def test_dw_sheet_fields_only_under_the_rule(dw):
    on = build_sheet(dying_dw_fighter(dw), dw)
    assert (on.dying_round, on.revival, on.can_bind_wounds, on.death_chance_text) == (
        "roll", "ability_loss", False, "2-in-6")
    off = build_sheet(dw_fighter(deaths_door=False), dw).model_dump()
    for key in ("dying_round", "revival", "can_bind_wounds", "death_chance_text"):
        assert key not in off


def test_ose_deaths_door_unchanged(ose):                       # Review Focus 2
    # 2 HP taking 6: -4, dead outright.
    spec = ose_fighter(max_hp=12, damage=10)
    take_damage(spec, ose, 6)
    assert spec.death_state == "dead"
    # 2 HP taking 5: -3, dying; 1 more: -4, still dying; bleeds to -10 and dies.
    spec = ose_fighter(max_hp=12, damage=10)
    take_damage(spec, ose, 5)
    assert spec.death_state == "dying" and current_hp(spec, ose) == -3
    take_damage(spec, ose, 1)
    assert spec.death_state == "dying" and current_hp(spec, ose) == -4
    for _ in range(5):
        assert next_round(spec, ose) is None
        assert spec.death_state == "dying"
    next_round(spec, ose)
    assert spec.death_state == "dead" and current_hp(spec, ose) == -10
    # Bind wounds: weakened, wakes in 1d6 turns.
    spec = ose_fighter(max_hp=12, damage=10)
    take_damage(spec, ose, 5)
    turns = bind_wounds(spec, ose, random.Random(3))
    assert 1 <= turns <= 6 and spec.weakened and current_hp(spec, ose) == 1
    # Magical healing: 1 hp, weakened, no ability lost.
    spec = ose_fighter(max_hp=12, damage=10)
    take_damage(spec, ose, 5)
    heal(spec, ose, 5, magical=True)
    assert spec.weakened and current_hp(spec, ose) == 1 and spec.ability_losses == {}
    sheet = build_sheet(spec, ose).model_dump()
    for key in ("dying_round", "revival", "can_bind_wounds", "death_chance_text"):
        assert key not in sheet


def test_dw_catalogue_binds_deaths_door(dw_games):
    dw = dw_games.get("dolmenwood")
    assert "deaths_door" not in dw.game.pinned_rules
    group = next(g for g in dw.optional_rules.groups if g.id == "dw_combat")
    assert group.name == "Other Combat Matters"
    ids = [r.id for r in group.rules]
    # The book's order (DPB p168): non-lethal attacks come last.
    assert ids == ["dw_two_weapons", "dw_charging", "dw_deaths_door", "dw_fighting_in_water",
                   "dw_invisible_opponents", "dw_missile_fire_into_melee",
                   "dw_non_lethal_attacks"]
    row = next(r for r in group.rules if r.id == "dw_deaths_door")
    assert row.setting == "deaths_door" and row.page == "DPB p168"
    assert all(r.page == "DPB p168" for r in group.rules)
    assert dw.optional_rules.setting_names()["deaths_door"] == row.name


def test_projection_carries_ability_losses():
    from aose.campaigns.projection import CHARACTER_FIELDS
    assert "ability_losses" in CHARACTER_FIELDS
