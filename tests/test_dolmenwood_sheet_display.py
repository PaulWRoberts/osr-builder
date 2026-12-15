"""How a Dolmenwood sheet presents its numbers (the Phase 2a fix wave): AC in the
game's own system, Speed and Travel Points, encumbrance text, damage strings and
the notes on traits. Each value is checked against the Dolmenwood Player's Book
(DPB; book page). Every switch defaults to OSE's output, checked here too."""
import pytest

from aose.data.games import Games, pinned_spec
from aose.models import CharacterSpec, ClassEntry, ItemInstance, RuleSet
from aose.paths import DATA_ROOT
from aose.sheet.view import build_sheet

ABILITIES = {"STR": 13, "INT": 10, "WIS": 10, "DEX": 13, "CON": 10, "CHA": 10}


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


@pytest.fixture(scope="module")
def ose(games):
    return games.get("ose")


def _dw(data, class_id="fighter", level=1, *, race="human", items=(), rules=None,
        abilities=None, **kw):
    base = dict(
        name="T", abilities=dict(abilities or ABILITIES), race_id=race,
        alignment="neutral",
        classes=[ClassEntry(class_id=class_id, level=level,
                            hp_rolls=([8] + [5] * 9)[:min(level, 10)])],
        ruleset=RuleSet(game="dolmenwood", **(rules or {})),
        items=[ItemInstance(instance_id=f"i_{cid}", catalog_id=cid, equip=slot)
               for cid, slot in items],
    )
    base.update(kw)
    return pinned_spec(CharacterSpec(**base), data)


def _ose(data, class_id="fighter", *, race="human", items=(), rules=None, abilities=None):
    return CharacterSpec(
        name="T", abilities=dict(abilities or ABILITIES), race_id=race,
        alignment="neutral",
        classes=[ClassEntry(class_id=class_id, level=1, hp_rolls=[8])],
        ruleset=RuleSet(**(rules or {})),
        items=[ItemInstance(instance_id=f"i_{cid}", catalog_id=cid, equip=slot)
               for cid, slot in items])


# --- C1: AC in the character's own system ---------------------------------

def test_dw_ac_breakdown_reads_ascending(dw):
    """DPB p118: leather is AC 12; p19: unarmoured AC is 10 plus DEX."""
    sheet = build_sheet(_dw(dw, race="breggle", items=[("leather_armour", "armor")]), dw)
    assert sheet.ac_lines[0].effect == "AC 12"
    assert sheet.ac_ascending == 14          # 12 + DEX 1 + fur 1
    card = next(r for g in sheet.inventory_groups for r in g.equipped
                if r.id == "leather_armour").detail
    assert next(s.value for s in card.stats if s.label == "AC") == "12 [7]"
    bare = build_sheet(_dw(dw), dw)
    assert bare.ac_lines[0].effect == "AC 10"


def test_ose_ac_breakdown_follows_the_ruleset(ose):
    leather = [("leather_armor", "armor")]
    desc = build_sheet(_ose(ose, items=leather), ose)
    assert desc.ac_lines[0].effect == "AC 7"
    asc = build_sheet(_ose(ose, items=leather, rules={"ac_system": "ascending"}), ose)
    assert asc.ac_lines[0].effect == "AC 12"


def test_payload_says_when_the_pack_pins_the_ac_system(dw, ose):
    assert dw.game.payload()["ac_system_pinned"] is True
    assert ose.game.payload()["ac_system_pinned"] is False


# --- C2: Speed and Travel Points ------------------------------------------

def test_dw_overland_is_travel_points(dw, ose):
    """DPB p147: Overland Travel is Speed / 5 Travel Points per day."""
    sheet = build_sheet(_dw(dw), dw)
    assert sheet.movement_encounter == 40
    assert sheet.movement_overland == 8
    assert dw.game.payload()["overland"] == "travel_points"
    assert build_sheet(_ose(ose), ose).movement_overland == 24     # miles, as before
    assert ose.game.payload()["overland"] == "miles"


def test_dw_weight_table_reads_speed(dw, ose):
    """DPB p148: the weight bands give Speed 40 / 30 / 20 / 10."""
    table = build_sheet(_dw(dw, rules={"encumbrance": "detailed"}), dw).encumbrance_table
    assert table.columns == ["Speed"]
    assert [r.movements for r in table.rows] == [[40], [30], [20], [10]]
    ose_table = build_sheet(_ose(ose, rules={"encumbrance": "detailed"}), ose).encumbrance_table
    assert [r.movements for r in ose_table.rows] == [[120], [90], [60], [30]]


