"""Race-as-class weapon bars and magic weapons through the allowance (Ruling A59).

* The OSE race-as-class classes read "They cannot use longbows or two-handed
  swords" (PB p72 duergar, p74 dwarf, p78 gnome, p82 halfling, p86
  svirfneblin; CC1 p10 goblin; CC4 p4 halfling hearthsinger, p6 halfling
  reeve). Their weapon lists are prose ("any appropriate to size") that reads
  as any, so each class carries its own ``weapons_barred``. Race-as-class is
  self-contained: the bar is the class's data, never the race's.
* Magic weapons follow "Per normal race / class restrictions" (RB p224 swords,
  p236 other weapons): an enchanted weapon is checked by its base weapon,
  against class bars and a kindred's bar alike.
"""
import random

import pytest
import yaml

from aose.data.loader import GameData
from aose.engine import quick_equipment as qe
from aose.engine.enchant import add_free_enchanted
from aose.engine.features import kindred_bar
from aose.engine.proficiency import allowed_weapon_ids
from aose.characters import load_draft, save_draft
from aose.characters.storage import load_character
from aose.paths import game_dir
from tests.test_size_allowances import (
    ABILITIES, OSE, _buy, _equip, _pack, _saved, _spec, _wizard_equip,
    client)  # noqa: F401  (the fixture, on this module's packs)
from tests.twin import TWIN_ID
from tools.validate_import import validate_file

BARRED = ("two_handed_sword", "long_bow")
RACE_AS_CLASS = ("duergar", "dwarf", "gnome", "goblin", "halfling", "halfling_hearthsinger",
                 "halfling_reeve", "svirfneblin")

# A fixture enchantment for any weapon (not book text).
FX_ENCHANTMENTS = [{"id": "fx_keen", "name_template": "{base} +1", "kind": "weapon",
                    "applies_to": {"include": ["any_weapon"]}, "magic_bonus": 1}]


@pytest.fixture(scope="module")
def packs(tmp_path_factory):
    root = tmp_path_factory.mktemp("barred")
    pack = _pack(root)
    (pack / "enchantments.yaml").write_text(yaml.safe_dump(FX_ENCHANTMENTS, sort_keys=False),
                                            encoding="utf-8")
    return root


def _magic_equip(client, character_id, base_id):
    spec = load_character(character_id, client.characters)
    inst = next(i for i in spec.items if i.catalog_id == base_id and i.enchantment_id)
    return client.post(f"/character/{character_id}/inventory/equip",
                       data={"category": "enchanted", "instance_id": inst.instance_id})


def _race_as_class_draft(client, class_id, gold=500):
    """A draft under demihuman classes driven to the Equipment step."""
    r = client.get("/wizard/new")
    draft_id = r.headers["location"].strip("/").split("/")[1]
    draft = load_draft(draft_id, client.drafts)
    draft["abilities"] = dict(ABILITIES)
    draft["ruleset"] = {**draft.get("ruleset", {}), "demihumans": "demihuman_classes"}
    save_draft(draft_id, draft, client.drafts)
    for step, form in (("abilities", {}), ("class", {"class_id": class_id}), ("adjust", {}),
                       ("hp/roll", None), ("hp", None),
                       ("identity", {"name": "Wren", "alignment": "neutral"}),
                       ("equipment/roll-gold", None)):
        r = client.post(f"/wizard/{draft_id}/{step}", data=form)
        assert r.status_code == 303, (step, r.text)
    draft = load_draft(draft_id, client.drafts)
    draft["gold"] = gold
    save_draft(draft_id, draft, client.drafts)
    return draft_id


def _with_magic(spec, base_id, enchantment_id, data):
    add_free_enchanted(spec, base_id, enchantment_id, data)
    return spec


# ── the data ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("class_id", RACE_AS_CLASS)
def test_race_as_class_bars_its_own_longbows_and_two_handed_swords(class_id):
    cls = OSE.classes[class_id]
    assert set(cls.weapons_barred) == set(BARRED)
    allowance = allowed_weapon_ids([cls], OSE)
    assert not any(allowance.allows(OSE.items[w]) for w in BARRED)
    assert allowance.allows(OSE.items["short_sword"])
    # The class's own data, not the race's: no kindred bar reaches it.
    assert not kindred_bar(_spec(cls.race_locked, class_id, OSE), OSE)


def test_free_text_still_reads_as_any_apart_from_the_bar():
    allowance = allowed_weapon_ids([OSE.classes["halfling"]], OSE)
    assert allowance.listed == "all"
    assert all(allowance.allows(OSE.items[w]) for w in ("sling", "short_bow", "sword", "spear"))
    assert allowed_weapon_ids([OSE.classes["fighter"]], OSE).allows(OSE.items["two_handed_sword"])


