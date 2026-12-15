"""Party stash service: authority, atomic persistence, concurrency, identify."""
import threading

import pytest

from aose.campaigns.party_stash import PartyStashService
from aose.characters.database import HostedCharacters
from aose.data.games import Games
from aose.models import CharacterSpec
from aose.models.storage import StorageLocation as L
from tests.test_campaign_awards import character, data, error_status, party  # noqa: F401

CARRIED = L(kind="carried")


def give(database, uid, **fields):
    spec, _ = character(database, uid)
    spec = CharacterSpec.model_validate(spec.model_dump() | fields)
    with database.transaction() as conn:
        conn.execute("UPDATE characters SET spec=?, revision=revision+1 WHERE id=?",
                     (spec.model_dump_json(), "char-" + uid))


@pytest.fixture
def stash(party, data):
    database, _ = party
    return database, PartyStashService(database, data)


def owner(database, data, uid):
    return HostedCharacters(database, uid, Games.from_packs({"ose": data}))


def test_deposit_and_withdraw_persist_both_sides(stash, data):
    database, service = stash
    give(database, "alice", items=[{"instance_id": "arr", "catalog_id": "arrow", "count": 20}])
    _, revision = character(database, "alice")
    service.move(owner(database, data, "alice"), "char-alice", deposit=True,
                 category="item", ref_id="arr", count=8)
    spec, new_revision = character(database, "alice")
    assert spec.items[0].count == 12 and new_revision == revision + 1
    contents, stash_revision = service.stash("camp")
    assert contents.items[0].count == 8 and stash_revision == 1
    service.move(owner(database, data, "bob"), "char-bob", deposit=False, category="item",
                 ref_id=contents.items[0].instance_id, dest=CARRIED, count=8)
    assert character(database, "bob")[0].items[0].count == 8
    assert service.stash("camp") [0].items == [] and service.stash("camp")[1] == 2
    log = service.view("camp", "peer")["log"]
    assert [entry["summary"].split(" ")[0] for entry in log] == ["took", "put"]
    assert log[0]["actor"] == "Bram"


def test_only_assigned_owners_reach_the_stash(stash, data):
    database, service = stash
    give(database, "alice", items=[{"instance_id": "t", "catalog_id": "torch"}])
    # someone else's character, through a handle for the wrong owner
    error_status(lambda: service.move(owner(database, data, "bob"), "char-alice", deposit=True,
                                      category="item", ref_id="t"), 404)
    with database.transaction() as conn:
        conn.execute("DELETE FROM assignments WHERE id='pc-alice'")
    assert service.campaign_for("alice", "char-alice") is None
    error_status(lambda: service.move(owner(database, data, "alice"), "char-alice", deposit=True,
                                      category="item", ref_id="t"), 404)
    error_status(lambda: service.view("camp", "stranger"), 404)


def test_archived_campaign_closes_the_stash(stash, data):
    database, service = stash
    with database.transaction() as conn:
        conn.execute("UPDATE campaigns SET status='archived' WHERE id='camp'")
    assert service.campaign_for("alice", "char-alice") is None


def test_a_vanished_thing_is_a_conflict_and_nothing_changes(stash, data):
    database, service = stash
    give(database, "alice", items=[{"instance_id": "t", "catalog_id": "torch"}])
    service.move(owner(database, data, "alice"), "char-alice", deposit=True, category="item", ref_id="t")
    service.move(owner(database, data, "bob"), "char-bob", deposit=False, category="item",
                 ref_id="t", dest=CARRIED)
    before = character(database, "alice")
    error_status(lambda: service.move(owner(database, data, "alice"), "char-alice", deposit=False,
                                      category="item", ref_id="t", dest=CARRIED), 409)
    assert character(database, "alice") == before


