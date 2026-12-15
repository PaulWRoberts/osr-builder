"""Tests for the leveling-up engine, the XP grant endpoint, and the
level-up routes."""
import random
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from tests.settings_helpers import use_ruleset
from aose.data.loader import GameData
from aose.engine.hp import max_hp, hp_remainder
from aose.engine.leveling import (
    all_advancement,
    class_advancement,
    grant_xp,
    level_up,
)
from aose.engine.leveling import prime_req_bonus_pct
from aose.models import Ability, CharacterSpec, ClassEntry, RuleSet
from aose.web.app import create_app
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")

# All prime-requisite scores sit in the 9–12 band → 1.00× XP multiplier, so XP
# awards land unscaled and the class XP thresholds read cleanly.  Tests that
# care about prime-req scaling set their own abilities.
_NEUTRAL_ABILITIES = {"STR": 12, "INT": 12, "WIS": 12, "DEX": 12, "CON": 14, "CHA": 10}


def _spec(level=1, xp=0, hp_rolls=None, multi=False, ruleset=None, abilities=None):
    if ruleset is None:
        ruleset = RuleSet(multiclassing=True) if multi else RuleSet()
    n = 2 if multi else 1
    share = xp // n  # each class starts with its own per-class XP
    if multi:
        classes = [
            ClassEntry(class_id="fighter", level=level, xp=share, hp_rolls=hp_rolls or [8]),
            ClassEntry(class_id="magic_user", level=level, xp=share, hp_rolls=hp_rolls or [4]),
        ]
    else:
        classes = [ClassEntry(class_id="fighter", level=level, xp=share,
                              hp_rolls=hp_rolls or [8])]
    return CharacterSpec(
        name="Test",
        abilities=abilities or dict(_NEUTRAL_ABILITIES),
        race_id="dwarf" if not multi else "elf",
        classes=classes,
        alignment="law",
        ruleset=ruleset,
    )


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


# ── prime-requisite XP multiplier (data-driven tiers) ───────────────────────

def _abil(**overrides):
    """A full ability dict (Ability-keyed) with neutral 12s, overridden."""
    base = {a: 12 for a in Ability}
    for k, v in overrides.items():
        base[Ability[k]] = v
    return base


@pytest.mark.parametrize("class_id, abilities, expected", [
    # ── single prime (fighter STR): standard table, penalties included ──
    ("fighter", _abil(STR=18), 1.10),   # 16+ → +10%
    ("fighter", _abil(STR=14), 1.05),   # 13–15 → +5%
    ("fighter", _abil(STR=12), 1.00),   # 9–12 → none
    ("fighter", _abil(STR=7), 0.90),    # 6–8 → −10% penalty (single-prime keeps it)
    # ── Pattern A: one ≥13 → 5%, both ≥13 → 10% (halfling_reeve = the bug) ──
    ("halfling_reeve", _abil(CON=14, WIS=18), 1.10),  # both ≥13 → +10% (was 1.05)
    ("halfling_reeve", _abil(CON=12, WIS=18), 1.05),  # only WIS ≥13 → +5%
    ("halfling_reeve", _abil(CON=12, WIS=12), 1.00),  # neither → none (no penalty)
    # ── Pattern B: one ≥13 → 5%, both ≥16 → 10% (barbarian) ──
    ("barbarian", _abil(STR=16, CON=13), 1.05),   # only one ≥16 → still +5%
    ("barbarian", _abil(STR=16, CON=16), 1.10),   # both ≥16 → +10%
    # ── Pattern C, specific ability needs 16 (elf: INT≥16 & STR≥13) ──
    ("elf", _abil(INT=16, STR=13), 1.10),   # the named ability is the 16 → +10%
    ("elf", _abil(INT=13, STR=16), 1.05),   # 16 on the wrong ability → only +5%
    ("elf", _abil(INT=13, STR=13), 1.05),   # both ≥13 → +5%
    ("elf", _abil(INT=12, STR=16), 1.00),   # INT below 13 → none
    # ── Pattern C, symmetric "one ≥16, other ≥13" (half_elf) ──
    ("half_elf", _abil(INT=16, STR=13), 1.10),
    ("half_elf", _abil(INT=13, STR=16), 1.10),
    ("half_elf", _abil(INT=13, STR=13), 1.05),
    # ── Pattern D: both ≥13 → 5%, both ≥16 → 10% (half_orc) ──
    ("half_orc", _abil(DEX=16, STR=16), 1.10),
    ("half_orc", _abil(DEX=16, STR=13), 1.05),
    # ── previously-unstated class, now sourced (mage: INT≥16 & WIS≥13) ──
    ("mage", _abil(INT=16, WIS=13), 1.10),
    ("mage", _abil(INT=13, WIS=16), 1.05),
])
def test_prime_req_multiplier_data_driven(data, class_id, abilities, expected):
    cls = data.classes[class_id]
    assert 1 + prime_req_bonus_pct(cls, abilities) / 100 == pytest.approx(expected)


