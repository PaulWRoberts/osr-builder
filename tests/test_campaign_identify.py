"""Referee awards arrive unidentified; receipts disguise; referee identifies."""
from tests.test_campaign_awards import alloc, character, data, error_status, party  # noqa: F401


def award(service, grants, uid="alice"):
    preview = service.preview("camp", "ref", [alloc(uid, grants=grants)])
    return service.confirm("camp", "ref", preview["id"])


RING = {"kind": "catalog", "catalog_id": "ring_protection_plus_1", "identified": False}
SWORD = {"kind": "enchanted", "catalog_id": "sword", "enchantment_id": "sword_plus_1", "identified": False}
POTION = {"kind": "catalog", "catalog_id": "potion_clairaudience", "count": 2, "identified": False}


def test_magic_grants_arrive_unidentified(party):
    database, service = party
    award(service, [RING, SWORD, POTION])
    spec, _ = character(database)
    ring = next(m for m in spec.magic_items if m.catalog_id == "ring_protection_plus_1")
    sword = next(i for i in spec.items if i.enchantment_id == "sword_plus_1")
    potions = [i for i in spec.items if i.catalog_id == "potion_clairaudience"]
    assert not ring.identified and not sword.identified
    assert len(potions) == 1 and potions[0].count == 2 and not potions[0].identified


def test_identified_grant_and_appearance(party):
    database, service = party
    award(service, [{**RING, "identified": True}, {**SWORD, "appearance": "a notched old blade"}])
    spec, _ = character(database)
    assert spec.magic_items[0].identified
    sword = next(i for i in spec.items if i.enchantment_id == "sword_plus_1")
    assert not sword.identified and sword.appearance == "a notched old blade"
    error_status(lambda: service.preview("camp", "ref", [alloc(grants=[{**RING, "appearance": "x" * 201}])]), 400)
    error_status(lambda: service.preview("camp", "ref", [alloc(grants=[{**RING, "identified": "yes"}])]), 400)


def test_mundane_and_container_grants_unaffected(party):
    database, service = party
    award(service, [{"kind": "catalog", "catalog_id": "sword"},
                    {"kind": "catalog", "catalog_id": "bag_of_holding"}])
    spec, _ = character(database)
    assert all(i.identified for i in spec.items)


def test_player_receipt_disguised_referee_true(party):
    _, service = party
    receipt = award(service, [RING, SWORD])
    mine = service.receipt(receipt["id"], "alice")
    text = repr(mine)
    assert "Ring of Protection" not in text and "ring_protection_plus_1" not in text
    assert "sword_plus_1" not in text and "Sword +1" not in text
    names = {i["name"] for i in mine["recipients"][0]["details"]["items"]}
    assert {"Unidentified ring", "Unidentified Sword"} <= names
    for entry in mine["recipients"][0]["details"]["items"]:
        assert not {"catalog_id", "enchantment_id", "charges_max", "extra_modifiers"} & set(entry)
    assert {g["name"] for g in mine["recipients"][0]["details"]["grants"]} == {"Unidentified ring", "Unidentified Sword"}
    referee = repr(service.receipt(receipt["id"], "ref"))
    assert "Ring of Protection +1" in referee
    assert "Ring of Protection" not in repr(service.history("camp", "alice"))


def test_identify_operation(party):
    database, service = party
    award(service, [RING])
    spec, revision = character(database)
    ring_id = spec.magic_items[0].instance_id
    listed = service.unidentified("camp", "ref", "pc-alice")
    assert listed[0]["name"] == "Ring of Protection +1" and listed[0]["disguise"] == "Unidentified ring"
    error_status(lambda: service.unidentified("camp", "alice", "pc-alice"), 403)
    error_status(lambda: service.identify("camp", "alice", "pc-alice", ring_id, revision, "op-x"), 403)
    error_status(lambda: service.identify("camp", "ref", "pc-alice", ring_id, revision - 1, "op-1"), 409)
    receipt = service.identify("camp", "ref", "pc-alice", ring_id, revision, "op-1")
    assert receipt["kind"] == "identify"
    spec, new_revision = character(database)
    assert spec.magic_items[0].identified and new_revision == revision + 1
    assert service.identify("camp", "ref", "pc-alice", ring_id, revision, "op-1") == receipt
    assert "Ring of Protection +1" in repr(service.receipt(receipt["id"], "alice"))
    error_status(lambda: service.identify("camp", "ref", "pc-alice", ring_id, new_revision, "op-2"), 400)
    assert service.unidentified("camp", "ref", "pc-alice") == []


def test_identify_in_retainer_world_has_a_receipt_entry(party):
    """Review #4: identifying a retainer-held item still records what it was."""
    from aose.models.character import MagicItemInstance, Retainer
    from tests.test_campaign_awards import make_spec
    database, service = party
    spec, _ = character(database)
    npc = make_spec("Hob")
    npc.magic_items = [MagicItemInstance(instance_id="rr", catalog_id="ring_protection_plus_1", identified=False)]
    spec.retainers = [Retainer(id="r1", spec=npc, loyalty=7)]
    with database.transaction() as conn:
        conn.execute("UPDATE characters SET spec=?,revision=revision+1 WHERE id='char-alice'", (spec.model_dump_json(),))
    _, revision = character(database)
    receipt = service.identify("camp", "ref", "pc-alice", "rr", revision, "op-r")
    names = [i["name"] for i in receipt["recipients"][0]["details"]["items"]]
    assert names == ["Ring of Protection +1"]


def test_identify_records_reason(party):
    database, service = party
    award(service, [RING])
    spec, revision = character(database)
    receipt = service.identify("camp", "ref", "pc-alice", spec.magic_items[0].instance_id, revision,
                               "op-reason", reason="Cast identify at the sage's tower")
    assert receipt["reason"] == "Cast identify at the sage's tower"
    assert service.receipt(receipt["id"], "alice")["reason"] == "Cast identify at the sage's tower"
