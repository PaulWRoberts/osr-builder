"""Transactional referee awards and private, durable receipts."""
import copy
import importlib.util
import json
import re
import time

import pytest

from aose.data.loader import GameData
from aose.models import CharacterSpec, ClassEntry, RuleSet
from tests.content_helpers import every_book, sources_except
from aose.paths import game_dir

# Every book on (campaign and characters), test-only sources included.
BOOKS = every_book("canonical-blocked", "campaign-blocked", "campaign_primary", "campaign_alternate")


def test_awards_service_exists():
    try:
        available = importlib.util.find_spec("aose.campaigns.awards") is not None
    except ModuleNotFoundError:
        available = False
    assert available, "Campaign awards service has not been implemented"


@pytest.fixture(scope="module")
def data():
    return GameData.load(game_dir("ose"))


def make_spec(name="Ada", multiclass=False):
    return CharacterSpec(
        name=name, race_id="human", alignment="neutral",
        abilities={"STR": 18, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        classes=[ClassEntry(class_id="fighter", hp_rolls=[8])]
        + ([ClassEntry(class_id="magic_user", hp_rolls=[4])] if multiclass else []),
        notes="owner secret", other_possessions=["old key"],
        ruleset=RuleSet(content_sources=BOOKS),
    )


@pytest.fixture
def party(tmp_path, data):
    from aose.characters.database import Database
    from aose.campaigns.awards import AwardsService
    from aose.campaigns.service import CampaignService
    database = Database(tmp_path / "campaign.sqlite3")
    CampaignService(database)
    service = AwardsService(database, data)
    with database.transaction() as conn:
        conn.execute("INSERT INTO campaigns(id,name,referee_uid,status,revision,ruleset) VALUES ('camp','Delvers','ref','active',1,?)",
                     (RuleSet(content_sources=BOOKS).model_dump_json(),))
        for uid in ("ref", "alice", "bob", "peer"):
            conn.execute("INSERT INTO members(id,campaign_id,uid,display_name) VALUES (?,?,?,?)", ("member-" + uid, "camp", uid, uid.title()))
        for uid, name in (("alice", "Ada"), ("bob", "Bram")):
            spec = make_spec(name, multiclass=uid == "alice")
            conn.execute("INSERT INTO characters(id,owner_uid,spec,revision) VALUES (?,?,?,?)", ("char-" + uid, uid, spec.model_dump_json(), 1))
            conn.execute("INSERT INTO assignments(id,campaign_id,character_id,peer_shared) VALUES (?,?,?,?)", ("pc-" + uid, "camp", "char-" + uid, 1))
    return database, service


def character(database, uid="alice"):
    with database.connect() as conn:
        row = conn.execute("SELECT * FROM characters WHERE id=?", ("char-" + uid,)).fetchone()
        return CharacterSpec.model_validate_json(row["spec"]), row["revision"]


def alloc(uid="alice", **kwargs):
    return {"assignment_id": "pc-" + uid, "xp": 0, "coins": {}, "grants": [], **kwargs}


def error_status(fn, expected):
    from aose.campaigns.service import CampaignError
    with pytest.raises(CampaignError) as error:
        fn()
    assert error.value.status == expected


def test_preview_is_read_only_then_atomic_multiclass_award_and_durable_retry(party, data):
    database, service = party
    preview = service.preview("camp", "ref", [alloc(xp=101, coins={"gp": 7}), alloc("bob", xp=20)], session_label="Session one", reason="Ruins")
    assert character(database)[1] == 1
    xp = preview["recipients"][0]["details"]["xp"]
    assert [(x["class_id"], x["delta"]) for x in xp] == [("fighter", 55), ("magic_user", 50)]
    receipt = service.confirm("camp", "ref", preview["id"])
    assert receipt["session_label"] == "Session one"
    assert [x.xp for x in character(database)[0].classes] == [55, 50]
    assert character(database)[0].coins[0].count == 7
    from aose.campaigns.awards import AwardsService
    restarted = AwardsService(database, data)
    assert restarted.confirm("camp", "ref", preview["id"]) == receipt
    assert character(database)[1] == 2
    assert len(restarted.history("camp", "ref")) == 1


def test_stale_recipient_rolls_back_entire_award(party):
    database, service = party
    preview = service.preview("camp", "ref", [alloc(xp=100), alloc("bob", xp=100)])
    with database.transaction() as conn:
        conn.execute("UPDATE characters SET revision=revision+1 WHERE id='char-bob'")
    error_status(lambda: service.confirm("camp", "ref", preview["id"]), 409)
    assert character(database)[1] == 1
    assert character(database)[0].classes[0].xp == 0
    assert service.history("camp", "ref") == []


def test_random_properties_resolved_once_and_bundles_preserved(party, data, monkeypatch):
    database, service = party
    random_item = next(i for i in data.items.values() if getattr(i, "charge_dice", None))
    bundle = next(i for i in data.items.values() if i.item_type == "ammunition" and i.bundle_count > 1)
    preview = service.preview("camp", "ref", [alloc(grants=[{"kind": "catalog", "catalog_id": random_item.id}, {"kind": "catalog", "catalog_id": bundle.id, "count": 2 * bundle.bundle_count}])])
    def no_reroll(*args, **kwargs):
        raise AssertionError("A saved preview must never reroll random properties")
    monkeypatch.setattr("aose.engine.magic.roll", no_reroll)
    assert service.get_preview("camp", "ref", preview["id"]) == preview
    receipt = service.confirm("camp", "ref", preview["id"])
    spec, _ = character(database)
    magic = spec.magic_items[0]
    details = preview["recipients"][0]["details"]["items"]
    resolved = next(i for i in details if i["kind"] == "magic_item")
    assert magic.charges_max == resolved["charges_max"]
    assert magic.instance_id == resolved["instance_id"]
    assert sum(i.count for i in spec.items if i.catalog_id == bundle.id) == 2 * bundle.bundle_count
    assert receipt["recipients"][0]["details"]["encumbrance"] == preview["recipients"][0]["details"]["encumbrance"]


def test_recipient_content_gate_aborts_preview(party, data):
    database, service = party
    item = next(i for i in data.items.values() if i.source != "ose_core" and i.item_type not in ("animal", "vehicle", "magic", "container"))
    spec, _ = character(database, "bob")
    spec.ruleset.content_sources = [s for s in BOOKS if s != item.source]
    with database.transaction() as conn:
        conn.execute("UPDATE characters SET spec=? WHERE id='char-bob'", (spec.model_dump_json(),))
    error_status(lambda: service.preview("camp", "ref", [alloc(xp=1), alloc("bob", grants=[{"kind": "catalog", "catalog_id": item.id}])]), 400)
    with database.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM award_previews").fetchone()[0] == 0
    assert character(database)[0].classes[0].xp == 0


@pytest.mark.parametrize("allocations", [[], [alloc(), alloc()], [alloc(xp=-1)], [alloc(xp=True)], [alloc(xp=2**40)], [alloc(coins={"gp": -1})], [alloc(coins={"bad": 1})], [alloc(grants=[{"kind": "possession", "text": " "}])], [alloc(grants=[{"kind": "catalog", "catalog_id": "sword", "count": 0}])]])
def test_rejects_bad_allocations_without_mutation(party, allocations):
    database, service = party
    error_status(lambda: service.preview("camp", "ref", allocations), 400)
    assert character(database)[1] == 1


def test_preview_expiry_role_and_campaign_revision_rechecked(party):
    database, service = party
    preview = service.preview("camp", "ref", [alloc(xp=1)])
    with database.transaction() as conn:
        conn.execute("UPDATE award_previews SET expires_at=? WHERE id=?", (time.time() - 1, preview["id"]))
    error_status(lambda: service.confirm("camp", "ref", preview["id"]), 409)
    preview = service.preview("camp", "ref", [alloc(xp=1)])
    with database.transaction() as conn:
        conn.execute("UPDATE campaigns SET revision=revision+1 WHERE id='camp'")
    error_status(lambda: service.confirm("camp", "ref", preview["id"]), 409)
    error_status(lambda: service.preview("camp", "alice", [alloc(xp=1)]), 403)
    error_status(lambda: service.get_preview("camp", "alice", preview["id"]), 403)


def test_health_is_bounded_logged_and_deduplicated(party):
    database, service = party
    result = service.health("camp", "ref", "pc-bob", "damage", 100, 1, "health-one", reason="Trap")
    assert result["recipients"][0]["details"]["hp"] == {"before": 8, "after": 0, "delta": -8}
    assert character(database, "bob")[0].damage_taken == 8
    assert service.health("camp", "ref", "pc-bob", "damage", 100, 1, "health-one") == result
    assert character(database, "bob")[1] == 2
    error_status(lambda: service.health("camp", "ref", "pc-bob", "set", 6, 1, "health-two"), 409)
    # a dead character can't be healed: only Resurrect or Undo bring them back
    error_status(lambda: service.health("camp", "ref", "pc-bob", "heal", 2, 2, "health-three"), 400)
    assert character(database, "bob")[0].death_state == "dead"
    service.health("camp", "ref", "pc-bob", "undo_death", 0, 2, "health-four")
    bob = character(database, "bob")[0]
    assert (bob.damage_taken, bob.death_state) == (0, "alive")


def test_health_magic_heal_revives_dying(party):
    database, service = party
    with database.transaction() as conn:
        spec = character(database, "bob")[0]
        spec.ruleset.deaths_door = True
        conn.execute("UPDATE characters SET spec=? WHERE id='char-bob'", (spec.model_dump_json(),))
    service.health("camp", "ref", "pc-bob", "damage", 10, 1, "h-1")      # 8 hp -> -2
    assert character(database, "bob")[0].death_state == "dying"
    error_status(lambda: service.health("camp", "ref", "pc-bob", "heal", 3, 2, "h-2"), 400)
    service.health("camp", "ref", "pc-bob", "heal_magic", 3, 2, "h-3")
    bob = character(database, "bob")[0]
    assert bob.death_state == "alive" and bob.weakened


def test_health_unknown_action(party):
    _, service = party
    error_status(lambda: service.health("camp", "ref", "pc-bob", "explode", 1, 1, "h-x"), 400)


def test_receipts_filter_owners_and_keep_personal_history_after_departure(party):
    database, service = party
    preview = service.preview("camp", "ref", [alloc(xp=100), alloc("bob", xp=777, coins={"pp": 333})])
    receipt = service.confirm("camp", "ref", preview["id"])
    owner = service.receipt(receipt["id"], "alice")
    assert [r["name"] for r in owner["recipients"]] == ["Ada"]
    serialized = json.dumps(owner)
    # whole numbers only: the receipt's random id and Unix timestamp can hold "777" by chance
    for number in ("777", "333"):
        assert not re.search(rf"\b{number}\b", serialized)
    for forbidden in ("Bram", "char-bob", "owner secret", "owner_uid", "before_spec", "after_spec", "actor_uid"):
        assert forbidden not in serialized
    error_status(lambda: service.receipt(receipt["id"], "peer"), 404)
    assert len(service.history("camp", "alice")) == 1
    assert service.history("camp", "peer") == []
    with database.transaction() as conn:
        conn.execute("DELETE FROM assignments WHERE id='pc-alice'")
        conn.execute("DELETE FROM members WHERE campaign_id='camp' AND uid='alice'")
    assert service.receipt(receipt["id"], "alice") == owner
    assert len(service.personal_history("alice")) == 1
    error_status(lambda: service.history("camp", "alice"), 404)


def test_exact_reversal_restores_pre_state_and_appends_linked_receipt(party):
    database, service = party
    before = character(database)[0]
    preview = service.preview("camp", "ref", [alloc(xp=101, coins={"gp": 12}, grants=[{"kind": "gem", "value": 100, "count": 2}]), alloc("bob", xp=30)])
    receipt = service.confirm("camp", "ref", preview["id"])
    reversed_receipt = service.reverse("camp", "ref", receipt["id"], "reverse-one")
    assert reversed_receipt["reverses_id"] == receipt["id"]
    assert character(database)[0] == before
    assert character(database)[1] == 3
    assert len(service.history("camp", "ref")) == 2
    assert service.reverse("camp", "ref", receipt["id"], "reverse-one") == reversed_receipt
    error_status(lambda: service.reverse("camp", "ref", receipt["id"], "reverse-two"), 409)


def test_reversal_refuses_any_later_edit_and_is_atomic(party):
    database, service = party
    preview = service.preview("camp", "ref", [alloc(xp=100), alloc("bob", xp=30)])
    receipt = service.confirm("camp", "ref", preview["id"])
    with database.transaction() as conn:
        conn.execute("UPDATE characters SET revision=revision+1 WHERE id='char-bob'")
    error_status(lambda: service.reverse("camp", "ref", receipt["id"], "reverse-one"), 409)
    assert character(database)[0].classes[0].xp == 55
    assert len(service.history("camp", "ref")) == 1


def test_reversal_requires_all_original_assignments(party):
    database, service = party
    preview = service.preview("camp", "ref", [alloc(xp=10)])
    receipt = service.confirm("camp", "ref", preview["id"])
    with database.transaction() as conn:
        conn.execute("DELETE FROM assignments WHERE id='pc-alice'")
    error_status(lambda: service.reverse("camp", "ref", receipt["id"], "reverse-one"), 409)


def test_operation_ids_cannot_be_reused_across_campaign_or_actor(party):
    database, service = party
    service.health("camp", "ref", "pc-bob", "damage", 1, 1, "health-one")
    with database.transaction() as conn:
        conn.execute("UPDATE campaigns SET referee_uid='alice',revision=revision+1 WHERE id='camp'")
    error_status(lambda: service.health("camp", "alice", "pc-bob", "damage", 1, 2, "health-one"), 409)
    assert character(database, "bob")[0].damage_taken == 1


def test_all_grant_adapters_create_carried_unequipped_objects(party, data):
    database, service = party
    from aose.engine.enchant import compatible_bases
    container = next(i for i in data.items.values() if i.item_type == "container" and i.source == "ose_core")
    ench = next(e for e in data.enchantments.values() if e.source == "ose_core" and compatible_bases(e, data))
    base = compatible_bases(ench, data)[0]
    spell = next(s for s in data.spells.values() if s.level > 0 and any(data.spell_lists[lid].caster_type == "arcane" and data.spell_lists[lid].source == "ose_core" for lid in s.spell_lists if lid in data.spell_lists))
    grants = [{"kind": "catalog", "catalog_id": container.id},
              {"kind": "enchanted", "catalog_id": base.id, "enchantment_id": ench.id},
              {"kind": "spell_source", "source_kind": "scroll", "caster_type": "arcane", "spell_ids": [spell.id]},
              {"kind": "gem", "value": 50, "count": 3, "label": "rubies"},
              {"kind": "jewellery", "value": 600, "damaged": True, "label": "crown"},
              {"kind": "possession", "text": "bronze key", "count": 2}]
    preview = service.preview("camp", "ref", [alloc(grants=grants)])
    service.confirm("camp", "ref", preview["id"])
    spec, _ = character(database)
    assert len(spec.containers) == len(spec.spell_sources) == len(spec.jewellery) == 1
    assert spec.items[0].enchantment_id == ench.id and spec.items[0].equip is None
    assert spec.gems[0].count == 3 and spec.jewellery[0].damaged
    assert spec.other_possessions == ["old key", "bronze key", "bronze key"]
    assert all(i.location.kind == "carried" for i in spec.items + spec.containers + spec.spell_sources + spec.gems + spec.jewellery)


def test_confirm_rechecks_current_catalog_content_without_reroll(party, data):
    database, service = party
    from aose.models import AdventuringGear
    item = AdventuringGear(id="award-test-item", name="Test", item_type="gear", cost_gp=0, category="gear")
    data.items[item.id] = item
    try:
        spec, _ = character(database)
        spec.ruleset.content_sources=sources_except("disabled")
        with database.transaction() as conn:
            conn.execute("UPDATE characters SET spec=? WHERE id='char-alice'", (spec.model_dump_json(),))
        preview = service.preview("camp", "ref", [alloc(grants=[{"kind": "catalog", "catalog_id": item.id}])])
        # A catalog or deployment reload can change eligibility with no character
        # revision change; confirmation must still check the current gates.
        data.items[item.id] = item.model_copy(update={"source": "disabled"})
        error_status(lambda: service.confirm("camp", "ref", preview["id"]), 409)
        assert character(database)[1] == 1
    finally:
        del data.items[item.id]


def _quiver_item(data):
    return next(i for i in data.items.values() if i.item_type == "ammunition" and i.bundle_count > 1)


def test_award_counts_are_units(party, data):
    database, service = party
    item = _quiver_item(data)
    preview = service.preview("camp", "ref", [alloc(grants=[{"kind": "catalog", "catalog_id": item.id, "count": 3}])])
    assert preview["recipients"][0]["details"]["grants"] == [{"kind": "catalog", "name": item.name, "count": 3}]
    service.confirm("camp", "ref", preview["id"])
    assert character(database)[0].items[0].count == 3
    preview = service.preview("camp", "ref", [alloc(grants=[{"kind": "catalog", "catalog_id": item.id, "count": 40}])])
    service.confirm("camp", "ref", preview["id"])
    assert character(database)[0].items[0].count == 43


def test_award_one_quiver_pick_gives_twenty(party, data):
    database, service = party
    item = _quiver_item(data)
    assert item.bundle_count == 20
    from aose.engine.acquire import default_count
    preview = service.preview("camp", "ref", [alloc(grants=[
        {"kind": "catalog", "catalog_id": item.id, "count": default_count(item)}])])
    service.confirm("camp", "ref", preview["id"])
    assert character(database)[0].items[0].count == 20


def test_old_shape_preview_confirms_as_409(party, data):
    database, service = party
    preview = service.preview("camp", "ref", [alloc(xp=5)])
    with database.transaction() as conn:
        row = conn.execute("SELECT payload FROM award_previews WHERE id=?", (preview["id"],)).fetchone()
        payload = json.loads(row["payload"])
        payload["recipients"][0]["allocation"]["grants"] = [{"kind": "item", "catalog_id": "torch", "quantity": 1, "bundles": True}]
        conn.execute("UPDATE award_previews SET payload=? WHERE id=?", (json.dumps(payload), preview["id"]))
    from aose.campaigns.service import CampaignError
    with pytest.raises(CampaignError) as error:
        service.confirm("camp", "ref", preview["id"])
    assert error.value.status == 409
    assert error.value.message == "This preview is out of date; prepare a new award."
    assert character(database)[1] == 1


def test_award_rejects_companion_line(party, data):
    database, service = party
    mule = next(i for i in data.items.values() if i.item_type == "animal")
    from aose.campaigns.service import CampaignError
    with pytest.raises(CampaignError) as error:
        service.preview("camp", "ref", [alloc(grants=[{"kind": "catalog", "catalog_id": mule.id}])])
    assert error.value.status == 400
    assert error.value.message.startswith("Ada:")


def test_players_never_see_the_true_name_of_unidentified_grants(party, data):
    database, service = party
    item = next(i for i in data.items.values() if getattr(i, "charge_dice", None))
    preview = service.preview("camp", "ref", [alloc(grants=[
        {"kind": "catalog", "catalog_id": item.id, "identified": False, "appearance": "a knobbled stick"}])])
    receipt = service.confirm("camp", "ref", preview["id"])
    referee = receipt["recipients"][0]["details"]["grants"][0]
    assert referee["name"] == item.name and referee["unidentified"]
    player = service.receipt(receipt["id"], "alice")["recipients"][0]["details"]["grants"][0]
    assert player["name"] == "a knobbled stick (unidentified)"
    assert item.name not in json.dumps(service.receipt(receipt["id"], "alice"))


def test_old_receipt_grant_summaries_stay_readable(party):
    from aose.campaigns.awards import AwardsService, operation_text
    details = {"items": [], "grants": [{"kind": "item", "quantity": 2, "bundles": True, "bundle_count": 20, "units": 40}]}
    stored = copy.deepcopy(details)
    assert AwardsService._disguise_details(details) == stored   # old keys survive untouched
    assert operation_text("award", {}, {"name": "Ada", "details": details}) == "The referee updated Ada."


def test_reading_receipts_does_not_need_a_writer_lock(party, data):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from aose.campaigns.awards import AwardsService
    database, service = party
    preview = service.preview("camp", "ref", [alloc(xp=1)])
    receipt = service.confirm("camp", "ref", preview["id"])
    locked, release = Event(), Event()
    def owner_edit():
        with database.transaction() as conn:
            conn.execute("UPDATE characters SET revision=revision+1 WHERE id='char-bob'")
            locked.set()
            assert release.wait(15)
    with ThreadPoolExecutor(max_workers=1) as executor:
        work = executor.submit(owner_edit)
        assert locked.wait(3)
        try:
            reader = AwardsService(database, data)
            assert reader.receipt(receipt["id"], "alice")["id"] == receipt["id"]
        finally:
            release.set()
        work.result()


def test_database_failure_rolls_back_changes_and_receipt_together(party):
    import sqlite3
    database, service = party
    preview = service.preview("camp", "ref", [alloc(xp=100), alloc("bob", xp=30)])
    with database.transaction() as conn:
        conn.execute("""CREATE TRIGGER fail_second_recipient BEFORE UPDATE ON characters
                        WHEN OLD.id='char-bob' BEGIN SELECT RAISE(ABORT,'write failed'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="write failed"):
        service.confirm("camp", "ref", preview["id"])
    assert character(database)[0].classes[0].xp == 0
    assert character(database)[1] == 1
    assert service.history("camp", "ref") == []
    with database.transaction() as conn:
        conn.execute("DROP TRIGGER fail_second_recipient")
    service.confirm("camp", "ref", preview["id"])
    assert character(database)[0].classes[0].xp == 55


def test_concurrent_confirmations_commit_one_award(party):
    from concurrent.futures import ThreadPoolExecutor
    database, service = party
    preview = service.preview("camp", "ref", [alloc(xp=100), alloc("bob", coins={"gp": 11})])
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: service.confirm("camp", "ref", preview["id"]), range(2)))
    assert results[0] == results[1]
    assert character(database)[1] == 2
    assert character(database, "bob")[0].coins[0].count == 11
    assert len(service.history("camp", "ref")) == 1


def test_personal_receipts_survive_character_deletion_and_archive(party):
    database, service = party
    preview = service.preview("camp", "ref", [alloc(xp=100)])
    receipt = service.confirm("camp", "ref", preview["id"])
    with database.transaction() as conn:
        conn.execute("DELETE FROM characters WHERE id='char-alice'")
        conn.execute("UPDATE campaigns SET status='archived' WHERE id='camp'")
    assert service.receipt(receipt["id"], "alice")["recipients"][0]["name"] == "Ada"
    assert service.personal_history("alice")[0]["id"] == receipt["id"]
    assert len(service.history("camp", "ref")) == 1
    error_status(lambda: service.health("camp", "ref", "pc-bob", "damage", 1, 1, "health-no"), 409)
    error_status(lambda: service.reverse("camp", "ref", receipt["id"], "reverse-no"), 409)


@pytest.mark.parametrize("magic_item", [False, True])
def test_reprinted_item_allowed_when_any_source_enabled(party, data, magic_item):
    from aose.models import AdventuringGear
    database, service = party
    item = AdventuringGear(
        id="award-reprinted-item", name="Reprinted treasure", item_type="gear",
        cost_gp=0, category="gear", magic=magic_item,
        source="campaign_primary", additional_sources=["campaign_alternate"],
    )
    data.items[item.id] = item
    try:
        spec, _ = character(database)
        spec.ruleset.content_sources = [s for s in BOOKS if s != "campaign_primary"]
        with database.transaction() as conn:
            conn.execute("UPDATE characters SET spec=?,revision=revision+1 WHERE id='char-alice'", (spec.model_dump_json(),))
        preview = service.preview("camp", "ref", [alloc(grants=[{"kind": "catalog", "catalog_id": item.id}])])
        service.confirm("camp", "ref", preview["id"])
        spec, _ = character(database)
        assert spec.items[0].catalog_id == item.id
        spec.ruleset.content_sources.remove("campaign_alternate")
        with database.transaction() as conn:
            conn.execute("UPDATE characters SET spec=?,revision=revision+1 WHERE id='char-alice'", (spec.model_dump_json(),))
        error_status(lambda: service.preview("camp", "ref", [alloc(grants=[{"kind": "catalog", "catalog_id": item.id}])]), 400)
        assert len(character(database)[0].items) == 1
    finally:
        del data.items[item.id]


def test_awards_enforce_canonical_content_without_blocking_existing_disabled_gear(party, data):
    from dataclasses import replace
    database, service = party
    item = data.items["torch"].model_copy(update={"source": "canonical-blocked", "additional_sources": []})
    service.data = replace(data, items={**data.items, item.id: item})
    from aose.models import ItemInstance, RuleSet
    spec, _ = character(database)
    spec.items = [ItemInstance(instance_id="old-disabled", catalog_id=item.id)]
    with database.transaction() as conn:
        conn.execute("UPDATE campaigns SET ruleset=? WHERE id='camp'", (RuleSet(content_sources=sources_except("canonical-blocked")).model_dump_json(),))
        conn.execute("UPDATE characters SET spec=? WHERE id='char-alice'", (spec.model_dump_json(),))
    preview = service.preview("camp", "ref", [alloc(xp=10)])
    service.confirm("camp", "ref", preview["id"])
    assert character(database)[0].items[0].instance_id == "old-disabled"
    error_status(lambda: service.preview("camp", "ref", [alloc(grants=[{"kind": "catalog", "catalog_id": item.id}])]), 400)


@pytest.mark.parametrize("source_kind", ["scroll", "spellbook"])
def test_awards_cannot_add_new_cantrip_document_using_grandfathered_casting_flag(party, data, source_kind):
    from aose.models import SpellSource, SpellSourceEntry
    from aose.campaigns.service import CampaignError
    database, service = party
    spell = next(s for s in data.spells.values() if s.level == 0 and "magic_user" in s.spell_lists)
    spec, _ = character(database)
    spec.ruleset.cantrips = True
    spec.spell_sources = [SpellSource(instance_id="old-cantrip", kind="scroll", caster_type="arcane",
                                      entries=[SpellSourceEntry(spell_id=spell.id)])]
    with database.transaction() as conn:
        conn.execute("UPDATE characters SET spec=? WHERE id='char-alice'", (spec.model_dump_json(),))
    preview = service.preview("camp", "ref", [alloc(xp=10)])
    service.confirm("camp", "ref", preview["id"])
    assert character(database)[0].spell_sources == spec.spell_sources
    with pytest.raises(CampaignError) as error:
        service.preview("camp", "ref", [alloc(grants=[{"kind": "spell_source", "source_kind": source_kind,
                                                       "caster_type": "arcane", "spell_ids": [spell.id]}])])
    assert error.value.status == 400
    assert error.value.message.startswith("Ada:")
    assert len(character(database)[0].spell_sources) == 1
    with database.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM award_previews").fetchone()[0] == 0


@pytest.mark.parametrize("source_kind", ["scroll", "spellbook"])
@pytest.mark.parametrize("disabled_source", ["spell", "spell_list"])
def test_awards_gate_document_sources_by_canonical_policy(party, data, source_kind, disabled_source):
    from dataclasses import replace
    from aose.models import RuleSet
    database, service = party
    spell = next(s for s in data.spells.values() if s.level == 1 and s.spell_lists == ["magic_user"])
    if disabled_source == "spell":
        spell = spell.model_copy(update={"source": "campaign-blocked"})
        service.data = replace(data, spells={**data.spells, spell.id: spell})
    else:
        spell_list = data.spell_lists["magic_user"].model_copy(update={"source": "campaign-blocked"})
        service.data = replace(data, spell_lists={**data.spell_lists, "magic_user": spell_list})
    with database.transaction() as conn:
        conn.execute("UPDATE campaigns SET ruleset=? WHERE id='camp'",
                     (RuleSet(content_sources=sources_except("campaign-blocked")).model_dump_json(),))
    error_status(lambda: service.preview("camp", "ref", [alloc(grants=[{
        "kind": "spell_source", "source_kind": source_kind, "caster_type": "arcane", "spell_ids": [spell.id],
    }])]), 400)
    assert character(database)[0].spell_sources == []
    assert character(database)[1] == 1


def test_awards_allow_physical_spellbook_with_standard_book_rules(party, data):
    database, service = party
    spell = next(s for s in data.spells.values() if s.level == 1 and "magic_user" in s.spell_lists)
    assert not character(database)[0].ruleset.advanced_spell_books
    preview = service.preview("camp", "ref", [alloc(grants=[{
        "kind": "spell_source", "source_kind": "spellbook", "spell_ids": [spell.id],
    }])])
    service.confirm("camp", "ref", preview["id"])
    spec, revision = character(database)
    assert revision == 2
    assert spec.spell_sources[0].kind == "spellbook"
    assert [entry.spell_id for entry in spec.spell_sources[0].entries] == [spell.id]


def test_confirmation_rechecks_canonical_acquisition_gate(party, data):
    from dataclasses import replace
    from aose.models import RuleSet
    database, service = party
    item = data.items["torch"].model_copy(update={"source": "canonical-blocked", "additional_sources": []})
    service.data = replace(data, items={**data.items, item.id: item})
    preview = service.preview("camp", "ref", [alloc(grants=[{"kind": "catalog", "catalog_id": item.id}])])
    with database.transaction() as conn:
        # A proper lifecycle update also invalidates this preview by revision;
        # the confirmation boundary must independently apply canonical gates.
        conn.execute("UPDATE campaigns SET ruleset=? WHERE id='camp'", (RuleSet(content_sources=sources_except("canonical-blocked")).model_dump_json(),))
    error_status(lambda: service.confirm("camp", "ref", preview["id"]), 409)
    assert character(database)[1] == 1


def test_health_subdual_and_clear(party):
    database, service = party
    with database.transaction() as conn:
        spec = character(database, "bob")[0]
        spec.ruleset.subduing = True
        conn.execute("UPDATE characters SET spec=? WHERE id='char-bob'", (spec.model_dump_json(),))
    result = service.health("camp", "ref", "pc-bob", "damage_subdual", 5, 1, "s-1")
    assert result["recipients"][0]["details"]["subdual"] == {"before": 0, "after": 5}
    bob = character(database, "bob")[0]
    assert (bob.damage_taken, bob.subdual_taken) == (0, 5)
    result = service.health("camp", "ref", "pc-bob", "clear_subdual", 0, 2, "s-2")
    assert result["recipients"][0]["details"]["subdual"] == {"before": 5, "after": 0}
    assert character(database, "bob")[0].subdual_taken == 0


def test_health_subdual_operation_text():
    from aose.campaigns.awards import operation_text
    recipient = {"name": "Bob", "details": {"hp": {"after": 8}, "subdual": {"before": 0, "after": 5}}}
    assert operation_text("health", {"action": "damage_subdual", "amount": 5}, recipient) == (
        "The referee dealt 5 subdual damage to Bob — now 5 subdual.")
    assert operation_text("health", {"action": "clear_subdual", "amount": 0}, recipient) == (
        "The referee cleared Bob's subdual damage.")


def test_health_subdual_refused_without_rule(party):
    _, service = party
    error_status(lambda: service.health("camp", "ref", "pc-bob", "damage_subdual", 5, 1, "s-x"), 400)
