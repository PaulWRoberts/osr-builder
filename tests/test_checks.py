"""On-sheet rolls (aose/engine/checks.py), judged by each game's rules:
OSE PB p222 (ability checks), p223 (saves), p239/p245 (attacks, damage);
CC1 p29 (d6 thief skills); Dolmenwood DPB p144–145."""
import pytest

from aose.engine import checks, dice
from aose.models.game import AbilityCheck, RollRules

OSE = RollRules()
DW = RollRules(ability_check="modifier", save_naturals=True, skill_naturals=True)
DW_CHECK = AbilityCheck(die=6, target=4, auto_fail=1, auto_succeed=6)


class Fixed:
    """An rng whose dice land on the given faces, in order."""

    def __init__(self, *faces):
        self.faces = list(faces)

    def randint(self, low, high):
        face = self.faces.pop(0)
        assert low <= face <= high
        return face


# ── ability checks ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("die,success", [(14, True), (15, False), (1, True), (20, False)])
def test_ose_ability_check_rolls_under_the_score(die, success):
    result = checks.ability_check("STR check", 14, OSE, None, rng=Fixed(die))
    assert (result.total, result.success) == (die, success)
    assert result.notation == "1d20"


def test_ose_naturals_beat_the_score():
    # a natural 1 passes even with a score of 3 and a hard task; a natural 20
    # fails even with an 18 and an easy one (PB p222)
    assert checks.ability_check("x", 3, OSE, None, modifier=-4, rng=Fixed(1)).success is True
    result = checks.ability_check("x", 18, OSE, None, modifier=4, rng=Fixed(20))
    assert result.success is False and result.outcome == "failure (natural 20)"


def test_ose_situational_modifier_raises_what_the_roll_may_reach():
    result = checks.ability_check("x", 12, OSE, None, modifier=2, rng=Fixed(14))
    assert result.success is True and result.outcome == "success (needs 14 or less)"


def test_dolmenwood_ability_check_adds_the_modifier_and_has_naturals():
    # STR 16 is +2 (DPB p22): a 2 reaches 4
    result = checks.ability_check("STR check", 16, DW, DW_CHECK, rng=Fixed(2))
    assert (result.notation, result.total, result.success) == ("1d6+2", 4, True)
    assert checks.ability_check("x", 18, DW, DW_CHECK, rng=Fixed(1)).success is False
    assert checks.ability_check("x", 3, DW, DW_CHECK, rng=Fixed(6)).success is True


def test_modifier_check_needs_the_profile_check():
    with pytest.raises(checks.CheckError):
        checks.ability_check("x", 10, DW, None, rng=Fixed(3))


# ── saves and skills ────────────────────────────────────────────────────────

def test_save_meets_or_beats_the_target():
    assert checks.saving_throw("Save vs Death", 12, OSE, rng=Fixed(12)).success is True
    result = checks.saving_throw("Save vs Death", 12, OSE, modifier=2, rng=Fixed(9))
    assert (result.notation, result.total, result.success) == ("1d20+2", 11, False)
    assert result.text() == "Save vs Death: 1d20+2 → 11 — failed (needs 12)"


def test_only_dolmenwood_saves_have_natural_results():
    # OSE: a natural 20 is just 20; a natural 1 with +12 still reaches 13
    assert checks.saving_throw("x", 21, OSE, rng=Fixed(20)).success is False
    assert checks.saving_throw("x", 13, OSE, modifier=12, rng=Fixed(1)).success is True
    assert checks.saving_throw("x", 21, DW, rng=Fixed(20)).success is True
    assert checks.saving_throw("x", 13, DW, modifier=12, rng=Fixed(1)).success is False


def test_skill_check_on_a_d6():
    result = checks.skill_check("Climb sheer surfaces", 4, OSE, rng=Fixed(4))
    assert (result.notation, result.success) == ("1d6", True)
    assert checks.skill_check("x", 4, OSE, rng=Fixed(3)).success is False
    # Dolmenwood: a natural 6 succeeds whatever the target (DPB p144)
    assert checks.skill_check("x", 7, DW, rng=Fixed(6)).success is True
    assert checks.skill_check("x", 7, OSE, rng=Fixed(6)).success is False


# ── attacks and damage ──────────────────────────────────────────────────────

