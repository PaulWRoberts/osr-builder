"""HTTP routes for mounting ship weapons and sizing rafts."""
from aose.characters import load_character
from aose.models import ItemInstance, VehicleInstance
from aose.models.storage import StorageLocation
from tests.test_companion_routes import _gp, _save_char, client  # noqa: F401 (fixture)

HOLD = StorageLocation(kind="vehicle", id="v1")


def _longship(**kw):
    return [VehicleInstance(instance_id="v1", catalog_id=kw.pop("catalog_id", "longship"),
                            hull_max=kw.pop("hull_max", 80), **kw)]


def _load(client):
    return load_character("finn", client._characters_dir)


def test_mount_and_unequip(client):
    _save_char(client, vehicles=_longship(),
               items=[ItemInstance(instance_id="c1", catalog_id="catapult")])
    r = client.post("/character/finn/vehicle/v1/weapon", data={"instance_id": "c1"})
    assert r.status_code == 303
    assert _load(client).vehicles[0].weapons == ["catapult"]

    r = client.post("/character/finn/vehicle/v1/unequip",
                    data={"category": "item", "instance_id": "v1_w0_catapult"})
    assert r.status_code == 303
    spec = _load(client)
    assert spec.vehicles[0].weapons == []
    assert [(i.catalog_id, i.location) for i in spec.items] == [("catapult", HOLD)]


def test_mount_refusal_is_400(client):
    _save_char(client, vehicles=_longship(catalog_id="sailing_ship_small", hull_max=90),
               items=[ItemInstance(instance_id="c1", catalog_id="catapult")])
    r = client.post("/character/finn/vehicle/v1/weapon", data={"instance_id": "c1"})
    assert r.status_code == 400
    assert "does not fit" in r.text


def test_unequip_bad_row_is_400(client):
    _save_char(client, vehicles=_longship(catalog_id="galley_war", hull_max=150))
    for bad in ("v1_w0_catapult", "v1_w0", "v2_w0_catapult", "v1_barding", "nonsense"):
        r = client.post("/character/finn/vehicle/v1/unequip",
                        data={"category": "item", "instance_id": bad})
        assert r.status_code == 400, bad


def test_cannot_sell_ship_with_weapon_mounted(client):
    _save_char(client, vehicles=_longship(weapons=["catapult"]))
    r = client.post("/character/finn/vehicle/remove",
                    data={"instance_id": "v1", "mode": "sell"})
    assert r.status_code == 400
    assert len(_load(client).vehicles) == 1


def test_war_galley_sells_with_its_built_in_ram(client):
    _save_char(client, gold=0.0, vehicles=_longship(catalog_id="galley_war", hull_max=150))
    r = client.post("/character/finn/vehicle/remove",
                    data={"instance_id": "v1", "mode": "sell"})
    assert r.status_code == 303
    assert _load(client).vehicles == []


def test_raft_sections_route_charges_gold(client):
    _save_char(client, gold=500.0, vehicles=_longship(catalog_id="raft_professional", hull_max=5))
    r = client.post("/character/finn/vehicle/v1/sections", data={"sections": "3"})
    assert r.status_code == 303
    spec = _load(client)
    assert spec.vehicles[0].sections == 3 and _gp(spec) == 300

    r = client.post("/character/finn/vehicle/v1/sections", data={"sections": "40"})
    assert r.status_code == 400


def test_stale_unmount_takes_off_nothing(client):
    """Another tab already unmounted the ram: the stale row (index 0, the ram)
    must not take the catapult that now sits at index 0."""
    _save_char(client, vehicles=_longship(catalog_id="galley_small", hull_max=100,
                                          weapons=["catapult"]))
    r = client.post("/character/finn/vehicle/v1/unequip",
                    data={"category": "item", "instance_id": "v1_w0_ram_galley_small"})
    assert r.status_code == 400
    assert _load(client).vehicles[0].weapons == ["catapult"]
