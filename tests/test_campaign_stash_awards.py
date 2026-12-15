"""The party stash as an award recipient: preview, confirm, log and notices."""
import json

import pytest

from aose.campaigns.party_stash import PartyStashService
from aose.models.storage import StorageLocation as L
from tests.test_campaign_awards import alloc, character, data, error_status, party  # noqa: F401
from tests.test_party_stash_service import give, owner

STASHED = L(kind="stashed")
SWORD = {"kind": "enchanted", "catalog_id": "sword", "enchantment_id": "sword_plus_1",
         "identified": False, "appearance": "silver-chased"}


@pytest.fixture
def stash_service(party, data):
    database, _ = party
    return PartyStashService(database, data)


def counts(database):
    with database.connect() as conn:
        return {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("operations", "operation_recipients", "operation_stash")}


def test_stash_only_award_lands_stashed_and_logs(party, stash_service):
    database, service = party
    preview = service.preview("camp", "ref", [], stash={
        "coins": {"gp": 300},
        "grants": [{"kind": "gem", "value": 50, "count": 2}, {"kind": "possession", "text": "Deed"}]})
    assert preview["recipients"] == []
    assert preview["stash"]["details"]["coins"] == {"gp": 300}
    assert stash_service.stash("camp")[1] == 0          # preview writes nothing
    receipt = service.confirm("camp", "ref", preview["id"])
    assert receipt["recipients"] == [] and receipt["stash"]["coins"] == {"gp": 300}
    contents, revision = stash_service.stash("camp")
    assert [(c.denom, c.count, c.location) for c in contents.coins] == [("gp", 300, STASHED)]
    assert sum(g.count for g in contents.gems) == 2
    assert contents.other_possessions == ["Deed"]
    assert revision == 1
    top = stash_service.view("camp", "alice")["log"][0]
    assert top["actor"] == "The referee"
    assert top["summary"].startswith("awarded 300 gp")
    assert "Deed" in top["summary"]


def test_mixed_award_is_one_operation(party):
    database, service = party
    preview = service.preview("camp", "ref", [alloc(xp=10)], stash={"coins": {"sp": 5}, "grants": []})
    service.confirm("camp", "ref", preview["id"])
    assert counts(database) == {"operations": 1, "operation_recipients": 1, "operation_stash": 1}
    assert character(database)[0].classes[0].xp > 0


def test_stash_line_refused_with_prefix(party):
    from aose.campaigns.service import CampaignError
    database, service = party
    with pytest.raises(CampaignError) as error:
        service.preview("camp", "ref", [], stash={"coins": {}, "grants": [{"kind": "catalog", "catalog_id": "mule"}]})
    assert error.value.status == 400
    assert error.value.message.startswith("Party stash: ")
    with database.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM award_previews").fetchone()[0] == 0


def test_neither_characters_nor_stash_is_refused(party):
    _, service = party
    error_status(lambda: service.preview("camp", "ref", []), 400)


def test_stash_checks_campaign_policy_only(party, stash_service):
    _, service = party
    preview = service.preview("camp", "ref", [], stash={"coins": {}, "grants": [{"kind": "catalog", "catalog_id": "plate_mail"}]})
    service.confirm("camp", "ref", preview["id"])
    assert [i.catalog_id for i in stash_service.stash("camp")[0].items] == ["plate_mail"]


def test_stash_changed_between_preview_and_confirm_is_409_and_atomic(party, stash_service, data):
    database, service = party
    preview = service.preview("camp", "ref", [alloc(xp=10)], stash={"coins": {"gp": 1}, "grants": []})
    give(database, "bob", items=[{"instance_id": "t", "catalog_id": "torch"}])
    stash_service.move(owner(database, data, "bob"), "char-bob", deposit=True,
                       category="item", ref_id="t")
    alice_before = character(database)
    stash_before = stash_service.stash("camp")
    with pytest.raises(Exception) as error:
        service.confirm("camp", "ref", preview["id"])
    assert error.value.status == 409
    assert error.value.message == "The party stash changed; prepare a new award."
    assert character(database) == alice_before
    assert stash_service.stash("camp") == stash_before
    assert counts(database) == {"operations": 0, "operation_recipients": 0, "operation_stash": 0}


