"""Death as stored state: death's door, Undo, resurrection, Weakened (PB p224-225)."""

import pytest

from aose.data.loader import GameData
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import game_dir

DATA_DIR = game_dir("ose")


@pytest.fixture(scope="module")
def game_data():
    return GameData.load(DATA_DIR)


def _fighter(max_roll=12, con=10, damage_taken=0, ruleset=None, **extra):
    """Single-class fighter whose max HP == max_roll at CON 9-12."""
    return CharacterSpec(
        name="Bran",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": con, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[max_roll])],
        alignment="neutral",
        damage_taken=damage_taken,
        ruleset=ruleset or RuleSet(),
        **extra,
    )


# ── Task 1: fields and rule flags ──────────────────────────────────────────

def test_new_fields_default():
    spec = _fighter()
    assert (spec.death_state, spec.damage_before_death, spec.weakened,
            spec.revive_turns, spec.resurrections) == ("alive", None, False, None, 0)


def test_rules_bound_in_catalogue(game_data):
    names = game_data.optional_rules.setting_names()
    assert names["deaths_door"] == "Hovering at death's door"
    assert names["resurrection_limits"] == "Limits on magical resurrection"


def test_projection_carries_death_fields():
    from aose.campaigns.projection import CHARACTER_FIELDS, RULE_FIELDS
    assert {"death_state", "damage_before_death", "weakened", "revive_turns",
            "resurrections"} <= set(CHARACTER_FIELDS)
    assert {"deaths_door", "resurrection_limits"} <= set(RULE_FIELDS)


# ── Task 2: effective state, HP floor, CON loss ────────────────────────────

from aose.engine import death, hp  # noqa: E402
from aose.engine.magic import effective_abilities  # noqa: E402
from aose.models import Ability  # noqa: E402

DOOR = RuleSet(deaths_door=True)


def test_alive_at_zero_reads_dead_rule_off(game_data):
    spec = _fighter(damage_taken=12)
    assert death.effective_state(spec, game_data) == "dead"
    assert death.is_dead(spec, game_data)


def test_alive_at_minus_two_reads_dying_rule_on(game_data):
    spec = _fighter(damage_taken=14, ruleset=DOOR)
    assert hp.current_hp(spec, game_data) == -2
    assert death.effective_state(spec, game_data) == "dying"
    assert death.is_dying(spec, game_data) and death.is_down(spec, game_data)
    assert not death.is_dead(spec, game_data)


def test_floor_minus_ten(game_data):
    spec = _fighter(damage_taken=40, ruleset=DOOR)
    assert hp.current_hp(spec, game_data) == -10


def test_rule_off_floor_zero(game_data):
    assert hp.current_hp(_fighter(damage_taken=40), game_data) == 0


def test_dying_with_rule_off_reads_dead(game_data):
    spec = _fighter(damage_taken=14, death_state="dying")
    assert death.effective_state(spec, game_data) == "dead"


def test_weakened_pins_current_at_one(game_data):
    spec = _fighter(weakened=True)
    assert hp.current_hp(spec, game_data) == 1


def test_resurrections_lower_con(game_data):
    spec = _fighter(con=13, resurrections=1)
    assert effective_abilities(spec, game_data)[Ability.CON] == 12
    assert death.permanent_con(spec) == 12
    assert spec.abilities[Ability.CON] == 13


def test_max_hp_drop_reads_dead(game_data):
    spec = _fighter(max_roll=1, con=13, damage_taken=1)
    assert hp.max_hp(spec, game_data) == 2
    assert death.effective_state(spec, game_data) == "alive"
    spec.resurrections = 1
    assert hp.max_hp(spec, game_data) == 1
    assert death.is_dead(spec, game_data)


def test_normalise_writes_back(game_data):
    spec = _fighter(damage_taken=12)
    death.normalise(spec, game_data)
    assert spec.death_state == "dead"
    assert spec.damage_before_death is None


def test_normalise_rule_off_clamps_damage(game_data):
    spec = _fighter(damage_taken=13, death_state="dying")   # dying, then rule switched off
    death.normalise(spec, game_data)
    assert spec.death_state == "dead" and spec.damage_taken == 12


# ── Task 3: transitions ────────────────────────────────────────────────────

LIMITS = RuleSet(resurrection_limits=True)


class Fixed:
    """A stand-in RNG whose every die shows ``value``."""
    def __init__(self, value):
        self.value = value

    def randint(self, a, b):
        return self.value


def test_rule_off_lethal_hit_records_restore_point(game_data):
    spec = _fighter()
    death.take_damage(spec, game_data, 3)
    death.take_damage(spec, game_data, 20)
    assert spec.death_state == "dead"
    assert hp.current_hp(spec, game_data) == 0
    assert spec.damage_before_death == 3


