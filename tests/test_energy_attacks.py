"""Energy guns: the club attack row and the cannot-fire state (spec §6, §8)."""
from aose.engine.attacks import attack_profiles
from aose.models import RuleSet
from tests.energy_helpers import game_data, inst, spec

VARIABLE = RuleSet(energy_weapons=True, variable_weapon_damage=True)
STRONG = {"STR": 16, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10}


def _rows(gun_id, *, cell=True, condition="intact", ruleset=VARIABLE):
    items = []
    gun = inst(gun_id, equip="main_hand", condition=condition)
    items.append(gun)
    if cell:
        c = inst("electric_cell", count=15)
        gun.loaded_ammo_id = c.instance_id
        items.append(c)
    rows = attack_profiles(spec(items=items, ruleset=ruleset, abilities=STRONG), game_data())
    return {r.name: r for r in rows}


def test_pistol_has_club_row():
    rows = _rows("plasma_pistol")
    unarmed = rows["Unarmed"]
    club = rows["Plasma Pistol (club)"]
    assert club.melee and not club.ranged
    assert club.damage == "1d4+2"                                  # STR +2, no plasma bonus
    assert club.to_hit_ascending == unarmed.to_hit_ascending      # STR +2 like unarmed
    gun = rows["Plasma Pistol"]
    assert gun.ranged and gun.damage == "1d6+2"                    # plasma +2, no STR


def test_rifle_club_d6():
    assert _rows("ion_rifle")["Ion Rifle (club)"].damage.startswith("1d6")
    assert _rows("ion_carbine")["Ion Carbine (club)"].damage.startswith("1d4")
    flat = _rows("ion_rifle", ruleset=RuleSet(energy_weapons=True))
    assert flat["Ion Rifle (club)"].damage.startswith("1d6")


def test_club_row_when_unloaded_or_broken():
    rows = _rows("ion_pistol", cell=False)
    assert rows["Ion Pistol"].unloaded and rows["Ion Pistol"].unloaded_label == "unloaded"
    assert not rows["Ion Pistol (club)"].unloaded
    rows = _rows("ion_pistol", condition="broken")
    assert rows["Ion Pistol (broken)"].unloaded
    assert rows["Ion Pistol (broken)"].unloaded_label == "broken — cannot fire"
    assert not rows["Ion Pistol (club)"].unloaded


def test_no_club_row_for_bow():
    arrows = inst("arrow", count=20)
    bow = inst("short_bow", equip="main_hand", loaded_ammo_id=arrows.instance_id)
    rows = attack_profiles(spec(items=[bow, arrows], ruleset=VARIABLE), game_data())
    assert not [r for r in rows if r.name.endswith("(club)")]


def test_sheet_shows_cannot_fire(tmp_path):
    from aose.characters import save_character
    from tests.energy_helpers import make_client
    client = make_client(tmp_path)
    gun = inst("ion_pistol", equip="main_hand", condition="broken")
    save_character("hero", spec(items=[gun]), client.characters_dir)
    html = client.get("/character/hero").text
    assert "broken — cannot fire" in html
    assert "Ion Pistol (club)" in html
