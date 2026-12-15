"""Treasure package service: referee-only, validated, never silently rewritten."""
import json

import pytest

from tests.test_campaign_awards import data, error_status, party  # noqa: F401


@pytest.fixture
def packages(party, data):  # noqa: F811
    from aose.campaigns.packages import PackagesService
    database, _ = party
    return database, PackagesService(database, data)


def _sword_line(data):
    from aose.engine.enchant import compatible_bases
    ench = next(e for e in data.enchantments.values()
                if e.source == "ose_core" and compatible_bases(e, data))
    base = compatible_bases(ench, data)[0]
    return {"kind": "enchanted", "catalog_id": base.id, "enchantment_id": ench.id,
            "identified": False, "appearance": "a notched blade"}


def test_create_get_list_package(packages, data):
    database, service = packages
    line = _sword_line(data)
    made = service.create("camp", "ref", name=" Dragon hoard ", note="n", xp=50,
                          coins={"gp": 100}, lines=[line, {"kind": "possession", "text": "deed"}])
    assert made["name"] == "Dragon hoard" and made["status"] == "ready" and made["keep"] is False
    assert made["revision"] == 1 and made["xp"] == 50 and made["coins"] == {"gp": 100}
    assert made["lines"][0]["identified"] is False and made["lines"][0]["appearance"] == "a notched blade"
    assert service.get("camp", "ref", made["id"]) == made
    other = service.create("camp", "ref", name="Second")
    listing = service.list("camp", "ref")
    assert {p["id"] for p in listing["ready"]} == {made["id"], other["id"]}
    assert listing["awarded"] == []


def test_update_requires_current_revision(packages):
    database, service = packages
    made = service.create("camp", "ref", name="A")
    updated = service.update("camp", "ref", made["id"], 1, name="B", note="", xp=3,
                             coins={}, lines=[], keep=True)
    assert updated["revision"] == 2 and updated["name"] == "B" and updated["keep"] is True
    with pytest.raises(Exception) as error:
        service.update("camp", "ref", made["id"], 1, name="C", note="", xp=0, coins={}, lines=[], keep=False)
    assert error.value.status == 409 and "reload" in error.value.message
    assert service.get("camp", "ref", made["id"])["name"] == "B"


def test_duplicate_and_delete(packages):
    database, service = packages
    made = service.create("camp", "ref", name="x" * 120, xp=5, keep=True)
    copy = service.duplicate("camp", "ref", made["id"])
    assert copy["id"] != made["id"] and copy["name"] == ("Copy of " + "x" * 120)[:120]
    assert copy["status"] == "ready" and copy["xp"] == 5 and copy["revision"] == 1
    service.delete("camp", "ref", made["id"])
    error_status(lambda: service.get("camp", "ref", made["id"]), 404)
    error_status(lambda: service.delete("camp", "ref", made["id"]), 404)
    assert [p["id"] for p in service.list("camp", "ref")["ready"]] == [copy["id"]]


def test_only_referee_of_active_campaign(packages):
    database, service = packages
    made = service.create("camp", "ref", name="A")
    calls = [
        lambda u: service.list("camp", u),
        lambda u: service.get("camp", u, made["id"]),
        lambda u: service.create("camp", u, name="B"),
        lambda u: service.update("camp", u, made["id"], 1, name="B", note="", xp=0, coins={}, lines=[], keep=False),
        lambda u: service.duplicate("camp", u, made["id"]),
        lambda u: service.delete("camp", u, made["id"]),
    ]
    for call in calls:
        error_status(lambda: call("alice"), 403)
        error_status(lambda: call("stranger"), 404)
    with database.transaction() as conn:
        conn.execute("UPDATE campaigns SET status='archived' WHERE id='camp'")
    for call in calls:
        error_status(lambda: call("ref"), 409)


@pytest.mark.parametrize("kwargs", [
    {"name": ""}, {"name": "   "}, {"name": "x" * 121}, {"name": "ok", "note": "n" * 2001},
    {"name": "ok", "xp": -1}, {"name": "ok", "xp": True}, {"name": "ok", "coins": {"bad": 1}},
    {"name": "ok", "coins": {"gp": -1}},
    {"name": "ok", "lines": [{"kind": "possession", "text": "k"}] * 101},
    {"name": "ok", "lines": [{"kind": "catalog", "catalog_id": "mule"}]},
    {"name": "ok", "lines": ["nope"]},
])
def test_validation(packages, kwargs):
    database, service = packages
    error_status(lambda: service.create("camp", "ref", **kwargs), 400)
    assert service.list("camp", "ref") == {"ready": [], "awarded": []}


