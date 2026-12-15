"""Weapon size and armour bulk allowances, and a kindred's weapon bar
(plan 2a Task 8; user decision D6, Rulings A56 and A58).

* Class lists name weapons by size ("Small weapons", DW p116) and armour by
  bulk ("Light armour", DW p117).
* A Small kindred can't use Large weapons (DW p41, p49, p53):
  ``mechanical.prohibited_weapon_sizes``.
* OSE races' "cannot use longbows or two-handed swords" (PB p32 duergar, p33
  dwarf, p35 gnome, p37 halfling, p39 svirfneblin; CC1 p22 goblin):
  ``mechanical.prohibited_weapons``, now enforced the same way. A race-as-class
  character keeps its class's own allowance.

The Small-kindred cases run on a temp copy of the fixture pack with a sized
weapon, a Small kindred and a size-listing class, so they don't depend on
Dolmenwood's content.
"""
import json
import random
import shutil

import pytest
import yaml
from fastapi.testclient import TestClient

from aose.characters import load_draft, save_draft
from aose.characters.storage import load_character, new_character_id, save_character
from aose.data.games import Games
from aose.data.loader import GameData
from aose.engine import quick_equipment as qe
from aose.engine.features import kindred_bar, kindred_barred_sizes
from aose.engine.proficiency import (
    KindredBar, allowed_armor_ids, allowed_weapon_ids, equip_gates)
from aose.engine.storage import add_item
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.models.storage import StorageLocation
from aose.paths import game_dir
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR, FIXTURE_PACK, TWIN_ID
from tools.validate_import import validate_file

SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}
CARRIED = StorageLocation(kind="carried")
OSE = GameData.load(game_dir("ose"))
ABILITIES = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}

SIZED_ITEMS = [
    {"id": "fx_bow", "item_type": "weapon", "name": "Fixture Longbow", "category": "weapons",
     "cost_gp": 40, "weight_cn": 30, "damage": {"variable": "1d6"}, "qualities": ["melee"],
     "size": "large"},
    {"id": "fx_blade", "item_type": "weapon", "name": "Fixture Blade", "category": "weapons",
     "cost_gp": 10, "weight_cn": 30, "damage": {"variable": "1d8"}, "qualities": ["melee"],
     "size": "medium"},
    {"id": "fx_mail", "item_type": "armor", "name": "Fixture Mail", "category": "armor",
     "cost_gp": 40, "weight_cn": 400, "ac_descending": 5, "movement_impact": "metal"},
]
WEE = {"id": "fx_wee", "name": "Fixture Wee", "size": "small", "languages": ["fx_common"],
       "allowed_classes": [],
       "features": [{"id": "fx_small", "name": "Armour and Weapons",
                     "text": "A fixture bar (not Dolmenwood text).",
                     "mechanical": {"prohibited_weapon_sizes": ["large"]}}]}


def _pack(root, *, scout_armour=("Light armour",)):
    """OSE and the fixture pack under ``root``, the fixture pack with sized
    weapons, a Small kindred and a class that lists weapons by size."""
    shutil.copytree(game_dir("ose"), root / "ose")
    pack = root / TWIN_ID
    shutil.copytree(FIXTURE_PACK, pack)
    items = pack / "equipment" / "items.yaml"
    items.write_text(items.read_text(encoding="utf-8").replace("qualities: [melee]",
                                                               "qualities: [melee]\n  size: small")
                     + yaml.safe_dump(SIZED_ITEMS, sort_keys=False), encoding="utf-8")
    (pack / "races" / "fx_wee.yaml").write_text(yaml.safe_dump(WEE, sort_keys=False),
                                               encoding="utf-8")
    scout = yaml.safe_load((pack / "classes" / "fx_warden.yaml").read_text(encoding="utf-8"))
    scout.pop("kit")
    scout.update(id="fx_scout", name="Fixture Scout",
                 weapons_allowed=["Small weapons", "Medium weapons"],
                 armor_allowed=list(scout_armour))
    (pack / "classes" / "fx_scout.yaml").write_text(yaml.safe_dump(scout, sort_keys=False),
                                                   encoding="utf-8")
    return pack


