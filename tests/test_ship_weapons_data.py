"""Ship weaponry catalogue, vessel weapon slots, crews and rafts (PB p110-113)."""

from aose.data.loader import GameData
from aose.models import AdventuringGear, ShipWeapon, Vehicle, VehicleInstance
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))
VESSELS = {i.id: i for i in DATA.items.values()
           if isinstance(i, Vehicle) and i.vehicle_category == "water_vessel"}


def test_ship_weapons_in_catalogue():
    cat = DATA.items["catapult"]
    assert isinstance(cat, ShipWeapon)
    assert (cat.cost_gp, cat.weapon_kind, cat.weight_cn) == (100, "catapult", 10000)
    assert cat.range == "150–300 yards"
    assert [(r.crew, r.thac0, r.attack_bonus, r.fires_every_rounds)
            for r in cat.crew_table] == [(2, 19, 0, 10), (3, 19, 0, 8), (4, 17, 2, 5)]

    large = DATA.items["ram_galley_large"]
    assert isinstance(large, ShipWeapon) and large.weapon_kind == "ram"
    assert large.cost_gp == 10000
    assert (large.damage_vs_ships, large.damage_vs_monsters) == ("(1d6+5) × 10", "6d6")
    assert (large.thac0, large.attack_bonus) == (19, 0)
    assert large.fits == ["galley_large"]

    small = DATA.items["ram_galley_small"]
    assert small.cost_gp == 3000
    assert (small.damage_vs_ships, small.damage_vs_monsters) == ("(1d4+4) × 10", "3d8")
    assert small.fits == ["galley_small"]

    for sid, cost in (("catapult_shot", 5), ("catapult_shot_pitch", 25)):
        shot = DATA.items[sid]
        assert isinstance(shot, AdventuringGear)
        assert shot.cost_gp == cost and shot.category == "ship_weaponry"
    for wid in ("catapult", "ram_galley_large", "ram_galley_small"):
        assert DATA.items[wid].category == "ship_weaponry"


def test_weapon_slots_match_book():
    expected = {
        "galley_large": {"ram": 1, "catapult": 2},
        "galley_small": {"ram": 1, "catapult": 2},
        "galley_war": {"ram": 1, "catapult": 3},
        "longship": {"catapult": 1},
        "warship_large": {"catapult": 2},
        "warship_small": {"catapult": 1},
    }
    for vid, v in VESSELS.items():
        assert v.weapon_slots == expected.get(vid, {}), vid
    assert VESSELS["galley_war"].built_in_weapons == ["ram_galley_large"]
    assert all(not v.built_in_weapons for vid, v in VESSELS.items() if vid != "galley_war")


def test_weapon_fits_exactly_the_slotted_ships():
    weapons = [i for i in DATA.items.values() if isinstance(i, ShipWeapon)]
    catapult_ships = {vid for vid, v in VESSELS.items() if v.weapon_slots.get("catapult")}
    ram_ships = {vid for vid, v in VESSELS.items() if v.weapon_slots.get("ram")}
    assert set(DATA.items["catapult"].fits) == catapult_ships
    for w in weapons:
        if w.weapon_kind == "ram":
            assert set(w.fits) <= ram_ships, w.id
    # every built-in weapon is a real ShipWeapon with a slot of its kind
    for vid, v in VESSELS.items():
        for wid in v.built_in_weapons:
            assert v.weapon_slots.get(DATA.items[wid].weapon_kind), (vid, wid)


def test_vessel_crews_match_book():
    assert VESSELS["galley_large"].required_crew == "Captain, 20 sailors, 180 rowers"
    assert VESSELS["galley_small"].required_crew == "Captain, 10 sailors, 60 rowers"
    assert VESSELS["galley_war"].required_crew == "Captain, 30 sailors, 300 rowers"
    assert VESSELS["longship"].required_crew == "Captain, 75 crew (60 when rowing only)"
    for vid in ("lifeboat", "canoe", "raft_professional", "raft_makeshift"):
        assert VESSELS[vid].required_crew == "None required (unskilled characters can pilot)", vid


def test_rafts_per_section():
    pro = VESSELS["raft_professional"]
    assert pro.per_section and pro.max_sections == 12
    assert (pro.cost_gp, pro.cargo_capacity_cn, pro.hull_points) == (100, 10000, "5")
    mk = VESSELS["raft_makeshift"]
    assert mk.per_section and mk.max_sections == 6
    assert (mk.cost_gp, mk.cargo_capacity_cn, mk.hull_points) == (0, 5000, "5")
    assert (mk.movement, mk.miles_per_day, mk.ac) == ("60' (30')", "12", 9)
    assert not any(v.per_section for vid, v in VESSELS.items()
                   if vid not in ("raft_professional", "raft_makeshift"))


def test_vehicle_instance_defaults():
    v = VehicleInstance(instance_id="v", catalog_id="canoe", hull_max=5)
    assert v.weapons == [] and v.sections == 1
