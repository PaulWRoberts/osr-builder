import pytest

from aose.engine import party_stash as ps
from aose.engine.slots import place_slots
from aose.engine.storage import StorageError, move_thing
from aose.models import PartyStash
from tests.slot_helpers import CARRIED, dw, hero, inside, item, ose, pack


def test_dw_backpack_refuses_an_eleventh_slot():
    data = dw()
    spec = hero(data, containers=[pack("backpack", "bp")],
                items=[item("crowbar", 9, at=inside("bp")), item("pole_10ft"), item("lantern")])
    pole, lantern = spec.items[1], spec.items[2]
    with pytest.raises(StorageError, match=r"Backpack is full \(11/10 slots\)"):
        move_thing(spec, "item", pole.instance_id, inside("bp"), data=data)
    assert pole.location == CARRIED
    move_thing(spec, "item", lantern.instance_id, inside("bp"), data=data)   # exactly 10/10
    assert place_slots(spec, inside("bp"), data) == 10


def test_dw_coins_count_against_capacity():
    data = dw()
    spec = hero(data, coins=150, containers=[pack("backpack", "bp")],
                items=[item("crowbar", 9, at=inside("bp"))])
    with pytest.raises(StorageError, match="is full"):
        move_thing(spec, "coin", "gp", inside("bp"), count=150, src=CARRIED, data=data)
    move_thing(spec, "coin", "gp", inside("bp"), count=100, src=CARRIED, data=data)


def test_ose_slot_mode_lifts_the_cn_cap():          # backpack 400 cn; referee judges
    data = ose()
    spec = hero(data, coins=700, containers=[pack("backpack", "bp")])
    move_thing(spec, "coin", "gp", inside("bp"), count=700, src=CARRIED, data=data)
    assert place_slots(spec, inside("bp"), data) == 7


def test_detailed_mode_keeps_the_cn_cap():
    data = ose()
    spec = hero(data, encumbrance="detailed", coins=700, containers=[pack("backpack", "bp")])
    with pytest.raises(StorageError):
        move_thing(spec, "coin", "gp", inside("bp"), count=700, src=CARRIED, data=data)


def test_a_container_already_over_capacity_still_takes_what_adds_nothing():   # review M4
    data = dw()
    spec = hero(data, containers=[pack("backpack", "bp")],
                items=[item("crowbar", 11, at=inside("bp")), item("garlic"), item("crowbar")])
    garlic, crowbar = spec.items[1], spec.items[2]
    move_thing(spec, "item", garlic.instance_id, inside("bp"), data=data)      # tiny: 11 -> 11
    assert garlic.location == inside("bp")
    with pytest.raises(StorageError, match=r"Backpack is full \(12/10 slots\)"):
        move_thing(spec, "item", crowbar.instance_id, inside("bp"), data=data)


def test_party_stash_withdraw_refuses_to_overfill_a_container():   # review I2
    data = dw()
    spec = hero(data, containers=[pack("backpack", "bp")],
                items=[item("crowbar", 10, at=inside("bp"))])
    stash = PartyStash(items=[item("crowbar", 5, at=ps.TOP), item("garlic", at=ps.TOP)])
    with pytest.raises(StorageError, match=r"Backpack is full \(15/10 slots\)"):
        ps.withdraw(spec, stash, "item", stash.items[0].instance_id, inside("bp"), data=data)
    assert [i.count for i in stash.items] == [5, 1]
    assert place_slots(spec, inside("bp"), data) == 10
    ps.withdraw(spec, stash, "item", stash.items[1].instance_id, inside("bp"), data=data)
    assert [i.catalog_id for i in stash.items] == ["crowbar"]