def _reeve_spec(con, wis):
    return CharacterSpec(
        name="Reeve",
        abilities={"STR": 10, "INT": 10, "WIS": wis, "DEX": 12, "CON": con, "CHA": 10},
        race_id="halfling",
        classes=[ClassEntry(class_id="halfling_reeve", level=1, xp=0, hp_rolls=[6])],
        alignment="law",
    )


def test_class_advancement_exposes_prime_req_bonus(data):
    # Both primes ≥13 → the reeve's +10% tier; the old min()-table gave +5%.
    adv = class_advancement(_reeve_spec(con=14, wis=18), data,
                            _reeve_spec(con=14, wis=18).classes[0])
    assert adv.xp_bonus_pct == 10


def test_every_multi_prime_class_has_xp_bonus_tiers(data):
    """Any class with 2+ prime requisites must encode explicit XP tiers — the
    single-ability table is wrong for them (it can't express 'both ≥13')."""
    missing = [
        c.id for c in data.classes.values()
        if len(c.prime_requisites) > 1 and not c.xp_bonus_tiers
    ]
    assert missing == []


# ── grant_xp ────────────────────────────────────────────────────────────────

def test_grant_xp_single_class_adds_to_the_one_class(data):
    spec = _spec(xp=500)
    grant_xp(spec, data, 1500)
    assert spec.classes[0].xp == 2000


def test_grant_xp_multi_splits_evenly(data):
    spec = _spec(xp=0, multi=True)
    grant_xp(spec, data, 1000)
    assert [e.xp for e in spec.classes] == [500, 500]


def test_grant_xp_multi_integer_truncates(data):
    spec = _spec(xp=0, multi=True)
    grant_xp(spec, data, 999)  # 999 // 2 = 499 per class
    assert [e.xp for e in spec.classes] == [499, 499]


def test_grant_xp_applies_prime_requisite_multiplier(data):
    # Fighter prime req STR 16 → +10% XP; award 1000 → +1100.
    spec = _spec(xp=0, abilities={**_NEUTRAL_ABILITIES, "STR": 16})
    grant_xp(spec, data, 1000)
    assert spec.classes[0].xp == 1100


def test_grant_xp_negative_clamps_at_zero_without_multiplier(data):
    spec = _spec(xp=100, abilities={**_NEUTRAL_ABILITIES, "STR": 16})
    grant_xp(spec, data, -9999)
    assert spec.classes[0].xp == 0


# ── class_advancement ──────────────────────────────────────────────────────

def test_advancement_l1_below_threshold(data):
    spec = _spec(level=1, xp=0)
    adv = class_advancement(spec, data, spec.classes[0])
    assert adv.current_level == 1
    assert adv.next_level == 2
    assert adv.next_threshold == 2000
    assert adv.current_xp == 0
    assert adv.can_level is False
    assert adv.at_max is False


