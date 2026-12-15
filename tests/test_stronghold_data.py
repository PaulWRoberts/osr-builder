"""Stronghold book data and the classes that may build one."""
from pathlib import Path

import pytest
from pydantic import ValidationError

from aose.data.loader import GameData
from aose.models import StrongholdGrant

from aose.paths import game_dir

DATA_DIR = game_dir("ose")

# Classes whose books let them build a stronghold (or a manor, lodge, academy,
# lair or den). Assassins, barbarians, demon hunters, hearthsingers and rangers
# gain followers or take over a guild instead.
BUILDERS = {
    "acolyte", "acrobat", "arcane_bard", "bard", "beast_master", "changeling",
    "chaos_knight", "cleric", "cultist", "dragonborn", "drow", "druid", "duergar",
    "dwarf", "dwarf_brewmaster", "elf", "fighter", "gargantua", "gnome", "goblin",
    "half_elf", "half_orc", "halfling", "halfling_reeve", "hephaestan",
    "illusionist", "kineticist", "knight", "mage", "magic_user", "mutoid",
    "mycelian", "paladin", "ratling", "svirfneblin", "thief", "tiefling",
    "tiefling_demonic_grimoire", "wood_elf",
}
HALF_PRICE = {"acolyte", "cleric", "cultist", "drow"}


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def grants(data):
    return {cid: f for cid, c in data.classes.items() for f in c.features if f.stronghold is not None}


def test_book_data_loads(data):
    r = data.strongholds
    assert r is not None and len(r.structures) == 12 and len(r.interior_features) == 19
    assert {s.id for s in r.structures if s.material == "wood"} == {"civilian_wood", "drawbridge"}
    assert r.structure(r.wall_id).per == "100ft" and r.structure(r.moat_id).per == "100ft"


def test_the_builders_and_their_discounts(data):
    found = grants(data)
    assert set(found) == BUILDERS
    assert {cid for cid, f in found.items() if f.stronghold.price_factor < 1} == HALF_PRICE
    for cid in HALF_PRICE:
        assert found[cid].stronghold.price_factor == 0.5 and found[cid].stronghold.price_condition
    assert found["cleric"].gained_at_level == 9
    assert found["fighter"].gained_at_level == 1 and found["knight"].gained_at_level == 3
    assert found["druid"].gained_at_level == 12 and found["half_elf"].gained_at_level == 9


def test_a_discount_needs_its_condition():
    with pytest.raises(ValidationError):
        StrongholdGrant(price_factor=0.5)
    with pytest.raises(ValidationError):
        StrongholdGrant(price_factor=0)
    assert StrongholdGrant().price_factor == 1.0
