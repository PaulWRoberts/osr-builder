from aose.engine import companions
from aose.engine.companions import CarrierSlots
from aose.engine.storage import move_targets
from aose.models import CoinStack
from aose.models.omit import OmitWhen
from aose.models.storage import StorageLocation
from tests.slot_helpers import hero, inside, item, ose, pack


def _horse(spec, data, crowbars):
    spec.animals = companions.add_free_animal([], "riding_horse", data)
    horse = spec.animals[0]
    spec.items.append(item("crowbar", crowbars, at=StorageLocation(kind="animal", id=horse.instance_id)))
    return horse


def test_riding_horse_carries_30_then_60_items():      # CC2 p29
    data = ose()
    spec = hero(data)
    horse = _horse(spec, data, 31)
    status = companions.animal_status(spec, horse, data)
    assert status.state == "encumbered"
    assert status.slots == CarrierSlots(load=31, capacity=60, unencumbered=30, over_by=0)
    spec.items[-1].count = 61
    status = companions.animal_status(spec, horse, data)
    assert status.state == "over_capacity" and status.slots.over_by == 1
    labels = [t["label"] for t in move_targets(spec, data)]
    assert "Riding horse (over capacity by 1 item)" in labels


def test_a_pack_on_the_horse_counts_with_no_split():
    data = ose()
    spec = hero(data)
    horse = _horse(spec, data, 20)
    spec.containers.append(pack("backpack", "hb", at=StorageLocation(kind="animal", id=horse.instance_id)))
    spec.items.append(item("crowbar", 15, at=inside("hb")))
    assert companions.animal_status(spec, horse, data).slots.load == 35


def test_canoe_capacity_in_items():                      # 6,000 cn -> 60 items
    data = ose()
    spec = hero(data)
    spec.vehicles = companions.add_free_vehicle([], "canoe", data)
    canoe = spec.vehicles[0]
    spec.coins.append(CoinStack(denom="gp", count=6050,
                                location=StorageLocation(kind="vehicle", id=canoe.instance_id)))
    status = companions.vehicle_status(spec, canoe, data)
    assert (status.slots.load, status.slots.capacity, status.slots.over_by) == (61, 60, 1)
    assert status.state == "over_capacity"


def test_no_slot_figures_outside_slot_mode():
    data = ose()
    spec = hero(data, encumbrance="detailed")
    status = companions.animal_status(spec, _horse(spec, data, 31), data)
    assert status.slots is None and "slots" not in status.model_dump()


def test_an_unhitched_cart_has_no_item_capacity():
    data = ose()
    spec = hero(data)
    spec.vehicles = companions.add_free_vehicle([], "cart", data)
    status = companions.vehicle_status(spec, spec.vehicles[0], data)
    assert status.state == "unhitched" and status.slots == CarrierSlots(
        load=0, capacity=None, unencumbered=None, over_by=0)


def test_omit_when_drops_only_matching_values():
    class Probe(OmitWhen):
        omit_when = {"a": None}
        a: int | None = None
        b: int | None = None
    assert Probe().model_dump() == {"b": None}
    assert Probe(a=1).model_dump() == {"a": 1, "b": None}