def test_disabled_content_marked_not_rewritten(packages, data):
    database, service = packages
    item = next(i for i in data.items.values()
                if i.source != "ose_core" and i.item_type not in ("animal", "vehicle", "magic", "container"))
    with database.transaction() as conn:
        conn.execute("UPDATE campaigns SET ruleset=? WHERE id='camp'",
                     (json.dumps({"content_sources": [item.source]}),))
    made = service.create("camp", "ref", name="Loot", lines=[{"kind": "catalog", "catalog_id": item.id}])
    assert "unavailable" not in made["lines"][0]
    with database.connect() as conn:
        before = conn.execute("SELECT lines FROM treasure_packages WHERE id=?", (made["id"],)).fetchone()["lines"]
        rules = json.loads(conn.execute("SELECT ruleset FROM campaigns WHERE id='camp'").fetchone()["ruleset"] or "{}")
    rules["content_sources"] = []
    with database.transaction() as conn:
        conn.execute("UPDATE campaigns SET ruleset=? WHERE id='camp'", (json.dumps(rules),))
    got = service.get("camp", "ref", made["id"])
    assert got["lines"][0]["unavailable"]
    assert service.list("camp", "ref")["ready"][0]["lines"][0]["unavailable"]
    with database.connect() as conn:
        assert conn.execute("SELECT lines FROM treasure_packages WHERE id=?", (made["id"],)).fetchone()["lines"] == before
    assert "unavailable" not in json.loads(before)[0]


def test_keep_must_be_bool_and_lines_a_list(packages):
    from aose.campaigns.service import CampaignError
    database, service = packages
    error_status(lambda: service.create("camp", "ref", name="ok", keep="yes"), 400)
    made = service.create("camp", "ref", name="A")
    error_status(lambda: service.update("camp", "ref", made["id"], 1, name="A", note="", xp=0,
                                        coins={}, lines=[], keep=1), 400)
    with pytest.raises(CampaignError) as error:
        service.create("camp", "ref", name="ok", lines="nope")
    assert error.value.status == 400 and error.value.message == "Items must be a list."
    assert [p["id"] for p in service.list("camp", "ref")["ready"]] == [made["id"]]


# -- linking a package to an award ---------------------------------------------

from tests.test_campaign_awards import alloc, character  # noqa: E402

ARROWS_40 = {"kind": "catalog", "catalog_id": "arrow", "count": 40}
GEMS_2 = {"kind": "gem", "value": 50, "count": 2}


def _hoard(service, data, **kwargs):
    fields = {"name": "Dragon hoard", "note": "Under the mountain", "xp": 300, "coins": {"gp": 100},
              "lines": [ARROWS_40, _sword_line(data), GEMS_2], **kwargs}
    return service.create("camp", "ref", **fields)


def _counts(database):
    with database.connect() as conn:
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("operations", "operation_recipients", "operation_stash")}


def test_leftovers_rules(party, packages, data):
    database, service = packages
    _, awards = party
    package = _hoard(service, data)
    sword = {**_sword_line(data), "identified": True}
    preview = awards.preview("camp", "ref", [
        alloc(xp=200, grants=[{"kind": "catalog", "catalog_id": "arrow", "count": 20}]),
        alloc("bob", coins={"gp": 60}, grants=[sword])], package_id=package["id"])
    assert preview["package"] == {
        "id": package["id"], "name": "Dragon hoard", "keep": False,
        "leftovers": {"xp": 100, "coins": {"gp": 40},
                      "lines": [{"kind": "catalog", "catalog_id": "arrow", "count": 20}, GEMS_2]}}


def test_package_leftovers_floors_and_omits_empties():
    from aose.campaigns.packages import package_leftovers
    package = {"xp": 10, "coins": {"gp": 5, "sp": 3}, "lines": [{"kind": "possession", "text": "deed"}]}
    got = package_leftovers(package, [{"xp": 50, "coins": {"gp": 9}, "grants": [
        {"kind": "possession", "text": "deed"}, {"kind": "possession", "text": "deed"}]}],
        {"coins": {"sp": 3}, "grants": []})
    assert got == {"xp": 0}