def test_stash_eligibility_change_after_preview_is_409(party, stash_service, data):
    database, service = party
    item = next(i for i in data.items.values() if i.source != "ose_core"
                and i.item_type not in ("animal", "vehicle", "magic", "container"))
    preview = service.preview("camp", "ref", [], stash={"coins": {}, "grants": [{"kind": "catalog", "catalog_id": item.id}]})
    with database.transaction() as conn:
        rules = json.loads(conn.execute("SELECT ruleset FROM campaigns WHERE id='camp'").fetchone()[0])
        rules["content_sources"] = [s for s in rules.get("content_sources", []) if s != item.source]
        conn.execute("UPDATE campaigns SET ruleset=? WHERE id='camp'", (json.dumps(rules),))
    error_status(lambda: service.confirm("camp", "ref", preview["id"]), 409)
    assert stash_service.stash("camp")[1] == 0


def test_unidentified_stash_award_logged_disguised(party, stash_service):
    _, service = party
    preview = service.preview("camp", "ref", [], stash={"coins": {}, "grants": [SWORD]})
    service.confirm("camp", "ref", preview["id"])
    summary = stash_service.view("camp", "alice")["log"][0]["summary"]
    assert "silver-chased" in summary
    assert "+1" not in summary


def test_old_preview_payload_without_stash_confirms(party):
    database, service = party
    preview = service.preview("camp", "ref", [alloc(xp=10)])
    with database.transaction() as conn:
        payload = json.loads(conn.execute("SELECT payload FROM award_previews WHERE id=?", (preview["id"],)).fetchone()[0])
        payload.pop("stash", None)
        conn.execute("UPDATE award_previews SET payload=? WHERE id=?", (json.dumps(payload), preview["id"]))
    receipt = service.confirm("camp", "ref", preview["id"])
    assert receipt["stash"] is None
    assert counts(database)["operation_stash"] == 0


def test_member_notices(party, monkeypatch):
    database, service = party
    database.live_hub = object()        # anything non-None: deliveries are captured below
    sent = []
    monkeypatch.setattr("aose.web.live.publish_after_commit",
                        lambda db, hub, deliveries: sent.extend(deliveries))
    preview = service.preview("camp", "ref", [alloc(xp=10)], stash={"coins": {"gp": 300}, "grants": [SWORD]})
    service.confirm("camp", "ref", preview["id"])
    by_uid = {}
    for uid, event in sent:
        by_uid.setdefault(uid, []).append(event)
    alice, bob, peer = by_uid["alice"], by_uid["bob"], by_uid["peer"]
    assert len(alice) == 1 and len(bob) == 1 and len(peer) == 1
    assert "Ada" in alice[0]["text"] and "the party stash" in alice[0]["text"]
    assert bob[0]["text"] == "The referee put 300 gp, silver-chased (unidentified) in the party stash."
    assert peer[0]["text"] == bob[0]["text"]
    assert all(event["kind"] == "stash" and event["campaign"] == "camp" for _, event in sent)
    assert all("+1" not in event["text"] for _, event in sent)
    assert [event["mine"] for event in by_uid["ref"]] == [True]


# -- receipts, history and reversal (Task 4) ---------------------------------

def stash_log(stash_service):
    return stash_service.view("camp", "ref")["log"]


def capture_notices(database, monkeypatch):
    database.live_hub = object()        # anything non-None: deliveries are captured below
    sent = []
    monkeypatch.setattr("aose.web.live.publish_after_commit",
                        lambda db, hub, deliveries: sent.extend(deliveries))
    return sent


