"""Firearm attack rows: misfire and armour-penetration notes, club row (spec §3, §6)."""
import pytest

from aose.engine.attacks import attack_profiles, weapon_notes
from aose.models import RuleSet
from tests.firearm_helpers import FIREARMS, game_data, inst, spec

VARIABLE = RuleSet(black_powder_firearms=True, variable_weapon_damage=True)
PENETRATION = RuleSet(black_powder_firearms=True, variable_weapon_damage=True,
                      firearm_armour_penetration=True)
AP_NOTE = "+2 to hit vs non-magical metal armour"


def _rows(gun_id, *, pouch=True, ruleset=VARIABLE):
    gun = inst(gun_id, equip="main_hand")
    items = [gun]
    if pouch:
        p = inst("ammunition_pouch", count=20)
        gun.loaded_ammo_id = p.instance_id
        items.append(p)
    return {r.name: r for r in attack_profiles(spec(items=items, ruleset=ruleset), game_data())}


@pytest.mark.parametrize("mech, note", [
    ("matchlock", "Misfire 1–3 (damp 1–6)"),
    ("wheellock", "Misfire 1 (damp 1–2)"),
    ("flintlock", "Misfire 1–2 (damp 1–4)"),
])
def test_misfire_notes(mech, note):
    name = game_data().items[f"{mech}_musket"].name
    assert _rows(f"{mech}_musket")[name].notes == [note]


def test_armour_penetration_note_follows_rule():
    assert AP_NOTE not in _rows("flintlock_pistol")["Flintlock Pistol"].notes
    notes = _rows("flintlock_pistol", ruleset=PENETRATION)["Flintlock Pistol"].notes
    assert notes == ["Misfire 1–2 (damp 1–4)", AP_NOTE]


def test_club_row_has_no_gun_notes():
    rows = _rows("matchlock_musket", ruleset=PENETRATION)
    club = rows["Matchlock Musket (club)"]
    assert club.notes == [] and club.melee and not club.ranged
    assert club.damage.startswith("1d6")
    assert not any(n.endswith("(club)") for n in _rows("matchlock_heavy_musket"))


def test_unloaded_without_pouch():
    assert _rows("wheellock_pistol", pouch=False)["Wheellock Pistol"].unloaded
    assert not _rows("wheellock_pistol")["Wheellock Pistol"].unloaded


def test_variable_damage():
    assert _rows("matchlock_pistol")["Matchlock Pistol"].damage == "1d8"
    assert _rows("matchlock_pistol", ruleset=FIREARMS)["Matchlock Pistol"].damage == "1d6"


def test_plain_weapons_have_no_declared_notes():
    data = game_data()
    for wid in ("short_bow", "sword", "ion_pistol"):
        assert weapon_notes(data.items[wid], PENETRATION) == []


def test_card_notes_are_the_declared_notes():
    rows = _rows("matchlock_musket", ruleset=PENETRATION)
    gun = rows["Matchlock Musket"]
    assert gun.card_notes == ["Misfire 1–3 (damp 1–6)", AP_NOTE]
    assert rows["Matchlock Musket (club)"].card_notes == []


def test_item_modal_shows_misfire_once(tmp_path):
    """The item pop-up shows the card's Misfire quality, not the same fact
    again from the attack row's notes; condition notes still come through."""
    import re
    from aose.characters import save_character
    from tests.energy_helpers import make_client
    client = make_client(tmp_path)
    gun = inst("matchlock_musket", equip="main_hand", condition="broken")
    save_character("hero", spec(items=[gun], ruleset=PENETRATION), client.characters_dir)
    html = client.get("/character/hero").text
    modal = re.search(rf'id="modal-item-[^"]*-{gun.instance_id}".*?</dialog>|'
                      rf'id="modal-item-[^"]*-{gun.instance_id}".*?class="ov-foot|'
                      rf'id="modal-item-[^"]*-{gun.instance_id}"(?:(?!id="modal-).)*', html, re.S)
    assert modal, "item modal not rendered"
    body = modal.group(0)
    assert "Misfire (1–3, damp 1–6)" in body          # the card's quality line
    assert "Misfire 1–3 (damp 1–6)" not in body       # not repeated as a note
    assert "+2 to hit vs non-magical metal armour" not in body
    assert "cannot fire" in body                       # condition note kept