def test_dw_basic_table_takes_the_books_rows(dw, ose):
    """DPB p148: Armour Bulk None / Light / Medium or Heavy; chainmail (Medium)
    is the third row."""
    spec = _dw(dw, items=[("chainmail", "armor")], rules={"encumbrance": "basic"})
    table = build_sheet(spec, dw).encumbrance_table
    assert [r.label for r in table.rows] == ["None", "Light", "Medium or Heavy"]
    assert table.columns == ["Without Treasure", "With Treasure"]
    assert [r.movements for r in table.rows] == [[40, 30], [30, 20], [20, 10]]
    assert [r.is_current_row for r in table.rows] == [False, False, True]
    ose_table = build_sheet(_ose(ose, rules={"encumbrance": "basic"}), ose).encumbrance_table
    assert [r.label for r in ose_table.rows] == ["Unarmoured", "Light armour", "Heavy armour"]
    assert ose_table.columns == ["Without Treasure", "Carrying Treasure"]
    assert ose_table.rows[0].movements == [120, 90]


# --- C3: the Detailed encumbrance text ------------------------------------

def test_dw_detailed_text_weighs_gear_by_item(dw, ose):
    text = build_sheet(_dw(dw, rules={"encumbrance": "detailed"}), dw).encumbrance_description
    assert "flat" not in text
    assert "adventuring gear by each item's weight" in text
    assert build_sheet(_ose(ose, rules={"encumbrance": "detailed"}), ose).encumbrance_description == (
        "Movement is set by total weight: armour and weapons by listed weight, "
        "miscellaneous gear as a flat 80 cn, plus all treasure.")


# --- I3: a thrown weapon's melee row and thrown figure --------------------

def _row(sheet, weapon_id):
    return next(a for a in sheet.attacks if a.weapon_id == weapon_id)


def test_dw_hunter_dagger_melee_and_thrown(dw):
    """DPB p23: STR to melee attack and damage; DEX to missile attack rolls,
    not damage. The hunter's missile +1 (DPB p68) is the thrown figure's."""
    abilities = {"STR": 8, "INT": 10, "WIS": 10, "DEX": 16, "CON": 10, "CHA": 10}
    sheet = build_sheet(_dw(dw, "hunter", abilities=abilities,
                            items=[("dagger", "main_hand")]), dw)
    row = _row(sheet, "dagger")
    assert (row.to_hit_ascending, row.damage) == (0, "1d4-1")     # +1, STR −1
    assert row.range_ft is None
    assert row.thrown is not None
    assert (row.thrown.to_hit_ascending, row.thrown.damage) == (4, "1d4")  # +1, DEX +2, missile +1
    assert row.thrown.range_ft == (10, 20, 30) and row.thrown.label == "thrown"   # DPB p118


def test_ose_halfling_missile_bonus_goes_to_the_thrown_dagger(ose):
    """OSE halflings' +1 missile attack (PB p38) is the thrown figure's only."""
    sheet = build_sheet(_ose(ose, race="halfling", items=[("dagger", "main_hand")]), ose)
    row = _row(sheet, "dagger")
    # THAC0 19 (+0), STR 13 +1 melee; DEX 13 +1 and the racial +1 thrown.
    assert (row.to_hit_ascending, row.thrown.to_hit_ascending) == (1, 2)
    assert row.damage == "1d6+1" and row.thrown.damage == "1d6"


def test_a_pure_missile_or_melee_weapon_has_no_thrown_figure(ose):
    sheet = build_sheet(_ose(ose, items=[("short_bow", "main_hand")]), ose)
    bow = _row(sheet, "short_bow")
    assert bow.thrown is None and bow.range_ft == (50, 100, 150)
    assert "thrown" not in bow.model_dump()       # omitted, so OSE sheets don't move


# --- M1: a banded damage constant folds into the modifier ------------------

def test_format_damage_folds_a_constant():
    from aose.engine.detail import format_damage
    assert format_damage("1d4+1", 1) == "1d4+2"
    assert format_damage("1d6+2", -1) == "1d6+1"
    assert format_damage("1d4+1", -1) == "1d4"
    assert format_damage("1d4+1", 0) == "1d4+1"
    assert format_damage("1d8", 2) == "1d8+2"
    assert format_damage("1d4+1", 1, halved=True) == "½(1d4+2)"


def test_breggle_horns_read_folded(dw):
    """DPB p33: horns 1d4+1 from Level 3 (STR 13 adds 1)."""
    sheet = build_sheet(_dw(dw, race="breggle", level=5), dw)
    horns = next(a for a in sheet.attacks if "orn" in a.name)
    assert horns.damage == "1d4+2"


