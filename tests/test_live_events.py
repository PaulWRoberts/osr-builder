"""Live campaign events: the hub, who hears what, and the event stream."""
import asyncio
import threading

import pytest

from aose.web import live
from tests.test_campaign_awards import alloc, character, data, error_status, party  # noqa: F401
from tests.test_campaign_identify import RING, award
from tests.test_party_stash_routes import SPA, give, move, sheet
from tests.test_party_stash_routes import party as stash_party
from tests.test_campaign_routes import hosted  # noqa: F401


class Recorder(live.EventHub):
    def __init__(self):
        super().__init__()
        self.sent = []

    def publish(self, uid, event):
        self.sent.append((uid, event))

    def to(self, uid):
        return [e for u, e in self.sent if u == uid]


@pytest.fixture
def heard(party):
    database, service = party
    database.live_hub = Recorder()
    return database, service, database.live_hub


# -- the hub ---------------------------------------------------------------

def test_hub_delivers_across_threads_and_forgets_closed_tabs():
    async def scenario():
        hub = live.EventHub()
        sub = hub.subscribe("u1")
        other = hub.subscribe("u2")
        threading.Thread(target=hub.publish, args=("u1", {"text": "hi"})).start()
        got = await asyncio.wait_for(sub.queue.get(), 2)
        assert got == {"text": "hi"} and other.queue.empty()
        sub.close()
        assert hub.listeners("u1") == 0 and hub.listeners("u2") == 1
        hub.publish("u1", {"text": "nobody"})   # no listener: dropped quietly
    asyncio.run(scenario())


def test_full_queue_drops_rather_than_blocks():
    async def scenario():
        hub = live.EventHub()
        sub = hub.subscribe("u")
        for n in range(live.QUEUE_SIZE + 5):
            hub.publish("u", {"n": n})
        await asyncio.sleep(0)
        assert sub.queue.qsize() == live.QUEUE_SIZE
    asyncio.run(scenario())


# -- referee operations -----------------------------------------------------

def test_award_tells_each_owner_and_echoes_to_the_referee(heard):
    database, service, hub = heard
    preview = service.preview("camp", "ref", [alloc(xp=100, coins={"gp": 7}), alloc("bob", xp=20)])
    assert hub.sent == []                       # a preview announces nothing
    service.confirm("camp", "ref", preview["id"])
    (alice,) = hub.to("alice")
    assert alice["text"].startswith("The referee awarded Ada ") and "7 gp" in alice["text"]
    assert alice["characters"] == ["char-alice"] and not alice["mine"] and alice["campaign"] == "camp"
    (bob,) = hub.to("bob")
    assert "XP" in bob["text"] and "gp" not in bob["text"]
    (referee,) = hub.to("ref")
    assert referee["mine"] and set(referee["characters"]) == {"char-alice", "char-bob"}
    assert hub.to("peer") == []
    service.confirm("camp", "ref", preview["id"])   # an idempotent retry is not news
    assert len(hub.sent) == 3


def test_unidentified_award_and_identify_texts_stay_honest(heard):
    database, service, hub = heard
    award(service, [RING])
    (text,) = [e["text"] for e in hub.to("alice")]
    assert "Unidentified ring" in text and "Protection" not in text
    spec, revision = character(database)
    service.identify("camp", "ref", "pc-alice", spec.magic_items[0].instance_id, revision, "op-1")
    assert hub.to("alice")[-1]["text"] == \
        "The referee identified Ada's Unidentified ring: it is Ring of Protection +1."


def test_health_and_reversal_texts(heard):
    database, service, hub = heard
    _, revision = character(database)
    service.health("camp", "ref", "pc-alice", "damage", 3, revision, "hp-1")
    assert hub.to("alice")[-1]["text"].startswith("The referee dealt 3 damage to Ada — now ")
    preview = service.preview("camp", "ref", [alloc(xp=5)])
    receipt = service.confirm("camp", "ref", preview["id"])
    service.reverse("camp", "ref", receipt["id"], "rev-1")
    assert hub.to("alice")[-1]["text"] == "The referee reversed an award to Ada."


def test_rolled_back_operation_announces_nothing(heard):
    database, service, hub = heard
    preview = service.preview("camp", "ref", [alloc(xp=10)])
    with database.transaction() as conn:
        conn.execute("UPDATE characters SET revision=revision+1 WHERE id='char-alice'")
    error_status(lambda: service.confirm("camp", "ref", preview["id"]), 409)
    assert hub.sent == []


# -- party stash, over HTTP -------------------------------------------------

def test_stash_move_tells_the_whole_party(hosted):
    app, clients = hosted
    hub = Recorder()
    app.state.database.live_hub = hub
    cid, ids = stash_party(app)
    give(app, 'uid-bob', ids['bob'], coins=[{'denom': 'gp', 'count': 12}])
    _, stamp = sheet(clients['bob'], ids['bob'])
    assert move(clients['bob'], ids['bob'], stamp, category='coin', denom='gp', count='12',
                src_kind='carried', dest_kind='party').status_code == 303
    by_uid = {uid: e for uid, e in hub.sent}
    assert set(by_uid) == {'uid-alice', 'uid-bob', 'uid-eve'}
    assert by_uid['uid-bob']['mine'] and not by_uid['uid-eve']['mine']
    assert by_uid['uid-eve']['text'].endswith('put 12 gp in the party stash.')
    assert by_uid['uid-eve']['kind'] == 'stash' and by_uid['uid-eve']['campaign'] == cid
    # a refused move announces nothing
    hub.sent.clear()
    assert move(clients['bob'], ids['bob'], stamp, category='coin', denom='gp', count='1',
                src_kind='carried', dest_kind='party').status_code == 409
    assert hub.sent == []


def test_session_flag_and_stream_gate(hosted):
    app, clients = hosted
    assert clients['eve'].get('/campaigns', headers=SPA).json()['session']['live'] is False
    assert clients['eve'].get('/campaigns/events').status_code == 204
    stash_party(app)
    assert clients['eve'].get('/campaigns', headers=SPA).json()['session']['live'] is True