def test_stash_only_package_xp_is_leftover(party, packages):
    database, service = packages
    _, awards = party
    package = service.create("camp", "ref", name="Purse", xp=300, coins={"gp": 50})
    preview = awards.preview("camp", "ref", [], stash={"coins": {"gp": 50}, "grants": []},
                             package_id=package["id"])
    assert preview["package"]["leftovers"] == {"xp": 300}


def test_one_off_package_marked_awarded_and_reversal_restores(party, packages, data):
    database, service = packages
    _, awards = party
    package = _hoard(service, data)
    preview = awards.preview("camp", "ref", [alloc(xp=10)], package_id=package["id"])
    awards.confirm("camp", "ref", preview["id"])
    got = service.get("camp", "ref", package["id"])
    assert got["status"] == "awarded" and got["awarded_operation_id"] == preview["id"]
    assert got["revision"] == 2
    assert [p["id"] for p in service.list("camp", "ref")["awarded"]] == [package["id"]]
    awards.reverse("camp", "ref", preview["id"], "undo-1")
    got = service.get("camp", "ref", package["id"])
    assert got["status"] == "ready" and got["awarded_operation_id"] is None
    assert got["revision"] == 3


def test_kept_package_stays_ready(party, packages, data):
    database, service = packages
    _, awards = party
    package = _hoard(service, data, keep=True)
    for uid in ("alice", "bob"):
        preview = awards.preview("camp", "ref", [alloc(uid, xp=10)], package_id=package["id"])
        awards.confirm("camp", "ref", preview["id"], save_leftovers=True)
    got = service.get("camp", "ref", package["id"])
    assert got["status"] == "ready" and got["awarded_operation_id"] is None and got["revision"] == 1
    assert [p["id"] for p in service.list("camp", "ref")["ready"]] == [package["id"]]


def test_second_award_of_one_off_is_409(party, packages, data):
    from aose.campaigns.service import CampaignError
    database, service = packages
    _, awards = party
    package = _hoard(service, data)
    first = awards.preview("camp", "ref", [alloc(xp=10)], package_id=package["id"])
    second = awards.preview("camp", "ref", [alloc("bob", xp=10)], stash={"coins": {"gp": 5}, "grants": []},
                            package_id=package["id"])
    awards.confirm("camp", "ref", first["id"])
    before = _counts(database)
    with pytest.raises(CampaignError) as error:
        awards.confirm("camp", "ref", second["id"], save_leftovers=True)
    assert error.value.status == 409 and error.value.message == "This package has already been awarded."
    assert _counts(database) == before
    assert character(database, "bob")[1] == 1
    with database.connect() as conn:
        assert conn.execute("SELECT revision FROM party_stashes").fetchall() == []
    listing = service.list("camp", "ref")
    assert listing["ready"] == [] and [p["awarded_operation_id"] for p in listing["awarded"]] == [first["id"]]


def test_save_leftovers_creates_rest_of_package(party, packages, data):
    database, service = packages
    _, awards = party
    package = _hoard(service, data, name="x" * 120)
    preview = awards.preview("camp", "ref", [alloc(xp=200, coins={"gp": 60})], package_id=package["id"])
    awards.confirm("camp", "ref", preview["id"], save_leftovers=True)
    rest = [p for p in service.list("camp", "ref")["ready"]]
    assert len(rest) == 1
    rest = rest[0]
    assert rest["name"] == ("Rest of " + "x" * 120)[:120]
    assert rest["note"] == "Under the mountain" and rest["keep"] is False and rest["status"] == "ready"
    assert rest["xp"] == 100 and rest["coins"] == {"gp": 40}
    assert rest["lines"] == [ARROWS_40, _sword_line(data), GEMS_2]
    awards.reverse("camp", "ref", preview["id"], "undo-1")
    assert service.get("camp", "ref", rest["id"]) == rest
    # Without the flag, none is created.
    other = _hoard(service, data, name="Other")
    preview = awards.preview("camp", "ref", [alloc("bob", xp=1)], package_id=other["id"])
    awards.confirm("camp", "ref", preview["id"])
    assert {p["name"] for p in service.list("camp", "ref")["ready"]} == {rest["name"], package["name"]}