def test_concurrent_withdrawals_of_the_last_item_never_duplicate(stash, data):
    database, service = stash
    give(database, "alice", magic_items=[{"instance_id": "ring", "catalog_id": "ring_protection_plus_1"}])
    service.move(owner(database, data, "alice"), "char-alice", deposit=True, category="magic", ref_id="ring")
    barrier, results = threading.Barrier(2), {}

    def grab(uid):
        barrier.wait()
        try:
            service.move(owner(database, data, uid), "char-" + uid, deposit=False,
                         category="magic", ref_id="ring", dest=CARRIED)
            results[uid] = "ok"
        except Exception as error:   # noqa: BLE001 - recorded for the assertion
            results[uid] = getattr(error, "status", repr(error))

    threads = [threading.Thread(target=grab, args=(uid,)) for uid in ("alice", "bob")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results.values(), key=str) == [409, "ok"]
    rings = sum(len(character(database, uid)[0].magic_items) for uid in ("alice", "bob"))
    assert rings == 1 and service.stash("camp")[0].magic_items == []


def test_concurrent_coin_withdrawals_respect_the_total(stash, data):
    database, service = stash
    give(database, "alice", coins=[{"denom": "gp", "count": 100}])
    service.move(owner(database, data, "alice"), "char-alice", deposit=True, category="coin",
                 ref_id="gp", count=100, src=CARRIED)
    barrier, results = threading.Barrier(2), []

    def grab(uid):
        barrier.wait()
        try:
            service.move(owner(database, data, uid), "char-" + uid, deposit=False, category="coin",
                         ref_id="gp", dest=CARRIED, count=70)
            results.append("ok")
        except Exception as error:   # noqa: BLE001
            results.append(getattr(error, "status", repr(error)))

    threads = [threading.Thread(target=grab, args=(uid,)) for uid in ("alice", "bob")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results, key=str) == [409, "ok"]
    held = sum(c.count for uid in ("alice", "bob") for c in character(database, uid)[0].coins)
    left = sum(c.count for c in service.stash("camp")[0].coins)
    assert held + left == 100 and left == 30


def test_referee_identifies_and_players_see_disguised(stash, data):
    database, service = stash
    give(database, "alice", items=[{"instance_id": "p", "catalog_id": "potion_healing", "count": 2,
                                    "identified": False, "appearance": "Fizzing red draught"}])
    service.move(owner(database, data, "alice"), "char-alice", deposit=True, category="item", ref_id="p")
    player = service.view("camp", "bob")
    assert "Healing" not in repr(player) and player["entries"][0]["name"] == "Fizzing red draught (unidentified)"
    referee = service.view("camp", "ref")
    assert referee["entries"][0]["name"] == "Potion of Healing"
    revision = referee["revision"]
    error_status(lambda: service.identify("camp", "alice", "p", revision), 403)
    error_status(lambda: service.identify("camp", "ref", "p", revision - 1), 409)
    assert service.identify("camp", "ref", "p", revision) == "Potion of Healing"
    assert service.stash("camp")[0].items[0].identified
    assert service.view("camp", "bob")["entries"][0]["name"] == "Potion of Healing"
    error_status(lambda: service.identify("camp", "ref", "p", revision + 1), 400)


def test_possession_moves_by_index_and_text(stash, data):
    database, service = stash
    service.move(owner(database, data, "alice"), "char-alice", deposit=True,
                 category="possession", ref_id="0", text="old key")
    assert character(database, "alice")[0].other_possessions == []
    assert service.stash("camp")[0].other_possessions == ["old key"]
    assert service.view("camp", "peer")["log"][0]["summary"].startswith("put old key")
    error_status(lambda: service.move(owner(database, data, "bob"), "char-bob", deposit=False,
                                      category="possession", ref_id="0", text="wrong", dest=CARRIED), 409)
    service.move(owner(database, data, "bob"), "char-bob", deposit=False,
                 category="possession", ref_id="0", text="old key", dest=CARRIED)
    assert character(database, "bob")[0].other_possessions == ["old key", "old key"]
    assert service.stash("camp")[0].other_possessions == []