def test_stash_receipt_visibility(party):
    _, service = party
    preview = service.preview("camp", "ref", [], stash={"coins": {}, "grants": [SWORD]})
    op = service.confirm("camp", "ref", preview["id"])["id"]
    referee = service.receipt(op, "ref")["stash"]
    assert referee["items"][0]["name"] == "Sword +1"
    assert referee["items"][0]["catalog_id"] == "sword"
    peer = service.receipt(op, "peer")
    assert peer["recipients"] == []
    entry = peer["stash"]["items"][0]
    assert entry["name"] == "silver-chased (unidentified)"
    assert "catalog_id" not in entry
    assert "+1" not in json.dumps(peer)
    error_status(lambda: service.receipt(op, "stranger"), 404)
    assert [r["id"] for r in service.history("camp", "peer")] == [op]


def test_mixed_receipt_hides_other_characters_from_member(party):
    _, service = party
    preview = service.preview("camp", "ref", [alloc(xp=10, coins={"pp": 333})],
                              stash={"coins": {"gp": 300}, "grants": []})
    op = service.confirm("camp", "ref", preview["id"])["id"]
    bob = service.receipt(op, "bob")
    assert bob["recipients"] == []
    assert bob["stash"]["coins"] == {"gp": 300}
    assert "Ada" not in json.dumps(bob) and "333" not in json.dumps(bob["stash"])
    alice = service.receipt(op, "alice")
    assert [r["name"] for r in alice["recipients"]] == ["Ada"] and alice["stash"] is not None
    assert len(service.receipt(op, "ref")["recipients"]) == 1


def test_departed_member_loses_stash_receipt_keeps_personal(party):
    database, service = party
    stash_only = service.confirm("camp", "ref", service.preview(
        "camp", "ref", [], stash={"coins": {"gp": 1}, "grants": []})["id"])["id"]
    mixed = service.confirm("camp", "ref", service.preview(
        "camp", "ref", [alloc(xp=10)], stash={"coins": {"gp": 2}, "grants": []})["id"])["id"]
    assert service.receipt(stash_only, "alice")["stash"] is not None
    with database.transaction() as conn:
        conn.execute("DELETE FROM members WHERE campaign_id='camp' AND uid='alice'")
    error_status(lambda: service.receipt(stash_only, "alice"), 404)
    personal = service.personal_history("alice")
    assert [r["id"] for r in personal] == [mixed]
    assert personal[0]["stash"] is None and [r["name"] for r in personal[0]["recipients"]] == ["Ada"]
    departed = service.receipt(mixed, "alice")
    assert departed["stash"] is None and len(departed["recipients"]) == 1


def test_stash_reversal_restores_and_logs(party, stash_service, monkeypatch):
    database, service = party
    service.confirm("camp", "ref", service.preview(
        "camp", "ref", [], stash={"coins": {"sp": 4}, "grants": []})["id"])
    alice_before = character(database)[0]
    stash_before, revision_before = stash_service.stash("camp")
    preview = service.preview("camp", "ref", [alloc(xp=10)], stash={
        "coins": {"gp": 300}, "grants": [SWORD, {"kind": "possession", "text": "Deed"}]})
    op = service.confirm("camp", "ref", preview["id"])["id"]
    sent = capture_notices(database, monkeypatch)
    reversal = service.reverse("camp", "ref", op, "undo-one")
    assert reversal["reverses_id"] == op
    assert character(database)[0] == alice_before
    contents, revision = stash_service.stash("camp")
    assert contents == stash_before
    assert revision == revision_before + 2
    assert stash_log(stash_service)[0]["actor"] == "The referee"
    assert stash_log(stash_service)[0]["summary"] == "reversed an award to the party stash"
    assert reversal["stash"]["coins"] == {"gp": -300}
    assert counts(database) == {"operations": 3, "operation_recipients": 2, "operation_stash": 3}
    # Members see the reversal in campaign history, the stash part disguised.
    peer = service.history("camp", "peer")
    assert [r["id"] for r in peer] == ["undo-one", op, peer[2]["id"]]
    assert "+1" not in json.dumps(peer)
    texts = {member: event["text"] for member, event in sent if member != "ref"}
    assert texts["bob"] == texts["peer"] == "The referee reversed an award to the party stash."
    assert texts["alice"] == ("The referee reversed an award to Ada. "
                              "The referee reversed an award to the party stash.")
    assert service.reverse("camp", "ref", op, "undo-one") == reversal
    error_status(lambda: service.reverse("camp", "ref", op, "undo-two"), 409)


