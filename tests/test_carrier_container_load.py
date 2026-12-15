"""A container stowed on an animal or vessel counts toward that carrier's load:
its own weight plus (scaled) everything inside it."""

import pytest

from aose.data.loader import GameData
from aose.engine import companions, storage
from aose.engine.storage import StorageError
from aose.models import (AnimalInstance, CharacterSpec, ClassEntry, CoinStack,
                         ContainerInstance, ItemInstance, VehicleInstance)
from aose.models.storage import StorageLocation
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))
CARRIED = StorageLocation(kind="carried")
MULE = StorageLocation(kind="animal", id="a1")
HOLD = StorageLocation(kind="vehicle", id="v1")
CHEST = StorageLocation(kind="container", id="k1")


def _spec(*, vessel=None, coins=(), containers=(), items=(), **vehicle):
    return CharacterSpec(
        name="Porter",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        alignment="neutral",
        coins=list(coins),
        items=list(items),
        containers=list(containers),
        animals=[AnimalInstance(instance_id="a1", catalog_id="mule")],
        vehicles=([VehicleInstance(instance_id="v1", catalog_id=vessel,
                                   hull_max=vehicle.pop("hull_max", 10), **vehicle)]
                  if vessel else []),
    )


def _chest(loc, cid="chest_wooden_large"):
    return ContainerInstance(instance_id="k1", catalog_id=cid, location=loc)


def _cp(n, loc):
    return CoinStack(denom="cp", count=n, location=loc)


def test_location_load_counts_a_loaded_container_on_a_carrier():
    spec = _spec(vessel="longship", hull_max=80,
                 containers=[_chest(HOLD)], coins=[_cp(1000, CHEST), _cp(500, HOLD)])
    assert storage.location_load_cn(spec, HOLD, DATA) == 1500
    assert companions.vehicle_load_cn(spec, spec.vehicles[0], DATA) == 1500


def test_animal_load_counts_its_saddle_bags():
    bags = ContainerInstance(instance_id="k1", catalog_id="saddle_bags", location=MULE)
    spec = _spec(containers=[bags], coins=[_cp(300, CHEST)])
    assert companions.animal_load_cn(spec, spec.animals[0], DATA) == 300


def test_mule_with_a_loaded_sack_is_over_capacity():
    spec = _spec(containers=[_chest(MULE)], coins=[_cp(1000, CHEST), _cp(3500, MULE)])
    status = companions.animal_status(spec, spec.animals[0], DATA)   # mule: 4,000
    assert (status.state, status.over_by_cn) == ("over_capacity", 500)


def test_a_loaded_container_aboard_counts_toward_the_vessel():
    spec = _spec(vessel="raft_professional", containers=[_chest(CARRIED)],
                 coins=[_cp(1000, CHEST), _cp(9500, HOLD)])   # raft holds 10,000
    storage.move_container(spec, "k1", HOLD, DATA)            # soft cap: allowed
    status = companions.vehicle_status(spec, spec.vehicles[0], DATA)
    assert (status.load_cn, status.state, status.over_by_cn) == (10500, "over_capacity", 500)


def test_filling_a_container_aboard_raises_the_vessel_load():
    spec = _spec(vessel="raft_professional", containers=[_chest(HOLD)],
                 coins=[_cp(9800, HOLD), _cp(500, CARRIED)])
    storage.move_coins(spec, "cp", CARRIED, CHEST, 500, data=DATA)
    assert storage.location_load_cn(spec, HOLD, DATA) == 10300


def test_container_keeps_its_own_hard_cap_aboard():
    spec = _spec(vessel="longship", hull_max=80, containers=[_chest(HOLD)],
                 coins=[_cp(1000, CHEST), _cp(1, CARRIED)])           # chest holds 1,000
    with pytest.raises(StorageError, match="full"):
        storage.move_coins(spec, "cp", CARRIED, CHEST, 1, data=DATA)


def test_raft_shrunk_below_a_loaded_chest_is_over_capacity():
    spec = _spec(vessel="raft_professional", sections=2, containers=[_chest(HOLD)],
                 coins=[_cp(1000, CHEST), _cp(9500, HOLD)])
    companions.set_sections(spec, "v1", 1, DATA)
    assert companions.vehicle_status(spec, spec.vehicles[0], DATA).over_by_cn == 500


def test_catapult_beside_a_loaded_chest_counts_both():
    spec = _spec(vessel="longship", hull_max=80, containers=[_chest(HOLD)],
                 coins=[_cp(1000, CHEST), _cp(29500, HOLD)],
                 items=[ItemInstance(instance_id="c1", catalog_id="catapult")])
    companions.mount_weapon(spec, "v1", "c1", DATA)
    assert companions.vehicle_status(spec, spec.vehicles[0], DATA).over_by_cn == 500


def test_carried_and_stashed_loads_are_unchanged():
    """PC encumbrance weighs carried containers itself (encumbrance.py); the raw
    location load of Carried must not start double-counting them."""
    spec = _spec(containers=[_chest(CARRIED)], coins=[_cp(1000, CHEST), _cp(7, CARRIED)])
    assert storage.location_load_cn(spec, CARRIED, DATA) == 7
