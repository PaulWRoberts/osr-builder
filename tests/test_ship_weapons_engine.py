"""Mounting ship weapons on owned vessels, and sizing rafts by section."""

import pytest

from aose.data.loader import GameData
from aose.engine import companions, storage
from aose.engine.shop import InsufficientFunds
from aose.models import CharacterSpec, ClassEntry, CoinStack, ItemInstance, VehicleInstance
from aose.models.storage import StorageLocation
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))
CARRIED = StorageLocation(kind="carried")
HOLD = StorageLocation(kind="vehicle", id="v1")


def _spec(vessel="longship", items=(), gp=0, **vehicle):
    return CharacterSpec(
        name="Captain",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        alignment="neutral",
        items=list(items),
        coins=[CoinStack(denom="gp", count=gp)] if gp else [],
        vehicles=[VehicleInstance(instance_id="v1", catalog_id=vessel,
                                  hull_max=vehicle.pop("hull_max", 80), **vehicle)],
    )


def _item(iid, cid, loc=CARRIED, count=1):
    return ItemInstance(instance_id=iid, catalog_id=cid, location=loc, count=count)


def _ballast(cn):
    """``cn`` coins of cargo in the hold (coins weigh 1 cn each)."""
    return CoinStack(denom="cp", count=cn, location=HOLD)


def _gp(spec):
    return sum(c.count for c in spec.coins if c.denom == "gp" and c.location == CARRIED)


# ── mounting ────────────────────────────────────────────────────────────────

def test_mount_catapult_from_carried():
    spec = _spec(items=[_item("c1", "catapult")])
    companions.mount_weapon(spec, "v1", "c1", DATA)
    v = spec.vehicles[0]
    assert v.weapons == ["catapult"]
    assert not any(i.catalog_id == "catapult" for i in spec.items)
    assert companions.vehicle_load_cn(spec, v, DATA) == 10000


def test_mount_from_vessel_hold():
    spec = _spec(items=[_item("c1", "catapult", HOLD)])
    companions.mount_weapon(spec, "v1", "c1", DATA)
    assert spec.vehicles[0].weapons == ["catapult"]
    assert spec.items == []


def test_mount_takes_one_from_a_stack():
    spec = _spec("galley_large", items=[_item("c1", "catapult", count=2)])
    companions.mount_weapon(spec, "v1", "c1", DATA)
    assert spec.vehicles[0].weapons == ["catapult"]
    assert [(i.catalog_id, i.count) for i in spec.items] == [("catapult", 1)]


def test_mount_rejects_unfitting():
    spec = _spec("sailing_ship_large", items=[_item("c1", "catapult")])
    with pytest.raises(ValueError, match="does not fit"):
        companions.mount_weapon(spec, "v1", "c1", DATA)
    spec = _spec("galley_large", items=[_item("r1", "ram_galley_small")])
    with pytest.raises(ValueError, match="does not fit"):
        companions.mount_weapon(spec, "v1", "r1", DATA)


def test_mount_rejects_non_ship_weapon():
    spec = _spec(items=[_item("t1", "torch")])
    with pytest.raises(ValueError):
        companions.mount_weapon(spec, "v1", "t1", DATA)


def test_mount_rejects_full_slots():
    spec = _spec("galley_large", items=[_item("c1", "catapult", count=3)])
    companions.mount_weapon(spec, "v1", "c1", DATA)
    companions.mount_weapon(spec, "v1", "c1", DATA)
    with pytest.raises(ValueError, match="2 catapults"):
        companions.mount_weapon(spec, "v1", "c1", DATA)

    spec = _spec("galley_large", items=[_item("r1", "ram_galley_large", count=2)])
    companions.mount_weapon(spec, "v1", "r1", DATA)
    with pytest.raises(ValueError, match="1 ram"):
        companions.mount_weapon(spec, "v1", "r1", DATA)


def test_war_galley_builtin_ram_fills_its_ram_slot():
    spec = _spec("galley_war")
    assert companions.weapon_slots_used(spec.vehicles[0], DATA) == {"ram": 1}
    assert [(w.id, built_in) for w, built_in in
            companions.mounted_weapons(spec.vehicles[0], DATA)] == [("ram_galley_large", True)]


def test_mount_past_cargo_leaves_the_ship_over_capacity():
    """Carriers are soft-capped: the catapult goes on, the ship can't move."""
    spec = _spec(items=[_item("c1", "catapult")])
    spec.coins.append(_ballast(35000))           # longship holds 40,000
    companions.mount_weapon(spec, "v1", "c1", DATA)
    status = companions.vehicle_status(spec, spec.vehicles[0], DATA)
    assert spec.vehicles[0].weapons == ["catapult"]
    assert (status.state, status.over_by_cn, status.can_move) == ("over_capacity", 5000, False)


def test_mount_from_hold_is_net_zero():  # the catapult already counted aboard
    spec = _spec(items=[_item("c1", "catapult", HOLD)])
    spec.coins.append(_ballast(30000))           # 40,000 / 40,000 already
    companions.mount_weapon(spec, "v1", "c1", DATA)
    assert companions.vehicle_load_cn(spec, spec.vehicles[0], DATA) == 40000


