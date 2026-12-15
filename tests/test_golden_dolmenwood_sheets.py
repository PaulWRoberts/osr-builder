"""The Dolmenwood gate (plan 2a Task 13): every golden Dolmenwood sheet is what
it was when the pack's characters landed. Regenerate deliberately with
AOSE_UPDATE_GOLDEN=1 and read the diff. The OSE goldens are separate
(``test_golden_sheets.py``)."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from aose.data.games import Games
from aose.models import RuleSet
from aose.paths import DATA_ROOT
from tests.golden_specs import (
    DW_RESEARCH_KEY, DW_RESEARCH_SPELL, DW_RETAINERS_KEY, dw_pair_allowed,
    golden_dolmenwood_specs,
)
from tests.test_golden_sheets import _check, _rewrite, _sheet

GOLDEN = Path(__file__).parent / "golden" / "dolmenwood_sheets.json"


@pytest.fixture(scope="module")
def dw():
    return Games.load(DATA_ROOT).get("dolmenwood")


def test_golden_dolmenwood_sheets_unchanged(dw):
    actual = {k: _sheet(s, dw) for k, s in golden_dolmenwood_specs(dw).items()}
    if os.environ.get("AOSE_UPDATE_GOLDEN") == "1":
        _rewrite(actual, GOLDEN)
        pytest.skip("golden Dolmenwood sheets rewritten")
    _check(actual, GOLDEN)


def test_golden_dolmenwood_specs_cover_every_kindred_and_class(dw):
    specs = golden_dolmenwood_specs(dw)
    ruleset = RuleSet(game="dolmenwood")
    barred = 0
    for race_id in dw.races:
        for class_id in dw.classes:
            # The wizard's own gate: a kindred-class is played as its own
            # kindred only (DPB p180).
            allowed = dw_pair_allowed(dw, race_id, class_id, ruleset)
            barred += not allowed
            for level in (1, 5):
                assert (f"{race_id}-{class_id}-L{level}" in specs) == allowed
    assert barred  # the fairy kindreds bar the holy classes (DPB p37, p41, p53)
    assert specs["human-fighter-L15"].classes[0].level == 15
    spent = specs["human-thief-L5-expertise"]
    assert spent.ruleset.skill_expertise and sum(spent.expertise_points["thief"].values()) == 10
    a = {k: s.model_dump(mode="json") for k, s in specs.items()}
    b = {k: s.model_dump(mode="json") for k, s in golden_dolmenwood_specs(dw).items()}
    assert a == b


def test_golden_dolmenwood_sheets_spot_values(dw):
    """Values read off the book, so the golden can't be built on a wrong one."""
    specs = golden_dolmenwood_specs(dw)
    sheet = {k: _sheet(specs[k], dw) for k in (
        "human-fighter-L1", "human-fighter-L15", "elf-thief-L1", "breggle-thief-L1",
        "grimalkin-thief-L1", "human-thief-L5-expertise")}
    fighter = sheet["human-fighter-L1"]
    assert fighter["attack_bonus"] == 1                                     # DPB p65
    assert [s["base"] for s in fighter["saves"]] == [12, 13, 14, 15, 16]  # DPB p65
    # 1d8 to Level 10 (8, then nine 2s), CON 13 +1 a Level, then +2 flat a Level.
    assert sheet["human-fighter-L15"]["max_hp"] == (8 + 9 * 2) + 10 * 1 + 5 * 2
    assert sheet["human-fighter-L15"]["attack_bonus"] == 10
    assert sheet["elf-thief-L1"]["lifespan"] is None                        # DPB p37: immortal
    assert sheet["breggle-thief-L1"]["movement_encounter"] == 40            # DPB p17: Speed 40
    grim = sheet["grimalkin-thief-L1"]
    assert (grim["race_size"], grim["race_creature_type"]) == ("Small", "Fairy")  # DPB p41
    assert grim["attack_bonus"] == 0                                        # DPB p75
    skills = {s["id"]: s["target"] for s in sheet["human-thief-L5-expertise"]["skills"]}
    assert (skills["climb_wall"], skills["pick_lock"], skills["stealth"]) == (3, 4, 4)