def test_ascending_attack_names_the_ac_it_reaches():
    result = checks.attack_roll("Sword attack", "ascending", 19, 17, 2, OSE, rng=Fixed(11))
    assert (result.notation, result.total, result.outcome) == ("1d20+2", 13, "hits AC 13")


def test_thac0_attack_subtracts_the_total_from_the_thac0():
    # THAC0 19 with a +2 weapon (to-hit THAC0 17): 12 + 2 = 14 hits AC 5 (PB p244)
    result = checks.attack_roll("x", "descending_thac0", 19, 17, 2, OSE, rng=Fixed(12))
    assert (result.notation, result.total, result.outcome) == ("1d20+2", 14, "hits AC 5")


def test_matrix_attack_looks_the_total_up_in_the_row():
    # THAC0 19 row: AC 0 needs 19, AC -1..-3 need 20 (PB p245)
    assert checks.attack_roll("x", "descending_matrix", 19, 19, 0, OSE, rng=Fixed(19)).outcome == "hits AC 0"
    assert checks.attack_roll("x", "descending_matrix", 19, 18, 1, OSE, rng=Fixed(19)).outcome == "hits AC -3"
    assert checks.attack_roll("x", "descending_matrix", 19, 19, 0, OSE, rng=Fixed(9)).outcome == "hits no AC on the matrix"


def test_natural_attack_results():
    assert checks.attack_roll("x", "ascending", 19, 30, -11, OSE, rng=Fixed(20)).outcome == "natural 20: hits"
    result = checks.attack_roll("x", "ascending", 19, 0, 19, OSE, rng=Fixed(1))
    assert (result.outcome, result.success) == ("natural 1: misses", False)


def test_damage_rolls_the_printed_dice_with_at_least_one():
    result = checks.damage_roll("Sword damage", "1d8+1", rng=Fixed(5))
    assert (result.notation, result.total) == ("1d8+1", 6)
    low = checks.damage_roll("x", "1d4-2", rng=Fixed(1))
    assert (low.total, low.outcome) == (1, "at least 1")
    broken = checks.damage_roll("x", "½(1d8+2)", rng=Fixed(7))
    assert (broken.notation, broken.total) == ("½(1d8+2)", 4)
    assert checks.damage_roll("x", "½·1d6", rng=Fixed(5)).total == 2
    with pytest.raises(checks.CheckError):
        checks.damage_roll("x", "")


# ── the dice box ────────────────────────────────────────────────────────────

def test_free_roll_sums_every_term():
    result = checks.free_roll("2d6+1d8-1", rng=Fixed(3, 4, 8))
    assert (result.notation, result.dice, result.total) == ("2d6+1d8-1", [3, 4, 8], 14)
    assert checks.free_roll("d%", rng=Fixed(42)).notation == "1d100"


@pytest.mark.parametrize("expr", ["", "1d7", "2d6 3", "31d6", "1d6+101", "d6++2", "+3", "banana"])
def test_free_roll_refuses_what_the_box_cannot_throw(expr):
    with pytest.raises(checks.CheckError):
        checks.parse_expression(expr)


def test_a_roll_lands_in_the_tray_as_one_readable_group():
    with dice.tray() as tray:
        checks.saving_throw("Save vs Spells", 15, OSE, modifier=1, rng=Fixed(15))
        checks.free_roll("2d4", rng=Fixed(1, 2))
    assert tray == [{"sides": 20, "value": 15}, {"sides": 4, "value": 1}, {"sides": 4, "value": 2}]
    assert dice.describe(tray.rolls) == ("Save vs Spells: 1d20+1 → 16 — saved (needs 15); "
                                          "Dice: 2d4 → 3 (1 · 2)")


def test_the_packs_say_how_their_rolls_play():
    from aose.data.loader import GameData
    from aose.paths import game_dir
    assert GameData.load(game_dir("ose")).game.rolls == OSE
    dw = GameData.load(game_dir("dolmenwood")).game
    assert dw.rolls.ability_check == "modifier" and dw.rolls.save_naturals and dw.rolls.skill_naturals


def test_a_free_roll_too_long_to_read_is_refused():
    # a modifier thousands of digits long is a refusal, not a server error
    with pytest.raises(checks.CheckError):
        checks.free_roll("1d6+" + "9" * 5000)