def test_nothing_left_creates_no_rest_of_package(party, packages):
    database, service = packages
    _, awards = party
    package = service.create("camp", "ref", name="Purse", coins={"gp": 50})
    preview = awards.preview("camp", "ref", [alloc(coins={"gp": 50})], package_id=package["id"])
    assert preview["package"]["leftovers"] == {"xp": 0}
    awards.confirm("camp", "ref", preview["id"], save_leftovers=True)
    assert service.list("camp", "ref")["ready"] == []


def test_package_edited_or_deleted_after_preview(party, packages, data):
    database, service = packages
    _, awards = party
    package = _hoard(service, data)
    preview = awards.preview("camp", "ref", [alloc(grants=[GEMS_2])], package_id=package["id"])
    service.update("camp", "ref", package["id"], 1, name="Changed", note="", xp=0, coins={},
                   lines=[{"kind": "possession", "text": "nothing"}], keep=False)
    awards.confirm("camp", "ref", preview["id"], save_leftovers=True)
    assert sum(g.count for g in character(database)[0].gems) == 2
    assert "nothing" not in character(database)[0].other_possessions
    rest = next(p for p in service.list("camp", "ref")["ready"])
    assert rest["name"] == "Rest of Dragon hoard" and rest["xp"] == 300   # the previewed leftovers
    assert rest["lines"] == [ARROWS_40, _sword_line(data)]
    gone = service.create("camp", "ref", name="Gone", xp=5)
    preview = awards.preview("camp", "ref", [alloc("bob", xp=5)], package_id=gone["id"])
    service.delete("camp", "ref", gone["id"])
    receipt = awards.confirm("camp", "ref", preview["id"])
    assert receipt["recipients"][0]["character_id"] == "char-bob"
    assert receipt["package"] == "Gone"


def test_package_name_hidden_from_player_receipts(party, packages, data):
    database, service = packages
    _, awards = party
    package = _hoard(service, data)
    preview = awards.preview("camp", "ref", [alloc(xp=10)], stash={"coins": {"gp": 1}, "grants": []},
                             package_id=package["id"])
    receipt = awards.confirm("camp", "ref", preview["id"])
    assert receipt["package"] == "Dragon hoard"
    assert awards.receipt(preview["id"], "ref")["package"] == "Dragon hoard"
    seen = [awards.receipt(preview["id"], "alice"), awards.receipt(preview["id"], "bob"),
            *awards.history("camp", "alice"), *awards.history("camp", "peer"),
            *awards.personal_history("alice")]
    for player_receipt in seen:
        assert "package" not in player_receipt
        assert "Dragon hoard" not in json.dumps(player_receipt)
    with database.connect() as conn:
        log = [r[0] for r in conn.execute("SELECT summary FROM party_stash_log").fetchall()]
    assert log and not any("Dragon hoard" in s for s in log)
    plain = awards.confirm("camp", "ref", awards.preview("camp", "ref", [alloc("bob", xp=1)])["id"])
    assert "package" not in plain or plain["package"] is None


def test_package_switched_to_keep_after_preview_saves_no_rest(party, packages, data):
    database, service = packages
    _, awards = party
    package = _hoard(service, data)
    preview = awards.preview("camp", "ref", [alloc(xp=10)], package_id=package["id"])
    service.update("camp", "ref", package["id"], 1, name="Dragon hoard", note="", xp=300,
                   coins={"gp": 100}, lines=[ARROWS_40], keep=True)
    awards.confirm("camp", "ref", preview["id"], save_leftovers=True)
    assert [p["name"] for p in service.list("camp", "ref")["ready"]] == ["Dragon hoard"]
    assert service.get("camp", "ref", package["id"])["status"] == "ready"


def test_package_deleted_before_preview_awards_without_it(party, packages):
    database, service = packages
    _, awards = party
    gone = service.create("camp", "ref", name="Gone", xp=5)
    service.delete("camp", "ref", gone["id"])
    preview = awards.preview("camp", "ref", [alloc(xp=5)], package_id=gone["id"])
    assert preview["package"] is None
    receipt = awards.confirm("camp", "ref", preview["id"], save_leftovers=True)
    assert receipt["recipients"][0]["character_id"] == "char-alice"
    assert "package" not in receipt
    assert service.list("camp", "ref")["ready"] == []
