"""Attack rolls spend ammunition (aose/engine/ammo.py ``fire``): one roll is
one shot from the loaded stack, an empty launcher can't roll, and a
character can keep the permissive way (``CharacterSpec.ammo_untracked``)."""
import pytest

from aose.characters import load_character, save_character
from aose.engine import ammo
from aose.engine.attacks import attack_profiles
from tests.energy_helpers import game_data, inst, make_client, spec

SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}


def _bow(count=3, **kw):
    arrows = inst("arrow", count=count)
    bow = inst("short_bow", equip="main_hand", loaded_ammo_id=arrows.instance_id)
    return spec(items=[bow, arrows], **kw), bow, arrows


def _row(world, name):
    return next(r for r in attack_profiles(world, game_data()) if r.name == name)


# ── engine ────────────────────────────────────────────────────────────────

def test_a_shot_spends_one_and_the_last_unloads():
    world, bow, arrows = _bow(count=2)
    row = _row(world, "Short Bow")
    assert row.loaded_ammo_count == 2
    assert ammo.fire(world, row, game_data()) == "1 arrow left"
    assert arrows.count == 1
    assert ammo.fire(world, _row(world, "Short Bow"), game_data()) == "no arrows left"
    assert arrows not in world.items and bow.loaded_ammo_id is None
    empty = _row(world, "Short Bow")
    assert empty.unloaded
    with pytest.raises(ammo.OutOfAmmo, match="out of ammunition"):
        ammo.fire(world, empty, game_data())


def test_what_spends_nothing():
    data = game_data()
    # melee: a sword, and an energy blade (its charges go by the encounter)
    sword = spec(items=[inst("sword", equip="main_hand")])
    assert ammo.fire(sword, _row(sword, "Sword"), data) is None
    cell = inst("electric_cell", count=15)
    blade = spec(items=[inst("ion_dagger", equip="main_hand", loaded_ammo_id=cell.instance_id), cell])
    assert ammo.fire(blade, _row(blade, "Ion Dagger"), data) is None and cell.count == 15
    # a void cell never runs out
    void = inst("void_cell")
    gun = spec(items=[inst("ion_pistol", equip="main_hand", loaded_ammo_id=void.instance_id), void])
    assert _row(gun, "Ion Pistol").loaded_ammo_count is None
    assert ammo.fire(gun, _row(gun, "Ion Pistol"), data) is None and void in gun.items
    # an energy gun spends a charge a shot (CC2: each shot uses 1 charge)
    cell = inst("electric_cell", count=15)
    gun = spec(items=[inst("ion_pistol", equip="main_hand", loaded_ammo_id=cell.instance_id), cell])
    assert ammo.fire(gun, _row(gun, "Ion Pistol"), data) == "14 charges left"


def test_a_broken_gun_cannot_fire_but_its_club_row_can():
    gun = spec(items=[inst("ion_pistol", equip="main_hand", condition="broken")])
    with pytest.raises(ammo.OutOfAmmo, match="broken"):
        ammo.fire(gun, _row(gun, "Ion Pistol (broken)"), game_data())
    assert ammo.fire(gun, _row(gun, "Ion Pistol (club)"), game_data()) is None


# ── the roll route ───────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path):
    return make_client(tmp_path)


def _attack(client, row="0"):
    return client.post("/character/hero/roll", data={"kind": "attack", "key": row}, headers=SPA)


def _bow_row(client):
    attacks = client.get("/character/hero", headers=SPA).json()["data"]["sheet"]["attacks"]
    return str(next(i for i, a in enumerate(attacks) if a["name"] == "Short Bow"))


def test_rolling_to_hit_spends_an_arrow_until_none_are_left(client):
    world, _bow_inst, arrows = _bow(count=2)
    save_character("hero", world, client.characters_dir)
    row = _bow_row(client)
    body = _attack(client, row).json()
    assert body["rolled"].startswith("Short Bow attack (1 arrow left): 1d20")
    held = next(i for i in load_character("hero", client.characters_dir).items
                if i.instance_id == arrows.instance_id)
    assert held.count == 1
    assert "(no arrows left)" in _attack(client, row).json()["rolled"]
    refused = _attack(client, row)
    assert refused.status_code == 400
    assert refused.json()["detail"] == "Short Bow is out of ammunition: load some on its card first."
    # damage still rolls: the arrow was already loosed
    assert client.post("/character/hero/roll", data={"kind": "damage", "key": row},
                       headers=SPA).status_code == 200


def test_the_permissive_way_neither_spends_nor_needs_ammo(client):
    world, _bow_inst, arrows = _bow(count=1)
    save_character("hero", world, client.characters_dir)
    page = client.get("/character/hero", headers=SPA).json()["data"]
    assert page["ammo_tracking"] == {"tracked": True, "strict": False}
    assert client.post("/character/hero/ammo/tracking", data={"tracked": ""}).status_code == 303
    assert load_character("hero", client.characters_dir).ammo_untracked
    row = _bow_row(client)
    body = _attack(client, row).json()
    assert body["rolled"].startswith("Short Bow attack: 1d20")
    assert load_character("hero", client.characters_dir).items[1].count == 1
    # an empty bow still rolls
    stored = load_character("hero", client.characters_dir)
    stored.items = stored.items[:1]
    save_character("hero", stored, client.characters_dir)
    assert _attack(client, row).status_code == 200
    # and back on
    client.post("/character/hero/ammo/tracking", data={"tracked": "1"})
    assert not load_character("hero", client.characters_dir).ammo_untracked
    assert _attack(client, row).status_code == 400


def test_strict_mode_always_tracks(client, strict):
    world, _bow_inst, _arrows = _bow(count=1)
    world.ammo_untracked = True                  # set before the campaign went strict
    save_character("hero", world, client.characters_dir)
    page = client.get("/character/hero", headers=SPA).json()["data"]
    assert page["ammo_tracking"] == {"tracked": True, "strict": True}
    refused = client.post("/character/hero/ammo/tracking", data={"tracked": ""}, headers=SPA)
    assert refused.status_code == 400 and "Strict Mode" in refused.json()["detail"]
    row = _bow_row(client)
    assert "(no arrows left)" in _attack(client, row).json()["rolled"]
    assert _attack(client, row).status_code == 400