@pytest.fixture(scope="module")
def packs(tmp_path_factory):
    root = tmp_path_factory.mktemp("sized")
    _pack(root)
    return root


@pytest.fixture
def fx(packs):
    return GameData.load(packs / TWIN_ID)


@pytest.fixture
def client(tmp_path, packs):
    app = create_app(games=Games.load(packs), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    client = TestClient(app, follow_redirects=False)
    client.characters = tmp_path / "characters"
    client.drafts = tmp_path / "drafts"
    return client


def _spec(race_id, class_id, data, *, game=None, items=()):
    rules = RuleSet(game=game, **data.game.pinned_rules) if game else RuleSet()
    spec = CharacterSpec(name="Wren", race_id=race_id, alignment="neutral", ruleset=rules,
                         abilities=ABILITIES,
                         classes=[ClassEntry(class_id=class_id, level=1, hp_rolls=[6])])
    for item_id in items:
        add_item(spec, item_id, 1, CARRIED, data)
    return spec


def _saved(client, spec):
    character_id = new_character_id()
    save_character(character_id, spec, client.characters)
    return character_id


def _equip(client, character_id, catalog_id):
    spec = load_character(character_id, client.characters)
    inst = next(i for i in spec.items if i.catalog_id == catalog_id)
    return client.post(f"/character/{character_id}/inventory/equip",
                       data={"category": "item", "instance_id": inst.instance_id})


def _shop_ids(acquisition):
    return {item["id"] for shelf in acquisition["shop"] for item in shelf["items"]}


def _equipment_draft(client, race_id, class_id, *, game=None, gold=500):
    """A draft driven to the Equipment step with ``gold`` to spend."""
    r = client.get("/wizard/new" + (f"?game={game}" if game else ""))
    draft_id = r.headers["location"].strip("/").split("/")[1]
    draft = load_draft(draft_id, client.drafts)
    draft["abilities"] = dict(ABILITIES)
    save_draft(draft_id, draft, client.drafts)
    for step, form in (("abilities", {}), ("race", {"race_id": race_id}),
                       ("class", {"class_id": class_id}), ("adjust", {}), ("hp/roll", None),
                       ("hp", None), ("identity", {"name": "Wren", "alignment": "neutral"}),
                       ("equipment/roll-gold", None)):
        r = client.post(f"/wizard/{draft_id}/{step}", data=form)
        assert r.status_code == 303, (step, r.text)
    draft = load_draft(draft_id, client.drafts)
    draft["gold"] = gold
    save_draft(draft_id, draft, client.drafts)
    return draft_id


def _buy(client, draft_id, catalog_id):
    line = json.dumps({"kind": "catalog", "catalog_id": catalog_id, "count": 1})
    r = client.post(f"/wizard/{draft_id}/acquire", data={"line": line, "mode": "buy"})
    assert r.status_code == 303, r.text
    draft = load_draft(draft_id, client.drafts)
    return next(i["instance_id"] for i in reversed(draft["items"])
                if i["catalog_id"] == catalog_id)


def _wizard_equip(client, draft_id, instance_id):
    return client.post(f"/wizard/{draft_id}/inventory/equip",
                       data={"category": "item", "instance_id": instance_id})


# ── tokens ─────────────────────────────────────────────────────────────────

def test_small_and_medium_weapons_token(fx):
    allowance = allowed_weapon_ids([fx.classes["fx_scout"]], fx)
    assert allowance.listed == {"fx_knife", "fx_blade"}
    assert allowance.allows(fx.items["fx_knife"]) and allowance.allows(fx.items["fx_blade"])
    assert not allowance.allows(fx.items["fx_bow"])


def test_light_armour_token(fx):
    assert allowed_armor_ids([fx.classes["fx_scout"]], fx) == {"fx_hide"}
    # Resolved before the fail-open path: on OSE's catalogue, leather only.
    light = OSE.classes["fighter"].model_copy(update={"armor_allowed": ["Light armour"]})
    armour = allowed_armor_ids([light], OSE)
    assert "leather_armor" in armour and "chain_mail" not in armour
    heavy = OSE.classes["fighter"].model_copy(update={"armor_allowed": ["Heavy armor"]})
    assert "chain_mail" in allowed_armor_ids([heavy], OSE)


def test_loader_refuses_a_misspelt_token_and_a_bad_bar(tmp_path):
    _pack(tmp_path, scout_armour=("Ligth armour",))
    with pytest.raises(ValueError, match="Ligth armour"):
        GameData.load(tmp_path / TWIN_ID)
    _pack(tmp_path / "b")
    wee = tmp_path / "b" / TWIN_ID / "races" / "fx_wee.yaml"
    wee.write_text(wee.read_text(encoding="utf-8").replace("- large", "- huge"),
                   encoding="utf-8")
    with pytest.raises(ValueError, match="huge"):
        GameData.load(tmp_path / "b" / TWIN_ID)


def test_validator_refuses_an_unknown_weapon_size(tmp_path):
    path = tmp_path / "items.yaml"
    path.write_text(yaml.safe_dump([{**SIZED_ITEMS[0], "size": "huge"}]), encoding="utf-8")
    assert validate_file(path, "item")
    path.write_text(yaml.safe_dump(SIZED_ITEMS[:1]), encoding="utf-8")
    assert validate_file(path, "item") == []


# ── a Small kindred's Large weapons ────────────────────────────────────────

def test_kindred_bar_reads_the_race_feature(fx):
    assert kindred_barred_sizes(_spec("fx_wee", "fx_warden", fx, game=TWIN_ID), fx) == {"large"}
    assert not kindred_bar(_spec("fx_kin", "fx_warden", fx, game=TWIN_ID), fx)


def test_small_kindred_cannot_equip_a_large_weapon(client, fx):
    character_id = _saved(client, _spec("fx_wee", "fx_warden", fx, game=TWIN_ID,
                                         items=("fx_bow", "fx_blade")))
    r = _equip(client, character_id, "fx_bow")
    assert r.status_code == 400 and "Fixture Wees can't use Large weapons." in r.text
    assert _equip(client, character_id, "fx_blade").status_code == 303
    kin_id = _saved(client, _spec("fx_kin", "fx_warden", fx, game=TWIN_ID, items=("fx_bow",)))
    assert _equip(client, kin_id, "fx_bow").status_code == 303


def test_wizard_shop_hides_large_weapons_for_a_small_kindred(client):
    draft_id = _equipment_draft(client, "fx_wee", "fx_warden", game=TWIN_ID)
    shop = _shop_ids(client.get(f"/wizard/{draft_id}/equipment",
                                headers=SPA).json()["data"]["acquisition"])
    assert "fx_bow" not in shop and {"fx_knife", "fx_blade"} <= shop
    kin = _equipment_draft(client, "fx_kin", "fx_warden", game=TWIN_ID)
    assert "fx_bow" in _shop_ids(client.get(f"/wizard/{kin}/equipment",
                                            headers=SPA).json()["data"]["acquisition"])


def test_wizard_equip_refuses_a_large_weapon_for_a_small_kindred(client):
    draft_id = _equipment_draft(client, "fx_wee", "fx_warden", game=TWIN_ID)
    r = _wizard_equip(client, draft_id, _buy(client, draft_id, "fx_bow"))
    assert r.status_code == 400 and "Large" in r.text
    assert _wizard_equip(client, draft_id, _buy(client, draft_id, "fx_blade")).status_code == 303


def test_race_change_puts_down_a_barred_weapon(client):
    draft_id = _equipment_draft(client, "fx_kin", "fx_warden", game=TWIN_ID)
    assert _wizard_equip(client, draft_id, _buy(client, draft_id, "fx_bow")).status_code == 303
    assert client.post(f"/wizard/{draft_id}/race", data={"race_id": "fx_wee"}).status_code == 303
    draft = load_draft(draft_id, client.drafts)
    assert [i.get("equip") for i in draft["items"] if i["catalog_id"] == "fx_bow"] == [None]
    assert draft["equipment_notices"] == [
        "Fixture Longbow unequipped: Fixture Wees can't use Large weapons."]


# ── OSE races' recorded bars (A58) ─────────────────────────────────────────

@pytest.mark.parametrize("race_id", ["duergar", "dwarf", "gnome", "goblin", "halfling",
                                     "svirfneblin"])
def test_ose_small_races_bar_longbows_and_two_handed_swords(race_id):
    bar = kindred_bar(_spec(race_id, "fighter", OSE), OSE)
    assert bar.weapon_ids == {"long_bow", "two_handed_sword"}


def test_ose_halfling_fighter_is_refused_at_the_sheet(client):
    character_id = _saved(client, _spec("halfling", "fighter", OSE,
                                        items=("two_handed_sword", "long_bow", "sword")))
    for weapon in ("two_handed_sword", "long_bow"):
        r = _equip(client, character_id, weapon)
        assert r.status_code == 400 and "Halflings can't use" in r.text, weapon
    assert _equip(client, character_id, "sword").status_code == 303
    human = _saved(client, _spec("human", "fighter", OSE, items=("two_handed_sword",)))
    assert _equip(client, human, "two_handed_sword").status_code == 303


def test_ose_halfling_fighter_is_refused_in_the_wizard(client):
    draft_id = _equipment_draft(client, "halfling", "fighter")
    shop = _shop_ids(client.get(f"/wizard/{draft_id}/equipment",
                                headers=SPA).json()["data"]["acquisition"])
    assert not {"two_handed_sword", "long_bow"} & shop and "sword" in shop
    for weapon in ("two_handed_sword", "long_bow"):
        r = _wizard_equip(client, draft_id, _buy(client, draft_id, weapon))
        assert r.status_code == 400 and "Halflings can't use" in r.text, weapon
    human = _equipment_draft(client, "human", "fighter")
    assert _wizard_equip(client, human, _buy(client, human, "two_handed_sword")).status_code == 303


def test_ose_sheet_shop_and_proficiency_respect_the_bar(client):
    halfling = _saved(client, _spec("halfling", "fighter", OSE))
    data = client.get(f"/character/{halfling}", headers=SPA).json()["data"]
    assert not {"two_handed_sword", "long_bow"} & _shop_ids(data["acquisition"])
    r = client.post(f"/character/{halfling}/proficiency/add",
                    data={"weapon_id": "two_handed_sword"})
    assert r.status_code == 400


def test_race_as_class_keeps_its_own_allowance():
    """The halfling class is self-contained: the halfling race's bar doesn't
    reach it, and its own weapon list decides."""
    spec = _spec("halfling", "halfling", OSE)
    assert not kindred_bar(spec, OSE)
    assert equip_gates(spec, OSE)["allowed_weapons"].bar == KindredBar()


def test_kit_heuristic_draws_no_barred_weapon():
    bar = KindredBar(kindred="Test", weapon_ids=frozenset({"battle_axe", "polearm", "sword"}))
    for seed in range(40):
        kit = qe.roll_kit("beast_master", OSE, rng=random.Random(seed), bar=bar)
        assert not {e.id for e in kit.inventory} & bar.weapon_ids, seed
    listed = sorted(allowed_weapon_ids([OSE.classes["cultist"]], OSE).listed)
    one = KindredBar(kindred="Test", weapon_ids=frozenset(listed[:1]))
    for seed in range(20):
        kit = qe.roll_kit("cultist", OSE, rng=random.Random(seed), bar=one)
        assert listed[0] not in {e.id for e in kit.inventory}, seed
