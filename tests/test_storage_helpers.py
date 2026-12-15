
from aose.characters.storage import new_character_id, safe_character_id
from aose.data.loader import GameData
from aose.engine import storage
from aose.models import CharacterSpec, ClassEntry, CoinStack, GemStack, ContainerInstance, ItemInstance
from aose.models.storage import StorageLocation
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))


def _spec(**kw):
    base = dict(
        name="Loader",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
    )
    base.update(kw)
    return CharacterSpec(**base)


def test_new_character_id_is_path_safe_and_random():
    import re
    first, second = new_character_id(), new_character_id()
    assert re.fullmatch(r"[0-9a-f]{32}", first)
    assert safe_character_id(first) == first
    assert first != second


# ── location_load_cn ─────────────────────────────────────────────────────────

def test_location_load_cn_sums_loose_and_coins_at_a_container():
    here = StorageLocation(kind="container", id="c1")
    sword_cn = DATA.items["sword"].weight_cn
    spec = _spec(
        containers=[ContainerInstance(instance_id="c1", catalog_id="backpack",
                                      location=StorageLocation(kind="carried"))],
        items=[ItemInstance(instance_id="sw1", catalog_id="sword", location=here)],
        coins=[CoinStack(denom="gp", count=7, location=here)],
        gems=[GemStack(instance_id="g1", value=50, count=3, label="", location=here)],
    )
    # sword weight + 7 coins (1cn) + 3 gems (1cn)
    assert storage.location_load_cn(spec, here, DATA) == sword_cn + 7 + 3


def test_location_load_cn_is_zero_for_empty_location():
    loc = StorageLocation(kind="animal", id="zzz")
    assert storage.location_load_cn(_spec(), loc, DATA) == 0


# ── _check_capacity ───────────────────────────────────────────────────────────

import pytest


def test_check_capacity_rejects_overfilling_a_container():
    # belt_pouch capacity_cn == 50; a sword (60 cn) does not fit.
    here = StorageLocation(kind="container", id="p1")
    spec = _spec(containers=[ContainerInstance(
        instance_id="p1", catalog_id="belt_pouch",
        location=StorageLocation(kind="carried"))])
    added = DATA.items["sword"].weight_cn
    with pytest.raises(storage.StorageError):
        storage._check_capacity(spec, here, added, DATA)


def test_check_capacity_allows_fitting_into_a_container():
    here = StorageLocation(kind="container", id="p1")
    spec = _spec(containers=[ContainerInstance(
        instance_id="p1", catalog_id="belt_pouch",
        location=StorageLocation(kind="carried"))])
    storage._check_capacity(spec, here, 10, DATA)  # 10 <= 50, must not raise


def test_check_capacity_never_blocks_carried_stashed_retainer():
    for kind in ("carried", "stashed"):
        storage._check_capacity(_spec(), StorageLocation(kind=kind), 99999, DATA)


from aose.models import AnimalInstance, VehicleInstance


def test_check_capacity_rejects_overloading_an_animal():
    # war_dog is not a beast of burden (cap None) -> carries nothing.
    here = StorageLocation(kind="animal", id="d1")
    spec = _spec(animals=[AnimalInstance(instance_id="d1", catalog_id="war_dog")])
    with pytest.raises(storage.StorageError):
        storage._check_capacity(spec, here, 1, DATA)


def test_check_capacity_allows_load_within_mule_cap():
    here = StorageLocation(kind="animal", id="m1")
    spec = _spec(animals=[AnimalInstance(instance_id="m1", catalog_id="mule")])
    storage._check_capacity(spec, here, 100, DATA)  # mule cap is thousands; ok


def test_check_capacity_never_refuses_a_vehicle_for_weight():
    # Soft cap: past its load a vehicle is over capacity (cannot move), but
    # loading it is never refused.
    here = StorageLocation(kind="vehicle", id="v1")
    cat = DATA.items["cart"]
    spec = _spec(vehicles=[VehicleInstance(instance_id="v1", catalog_id="cart",
                                           hull_max=1)])
    storage._check_capacity(spec, here, cat.team.double_capacity_cn * 10, DATA)