def test_advancement_at_exact_threshold_can_level(data):
    spec = _spec(level=1, xp=2000)
    adv = class_advancement(spec, data, spec.classes[0])
    assert adv.can_level is True


def test_advancement_well_past_threshold_still_only_one_level(data):
    """Even with 100k XP, the next level is only L2 — we don't multi-level."""
    spec = _spec(level=1, xp=100000)
    adv = class_advancement(spec, data, spec.classes[0])
    assert adv.next_level == 2
    assert adv.can_level is True


def test_advancement_at_class_max_blocks_further_levels(data):
    # Fighter max_level is 14; a L14 character cannot advance further.
    spec = _spec(level=14, xp=999999, hp_rolls=[8] * 14)
    adv = class_advancement(spec, data, spec.classes[0])
    assert adv.at_max is True
    assert adv.can_level is False


def test_advancement_respects_race_cap_when_rule_on(data):
    """Synthetic: cap fighter at 2 for dwarves; a L2 dwarf fighter can't go higher."""
    patched_race = data.races["dwarf"].model_copy(update={"class_level_caps": {"fighter": 2}})
    patched = replace(data, races={**data.races, "dwarf": patched_race})
    spec = _spec(level=2, xp=10000, hp_rolls=[8, 8],
                 ruleset=RuleSet(lift_demihuman_restrictions=False))
    adv = class_advancement(spec, patched, spec.classes[0])
    assert adv.at_max is True


def test_advancement_ignores_race_cap_when_rule_off(data):
    patched_race = data.races["dwarf"].model_copy(update={"class_level_caps": {"fighter": 2}})
    patched = replace(data, races={**data.races, "dwarf": patched_race})
    spec = _spec(level=2, xp=10000, hp_rolls=[8, 8],
                 ruleset=RuleSet(lift_demihuman_restrictions=True))
    adv = class_advancement(spec, patched, spec.classes[0])
    assert adv.at_max is False
    assert adv.next_level == 3


# ── level_up mutation ──────────────────────────────────────────────────────

def test_level_up_increments_level_and_appends_hp(data):
    spec = _spec(level=1, xp=2000)
    rng = random.Random(0)
    new_hp = level_up(spec, data, "fighter", rng=rng)
    assert spec.classes[0].level == 2
    assert spec.classes[0].hp_rolls == [8, new_hp]
    assert 1 <= new_hp <= 8


def test_level_up_xp_short_raises(data):
    spec = _spec(level=1, xp=1999)
    with pytest.raises(ValueError, match="Need 2000"):
        level_up(spec, data, "fighter")


def test_level_up_at_max_raises(data):
    spec = _spec(level=14, xp=999999, hp_rolls=[8] * 14)
    with pytest.raises(ValueError, match="maximum level"):
        level_up(spec, data, "fighter")


def test_level_up_unknown_class_raises(data):
    spec = _spec(level=1, xp=2000)
    with pytest.raises(ValueError, match="no class 'cleric'"):
        level_up(spec, data, "cleric")


def test_level_up_multi_advances_one_class_only(data):
    """Multi-class fighter/magic-user: levelling fighter shouldn't touch MU."""
    spec = _spec(level=1, xp=4000, multi=True)  # each class has 2000 → fighter ready, MU not (2500)
    level_up(spec, data, "fighter")
    levels = {e.class_id: e.level for e in spec.classes}
    assert levels == {"fighter": 2, "magic_user": 1}


def test_level_up_multi_blocks_when_class_threshold_higher(data):
    """MU threshold is 2500; with per-class XP 2000 the MU can't level even
    though fighter just did."""
    spec = _spec(level=1, xp=4000, multi=True)
    level_up(spec, data, "fighter")
    with pytest.raises(ValueError, match="Need 2500"):
        level_up(spec, data, "magic_user")


# ── all_advancement ────────────────────────────────────────────────────────

def test_all_advancement_returns_one_per_class(data):
    spec = _spec(level=1, xp=0, multi=True)
    rows = all_advancement(spec, data)
    assert [r.class_id for r in rows] == ["fighter", "magic_user"]


