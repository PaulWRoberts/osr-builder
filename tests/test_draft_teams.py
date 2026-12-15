"""Draft teams and over capacity (spec: vehicle-draft-teams).

Land vehicles are pulled by hitched draft animals (draft horse = 2 units,
mule = 1): below the minimum team they cannot move; the minimum team carries
the base load and double the team the extra load (nothing between, nothing
above). Every animal and vehicle is soft-capped: never refused for weight, but
over capacity it cannot move. Dogs take nothing; hitched or barded animals
carry no pack load.
"""

import pytest

from aose.data.loader import GameData
from aose.engine import companions, storage
from aose.engine.companions import HitchError, animal_status, hitch, unhitch, vehicle_status
from aose.models import (AnimalInstance, CharacterSpec, CoinStack, ItemInstance,
                         VehicleInstance)
from aose.models.storage import StorageLocation as L
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))


def _spec(animals=(), vehicles=(), **kw):
    return CharacterSpec(
        name="H", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10,
                             "CON": 10, "CHA": 10},
        race_id="human", classes=[{"class_id": "fighter"}], alignment="neutral",
        animals=list(animals), vehicles=list(vehicles), **kw)


def _animal(iid, cid, **kw):
    return AnimalInstance(instance_id=iid, catalog_id=cid, **kw)


def _vehicle(iid="v", cid="wagon"):
    return VehicleInstance(instance_id=iid, catalog_id=cid, hull_max=4)


def _gp(n, loc):
    return CoinStack(denom="gp", count=n, location=loc)


# ── Vehicle tiers ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("team, state, capacity", [
    ([], "unhitched", None),
    (["mule"], "under_teamed", None),
    (["draft_horse"], "under_teamed", None),            # 2 of 4 units
    (["draft_horse", "draft_horse"], "ready", 15000),   # minimum
    (["mule"] * 4, "ready", 15000),                     # minimum, mules
    (["draft_horse"] * 3, "ready", 15000),              # between tiers: base load
    (["draft_horse", "draft_horse", "draft_horse", "mule", "mule"], "ready", 25000),
    (["draft_horse"] * 4, "ready", 25000),              # double team
])
def test_wagon_tiers(team, state, capacity):
    animals = [_animal(f"a{i}", cid, hitched_to="v") for i, cid in enumerate(team)]
    status = vehicle_status(_spec(animals, [_vehicle()]), _vehicle(), DATA)
    assert (status.state, status.capacity_cn) == (state, capacity)
    assert status.can_move == (state == "ready")


def test_cart_takes_mixed_team():
    animals = [_animal("h", "draft_horse", hitched_to="v"),
               _animal("m1", "mule", hitched_to="v"), _animal("m2", "mule", hitched_to="v")]
    spec = _spec(animals, [_vehicle(cid="cart")])
    status = vehicle_status(spec, spec.vehicles[0], DATA)
    assert status.units == 4 and status.capacity_cn == 8000


def test_downed_animal_pulls_nothing():
    animals = [_animal("h1", "draft_horse", hitched_to="v"),
               _animal("h2", "draft_horse", hitched_to="v", hp_damage=13)]
    spec = _spec(animals, [_vehicle()])
    status = vehicle_status(spec, spec.vehicles[0], DATA)
    assert status.units == 2 and status.state == "under_teamed"


def test_vehicle_over_capacity_cannot_move():
    animals = [_animal("h", "draft_horse", hitched_to="v")]
    spec = _spec(animals, [_vehicle(cid="cart")], coins=[_gp(4001, L(kind="vehicle", id="v"))])
    status = vehicle_status(spec, spec.vehicles[0], DATA)
    assert status.state == "over_capacity" and not status.can_move
    assert status.over_by_cn == 1


def test_water_vessel_soft_capped():
    spec = _spec(vehicles=[_vehicle(cid="canoe")])
    cap = DATA.items["canoe"].cargo_capacity_cn
    spec.coins.append(_gp(cap + 5, L(kind="vehicle", id="v")))
    status = vehicle_status(spec, spec.vehicles[0], DATA)
    assert status.state == "over_capacity" and status.over_by_cn == 5
    assert not status.has_team


def test_dangling_hitch_reads_as_unhitched():
    spec = _spec([_animal("m", "mule", hitched_to="gone")])
    assert animal_status(spec, spec.animals[0], DATA).state == "ready"


# ── Animal bands ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("load, state, miles", [
    (3000, "ready", 30), (3001, "encumbered", 15),
    (6000, "encumbered", 15), (6001, "over_capacity", 0),
])
def test_camel_bands(load, state, miles):
    spec = _spec([_animal("c", "camel")], coins=[_gp(load, L(kind="animal", id="c"))])
    status = animal_status(spec, spec.animals[0], DATA)
    assert status.state == state and status.miles_per_day == miles
    assert status.can_move == (state != "over_capacity")
    if state == "encumbered":
        assert status.movement == "75' (25')"


def test_barding_counts_toward_bands():
    # 600 cn barding + 3,900 cn of coin = 4,500: a draft horse's unencumbered max
    spec = _spec([_animal("h", "draft_horse", armor_id="horse_barding")],
                 coins=[_gp(3900, L(kind="animal", id="h"))])
    assert animal_status(spec, spec.animals[0], DATA).state == "ready"
    spec.coins[0].count += 1
    assert animal_status(spec, spec.animals[0], DATA).state == "encumbered"