def test_negative_damage_refused(game_data):
    with pytest.raises(death.DeathError):
        death.take_damage(_fighter(), game_data, -1)


def test_damage_refused_when_dead(game_data):
    spec = _fighter(damage_taken=12)
    with pytest.raises(death.DeathError, match="can't take damage"):
        death.take_damage(spec, game_data, 1)


def test_door_zero_to_minus_three_is_dying(game_data):
    spec = _fighter(ruleset=DOOR)
    death.take_damage(spec, game_data, 14)
    assert (spec.death_state, hp.current_hp(spec, game_data)) == ("dying", -2)
    assert spec.damage_before_death == 0


def test_door_minus_four_kills(game_data):
    spec = _fighter(ruleset=DOOR)
    death.take_damage(spec, game_data, 16)
    assert spec.death_state == "dead"


def test_door_damage_clamped_at_minus_ten(game_data):
    spec = _fighter(ruleset=DOOR)
    death.take_damage(spec, game_data, 99)
    assert hp.current_hp(spec, game_data) == -10 and spec.damage_taken == 22


def test_dying_hit_kills_only_at_minus_ten(game_data):
    spec = _fighter(ruleset=DOOR, damage_taken=14, death_state="dying")
    death.take_damage(spec, game_data, 5)
    assert (spec.death_state, hp.current_hp(spec, game_data)) == ("dying", -7)
    death.take_damage(spec, game_data, 3)
    assert spec.death_state == "dead"


def test_next_round_bleeds(game_data):
    spec = _fighter(ruleset=DOOR, damage_taken=14, death_state="dying")
    death.next_round(spec, game_data)
    assert (spec.death_state, hp.current_hp(spec, game_data)) == ("dying", -3)


def test_next_round_bleeds_to_death(game_data):
    spec = _fighter(ruleset=DOOR, damage_taken=21, death_state="dying")
    death.next_round(spec, game_data)
    assert spec.death_state == "dead"


def test_next_round_refused_when_alive(game_data):
    with pytest.raises(death.DeathError):
        death.next_round(_fighter(ruleset=DOOR), game_data)


def test_bind_wounds_revives_weakened(game_data):
    spec = _fighter(ruleset=DOOR, damage_taken=14, death_state="dying", damage_before_death=2)
    assert death.bind_wounds(spec, game_data, rng=Fixed(4)) == 4
    assert spec.death_state == "alive" and spec.weakened
    assert hp.current_hp(spec, game_data) == 1
    assert spec.revive_turns == 4 and spec.damage_before_death is None


def test_mundane_heal_refused_while_dying(game_data):
    spec = _fighter(ruleset=DOOR, damage_taken=14, death_state="dying")
    with pytest.raises(death.DeathError, match="Bind wounds"):
        death.heal(spec, game_data, 5)


def test_magic_heal_revives(game_data):
    spec = _fighter(ruleset=DOOR, damage_taken=14, death_state="dying")
    death.heal(spec, game_data, 5, magical=True)
    assert spec.death_state == "alive" and spec.weakened
    assert hp.current_hp(spec, game_data) == 1


def test_heal_refused_while_weakened(game_data):
    spec = _fighter(weakened=True, damage_taken=11)
    with pytest.raises(death.DeathError, match="Weakened"):
        death.heal(spec, game_data, 3, magical=True)


def test_heal_refused_while_dead(game_data):
    with pytest.raises(death.DeathError, match="Resurrect"):
        death.heal(_fighter(damage_taken=12), game_data, 3, magical=True)


def test_heal_alive(game_data):
    spec = _fighter(damage_taken=5)
    death.heal(spec, game_data, 20)
    assert hp.current_hp(spec, game_data) == 12


def test_set_hp_down_and_up(game_data):
    spec = _fighter()
    death.set_hp(spec, game_data, 4)
    assert hp.current_hp(spec, game_data) == 4
    death.set_hp(spec, game_data, 9)
    assert hp.current_hp(spec, game_data) == 9
    death.set_hp(spec, game_data, -5)
    assert spec.death_state == "dead" and hp.current_hp(spec, game_data) == 0


def test_weakened_after_level_up_still_one_then_hit_drops(game_data):
    spec = _fighter(ruleset=DOOR, weakened=True, damage_taken=11)
    spec.classes[0].level = 2
    spec.classes[0].hp_rolls = [12, 8]
    assert hp.max_hp(spec, game_data) == 20
    assert hp.current_hp(spec, game_data) == 1
    death.take_damage(spec, game_data, 1)
    assert (spec.death_state, hp.current_hp(spec, game_data)) == ("dying", 0)


