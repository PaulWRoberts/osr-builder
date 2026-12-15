"""Retainer pay (OSE Advanced, Retainers: Wages and Upkeep, Standard Rate,
Shares of Treasure): a fee a day plus a share of treasure, paid on the sheet
(daily fees, treasure shares) and in campaign awards (the retainers' shares
of the coins come off the top, editable by the referee)."""
import random
from fractions import Fraction
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import FormData

from aose.campaigns.retainer_pool import RetainerPoolService
from aose.characters import load_character, save_character
from aose.characters.database import HostedCharacters
from aose.data.games import Games
from aose.engine import retainer_pay as rp
from aose.models import CharacterSpec, ClassEntry, CoinStack, RuleSet
from aose.models.character import Retainer
from aose.models.storage import StorageLocation
from aose.web.app import create_app
from tests.settings_helpers import use_ruleset
from tests.test_campaign_awards import alloc, character, data, error_status, party  # noqa: F401

from aose.paths import game_dir

DATA_DIR = game_dir("ose")
DENOMS = ("pp", "gp", "ep", "sp", "cp")   # the OSE pack's coins (``_denoms``)
STASHED = StorageLocation(kind="stashed")


def _npc(name):
    return CharacterSpec(name=name, race_id="human", alignment="law",
                         abilities={k: 10 for k in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
                         classes=[ClassEntry(class_id="fighter", hp_rolls=[6])])


def _pc(*, gp=0, stashed=0, retainers=()):
    coins = ([CoinStack(denom="gp", count=gp)] if gp else []) + \
            ([CoinStack(denom="gp", count=stashed, location=STASHED)] if stashed else [])
    return CharacterSpec(
        name="Wyn", abilities={k: 12 for k in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
        race_id="human", alignment="law", coins=coins,
        classes=[ClassEntry(class_id="fighter", level=5, hp_rolls=[8] * 5)],
        retainers=[Retainer(id=rid, spec=_npc(name), loyalty=7, **terms) for rid, name, terms in retainers])


def purse(spec, where="carried"):
    return sum(c.count for c in spec.coins if c.denom == "gp" and c.location.kind == where)


# ── the engine ───────────────────────────────────────────────────────────────

def test_a_retainer_stored_before_pay_terms_loads_with_no_fee_and_a_half_share():
    old = {"id": "r1", "spec": _npc("Wat").model_dump(mode="json"), "loyalty": 7}
    r = Retainer.model_validate(old)
    assert (r.wage_cp, r.share, r.days_paid, r.wages_paid_cp, r.shares_paid_cp) == (0, "half", 0, 0, 0)
    assert rp.terms_text(r) == "no fee · half share"


def test_set_terms_and_refusals():
    spec = _pc(retainers=[("r1", "Wat", {})])
    rp.set_terms(spec, "r1", wage_cp=200, share="full")
    assert rp.terms_text(spec.retainers[0]) == "2gp a day · full share"
    with pytest.raises(rp.RetainerPayError):
        rp.set_terms(spec, "r1", share="quarter")
    with pytest.raises(rp.RetainerPayError):
        rp.set_terms(spec, "nobody", wage_cp=100)


def test_daily_fees_come_from_stashed_then_carried_into_their_purses():
    spec = _pc(gp=20, stashed=5, retainers=[("r1", "Wat", {"wage_gp": 1}), ("r2", "Kel", {"wage_gp": 2}),
                                           ("r3", "Bo", {})])
    bill = rp.pay_days(spec, None, days=3)
    assert [(r.name, r.total_gp) for r in bill.rows] == [("Wat", 3), ("Kel", 6)]   # Bo is on no fee
    assert bill.total_gp == 9
    assert (purse(spec, "stashed"), purse(spec)) == (0, 16)       # 5 stashed, then 4 carried
    wat, kel, _ = spec.retainers
    assert (purse(wat.spec), wat.days_paid, wat.wages_paid_cp) == (3, 3, 300)
    assert (purse(kel.spec), kel.days_paid, kel.wages_paid_cp) == (6, 3, 600)


def test_short_coins_pay_nothing():
    spec = _pc(gp=2, retainers=[("r1", "Wat", {"wage_gp": 1})])
    with pytest.raises(rp.RetainerPayError, match="Not enough coin"):
        rp.pay_days(spec, ["r1"], days=3)
    assert purse(spec) == 2 and purse(spec.retainers[0].spec) == 0 and spec.retainers[0].days_paid == 0


def test_the_books_example_five_pcs_and_a_half_share_divide_by_five_and_a_half():
    spec = _pc(retainers=[("r1", "Wat", {"share": "half"})])
    split = rp.share_split(spec, 2750, 5)
    assert (split.total_shares, split.per_share_gp, [r.gp for r in split.rows]) == (5.5, 500.0, [250])


def test_treasure_shares_from_the_treasure_or_the_purse():
    spec = _pc(gp=100, retainers=[("r1", "Wat", {"share": "half"}), ("r2", "Kel", {"share": "full"}),
                                  ("r3", "Bo", {"share": "none"})])
    split = rp.pay_shares(spec, 300, Fraction(3, 2))      # 1 PC + another PC's half-share retainer
    assert split.total_shares == 3.0 and [(r.name, r.gp) for r in split.rows] == [("Wat", 50), ("Kel", 100)]
    assert purse(spec) == 100                              # out of the treasure: the PC pays nothing
    assert [purse(r.spec) for r in spec.retainers] == [50, 100, 0]
    assert spec.retainers[1].shares_paid_cp == 10_000
    rp.pay_shares(spec, 120, 1, ["r1"], from_purse=True)  # 120 ÷ 1.5 = 80; a half share is 40
    assert purse(spec) == 60 and purse(spec.retainers[0].spec) == 90
    with pytest.raises(rp.RetainerPayError, match="halves"):
        rp.share_split(spec, 100, "1.25")
    with pytest.raises(rp.RetainerPayError):
        rp.pay_shares(spec, 100, 1, ["r3"])               # no share: nothing to pay



@pytest.mark.parametrize("state", ["dead", "dead_final"])
def test_a_dead_retainer_draws_no_fee_and_starts_unticked(state, data):
    from aose.sheet.view import build_sheet
    spec = _pc(retainers=[("r1", "Wat", {"wage_gp": 2}), ("r2", "Kel", {"wage_gp": 3})])
    spec.retainers[1].spec.death_state = state
    company = build_sheet(spec, data).companions
    assert company.daily_gp == 2
    assert [(c.name, c.alive) for c in company.retainers] == [("Wat", True), ("Kel", False)]


# ── the sheet routes ─────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path):
    settings_path = tmp_path / "settings.json"
    use_ruleset(settings_path, RuleSet())
    (tmp_path / "examples").mkdir()
    app = create_app(data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=settings_path)
    c = TestClient(app, follow_redirects=False)
    c._dir = tmp_path / "characters"
    save_character("c", _pc(gp=100), c._dir)
    return c


def test_hire_with_terms_then_change_them_and_pay(client):
    base = "/character/c/retainer"
    assert client.post(base + "/add", data={"name": "Wat", "class_id": "fighter", "level": "1",
                                            "race_id": "human", "alignment": "law",
                                            "wage_gp": "2", "share": "full"}).status_code == 303
    [wat] = load_character("c", client._dir).retainers
    assert (wat.wage_cp, wat.share) == (200, "full")
    kit = purse(wat.spec)                     # what is left of their starting money
    assert client.post(base + "/add", data={"class_id": "fighter", "level": "1", "race_id": "human",
                                            "alignment": "law", "share": "most"}).status_code == 400

    assert client.post(f"{base}/{wat.id}/terms", data={"wage_gp": "1", "share": "half"}).status_code == 303
    sheet = client.get("/character/c", headers={"X-AOSE-SPA": "1"}).json()["data"]["sheet"]
    card = sheet["companions"]["retainers"][0]
    assert card["terms_text"] == "1gp a day · half share"
    assert sheet["companions"]["daily_gp"] == 1 and sheet["companions"]["carried_gp"] == 100

    assert client.post(base + "/pay-days", data={"subset": "1", "retainer_id": wat.id,
                                                 "days": "7"}).status_code == 303
    spec = load_character("c", client._dir)
    assert purse(spec) == 93 and purse(spec.retainers[0].spec) == kit + 7 and spec.retainers[0].days_paid == 7
    assert client.post(base + "/pay-days", data={"subset": "1"}).status_code == 400   # none ticked

    # 5 PCs and Wat's half share: 2,750gp ÷ 5.5 → Wat takes 250gp, out of the treasure
    assert client.post(base + "/pay-shares", data={
        "subset": "1", "retainer_id": wat.id, "treasure_gp": "2750", "party_pcs": "5",
        "party_other": "0", "source": "treasure"}).status_code == 303
    spec = load_character("c", client._dir)
    assert purse(spec) == 93 and purse(spec.retainers[0].spec) == kit + 257
    assert spec.retainers[0].shares_paid_cp == 25_000
    assert client.post(base + "/pay-shares", data={
        "retainer_id": wat.id, "treasure_gp": "2750", "party_pcs": "5", "source": "purse"}).status_code == 400  # short


def test_strict_mode_leaves_pay_to_the_referee(client, monkeypatch):
    base = "/character/c/retainer"
    client.post(base + "/add", data={"name": "Wat", "class_id": "fighter", "level": "1",
                                     "race_id": "human", "alignment": "law"})
    rid = load_character("c", client._dir).retainers[0].id
    import aose.web.routes as routes
    monkeypatch.setattr(routes, "character_strict", lambda request, cid: True)
    assert client.post(f"{base}/{rid}/terms", data={"wage_gp": "1"}).status_code == 400
    assert client.post(base + "/add", data={"name": "Kel", "class_id": "fighter", "level": "1",
                                            "race_id": "human", "alignment": "law",
                                            "wage_gp": "3"}).status_code == 400
    assert client.post(base + "/pay-shares", data={"retainer_id": rid, "treasure_gp": "100",
                                                   "source": "treasure"}).status_code == 400
    assert client.post(base + "/pay-shares", data={"retainer_id": rid, "treasure_gp": "100",
                                                   "source": "purse"}).status_code == 303
    assert purse(load_character("c", client._dir)) == 67     # 100 ÷ 1.5 = 66.67; a half share is 33


# ── campaign awards ──────────────────────────────────────────────────────────

def _hire_into(database, uid, retainers):
    spec, _ = character(database, uid)
    spec.retainers = [Retainer(id=rid, spec=_npc(name), loyalty=7, **terms) for rid, name, terms in retainers]
    with database.transaction() as conn:
        conn.execute("UPDATE characters SET spec=? WHERE id=?", (spec.model_dump_json(), "char-" + uid))


def test_an_award_lands_a_retainers_share_in_its_purse_and_says_so(party, data):
    database, service = party
    _hire_into(database, "alice", [("r1", "Wat", {})])
    preview = service.preview("camp", "ref", [
        alloc(coins={"gp": 500}, retainer_coins={"r1": {"gp": 250}}), alloc("bob", coins={"gp": 500})],
        pending_treasure={"name": "Hoard", "participants": ["a:pc-alice", "a:pc-bob"]})
    [wat] = preview["recipients"][0]["details"]["retainers"]
    assert wat["coins"] == {"gp": 250} and wat["xp"] == [] and wat["share"] == "half"
    assert preview["pending_treasure"]["entries"][0]["coins"] == {"gp": 1250}   # its share is treasure too
    receipt = service.confirm("camp", "ref", preview["id"])
    spec, _ = character(database)
    assert purse(spec) == 500
    assert purse(spec.retainers[0].spec) == 250 and spec.retainers[0].shares_paid_cp == 25_000
    from aose.campaigns.awards import operation_text
    text = operation_text("award", receipt, receipt["recipients"][0])
    assert "250 gp for Wat's share" in text
    service.confirm("camp", "ref", service.preview("camp", "ref", [
        alloc(retainer_coins={"r1": {"sp": 5, "cp": 3}})])["id"])
    spec, _ = character(database)
    assert spec.retainers[0].shares_paid_cp == 25_053   # silver and copper shares still count
    error_status(lambda: service.preview("camp", "ref", [alloc(retainer_coins={"gone": {"gp": 1}})]), 400)
    error_status(lambda: service.preview("camp", "ref", [alloc(retainer_coins={"r1": {"mithril": 1}})]), 400)


def test_package_leftovers_count_the_retainers_shares_as_handed_out():
    from aose.campaigns.packages import package_leftovers
    left = package_leftovers({"xp": 0, "coins": {"gp": 1000}, "lines": []},
                             [alloc(coins={"gp": 600}, retainer_coins={"r1": {"gp": 300}})], None)
    assert left["coins"] == {"gp": 100}


def test_the_referee_sets_a_retainers_pay_with_a_receipt(party, data):
    database, service = party
    _hire_into(database, "alice", [("r1", "Wat", {})])
    _, revision = character(database)
    receipt = service.retainer_terms("camp", "ref", "pc-alice", "r1", revision, "op-terms",
                                     wage_gp=2, share="full")
    spec, _ = character(database)
    assert (spec.retainers[0].wage_cp, spec.retainers[0].share) == (200, "full")
    [change] = receipt["recipients"][0]["details"]["retainer_terms"]
    assert change["before"] == {"wage_gp": 0, "share": "half"} and change["after"] == {"wage_gp": 2, "share": "full"}
    from aose.campaigns.awards import operation_text
    payload = {"retainer": "Wat", "wage_gp": 2, "share": "full"}   # what the live event reads
    assert operation_text("retainer_terms", payload, receipt["recipients"][0]) == \
        "The referee set the pay of Ada's retainer Wat: 2gp a day and a full share of treasure."
    error_status(lambda: service.retainer_terms("camp", "alice", "pc-alice", "r1", revision + 1, "op-2",
                                                wage_gp=5, share="half"), 403)
    error_status(lambda: service.retainer_terms("camp", "ref", "pc-alice", "r1", revision, "op-3",
                                                wage_gp=5, share="half"), 409)    # stale revision
    error_status(lambda: service.retainer_terms("camp", "ref", "pc-alice", "r1", revision + 1, "op-4",
                                                wage_gp=2, share="full"), 400)    # unchanged


def _form(**fields):
    items = []
    for key, value in fields.items():
        for v in (value if isinstance(value, list) else [value]):
            items.append((key, str(v)))
    return FormData(items)


def test_the_allocation_takes_the_retainers_shares_off_the_top(party, data):
    """Five characters and a half-share retainer find 2,750gp: the page fills
    the retainer's 250gp; the other 2,500gp divide between the characters.
    The referee may raise or lower that share; XP is unchanged."""
    from aose.web.campaign_routes import _allocations
    rows = [{"id": f"pc-{i}", "name": f"PC {i}", "spec": _pc(retainers=[("r1", "Wat", {})] if i == 0 else [])}
            for i in range(5)]
    form = _form(xp_mode="each", xp_amount=100, coin_mode="pool", coin_gp=2750,
                 **{"coin_ret_gp_pc-0_r1": 250})
    allocations, _ = _allocations(None, form, rows, DENOMS)
    assert [a["coins"]["gp"] for a in allocations] == [500] * 5
    assert allocations[0]["retainer_coins"] == {"r1": {"gp": 250}}
    assert all(a["xp"] == 100 for a in allocations) and "retainer_xp" not in allocations[0]

    # the referee raises it to 300: 2,450 left is 490 each
    allocations, _ = _allocations(None, _form(coin_mode="pool", coin_gp=2750,
                                              **{"coin_ret_gp_pc-0_r1": 300}), rows, DENOMS)
    assert [a["coins"]["gp"] for a in allocations] == [490] * 5
    assert allocations[0]["retainer_coins"] == {"r1": {"gp": 300}}

    # left at nothing, the retainer takes no share
    allocations, _ = _allocations(None, _form(coin_mode="pool", coin_gp=2750), rows, DENOMS)
    assert [a["coins"]["gp"] for a in allocations] == [550] * 5 and "retainer_coins" not in allocations[0]

    from aose.campaigns.service import CampaignError
    with pytest.raises(CampaignError, match="more than"):
        _allocations(None, _form(coin_mode="pool", coin_gp=100, **{"coin_ret_gp_pc-0_r1": 101}), rows, DENOMS)


# ── retainers for hire ───────────────────────────────────────────────────────

def test_an_offer_carries_its_pay_into_the_hire(party, data):
    database, _ = party
    service = RetainerPoolService(database, data)
    offer = service.generate("camp", "ref", name="Sten", class_id="fighter", race_id="human",
                             alignment="law", wage_gp=1, share="half", rng=random.Random(1))
    [row] = service.view("camp", "alice")["offered"]
    assert row["terms_text"] == "1gp a day · half share"
    service.edit("camp", "ref", offer, 1, note="wants a mule", wage_gp=3, share="full")
    [row] = service.view("camp", "alice")["offered"]
    assert (row["wage_gp"], row["share"], row["note"]) == (3, "full", "wants a mule")
    error_status(lambda: service.edit("camp", "ref", offer, 2, note="", share="most"), 400)
    service.hire(HostedCharacters(database, "alice", Games.from_packs({"ose": data})), "camp", "char-alice", offer)
    [sten] = character(database)[0].retainers
    assert (sten.wage_cp, sten.share) == (300, "full")


def test_an_older_pool_table_gains_the_pay_columns(tmp_path):
    import sqlite3
    from aose.campaigns.repository import add_campaign_columns
    conn = sqlite3.connect(tmp_path / "old.sqlite3")
    conn.execute("CREATE TABLE campaign_retainers (id TEXT PRIMARY KEY, note TEXT)")
    add_campaign_columns(conn)
    add_campaign_columns(conn)   # idempotent
    columns = {row[1] for row in conn.execute("PRAGMA table_info(campaign_retainers)")}
    assert {"wage_gp", "share"} <= columns


# ── pay in copper, and the book's shares (two games, Phase 4a Task 2) ───────

MIN_SPEC = _npc("Wat").model_dump(mode="json")
BASE = {"id": "r1", "spec": _npc("Wat"), "loyalty": 7}


def R(**terms):
    return Retainer(**BASE, **terms)


def coins_of(spec):
    return {c.denom: c.count for c in spec.coins if c.location.kind == "carried" and c.count}


def total_value_cp(spec):
    from aose.engine.shop import coins_at_cp
    return coins_at_cp(spec, "carried") + coins_at_cp(spec, "stashed")


@pytest.fixture
def dw_employer():
    spec = _pc(gp=10)
    spec.retainers = [Retainer(**BASE, wage_cp=20, share="none")]
    return spec


def test_ose_retainer_round_trips_byte_identical():          # Review Focus 1
    raw = {"id": "r1", "spec": MIN_SPEC, "loyalty": 7, "role": "", "wage_gp": 1, "share": "half",
           "days_paid": 2, "wages_paid_gp": 2, "shares_paid_cp": 0}
    r = Retainer.model_validate(raw)
    assert (r.wage_cp, r.wages_paid_cp) == (100, 200)
    dumped = r.model_dump(mode="json")
    assert list(dumped) == list(raw) and dumped["wage_gp"] == 1 and dumped["wages_paid_gp"] == 2
    assert Retainer.model_validate_json(r.model_dump_json()).model_dump(mode="json") == dumped


def test_silver_wage_dumps_copper():
    dumped = R(wage_cp=20).model_dump(mode="json")
    assert dumped["wage_cp"] == 20 and "wage_gp" not in dumped
    assert Retainer.model_validate(dumped).wage_cp == 20


def test_silver_wage_pays_in_silver(dw_employer):             # Review Focus 2
    bill = rp.pay_days(dw_employer, days=3)
    assert bill.total_gp == 0.6 and bill.rows[0].wage_gp == 0.2
    assert coins_of(dw_employer.retainers[0].spec) == {"sp": 6}
    assert total_value_cp(dw_employer) == 1000 - 60
    assert dw_employer.retainers[0].wages_paid_cp == 60


def test_terms_text():
    assert rp.terms_text(R(wage_cp=100, share="half")) == "1gp a day · half share"
    assert rp.terms_text(R(wage_cp=20, share="none")) == "0.2gp a day · no share"
    assert rp.terms_text(R(wage_cp=0, share="two_thirds")) == "no fee · two-thirds share"


def test_share_split_examples():
    # OSE PB p116 and DPB p135: 2,750gp, 5 PCs + a half share = 5.5 shares → 500gp a share
    ose_spec_half = _pc(retainers=[("r1", "Wat", {"share": "half"})])
    assert rp.share_split(ose_spec_half, 2750, 5).per_share_gp == 500
    # 1,300gp, party 4 + a third share → 300 a share; the retainer takes 100
    dw_spec_third = _pc(retainers=[("r1", "Wat", {"share": "third"})])
    assert rp.share_split(dw_spec_third, 1300, 4, unit=12).rows[0].gp == 100


def test_party_share_units():
    assert rp._shares("5.5", 2) == Fraction(11, 2)
    with pytest.raises(rp.RetainerPayError, match="halves"):
        rp._shares("5.25", 2)
    assert rp._shares("4.33", 12) == Fraction(13, 3)
    with pytest.raises(rp.RetainerPayError, match="thirds or quarters"):
        rp._shares("4.1", 12)


def test_share_unit_follows_the_offered_shares(data):
    from aose.paths import game_dir
    from aose.data.loader import GameData
    assert rp.share_unit(data) == 2
    assert rp.share_unit(GameData.load(game_dir("dolmenwood"))) == 12     # DPB p135: thirds and quarters


def test_set_terms_refuses_a_share_not_offered():
    spec = _pc(retainers=[("r1", "Wat", {})])
    with pytest.raises(rp.RetainerPayError) as e:
        rp.set_terms(spec, "r1", share="third")
    assert str(e.value) == "Choose a half share, a full share or no share."
    rp.set_terms(spec, "r1", wage_cp=20, share="third",
                 offered=("none", "quarter", "third", "half", "two_thirds", "full"))
    assert (spec.retainers[0].wage_cp, spec.retainers[0].share) == (20, "third")


def test_a_campaign_stand_in_keeps_a_silver_wage():
    """Plan audit 4a-2.5: the projection lists both spellings of the pay keys."""
    from aose.campaigns.projection import campaign_spec
    spec = _pc(retainers=[("r1", "Wat", {"wage_cp": 20, "wages_paid_cp": 60}),
                          ("r2", "Kel", {"wage_cp": 100})])
    wat, kel = campaign_spec(spec).retainers
    assert (wat.wage_cp, wat.wages_paid_cp, kel.wage_cp) == (20, 60, 100)


def test_terms_for_reads_a_pool_row():
    assert rp.terms_for(50, "third") == "0.5gp a day · third share"
    assert rp.terms_for(100_000_000, "none") == "1,000,000gp a day · no share"