def test_mount_rejects_item_elsewhere():
    spec = _spec(items=[_item("c1", "catapult", StorageLocation(kind="stashed"))])
    with pytest.raises(ValueError, match="pack or"):
        companions.mount_weapon(spec, "v1", "c1", DATA)


def test_mounted_weight_counts_when_loading_cargo():
    spec = _spec(items=[_item("c1", "catapult"), _item("s1", "catapult_shot")])
    companions.mount_weapon(spec, "v1", "c1", DATA)
    spec.coins.append(CoinStack(denom="cp", count=30001))
    storage.move_coins(spec, "cp", CARRIED, HOLD, 30001, data=DATA)
    status = companions.vehicle_status(spec, spec.vehicles[0], DATA)
    assert (status.load_cn, status.over_by_cn) == (40001, 1)


# ── unmounting ──────────────────────────────────────────────────────────────

def test_unmount_returns_to_hold_and_merges():
    spec = _spec("galley_large", items=[_item("c1", "catapult", count=2)])
    companions.mount_weapon(spec, "v1", "c1", DATA)
    companions.mount_weapon(spec, "v1", "c1", DATA)
    spec.items.append(_item("c2", "catapult", HOLD))
    companions.unmount_weapon(spec, "v1", 0, DATA)
    assert spec.vehicles[0].weapons == ["catapult"]
    held = [i for i in spec.items if i.location == HOLD]
    assert [(i.catalog_id, i.count) for i in held] == [("catapult", 2)]


def test_built_in_ram_is_not_removable():
    spec = _spec("galley_war")
    with pytest.raises(ValueError):
        companions.unmount_weapon(spec, "v1", 0, DATA)


def test_mounted_weapon_counts_as_a_holding():
    spec = _spec(items=[_item("c1", "catapult")])
    companions.mount_weapon(spec, "v1", "c1", DATA)
    assert storage.holdings_count(spec, HOLD) == 1
    assert storage.holdings_count(_spec("galley_war"), HOLD) == 0


def test_unload_to_carried_unmounts_weapons():
    spec = _spec(items=[_item("c1", "catapult")])
    companions.mount_weapon(spec, "v1", "c1", DATA)
    storage.unload_to_carried(spec, HOLD, DATA)
    assert spec.vehicles[0].weapons == []
    assert [(i.catalog_id, i.location) for i in spec.items] == [("catapult", CARRIED)]


def test_campaign_facts_see_mounted_weapons_as_owned():
    from aose.campaigns.content import campaign_acquisitions_changed
    before = _spec(items=[_item("c1", "catapult")])
    after = before.model_copy(deep=True)
    companions.mount_weapon(after, "v1", "c1", DATA)
    assert not campaign_acquisitions_changed(before, after)
    again = after.model_copy(deep=True)
    companions.unmount_weapon(again, "v1", 0, DATA)
    assert not campaign_acquisitions_changed(after, again)


# ── raft sections ───────────────────────────────────────────────────────────

def test_raft_sections_scale_capacity_hull_and_cost():
    spec = _spec("raft_professional", gp=500, hull_max=5)
    charged = companions.set_sections(spec, "v1", 4, DATA)
    v = spec.vehicles[0]
    assert charged == 300 and _gp(spec) == 200
    assert v.sections == 4 and v.hull_max == 20
    assert companions.vehicle_capacity(spec, v, DATA) == 40000


def test_makeshift_raft_sections_are_free():
    spec = _spec("raft_makeshift", hull_max=5)
    assert companions.set_sections(spec, "v1", 6, DATA) == 0
    assert companions.vehicle_capacity(spec, spec.vehicles[0], DATA) == 30000


def test_raft_sections_limits():
    spec = _spec("raft_professional", gp=5000, hull_max=5)
    for bad in (0, 13):
        with pytest.raises(ValueError):
            companions.set_sections(spec, "v1", bad, DATA)
    with pytest.raises(ValueError):
        companions.set_sections(_spec("longship"), "v1", 2, DATA)
    poor = _spec("raft_professional", gp=50, hull_max=5)
    with pytest.raises(InsufficientFunds):
        companions.set_sections(poor, "v1", 2, DATA)
    assert poor.vehicles[0].sections == 1 and _gp(poor) == 50


def test_raft_shrink_below_its_load_is_over_capacity_and_clamps_damage():
    spec = _spec("raft_professional", hull_max=10, sections=2, hull_damage=8)
    spec.coins.append(_ballast(15000))
    assert companions.set_sections(spec, "v1", 1, DATA) == 0
    v = spec.vehicles[0]
    assert (v.sections, v.hull_max, v.hull_damage) == (1, 5, 5)
    status = companions.vehicle_status(spec, v, DATA)
    assert (status.state, status.over_by_cn) == ("over_capacity", 5000)


def test_raft_refund_scales_with_sections():
    vehicles = [VehicleInstance(instance_id="v1", catalog_id="raft_professional",
                                hull_max=40, sections=8)]
    _, gold = companions.remove_vehicle(vehicles, 0, "v1", "refund", DATA)
    assert gold == 800