def test_golden_dolmenwood_caster_spot_values(dw):
    """The Phase 3a casters, read off the book (plan 3a Task 8)."""
    specs = golden_dolmenwood_specs(dw)
    magician = _sheet(specs["human-magician-L5"], dw)
    (block,) = magician["spells"]
    assert {g["level"]: g["cap"] for g in block["slot_groups"]} == {1: 2, 2: 2, 3: 1}  # DPB p73
    friar = _sheet(specs["human-friar-L1"], dw)
    # Unarmoured 10, DEX 13 +1, Armour of Faith +2 at Level 1 (DPB p66-67).
    assert specs["human-friar-L1"].abilities["DEX"] == 13
    assert friar["ac_ascending"] == 10 + 1 + 2
    bard = {s["id"]: s["target"] for s in _sheet(specs["human-bard-L1"], dw)["skills"]}
    assert (bard["decipher_document"], bard["legerdemain"], bard["listen"],
            bard["monster_lore"]) == (6, 6, 5, 5)                            # DPB p58


def test_golden_dolmenwood_research_spot_values(dw):
    """Phase 3r: the researched magician's own spell is known and written into a
    book (DPB p78, A74); the spell failed at study isn't known."""
    spec = golden_dolmenwood_specs(dw)[DW_RESEARCH_KEY]
    sheet = _sheet(spec, dw)
    (block,) = sheet["spells"]
    assert DW_RESEARCH_SPELL in [s["name"] for s in block["known"]]
    books = {b["name"]: [e["name"] for e in b["entries"]] for b in sheet["spell_sources"]}
    assert books["Fen Folio"] == [DW_RESEARCH_SPELL]
    (failed,) = spec.classes[0].study_failed
    assert failed not in spec.classes[0].spellbook
    (project,) = spec.research
    assert (project.weeks, project.gp, project.weeks_done, project.outcome) == (2, 1000, 0, "")


def test_golden_dolmenwood_kit_sheets_spot_values(dw):
    """The two kit-rolled sheets (plan 2b Task 6), checked by hand against the
    book: DPB p19 (the kit), p64 and p68 (class kits), p148-149 (encumbrance)."""
    specs = golden_dolmenwood_specs(dw)
    fighter = _sheet(specs["human-fighter-L1-kit-slots"], dw)
    # Plate 3 + shield 1 + longsword 1 + dagger 1 + pouch gold 1 = 7 equipped
    # (Speed 20); lantern, iron spikes, 2 rations, tinder box, torches, the
    # waterskin and the sack not in use (no hand is free: packed away, fix wave
    # I5) = 8 stowed (DPB p149).
    slots = fighter["slot_encumbrance"]
    assert (slots["equipped"], slots["packed"], fighter["movement_encounter"]) == (7, 8, 20)
    assert fighter["ac_ascending"] == 16 + 1 + 1                           # plate, shield, DEX 13
    hunter_spec = specs["grimalkin-hunter-L1-kit"]
    ids = {i.catalog_id for i in hunter_spec.items}
    assert "shortbow" in ids and "longbow" not in ids                       # DPB p68, Small
    pack = next(c.instance_id for c in hunter_spec.containers if c.catalog_id == "backpack")
    packed = {i.catalog_id: i.count for i in hunter_spec.items
              if i.location.kind == "container" and i.location.id == pack}
    assert packed == {"rations_preserved": 2, "tinder_box": 1, "waterskin": 1}  # DPB p19
    hunter = _sheet(hunter_spec, dw)
    # 689 coins (gear p116-118, 9 gp in the pouch): 601-800 is Speed 20 (DPB p148).
    assert (hunter["carried_weight_cn"], hunter["movement_encounter"]) == (689, 20)


def test_golden_dolmenwood_retainers_spot_values(dw):
    """Phase 4a: the fighter's company, read off the book. Townsfolk on a Mean
    wage take 2sp a day and no share, earn no XP and carry nothing (DPB p134-135);
    a hired magician carries one of the six premade books (p72); an elf
    enchanter on a Decent offer takes a two-thirds share and has its kindred
    glamour rolled (p35, p92)."""
    spec = golden_dolmenwood_specs(dw)[DW_RETAINERS_KEY]
    sheet = _sheet(spec, dw)
    folk, magician, enchanter = sheet["companions"]["retainers"]
    assert (folk["terms_text"], folk["offer"], folk["earns_xp"]) == (
        "0.2gp a day \u00b7 no share", "mean", False)
    assert folk["inventory"] == []
    assert (magician["terms_text"], magician["offer"]) == ("no fee \u00b7 half share", "standard")
    (book,) = magician["sheet"]["spell_sources"]
    premade = {b.name: b.spell_ids for b in dw.classes["magician"].starting_spell_books.books}
    assert [e["spell_id"] for e in book["entries"]] == premade[book["name"]]
    assert (enchanter["terms_text"], enchanter["offer"]) == ("no fee \u00b7 two-thirds share", "decent")
    elf = spec.retainers[2].spec
    assert len(elf.feature_choices["kindred_glamour"]) == 1
    assert sheet["companions"]["daily_gp"] == 0.2