# ── HTTP endpoints ─────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path):
    characters_dir = tmp_path / "characters"
    drafts_dir = tmp_path / "drafts"
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir()
    settings_path = tmp_path / "settings.json"
    use_ruleset(settings_path, RuleSet())
    app = create_app(
        data_dir=DATA_DIR,
        characters_dir=characters_dir,
        drafts_dir=drafts_dir,
        examples_dir=examples_dir,
        settings_path=settings_path,
    )
    c = TestClient(app, follow_redirects=False)
    c._characters_dir = characters_dir
    return c


def _seed(client, **overrides):
    spec = _spec(**overrides)
    save_character("test", spec, client._characters_dir)
    return spec


def test_grant_xp_adds(client):
    _seed(client, xp=500)
    r = client.post("/character/test/xp", data={"amount": "1500"})
    assert r.status_code == 303
    assert r.headers["location"] == "/character/test"
    assert load_character("test", client._characters_dir).classes[0].xp == 2000


def test_grant_xp_negative_clamps_at_zero(client):
    _seed(client, xp=100)
    client.post("/character/test/xp", data={"amount": "-9999"})
    assert load_character("test", client._characters_dir).classes[0].xp == 0


def test_grant_xp_missing_character_404s(client):
    r = client.post("/character/nobody/xp", data={"amount": "100"})
    assert r.status_code == 404


def test_level_up_roll_route_stores_pending_and_303s(client):
    _seed(client, level=1, xp=2000)
    r = client.post("/character/test/level-up/fighter/roll")
    assert r.status_code == 303
    assert r.headers["location"].startswith("/character/test")
    spec = load_character("test", client._characters_dir)
    assert "fighter" in spec.pending_level_up
    assert 1 <= spec.pending_level_up["fighter"] <= 8
    # Did NOT advance.
    assert spec.classes[0].level == 1
    assert len(spec.classes[0].hp_rolls) == 1


def test_level_up_roll_route_strict_lock_400s(client, strict):
    """A second Roll under Strict Mode while a pending exists returns 400."""
    _seed(client, level=1, xp=2000)
    client.post("/character/test/level-up/fighter/roll")
    r = client.post("/character/test/level-up/fighter/roll")
    assert r.status_code == 400
    assert "locked" in r.json()["detail"].lower()


def test_level_up_roll_route_xp_short_400s(client):
    _seed(client, level=1, xp=500)
    r = client.post("/character/test/level-up/fighter/roll")
    assert r.status_code == 400


def test_level_up_confirm_route_advances_and_clears_pending(client):
    _seed(client, level=1, xp=2000)
    client.post("/character/test/level-up/fighter/roll")
    spec_before = load_character("test", client._characters_dir)
    pending = spec_before.pending_level_up["fighter"]

    r = client.post("/character/test/level-up/fighter/confirm")
    assert r.status_code == 303
    spec_after = load_character("test", client._characters_dir)
    assert spec_after.classes[0].level == 2
    assert spec_after.classes[0].hp_rolls == [8, pending]
    assert spec_after.pending_level_up == {}


def test_level_up_confirm_without_roll_400s(client):
    """Sub-name-level confirm with no pending roll returns 400."""
    _seed(client, level=1, xp=2000)
    r = client.post("/character/test/level-up/fighter/confirm")
    assert r.status_code == 400


def test_level_up_cancel_route_clears_pending(client):
    _seed(client, level=1, xp=2000)
    client.post("/character/test/level-up/fighter/roll")
    r = client.post("/character/test/level-up/fighter/cancel")
    assert r.status_code == 303
    spec = load_character("test", client._characters_dir)
    assert spec.pending_level_up == {}
    assert spec.classes[0].level == 1


def test_level_up_cancel_is_idempotent(client):
    _seed(client, level=1, xp=2000)
    r = client.post("/character/test/level-up/fighter/cancel")
    assert r.status_code == 303


