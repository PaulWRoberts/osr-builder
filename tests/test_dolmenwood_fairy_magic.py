"""Dolmenwood's fairy magic: the glamours and fairy runes (DPB pp92-99), the
mossling knacks (pp112-113) and Symbiotic Flesh (p49), imported as shared
choice tables (3b Tasks 7 and 8). Spot values are checked against the book."""
import pytest

from aose.data.games import Games, pinned_spec
from aose.engine.feature_choices import effective_pick
from aose.engine.innate import innate_abilities
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT
from aose.sheet.view import build_sheet


@pytest.fixture(scope="module")
def dw():
    return Games.load(DATA_ROOT).get("dolmenwood")


RUNE_TABLES = ("lesser_runes", "greater_runes", "mighty_runes")


def test_glamours_table(dw):
    t = dw.choice_tables["glamours"]
    assert len(t.options) == 20 and {"Awe", "Fairy Dust", "Walk in Shadows"} <= {o.name for o in t.options}


def test_glamours_are_unlimited_except_fairy_dust(dw):
    """DPB p92: no daily limit unless a glamour says so; only Fairy Dust says
    plain 'once per day' (p94). Once per Turn, per subject, per door stay text."""
    t = dw.choice_tables["glamours"]
    assert t.option_uses is None
    limited = {o.name: o.daily_uses.per_day for o in t.options if o.daily_uses}
    assert limited == {"Fairy Dust": 1}


def test_moon_sight_glamour_id_avoids_the_woodgrue_trait(dw):
    ids = {o.id for o in dw.choice_tables["glamours"].options}
    assert "moon_sight_glamour" in ids and "moon_sight" not in ids
    assert any(f.id == "moon_sight" for f in dw.races["woodgrue"].features)


def test_lesser_runes(dw):
    assert [o.name for o in dw.choice_tables["lesser_runes"].options] == [
        "Deathly Blossom", "Fog Cloud", "Gust of Wind", "Proof Against Deadly Harm", "Rune of Vanishing",
        "Sway the Mortal Mind"]


def test_greater_and_mighty_runes(dw):
    assert [o.name for o in dw.choice_tables["greater_runes"].options] == [
        "Arcane Unbinding", "Fairy Gold", "Fairy Steed", "Ice Storm", "Rune of Invisibility", "Sway the Mind"]
    assert [o.name for o in dw.choice_tables["mighty_runes"].options] == [
        "Dream Ship", "Eternal Slumber", "Rune of Death", "Rune of Wishing", "Summon Wild Hunt",
        "Unravel Death"]


def test_rune_frequencies(dw):
    band = lambda t: {k: (v.uses, v.per) for k, v in dw.choice_tables[t].option_uses.period_by_level.items()}
    assert band("lesser_runes") == {1: (1, "day"), 5: (2, "day"), 10: (3, "day")}
    assert band("greater_runes") == {1: (1, "level"), 5: (1, "week"), 10: (1, "day")}
    assert band("mighty_runes") == {1: (1, "ever"), 10: (1, "year")}


def test_runes_are_repeatable(dw):
    """DPB p93: a rune granted again doubles its uses, so a rune may be taken twice."""
    for t in RUNE_TABLES:
        options = dw.choice_tables[t].options
        assert len(options) == 6 and all(o.repeatable for o in options)
        # No rune prints its own frequency: each takes the table's (p93).
        assert all(o.daily_uses is None for o in options)


# --- Task 8: knacks, kindred glamours and Symbiotic Flesh ------------------


def group(owner, group_id):
    return next(g for g in owner.feature_choices if g.id == group_id)


def test_knacks_table(dw):
    t = dw.choice_tables["knacks"]
    assert [o.name for o in t.options] == [
        "Bird friend", "Lock singer", "Root friend", "Thread whistling", "Wood kenning", "Yeast master"]
    assert all([t.gained_at_level for t in o.tiers] == [1, 3, 5, 7] for o in t.options)
    assert all(tier.id.startswith(o.id + "_") for o in t.options for tier in o.tiers)


def test_bird_friend_tiers(dw):
    o = next(o for o in dw.choice_tables["knacks"].options if o.name == "Bird friend")
    assert [t.gained_at_level for t in o.tiers] == [1, 3, 5, 7]
    assert [t.daily_uses.per_day if t.daily_uses else None for t in o.tiers] == [None, None, 1, 1]


def test_once_per_day_knack_talents(dw):
    """DPB pp112-113: the talents that print 'once per day'."""
    daily = {t.id for o in dw.choice_tables["knacks"].options for t in o.tiers if t.daily_uses}
    assert daily == {
        "bird_friend_twittering_message", "bird_friend_summon_flock",
        "root_friend_root_question", "root_friend_summon_roots", "root_friend_root_respite",
        "root_friend_summon_root_thing", "wood_kenning_true_name",
        "yeast_master_yeasty_belch", "yeast_master_yeast_feast"}


def test_symbiotic_flesh_table(dw):
    t = dw.choice_tables["symbiotic_flesh"]
    assert len(t.options) == 20 and t.page == "DPB p49"


def test_elf_and_grimalkin_roll_one_glamour(dw):
    for k in ("elf", "grimalkin"):
        g = group(dw.races[k], "kindred_glamour")
        assert (g.pick, g.roll_dice, g.options_from) == (1, "d20", "glamours")
        assert len(g.options) == 20
        assert not any(f.id == "glamours" for f in dw.races[k].features)


def test_mossling_knack_and_flesh(dw):
    m = dw.races["mossling"]
    knack = group(m, "knack")
    assert (knack.pick, knack.roll_dice, knack.options_from) == (1, "d6", "knacks")
    flesh = group(m, "symbiotic_flesh")
    assert (flesh.cosmetic, flesh.roll_dice, flesh.options_from) == (True, "d20", "symbiotic_flesh")
    assert effective_pick(flesh, 7) == 7
    assert flesh.pick_by_level == {n: n for n in range(1, 16)}
    assert not {"knacks", "symbiotic_flesh"} & {f.id for f in m.features}


def test_no_phase_3_placeholders_remain(dw):
    assert not any("Phase 3" in f.text for r in dw.races.values() for f in r.features)


def _mossling(dw, level, knack):
    return pinned_spec(CharacterSpec(
        name="Moss", race_id="mossling", alignment="neutral",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        ruleset=RuleSet(game="dolmenwood"),
        classes=[ClassEntry(class_id="fighter", level=level, hp_rolls=[8] * level)],
        feature_choices={"knack": [knack], "symbiotic_flesh": [
            o.id for o in dw.choice_tables["symbiotic_flesh"].options[:level]]}), dw)


def test_a_knack_grows_with_level_on_the_sheet(dw):
    """Root friend at Level 5: three once-a-day talents, the fourth at Level 7 (DPB p112)."""
    uses = {a.id: a.max_uses for a in innate_abilities(_mossling(dw, 5, "root_friend"), dw)}
    assert uses == {"root_friend_root_question": 1, "root_friend_summon_roots": 1,
                    "root_friend_root_respite": 1}
    names = [f.name for f in build_sheet(_mossling(dw, 7, "root_friend"), dw).race_features]
    assert names.index("Root friend") < names.index("Summon root thing")
    assert {"Knack", "Symbiotic Flesh"}.isdisjoint(names)   # the old text features are gone
