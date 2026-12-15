"""The wizard shop for a new character: a weapon, armour or shield bought goes
in hand or on when its place is free and the class may use it, and every
purchase is listed with what it cost and a one-press return at full price."""
import json

from aose.characters.drafts import load_draft, save_draft
from tests.wizard_helpers import drive_wizard_to_equipment, wizard_client

SPA = {"X-AOSE-SPA": "1"}


def _buy(client, draft_id, catalog_id, count=1):
    line = {"kind": "catalog", "catalog_id": catalog_id, "count": count, "material_id": ""}
    r = client.post(f"/wizard/{draft_id}/acquire", data={"line": json.dumps(line), "mode": "buy"})
    assert r.status_code == 303, r.text
    return load_draft(draft_id, client._drafts_dir)


def _cleric(tmp_path, gold=100):
    client = wizard_client(tmp_path)
    draft_id = drive_wizard_to_equipment(client, tmp_path, class_id="cleric")
    draft = load_draft(draft_id, client._drafts_dir)
    draft["gold"] = gold
    save_draft(draft_id, draft, client._drafts_dir)
    return client, draft_id


def _equipped(draft):
    return {i["catalog_id"]: i.get("equip") for i in draft["items"]}


def test_first_usable_weapon_armour_and_shield_are_readied(tmp_path):
    client, draft_id = _cleric(tmp_path)
    # A cleric may not use edged weapons (PB p48): the sword stays carried.
    assert _equipped(_buy(client, draft_id, "sword"))["sword"] is None
    assert _equipped(_buy(client, draft_id, "mace"))["mace"] == "main_hand"
    draft = _buy(client, draft_id, "leather_armor")
    assert _equipped(draft)["leather_armor"] == "armor"
    assert _equipped(_buy(client, draft_id, "shield"))["shield"] == "off_hand"
    # The hand is taken: a second blunt weapon stays carried.
    draft = _buy(client, draft_id, "war_hammer")
    assert _equipped(draft)["war_hammer"] is None and _equipped(draft)["mace"] == "main_hand"


def test_receipt_lists_purchases_and_a_return_refunds_one(tmp_path):
    client, draft_id = _cleric(tmp_path, gold=100)
    _buy(client, draft_id, "torch", count=6)
    _buy(client, draft_id, "mace")
    data = client.get(f"/wizard/{draft_id}/equipment", headers=SPA).json()["data"]
    lines = {p["catalog_id"]: p for p in data["receipt"]}
    assert lines["torch"]["units"] == 6 and lines["torch"]["paid_cp"] == 100
    assert lines["mace"]["paid_cp"] == 500
    assert data["spent_gp"] == 6 and data["gold"] == 94
    assert data["purse"] == [{"denom": "gp", "count": 94}] and data["purse_label"] == "Purse"
    # Return the mace (it was wielded): full price back, and it's gone.
    r = client.post(f"/wizard/{draft_id}/acquire/return", data={"line_id": lines["mace"]["id"]})
    assert r.status_code == 303, r.text
    data = client.get(f"/wizard/{draft_id}/equipment", headers=SPA).json()["data"]
    assert data["gold"] == 99 and data["spent_gp"] == 1
    assert [p["catalog_id"] for p in data["receipt"]] == ["torch"]
    assert not any(i["catalog_id"] == "mace" for i in load_draft(draft_id, client._drafts_dir)["items"])