def test_level_up_route_advances_class(client):
    _seed(client, level=1, xp=2000)
    r = client.post("/character/test/level-up/fighter")
    assert r.status_code == 303
    spec = load_character("test", client._characters_dir)
    assert spec.classes[0].level == 2
    assert len(spec.classes[0].hp_rolls) == 2


def test_level_up_route_insufficient_xp_400s(client):
    _seed(client, level=1, xp=500)
    r = client.post("/character/test/level-up/fighter")
    assert r.status_code == 400
    assert "Need 2000" in r.json()["detail"]


def test_level_up_route_unknown_class_400s(client):
    _seed(client, level=1, xp=10000)
    r = client.post("/character/test/level-up/cleric")
    assert r.status_code == 400


def test_level_up_route_max_level_400s(client):
    _seed(client, level=14, xp=999999, hp_rolls=[8] * 14)
    r = client.post("/character/test/level-up/fighter")
    assert r.status_code == 400


# ── Sheet rendering of the new section ────────────────────────────────────

def test_sheet_renders_total_xp_and_thresholds(client):
    _seed(client, level=1, xp=1500)
    r = client.get("/character/test")
    # XP numbers appear in the xp-track div in the header.
    assert "1500" in r.text
    assert "2000" in r.text  # next-level threshold


def test_sheet_shows_level_up_button_when_ready(client):
    _seed(client, level=1, xp=2500)
    r = client.get("/character/test")
    # Header trigger button shows "Level Up →" only when can_level.
    assert "Level up → 2" in r.text
    assert 'data-modal="modal-levelup-fighter"' in r.text


def test_sheet_omits_level_up_button_when_short(client):
    _seed(client, level=1, xp=500)
    r = client.get("/character/test")
    # "Level Up →" text (with the arrow) only appears on the header trigger
    # button which is hidden when XP is short.
    assert "Level up →" not in r.text


def test_sheet_shows_max_level_label(client):
    _seed(client, level=14, xp=999999, hp_rolls=[8] * 14)
    r = client.get("/character/test")
    # At max level the xp-track row shows a "Max" pill instead of a button.
    assert ">Max<" in r.text


def test_sheet_shows_prime_req_xp_bonus(client):
    """A reeve with both primes ≥13 shows the +10% prime-requisite XP bonus."""
    spec = _reeve_spec(con=14, wis=18)
    save_character("reeve", spec, client._characters_dir)
    r = client.get("/character/reeve")
    assert "+10% prime req." in r.text


def test_grant_xp_form_present(client):
    _seed(client, xp=0)
    r = client.get("/character/test")
    assert 'action="/character/test/xp"' in r.text
    assert 'name="amount"' in r.text


# ── End-to-end: grant XP → level up → sheet reflects new level ────────────

def test_full_grant_then_level_flow(client):
    _seed(client, level=1, xp=0)
    client.post("/character/test/xp", data={"amount": "2200"})
    client.post("/character/test/level-up/fighter")
    spec = load_character("test", client._characters_dir)
    assert spec.classes[0].level == 2
    r = client.get("/character/test")
    assert "Fighter 2" in r.text  # class summary


# ── Name-level HP: fixed step, no CON ────────────────────────────────────────

def _fighter_spec(level, hp_rolls, con=14, ruleset=None):
    return CharacterSpec(
        name="Vala",
        abilities={"STR": 12, "INT": 12, "WIS": 12, "DEX": 12, "CON": con, "CHA": 10},
        race_id="dwarf",
        classes=[ClassEntry(class_id="fighter", level=level, xp=0, hp_rolls=hp_rolls)],
        alignment="law",
        ruleset=ruleset or RuleSet(),
    )


def test_max_hp_at_name_level_unchanged(data):
    # L9 fighter, CON 14 (+1): 9 rolled events of 8 each + 1 CON each = 9*9 = 81.
    spec = _fighter_spec(9, [8] * 9)
    assert max_hp(spec, data) == 81