def test_stash_only_award_reverses(party, stash_service):
    _, service = party
    op = service.confirm("camp", "ref", service.preview(
        "camp", "ref", [], stash={"coins": {"gp": 5}, "grants": []})["id"])["id"]
    reversal = service.reverse("camp", "ref", op, "undo-stash")
    assert reversal["recipients"] == [] and reversal["stash"]["coins"] == {"gp": -5}
    contents, revision = stash_service.stash("camp")
    assert contents.coins == [] and revision == 2


def test_stash_reversal_blocked_after_withdrawal(party, stash_service, data):
    database, service = party
    preview = service.preview("camp", "ref", [alloc(xp=10)], stash={
        "coins": {}, "grants": [{"kind": "catalog", "catalog_id": "torch", "count": 2}]})
    op = service.confirm("camp", "ref", preview["id"])["id"]
    torch = stash_service.stash("camp")[0].items[0]
    stash_service.move(owner(database, data, "bob"), "char-bob", deposit=False,
                       category="item", ref_id=torch.instance_id, dest=L(kind="carried"), count=1)
    alice_before, bob_before = character(database), character(database, "bob")
    stash_before = stash_service.stash("camp")
    log_before = stash_log(stash_service)
    with pytest.raises(Exception) as error:
        service.reverse("camp", "ref", op, "undo-one")
    assert error.value.status == 409
    assert error.value.message == "The party stash changed after this award; automatic reversal is unavailable."
    assert character(database) == alice_before and character(database, "bob") == bob_before
    assert stash_service.stash("camp") == stash_before
    assert stash_log(stash_service) == log_before
    assert counts(database) == {"operations": 1, "operation_recipients": 1, "operation_stash": 1}


def test_stash_revalidation_maps_unexpected_errors_to_409(party, stash_service, monkeypatch):
    database, service = party
    preview = service.preview("camp", "ref", [], stash={
        "coins": {}, "grants": [{"kind": "catalog", "catalog_id": "torch"}]})

    def broken(*args, **kwargs):
        raise KeyError("torch")
    monkeypatch.setattr("aose.engine.acquire.validate", broken)
    with pytest.raises(Exception) as error:
        service.confirm("camp", "ref", preview["id"])
    assert error.value.status == 409
    assert error.value.message == "Party stash content eligibility changed; prepare a new award."
    assert stash_service.stash("camp")[1] == 0
    assert counts(database)["operations"] == 0


def test_owner_of_several_recipients_hears_whole_sentences(party, monkeypatch):
    from tests.test_campaign_awards import make_spec
    database, service = party
    with database.transaction() as conn:
        conn.execute("INSERT INTO characters(id,owner_uid,spec,revision) VALUES (?,?,?,?)",
                     ("char-cade", "alice", make_spec("Cade").model_dump_json(), 1))
        conn.execute("INSERT INTO assignments(id,campaign_id,character_id,peer_shared) VALUES (?,?,?,?)",
                     ("pc-cade", "camp", "char-cade", 1))
    preview = service.preview("camp", "ref", [
        alloc(coins={"gp": 5}),
        alloc("cade", grants=[{"kind": "possession", "text": "Deed of the keep."}])],
        stash={"coins": {"gp": 300}, "grants": []})
    sent = capture_notices(database, monkeypatch)
    service.confirm("camp", "ref", preview["id"])
    alice = [event["text"] for uid, event in sent if uid == "alice"]
    assert alice == ["The referee awarded Ada 5 gp. The referee awarded Cade Deed of the keep. "
                     "The referee put 300 gp in the party stash."]


# -- final review fixes ----------------------------------------------------------