def test_loader_refuses_a_misspelt_barred_id(tmp_path):
    pack = _pack(tmp_path)
    path = pack / "classes" / "fx_scout.yaml"
    scout = yaml.safe_load(path.read_text(encoding="utf-8"))
    scout["weapons_barred"] = ["fx_bowe"]
    path.write_text(yaml.safe_dump(scout, sort_keys=False), encoding="utf-8")
    with pytest.raises(ValueError, match="weapons_barred"):
        GameData.load(pack)
    assert validate_file(game_dir("ose") / "classes" / "halfling.yaml", "class") == []


def test_kit_heuristic_never_draws_a_barred_weapon():
    for class_id in ("halfling", "dwarf"):
        for seed in range(40):
            kit = qe.roll_kit(class_id, OSE, rng=random.Random(seed))
            assert not {e.id for e in kit.inventory} & set(BARRED), (class_id, seed)


# ── the sheet and the wizard ───────────────────────────────────────────────

@pytest.mark.parametrize("class_id", ["halfling", "dwarf"])
def test_race_as_class_is_refused_at_the_sheet(client, class_id):
    character_id = _saved(client, _spec(class_id, class_id, OSE,
                                        items=(*BARRED, "short_sword", "sling")))
    for weapon in BARRED:
        r = _equip(client, character_id, weapon)
        assert r.status_code == 400 and "This class cannot use" in r.text, weapon
    assert _equip(client, character_id, "short_sword").status_code == 303
    spec = load_character(character_id, client.characters)
    assert {i.catalog_id for i in spec.items if i.equip} == {"short_sword"}


def test_halfling_class_can_equip_a_short_sword_and_a_sling(client):
    for weapon in ("short_sword", "sling"):
        character_id = _saved(client, _spec("halfling", "halfling", OSE, items=(weapon,)))
        assert _equip(client, character_id, weapon).status_code == 303, weapon


@pytest.mark.parametrize("class_id", ["halfling", "dwarf"])
def test_race_as_class_is_refused_in_the_wizard(client, class_id):
    draft_id = _race_as_class_draft(client, class_id)
    for weapon in BARRED:
        r = _wizard_equip(client, draft_id, _buy(client, draft_id, weapon))
        assert r.status_code == 400 and "This class cannot use" in r.text, weapon
    assert _wizard_equip(client, draft_id, _buy(client, draft_id, "short_sword")).status_code == 303


# ── magic weapons ──────────────────────────────────────────────────────────

def test_magic_two_handed_sword_is_refused_to_a_halfling_class(client):
    halfling = _saved(client, _with_magic(_spec("halfling", "halfling", OSE),
                                          "two_handed_sword", "sword_plus_1", OSE))
    r = _magic_equip(client, halfling, "two_handed_sword")
    assert r.status_code == 400 and "Two-Handed Sword +1" in r.text
    fighter = _saved(client, _with_magic(_spec("human", "fighter", OSE),
                                         "two_handed_sword", "sword_plus_1", OSE))
    assert _magic_equip(client, fighter, "two_handed_sword").status_code == 303
    spec = load_character(fighter, client.characters)
    assert [i.enchantment_id for i in spec.items if i.equip == "main_hand"] == ["sword_plus_1"]


def test_magic_sword_is_refused_to_a_cleric():
    """A cleric's blunt-only rule reaches a magic sword (RB p224)."""
    from aose.engine.inventory_actions import equip_thing
    from aose.engine.proficiency import equip_gates
    spec = _with_magic(_spec("human", "cleric", OSE), "sword", "sword_plus_1", OSE)
    with pytest.raises(ValueError, match="cannot use"):
        equip_thing(spec, "enchanted", spec.items[-1].instance_id, data=OSE,
                    **equip_gates(spec, OSE))
    spec = _with_magic(_spec("human", "cleric", OSE), "mace", "mace_plus_1", OSE)
    equip_thing(spec, "enchanted", spec.items[-1].instance_id, data=OSE, **equip_gates(spec, OSE))
    assert spec.items[-1].equip == "main_hand"


def test_magic_large_weapon_is_refused_to_a_small_kindred(client, packs):
    fx = GameData.load(packs / TWIN_ID)
    wee = _saved(client, _with_magic(_spec("fx_wee", "fx_warden", fx, game=TWIN_ID),
                                     "fx_bow", "fx_keen", fx))
    r = _magic_equip(client, wee, "fx_bow")
    assert r.status_code == 400 and "can't use Large weapons" in r.text
    kin = _saved(client, _with_magic(_spec("fx_kin", "fx_warden", fx, game=TWIN_ID),
                                     "fx_bow", "fx_keen", fx))
    assert _magic_equip(client, kin, "fx_bow").status_code == 303