def test_max_hp_one_level_past_name_adds_fixed_step_no_con(data):
    # L10 fighter: still 9 rolls (none added past name level) + fixed (10-9)*2 = 2.
    spec = _fighter_spec(10, [8] * 9)
    assert max_hp(spec, data) == 83  # 81 + 2


def test_fixed_step_ignores_con(data):
    # Same as above but CON 18 (+3). Rolled part = 9*(8+3)=99; fixed still +2.
    spec = _fighter_spec(10, [8] * 9, con=18)
    assert max_hp(spec, data) == 101  # 99 + 2 (no CON on the fixed step)


def test_max_hp_at_class_max_full_fixed_run(data):
    # L14 fighter: 9 rolls + (14-9)*2 = 10 fixed. CON +1 -> 9*9 + 10 = 91.
    spec = _fighter_spec(14, [8] * 9)
    assert max_hp(spec, data) == 91


def test_defensive_cap_ignores_overlong_hp_rolls(data):
    # A stale character with 14 rolls at L14 must still count only 9 rolls.
    spec = _fighter_spec(14, [8] * 14)
    assert max_hp(spec, data) == 91  # identical to the 9-roll case


def test_multiclass_fixed_step_divides_and_tracks_fraction(data):
    # Fighter L10 (step 2) + magic_user L10 (step 1), each 9 rolls of value 2.
    # Rolled: creation event sum=4 -> 4/2+1=3; then 8 fighter + 8 MU single
    #   events of 2 each -> (2/2 + 1)=2 apiece, 16 events -> 32; rolled total 35.
    # Fixed: ((10-9)*2 + (10-9)*1) / 2 = 3/2 = 1.5.
    # Total 36.5 -> max_hp 36, remainder 1/2.
    from fractions import Fraction
    spec = CharacterSpec(
        name="Twin",
        abilities={"STR": 12, "INT": 12, "WIS": 12, "DEX": 12, "CON": 14, "CHA": 10},
        race_id="elf",
        classes=[
            ClassEntry(class_id="fighter", level=10, xp=0, hp_rolls=[2] * 9),
            ClassEntry(class_id="magic_user", level=10, xp=0, hp_rolls=[2] * 9),
        ],
        alignment="neutral",
        ruleset=RuleSet(multiclassing=True),
    )
    assert max_hp(spec, data) == 36
    assert hp_remainder(spec, data) == Fraction(1, 2)


# ── level_up past name level ──────────────────────────────────────────────────

def test_level_up_past_name_level_rolls_nothing(data):
    # Fighter at name level (9) with 9 rolls; XP for L10 is 360000.
    spec = _fighter_spec(9, [8] * 9)
    spec.classes[0].xp = 360000
    result = level_up(spec, data, "fighter")
    assert spec.classes[0].level == 10
    assert spec.classes[0].hp_rolls == [8] * 9   # no new roll appended
    assert result == 0                            # no die rolled


def test_level_up_at_name_level_minus_one_still_rolls(data):
    # Leveling 8 -> 9 is the last rolling level; a die is still added.
    spec = _fighter_spec(8, [8] * 8)
    spec.classes[0].xp = 240000
    result = level_up(spec, data, "fighter")
    assert spec.classes[0].level == 9
    assert len(spec.classes[0].hp_rolls) == 9
    assert 1 <= result <= 8


def test_confirm_level_up_applies_pending_and_clears(data):
    """Sub-name-level confirm appends the pending roll, clears pending, bumps level."""
    from aose.engine.leveling import roll_pending_hp, confirm_level_up
    spec = _spec(level=1, xp=2000)
    rolled = roll_pending_hp(spec, data, "fighter", rng=random.Random(3))
    gained = confirm_level_up(spec, data, "fighter")
    assert gained == rolled
    assert spec.classes[0].level == 2
    assert spec.classes[0].hp_rolls == [8, rolled]
    assert spec.pending_level_up == {}