def test_empty_stash_part_is_no_stash_recipient(party, stash_service, data, monkeypatch):
    from aose.campaigns.service import CampaignError
    database, service = party
    sent = capture_notices(database, monkeypatch)
    preview = service.preview("camp", "ref", [alloc(xp=10)],
                              stash={"coins": {"gp": 0, "sp": 0}, "grants": []})
    assert preview["stash"] is None
    op = service.confirm("camp", "ref", preview["id"])["id"]
    assert counts(database) == {"operations": 1, "operation_recipients": 1, "operation_stash": 0}
    assert stash_service.stash("camp")[1] == 0          # no revision bump
    assert stash_log(stash_service) == []                # no "awarded nothing" line
    assert {uid for uid, _ in sent} == {"alice", "ref"}  # only the recipient's owner hears
    # A later deposit by a player leaves the character part reversible.
    give(database, "bob", items=[{"instance_id": "t", "catalog_id": "torch"}])
    stash_service.move(owner(database, data, "bob"), "char-bob", deposit=True,
                       category="item", ref_id="t")
    reversal = service.reverse("camp", "ref", op, "undo-empty")
    assert reversal["stash"] is None and len(reversal["recipients"]) == 1
    # The stash alone, with nothing in it, is no recipient at all.
    with pytest.raises(CampaignError) as error:
        service.preview("camp", "ref", [], stash={"coins": {"gp": 0}, "grants": []})
    assert error.value.status == 400 and error.value.message == "Choose at least one recipient."


def test_preview_in_flight_with_empty_stash_part_confirms_without_it(party, stash_service):
    database, service = party
    preview = service.preview("camp", "ref", [alloc(xp=10)], stash={"coins": {"gp": 1}, "grants": []})
    with database.transaction() as conn:   # as stored before empty stash parts were dropped
        payload = json.loads(conn.execute("SELECT payload FROM award_previews WHERE id=?", (preview["id"],)).fetchone()[0])
        payload["stash"]["allocation"] = {"coins": {"gp": 0}, "grants": []}
        conn.execute("UPDATE award_previews SET payload=? WHERE id=?", (json.dumps(payload), preview["id"]))
    receipt = service.confirm("camp", "ref", preview["id"])
    assert receipt["stash"] is None and counts(database)["operation_stash"] == 0
    assert stash_service.stash("camp")[1] == 0


def test_possession_full_stop_not_doubled_in_stash_text(party, stash_service, monkeypatch):
    database, service = party
    sent = capture_notices(database, monkeypatch)
    preview = service.preview("camp", "ref", [], stash={"coins": {"gp": 5}, "grants": [
        {"kind": "possession", "text": "Deed to the mill."}]})
    service.confirm("camp", "ref", preview["id"])
    bob = [event["text"] for uid, event in sent if uid == "bob"]
    assert bob == ["The referee put 5 gp, Deed to the mill in the party stash."]
    assert stash_log(stash_service)[0]["summary"] == "awarded 5 gp, Deed to the mill"


def test_refused_lines_are_named(party, data):
    from aose.campaigns.service import CampaignError
    database, service = party
    item = next(i for i in data.items.values() if i.source != "ose_core"
                and i.item_type not in ("animal", "vehicle", "magic", "container"))
    with database.transaction() as conn:
        rules = json.loads(conn.execute("SELECT ruleset FROM campaigns WHERE id='camp'").fetchone()[0])
        rules["content_sources"] = [s for s in rules.get("content_sources", []) if s != item.source]
        conn.execute("UPDATE campaigns SET ruleset=? WHERE id='camp'", (json.dumps(rules),))
    line = {"kind": "catalog", "catalog_id": item.id}
    with pytest.raises(CampaignError) as error:
        service.preview("camp", "ref", [alloc(grants=[line])])
    assert error.value.message == f"Ada: {item.name}: This item is disabled by the content rules."
    with pytest.raises(CampaignError) as error:
        service.preview("camp", "ref", [], stash={"coins": {}, "grants": [line]})
    assert error.value.message == f"Party stash: {item.name}: This item is disabled by the content rules."