def test_undo_restores_and_no_penalty(game_data):
    spec = _fighter()
    death.take_damage(spec, game_data, 5)
    death.take_damage(spec, game_data, 20)
    assert death.can_undo(spec, game_data)
    death.undo_death(spec, game_data)
    assert hp.current_hp(spec, game_data) == 7
    assert spec.death_state == "alive" and spec.resurrections == 0
    assert spec.damage_before_death is None


def test_undo_from_dying(game_data):
    spec = _fighter(ruleset=DOOR)
    death.take_damage(spec, game_data, 13)
    death.undo_death(spec, game_data)
    assert hp.current_hp(spec, game_data) == 12


def test_no_undo_for_old_zero_hp_save(game_data):
    spec = _fighter(damage_taken=12)
    assert not death.can_undo(spec, game_data)
    with pytest.raises(death.DeathError, match="Nothing to undo"):
        death.undo_death(spec, game_data)


def test_rule_turned_off_while_dying_keeps_undo(game_data):
    spec = _fighter(ruleset=RuleSet(deaths_door=True, resurrection_limits=False))
    death.take_damage(spec, game_data, 3)
    death.take_damage(spec, game_data, 11)
    assert spec.death_state == "dying"
    spec.ruleset.deaths_door = False
    assert death.is_dead(spec, game_data)
    assert death.can_undo(spec, game_data)
    assert death.resurrection_status(spec, game_data).allowed


def test_no_undo_after_failed_resurrection(game_data):
    spec = _fighter(ruleset=LIMITS)
    death.take_damage(spec, game_data, 2)
    death.take_damage(spec, game_data, 20)
    assert death.resurrection_status(spec, game_data).chance == 75
    assert death.resurrect(spec, game_data, rng=Fixed(100)) is False
    assert spec.death_state == "dead_final"
    assert not death.can_undo(spec, game_data)
    status = death.resurrection_status(spec, game_data)
    assert not status.allowed and status.reason == "Death is final"
    assert spec.resurrections == 0


def test_resurrect_limits_on_success(game_data):
    spec = _fighter(ruleset=LIMITS, damage_taken=12)
    assert death.resurrect(spec, game_data, rng=Fixed(75)) is True
    assert spec.resurrections == 1 and spec.weakened


def test_resurrect_limits_off_always_works_and_costs_con(game_data):
    spec = _fighter(damage_taken=12)
    status = death.resurrection_status(spec, game_data)
    assert status.allowed and status.chance is None and status.remaining is None
    assert death.resurrect(spec, game_data) is True
    assert spec.resurrections == 1 and spec.weakened and spec.death_state == "alive"
    assert hp.current_hp(spec, game_data) == 1
    assert effective_abilities(spec, game_data)[Ability.CON] == 9


def test_resurrect_refused_when_alive(game_data):
    with pytest.raises(death.DeathError, match="Not dead"):
        death.resurrect(_fighter(), game_data)


def test_resurrect_cap(game_data):
    spec = _fighter(con=3, ruleset=LIMITS, damage_taken=12, resurrections=3)
    status = death.resurrection_status(spec, game_data)
    assert not status.allowed
    assert status.reason == "No resurrections left (limit CON 3)"


def test_chance_uses_permanent_con(game_data):
    spec = _fighter(con=12, ruleset=LIMITS, damage_taken=12, resurrections=2)
    status = death.resurrection_status(spec, game_data)
    assert (status.chance, status.remaining) == (75, 10)


def test_bed_rest_sets_one_hp(game_data):
    spec = _fighter(weakened=True, revive_turns=3)
    death.finish_bed_rest(spec, game_data)
    assert not spec.weakened and spec.revive_turns is None
    assert hp.current_hp(spec, game_data) == 1
    death.heal(spec, game_data, 5)
    assert hp.current_hp(spec, game_data) == 6


def test_bed_rest_refused_when_not_weakened(game_data):
    with pytest.raises(death.DeathError, match="Not weakened"):
        death.finish_bed_rest(_fighter(), game_data)


def test_weakened_halves_movement(game_data):
    from aose.engine.encumbrance import effective_movement
    spec = _fighter(ruleset=RuleSet(encumbrance="none"), weakened=True)
    assert effective_movement(spec, game_data) == 60


# ── Final review fixes ─────────────────────────────────────────────────────

def test_dead_hp_stays_zero_after_level_up(game_data):
    spec = _fighter(damage_taken=12, death_state="dead")
    spec.classes[0].level = 2
    spec.classes[0].hp_rolls = [12, 8]
    assert hp.current_hp(spec, game_data) == 0


def test_dying_hp_stays_down_after_con_boost(game_data):
    spec = _fighter(ruleset=DOOR, damage_taken=13, death_state="dying")   # -1
    spec.abilities[Ability.CON] = 16                                       # +2 → raw +1
    assert hp.current_hp(spec, game_data) == 0
    assert death.is_dying(spec, game_data)