def test_confirm_level_up_sub_name_level_requires_pending(data):
    """Sub-name-level confirm with no pending roll raises."""
    from aose.engine.leveling import confirm_level_up
    spec = _spec(level=1, xp=2000)
    with pytest.raises(ValueError, match="No pending HP roll"):
        confirm_level_up(spec, data, "fighter")
    assert spec.classes[0].level == 1


def test_confirm_level_up_at_name_level_no_pending_needed(data):
    """At/beyond name level: confirm succeeds without a pending roll;
    level bumps; hp_rolls untouched; gained == 0."""
    from aose.engine.leveling import confirm_level_up
    cls = data.classes["fighter"]
    nl = cls.name_level
    threshold = cls.progression[nl + 1].xp_required
    spec = _spec(level=nl, xp=threshold, hp_rolls=[8] * nl)
    gained = confirm_level_up(spec, data, "fighter")
    assert gained == 0
    assert spec.classes[0].level == nl + 1
    assert spec.classes[0].hp_rolls == [8] * nl


def test_confirm_level_up_xp_short_raises(data):
    from aose.engine.leveling import confirm_level_up
    spec = _spec(level=1, xp=500)
    # Even with a stray pending value, can_level governs.
    spec.pending_level_up["fighter"] = 7
    with pytest.raises(ValueError, match="Need 2000"):
        confirm_level_up(spec, data, "fighter")
    assert spec.classes[0].level == 1


def test_confirm_level_up_at_max_raises(data):
    from aose.engine.leveling import confirm_level_up
    spec = _spec(level=14, xp=999999, hp_rolls=[8] * 14)
    with pytest.raises(ValueError, match="maximum level"):
        confirm_level_up(spec, data, "fighter")


def test_roll_pending_hp_stores_in_pending(data):
    """A successful roll lands in pending_level_up, leaves level & hp_rolls alone."""
    from aose.engine.leveling import roll_pending_hp
    spec = _spec(level=1, xp=2000)  # enough for L2 fighter (threshold 2000)
    rng = random.Random(7)
    rolled = roll_pending_hp(spec, data, "fighter", rng=rng)
    assert 1 <= rolled <= 8
    assert spec.pending_level_up == {"fighter": rolled}
    assert spec.classes[0].level == 1
    assert spec.classes[0].hp_rolls == [8]


def test_roll_pending_hp_xp_short_raises(data):
    from aose.engine.leveling import roll_pending_hp
    spec = _spec(level=1, xp=500)
    with pytest.raises(ValueError, match="Need 2000"):
        roll_pending_hp(spec, data, "fighter")
    assert spec.pending_level_up == {}


def test_roll_pending_hp_at_max_raises(data):
    from aose.engine.leveling import roll_pending_hp
    spec = _spec(level=14, xp=999999, hp_rolls=[8] * 14)
    with pytest.raises(ValueError, match="maximum level"):
        roll_pending_hp(spec, data, "fighter")


def test_roll_pending_hp_at_name_level_raises(data):
    """At/beyond name level there is no Hit Die to roll — caller should
    skip straight to confirm_level_up instead."""
    from aose.engine.leveling import roll_pending_hp
    cls = data.classes["fighter"]
    nl = cls.name_level
    threshold = cls.progression[nl + 1].xp_required
    spec = _spec(level=nl, xp=threshold, hp_rolls=[8] * nl)
    with pytest.raises(ValueError, match="name level"):
        roll_pending_hp(spec, data, "fighter")


def test_roll_pending_hp_strict_mode_locks_after_one_roll(data):
    """Under Strict Mode, a second roll while a pending value exists raises."""
    from aose.engine.leveling import roll_pending_hp
    spec = _spec(level=1, xp=2000)
    roll_pending_hp(spec, data, "fighter", rng=random.Random(1), strict=True)
    with pytest.raises(ValueError, match="locked"):
        roll_pending_hp(spec, data, "fighter", rng=random.Random(2), strict=True)