def test_versatile_two_handed_row_keeps_its_modifiers(ose):
    """CC3's bastard sword: 1d6+1 one-handed, 1d8+1 two-handed, plus STR."""
    spec = _ose(ose, items=[("bastard_sword", "main_hand")],
                rules={"variable_weapon_damage": True})
    rows = {a.name: a.damage for a in build_sheet(spec, ose).attacks}
    assert rows["Bastard Sword"] == "1d6+2"
    assert rows["Bastard Sword (Two-handed)"] == "1d8+2"


# --- M2, M3, M4, M5, M9, M10: notes and gear weapons -----------------------

def test_elf_beauty_is_a_conditional_cha_line(dw):
    """DPB p37: +2 CHA with mortals (max 18) never changes the score."""
    sheet = build_sheet(_dw(dw, race="elf"), dw)
    cha = next(a for a in sheet.abilities if a.ability == "CHA")
    assert cha.score == 10 and cha.has_conditional
    assert [(ln.source, ln.effect, ln.note) for ln in cha.lines] == [
        ("Unearthly Beauty", "+2", "when interacting with mortals (maximum 18)")]


def test_human_decisiveness_notes_the_initiative_line(dw, ose):
    """DPB p45: on a tied Initiative Roll, humans act first."""
    assert build_sheet(_dw(dw), dw).initiative_notes == ["Decisiveness: wins tied initiative"]
    assert build_sheet(_dw(dw, race="elf"), dw).initiative_notes == []
    assert "initiative_notes" not in build_sheet(_ose(ose), ose).model_dump()


def _carrying(data, race, carried, **kw):
    spec = _dw(data, race=race, **kw)
    spec.items += [ItemInstance(instance_id=f"c_{c}", catalog_id=c) for c in carried]
    return build_sheet(spec, data)


def test_woodgrue_instrument_row_needs_an_instrument(dw):
    """DPB p53: a woodgrue can use a musical instrument as a 1d4 melee weapon."""
    def rows(sheet):
        return [a.name for a in sheet.attacks]
    assert "Musical instrument" not in rows(_carrying(dw, "woodgrue", []))
    with_one = _carrying(dw, "woodgrue", ["musical_instrument_wind"])
    row = next(a for a in with_one.attacks if a.name == "Musical instrument")
    assert row.damage == "1d4+1"                      # STR 13


def test_carried_torch_and_flasks_get_attack_rows(dw):
    """DPB p118: a flaming torch is a 1d4 Medium melee weapon; holy water and
    burning oil are thrown 1d8 (10/30/50)."""
    sheet = _carrying(dw, "human", ["torches", "oil_flask", "holy_water"])
    rows = {a.name: a for a in sheet.attacks}
    torch = rows["Torch (flaming)"]
    assert (torch.melee, torch.to_hit_ascending, torch.damage) == (True, 2, "1d4+1")
    oil = rows["Oil (flask, burning)"]
    assert (oil.ranged, oil.to_hit_ascending, oil.damage, oil.range_ft) == (
        True, 2, "1d8", (10, 30, 50))                  # +1 Attack, DEX +1, no STR
    assert "Holy Water (vial)" in rows
    assert "Torch (flaming)" not in {a.name for a in build_sheet(_dw(dw), dw).attacks}


def test_immortal_kindred_says_so(dw, ose):
    """DPB p37, p41: elves and grimalkins have no lifespan."""
    assert build_sheet(_dw(dw, race="elf"), dw).immortal is True
    assert build_sheet(_dw(dw), dw).immortal is False
    assert "immortal" not in build_sheet(_ose(ose), ose).model_dump()


def test_situational_notes_read_as_written(dw):
    thief = build_sheet(_dw(dw, "thief"), dw)
    assert [ln.note for ln in thief.attack_lines if ln.conditional] == [
        "from behind, unaware target"]


def test_spend_picker_says_when_a_point_changes_nothing(dw):
    """A63: a Dolmenwood thief's Listen is the better of its class target and
    its kindred's (elf Target 5, DPB p37), so a first point there changes
    nothing; it stays allowed and says why."""
    from aose.engine.skills import skills_detail
    spec = _dw(dw, "thief", race="elf", rules={"skill_expertise": True})
    rows = {r.id: r for r in skills_detail(spec, dw)}
    assert (rows["listen"].display, rows["listen"].next_display) == ("Target 5", "Target 5")
    assert rows["listen"].next_note == "no change until above Elf Target 5"
    assert (rows["stealth"].next_display, rows["stealth"].next_note) == ("Target 5", None)
    assert "next_note" not in rows["stealth"].model_dump()