def test_hitched_animal_moves_with_its_vehicle():
    spec = _spec([_animal("h", "draft_horse", hitched_to="v")], [_vehicle(cid="cart")])
    status = animal_status(spec, spec.animals[0], DATA)
    assert status.state == "hitched" and status.miles_per_day == "12"


# ── Storage: soft cap and refusals ─────────────────────────────────────────

def test_overloading_an_animal_is_allowed():
    spec = _spec([_animal("m", "mule")],
                 items=[ItemInstance(instance_id="pm", catalog_id="plate_mail")])
    spec.coins.append(_gp(4000, L(kind="animal", id="m")))
    storage.move_item(spec, "pm", L(kind="animal", id="m"), data=DATA)
    assert animal_status(spec, spec.animals[0], DATA).over_by_cn == 500


def test_dog_takes_nothing():
    spec = _spec([_animal("d", "hunting_dog")],
                 items=[ItemInstance(instance_id="t", catalog_id="torch")])
    with pytest.raises(storage.StorageError):
        storage.move_item(spec, "t", L(kind="animal", id="d"), data=DATA)
    assert not any(t["id"] == "d" for t in storage.move_targets(spec, DATA))


def test_hitched_animal_takes_no_cargo():
    spec = _spec([_animal("m", "mule", hitched_to="v")], [_vehicle(cid="cart")],
                 items=[ItemInstance(instance_id="t", catalog_id="torch")])
    with pytest.raises(storage.StorageError):
        storage.move_item(spec, "t", L(kind="animal", id="m"), data=DATA)
    assert not any(t["id"] == "m" for t in storage.move_targets(spec, DATA))


# ── Hitch / unhitch ────────────────────────────────────────────────────────

def test_hitch_and_unhitch():
    spec = _spec([_animal("m", "mule")], [_vehicle(cid="cart")])
    hitch(spec, "m", "v", DATA)
    assert spec.animals[0].hitched_to == "v"
    unhitch(spec, "m")
    assert spec.animals[0].hitched_to is None


def test_hitch_moves_between_vehicles():
    spec = _spec([_animal("h", "draft_horse", hitched_to="v1")],
                 [_vehicle("v1", "cart"), _vehicle("v2", "cart")])
    hitch(spec, "h", "v2", DATA)
    assert spec.animals[0].hitched_to == "v2"


@pytest.mark.parametrize("animal, vehicle, why", [
    (_animal("x", "camel"), "cart", "only draft horses and mules"),
    (_animal("x", "mule"), "canoe", "not pulled by animals"),
    (_animal("x", "draft_horse", armor_id="horse_barding"), "cart", "barding"),
])
def test_hitch_refusals(animal, vehicle, why):
    spec = _spec([animal], [_vehicle(cid=vehicle)])
    with pytest.raises(HitchError, match=why):
        hitch(spec, "x", "v", DATA)
    assert spec.animals[0].hitched_to is None


def test_hitch_refuses_loaded_animal():
    spec = _spec([_animal("m", "mule")], [_vehicle(cid="cart")],
                 items=[ItemInstance(instance_id="t", catalog_id="torch",
                                     location=L(kind="animal", id="m"))])
    with pytest.raises(HitchError, match="pack"):
        hitch(spec, "m", "v", DATA)


def test_hitch_refuses_past_full_team():
    spec = _spec([_animal("h1", "draft_horse", hitched_to="v"),
                  _animal("h2", "draft_horse", hitched_to="v"),
                  _animal("m", "mule")], [_vehicle(cid="cart")])
    with pytest.raises(HitchError, match="full team"):
        hitch(spec, "m", "v", DATA)


def test_hitched_animal_cannot_be_barded():
    spec = _spec([_animal("h", "draft_horse", hitched_to="v")], [_vehicle(cid="cart")],
                 items=[ItemInstance(instance_id="b", catalog_id="horse_barding")])
    with pytest.raises(ValueError, match="Unhitch"):
        companions.assign_armor(spec.items, spec.animals, "h", "horse_barding", DATA)


def test_unhitch_team():
    animals = [_animal("a", "mule", hitched_to="v"), _animal("b", "mule", hitched_to="w")]
    out = companions.unhitch_team(animals, "v")
    assert [a.hitched_to for a in out] == [None, "w"]


# ── Old shape ──────────────────────────────────────────────────────────────

def test_old_extra_animals_flag_is_dropped_on_load():
    v = VehicleInstance.model_validate(
        {"instance_id": "v", "catalog_id": "cart", "hull_max": 3, "extra_animals": True})
    assert "extra_animals" not in v.model_dump()


def test_campaign_projection_keeps_the_hitch():
    from aose.campaigns.projection import campaign_spec
    spec = _spec([_animal("m", "mule", hitched_to="v")], [_vehicle(cid="cart")])
    projected = campaign_spec(spec)
    assert projected.animals[0].hitched_to == "v"
    assert vehicle_status(projected, projected.vehicles[0], DATA).units == 1