def test_roll_pending_hp_non_strict_allows_reroll(data):
    """With Strict off, a second roll overwrites the pending value."""
    from aose.engine.leveling import roll_pending_hp
    spec = _spec(level=1, xp=2000, ruleset=RuleSet())
    first = roll_pending_hp(spec, data, "fighter", rng=random.Random(1))
    second = roll_pending_hp(spec, data, "fighter", rng=random.Random(2))
    assert spec.pending_level_up == {"fighter": second}
    # (first and second are independent; we just verify the second one stuck)
    _ = first


def test_roll_pending_hp_unknown_class_raises(data):
    from aose.engine.leveling import roll_pending_hp
    spec = _spec(level=1, xp=2000)
    with pytest.raises(ValueError, match="no class"):
        roll_pending_hp(spec, data, "cleric")


def test_cancel_pending_level_up_clears_one_class(data):
    """Cancelling clears that class's pending entry without touching others."""
    from aose.engine.leveling import cancel_pending_level_up
    spec = _spec(multi=True, xp=8000)  # two classes
    spec.pending_level_up = {"fighter": 6, "magic_user": 3}
    cancel_pending_level_up(spec, "fighter")
    assert spec.pending_level_up == {"magic_user": 3}


def test_cancel_pending_level_up_is_idempotent(data):
    """Cancelling a class with no pending entry is a no-op (no KeyError)."""
    from aose.engine.leveling import cancel_pending_level_up
    spec = _spec()
    assert spec.pending_level_up == {}
    cancel_pending_level_up(spec, "fighter")  # must not raise
    assert spec.pending_level_up == {}


def test_advancement_current_threshold_l1_is_zero(data):
    """L1 characters: current_threshold is 0 (display floor)."""
    spec = _spec(level=1, xp=500)
    adv = class_advancement(spec, data, spec.classes[0])
    assert adv.current_threshold == 0


def test_advancement_current_threshold_matches_progression(data):
    """At L3 the current_threshold equals progression[3].xp_required."""
    spec = _spec(level=3, xp=5000, hp_rolls=[8, 8, 8])
    cls = data.classes["fighter"]
    expected = cls.progression[3].xp_required
    adv = class_advancement(spec, data, spec.classes[0])
    assert adv.current_threshold == expected


def test_advancement_current_threshold_at_max_level(data):
    """At max level, current_threshold still reads the current level's floor."""
    spec = _spec(level=14, xp=999999, hp_rolls=[8] * 14)
    cls = data.classes["fighter"]
    expected = cls.progression[14].xp_required
    adv = class_advancement(spec, data, spec.classes[0])
    assert adv.current_threshold == expected
    assert adv.at_max is True


def test_pending_level_up_defaults_empty_and_roundtrips(data, tmp_path):
    """The new pending_level_up dict defaults to empty and survives save/load."""
    from aose.characters import save_character, load_character
    spec = _spec()
    assert spec.pending_level_up == {}
    spec.pending_level_up["fighter"] = 5
    cdir = tmp_path / "chars"
    save_character("pendtest", spec, cdir)
    reloaded = load_character("pendtest", cdir)
    assert reloaded.pending_level_up == {"fighter": 5}


def test_level_up_then_drain_round_trips_max_hp(data):
    # Start at name level (9 rolls), record max HP, level to 10 (+2 fixed),
    # then drain back to 9. Max HP must return to the original value and the
    # roll list must be intact.
    spec = _fighter_spec(9, [8] * 9)
    spec.classes[0].xp = 360000
    before = max_hp(spec, data)          # 81

    level_up(spec, data, "fighter")      # -> L10, +2 fixed, no roll
    assert max_hp(spec, data) == before + 2

    from aose.engine.energy_drain import energy_drain
    energy_drain(spec, data, 1, "new_min")   # -> L9
    assert spec.classes[0].level == 9
    assert spec.classes[0].hp_rolls == [8] * 9
    assert max_hp(spec, data) == before
