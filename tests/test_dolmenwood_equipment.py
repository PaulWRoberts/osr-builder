"""Dolmenwood's weapons, armour, ammunition and adventuring gear, imported from
the Dolmenwood Player's Book (book pp116-119, PDF 118-121; plan 2a Task 9).
Spot values are checked against the book; sheet values come through
``build_sheet``.

The sheet tests borrow OSE's fighter (the kit is under test, not the class)."""
import copy

import pytest

from aose.data.games import Games, pinned_spec
from aose.engine.features import kindred_bar
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT
from aose.sheet.view import build_sheet
from tests._itemhelp import coerce_equipment


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


@pytest.fixture(scope="module")
def dw_fighter(games, dw):
    data = copy.copy(dw)
    data.classes = {**dw.classes, "fighter": games.get("ose").classes["fighter"]}
    return data


def _spec(data, race_id, **kw):
    base = dict(
        name="T",
        abilities={"STR": 13, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id=race_id,
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        ruleset=RuleSet(game="dolmenwood"),
    )
    base.update(kw)
    coerce_equipment(base)
    return pinned_spec(CharacterSpec(**base), data)


# --- the catalogue (DW p116-118) -------------------------------------------

def test_weapon_sizes_and_hands(dw):
    w = dw.items
    assert (w["dagger"].size, w["longsword"].size, w["lance"].size, w["longbow"].size) == (
        "small", "medium", "large", "large")
    assert w["longbow"].hands == 2 and w["shortbow"].hands == 2
    assert w["longbow"].ranged and w["longsword"].melee
    assert (w["longbow"].range_short, w["longbow"].range_medium, w["longbow"].range_long) == (
        70, 140, 210)
    assert w["spear"].melee and w["spear"].ranged and w["spear"].range_long == 60
    assert {q.id for q in w["crossbow"].qualities} == {
        "armour_piercing", "missile", "reload", "two_handed"}
    assert {q.id for q in w["lance"].qualities} == {"brace", "charge", "melee", "reach"}
    assert (w["two_handed_sword"].damage.variable, w["polearm"].weight_cn) == ("1d10", 140)


def test_every_weapon_has_a_size_and_known_qualities(dw):
    weapons = [i for i in dw.items.values() if i.item_type == "weapon"]
    # DW p118 lists 20; the flaming torch, holy water and burning oil are gear
    # (p116) whose weapon profile makes them weapons too.
    assert len(weapons) == 17
    gear = [dw.items[i].as_weapon() for i in ("torches", "holy_water", "oil_flask")]
    assert [(w.name, w.damage.variable, w.size) for w in gear] == [
        ("Torch (flaming)", "1d4", "medium"), ("Holy Water (vial)", "1d8", "small"),
        ("Oil (flask, burning)", "1d8", "small")]
    assert all(w.size for w in [*weapons, *gear])
    assert {q.id for w in [*weapons, *gear] for q in w.qualities} <= set(dw.qualities)


def test_armour_ac_and_bulk(dw):
    a = dw.items
    assert {i: (19 - a[i].ac_descending, a[i].weight_class) for i in
            ("leather_armour", "bark_armour", "chainmail", "pinecone_armour", "plate_mail",
             "full_plate")} == {
        "leather_armour": (12, "light"), "bark_armour": (13, "light"),
        "chainmail": (14, "medium"), "pinecone_armour": (15, "medium"),
        "plate_mail": (16, "heavy"), "full_plate": (17, "heavy")}
    assert a["shield"].ac_bonus == 1 and a["shield"].is_shield
    assert (a["full_plate"].cost_gp, 19 - a["full_plate"].untailored_ac_descending) == (1000, 16)


def test_containers(dw):
    assert (dw.items["backpack"].capacity_cn, dw.items["backpack"].weight_cn,
            dw.items["backpack"].cost_gp) == (400, 50, 4)
    assert (dw.items["belt_pouch"].capacity_cn, dw.items["sack"].capacity_cn) == (50, 600)


def test_candles_are_a_bundle_of_ten_weighing_twenty(dw):
    c = dw.items["candles"]
    assert (c.weight_cn, c.bundle_count, c.weight_cn * c.bundle_count) == (2, 10, 20)
    t, s = dw.items["torches"], dw.items["iron_spikes"]
    assert (t.weight_cn, t.bundle_count, t.cost_gp) == (10, 3, 1)
    assert (s.weight_cn, s.bundle_count) == (5, 12)


def test_ammunition_bundles_and_launchers(dw):
    i = dw.items
    assert (i["arrows"].weight_cn, i["arrows"].bundle_count, i["arrows"].cost_gp) == (1, 20, 5)
    assert (i["quarrels"].weight_cn, i["quarrels"].bundle_count, i["quarrels"].cost_gp) == (
        1, 20, 10)
    assert (i["sling_stones"].cost_gp, i["sling_stones"].weight_cn) == (0, 1)
    assert set(i["longbow"].accepts_ammo) == set(i["arrows"].groups)
    assert set(i["crossbow"].accepts_ammo) == set(i["quarrels"].groups)
    assert set(i["sling"].accepts_ammo) == set(i["sling_stones"].groups)


def test_no_item_is_priced_in_electrum(dw):
    # DW p116: gold, silver, copper and pellucidium; no electrum. Every catalogue
    # price is gp-denominated and whole in copper.
    assert {c.id for c in dw.game.currency} == {"pp", "gp", "sp", "cp"}
    for item in dw.items.values():
        assert round(item.cost_gp * 100, 6) == int(round(item.cost_gp * 100)), item.id


def test_ose_catalogue_is_untouched(games):
    ose = games.get("ose")
    assert "longsword" not in ose.items and "sword" in ose.items


# --- on the sheet ----------------------------------------------------------

def test_a_small_kindred_is_refused_the_lance_and_longbow(dw):
    bar = kindred_bar(_spec(dw, "grimalkin"), dw)
    assert bar.refuses(dw.items["lance"]) and bar.refuses(dw.items["longbow"])
    assert not bar.refuses(dw.items["shortbow"]) and not bar.refuses(dw.items["dagger"])
    assert bar.reason(dw.items["two_handed_sword"]) == "Grimalkins can't use Large weapons."
    assert not kindred_bar(_spec(dw, "human"), dw).refuses(dw.items["lance"])


def test_longsword_damage_and_qualities_on_the_sheet(dw_fighter):
    sheet = build_sheet(_spec(dw_fighter, "human", inventory=["longsword"],
                              equipped={"main_hand": "longsword"}), dw_fighter)
    sword = next(p for p in sheet.attacks if p.weapon_id == "longsword")
    assert sword.melee and not sword.ranged
    assert sword.damage == "1d8+1"   # DW p118 1d8; STR 13 +1 to melee
    assert [q.id for q in sheet.weapon_qualities_reference] == ["melee"]


def test_chainmail_and_shield_ac_on_the_sheet(dw_fighter):
    sheet = build_sheet(_spec(dw_fighter, "human", inventory=["chainmail", "shield"],
                              equipped={"armor": "chainmail", "off_hand": "shield"}),
                        dw_fighter)
    assert sheet.ac_ascending == 15   # chainmail AC 14 + shield +1 (DW p118)
