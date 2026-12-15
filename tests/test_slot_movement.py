import pytest

from aose.engine.encumbrance import effective_movement
from aose.engine.slots import band_index, carried_load
from aose.models import MagicItemInstance
from tests.slot_helpers import dw, hero, inside, item, morgan, ose, pack


def test_band_index():
    assert [band_index(n, [3, 5, 7, 9]) for n in (0, 3, 4, 9, 10)] == [0, 0, 1, 3, None]


def test_morgan_moves_60_on_both_packs():          # CC2 p29
    assert effective_movement(morgan(ose()), ose()) == 60
    assert effective_movement(morgan(dw()), dw()) == 60


def test_ten_equipped_stops_ose_but_not_dw():       # 8-9 vs 8-10
    for data, expected in ((ose(), 0), (dw(), 30)):
        assert effective_movement(hero(data, items=[item("crowbar", 10)]), data) == expected


def test_seventeen_packed_cannot_move():
    data = ose()
    spec = hero(data, containers=[pack("backpack", "bp")], items=[item("crowbar", 17, at=inside("bp"))])
    assert effective_movement(spec, data) == 0
    spec.items[0].count = 16
    assert effective_movement(spec, data) == 30


@pytest.mark.parametrize("str_score, option, packed, expected", [
    (16, True, 12, 120),   # CC2 p29: STR 16 (+2) carries 12 packed at 120'
    (16, False, 12, 90),
    (16, True, 18, 30),
    (16, True, 19, 0),
    (3, True, 7, 120),     # STR 3 (-3): bands 7 / 9 / 11 / 13
    (3, True, 8, 90),
    (3, True, 14, 0),
])
def test_str_option(str_score, option, packed, expected):
    data = ose()
    spec = hero(data, str_score=str_score, str_option=option, containers=[pack("backpack", "bp")],
                items=[item("crowbar", packed, at=inside("bp"))])
    assert effective_movement(spec, data) == expected


def test_str_option_ignored_outside_slots():       # Review Focus 5
    data = ose()
    for mode in ("basic", "detailed"):
        on = morgan(data, encumbrance=mode, str_score=18, str_option=True)
        off = morgan(data, encumbrance=mode, str_score=18)
        assert effective_movement(on, data) == effective_movement(off, data)


def test_gauntlets_give_no_slot_room():            # their extra capacity is detailed-only
    data = ose()
    spec = morgan(data, magic=[MagicItemInstance(
        instance_id="g", catalog_id="gauntlets_of_ogre_power", equipped=True)])
    assert carried_load(spec, data).equipped == 7 and effective_movement(spec, data) == 60
    spec.items.append(item("dagger"))
    assert effective_movement(spec, data) == 30


def test_weakened_halves_slot_movement():
    data = ose()
    spec = morgan(data)
    spec.weakened = True
    assert effective_movement(spec, data) == 30
