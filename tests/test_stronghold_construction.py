"""Stronghold construction (OSE Advanced p123-124): approval, Begin (price and
engineers), monthly advances (free delivery months, paid construction months),
completion, re-timing, waiving, abandoning and buying; the referee's actions."""
from pathlib import Path

import pytest

from aose.data.loader import GameData
from aose.engine import shop
from aose.engine import specialists as sp
from aose.engine import strongholds as sh
from aose.models import CharacterSpec, ClassEntry, CoinStack, RuleSet
from aose.models.storage import StorageLocation
from tests.test_campaign_awards import character, error_status, party  # noqa: F401

from aose.paths import game_dir

DATA_DIR = game_dir("ose")
STASHED = StorageLocation(kind="stashed")
P123 = (
    {"kind": "structure", "structure_id": "barbican", "count": 1},
    {"kind": "structure", "structure_id": "bastion", "count": 2},
    {"kind": "run", "structure_id": "wall_castle", "length_ft": 200, "height_ft": 20},
    {"kind": "delving", "sections": 200},
)


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def cleric(stashed=0, carried=0):
    coins = []
    if stashed:
        coins.append(CoinStack(denom="gp", count=stashed, location=STASHED))
    if carried:
        coins.append(CoinStack(denom="gp", count=carried))
    return CharacterSpec(name="Anselm", abilities={k: 12 for k in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
                         race_id="human", alignment="law", ruleset=RuleSet(), coins=coins,
                         classes=[ClassEntry(class_id="cleric", level=9, hp_rolls=[6] * 9)])


def plan(s, data, *lines, **settings):
    st = sh.new_plan(s, "Abbey")
    for line in lines:
        sh.add_line(s, st.instance_id, line, data)
    if settings:
        sh.update_settings(s, st.instance_id, **settings)
    return st.instance_id


def gp(s, kind):
    return shop.coins_at_cp(s, kind) // 100


def test_p123_end_to_end(data):
    s = cleric(stashed=140_000, carried=1_000)
    sid = plan(s, data, *P123, in_favour=True)
    sh.approve(s, sid, data, by="Referee", engineers_waived=False, delivery_months=2)
    assert sh.get(s, sid).approval.price_gp == 103_125
    sh.begin(s, sid, data, strict=True, hire_engineers=True)
    assert gp(s, "stashed") == 140_000 - 103_125 and gp(s, "carried") == 1_000
    assert sp.engineers_for(s, data, sid) == 3
    assert sp.monthly_bill(s, data).rows == []                 # paid by the project, not the payroll
    results = [sh.advance_month(s, sid, data) for _ in range(16)]
    assert [r.wages_gp for r in results] == [0, 0] + [2_250] * 14
    assert [r.phase for r in results[:3]] == ["delivery", "delivery", "construction"]
    assert results[-1].complete and results[-1].dismissed == 3 and not any(r.complete for r in results[:-1])
    st = sh.get(s, sid)
    assert st.status == "complete" and st.construction.wages_paid_gp == 31_500
    assert st.construction.days_done == 412 and st.construction.price_paid_gp == 103_125
    assert s.specialists == []
    assert gp(s, "stashed") + gp(s, "carried") == 141_000 - 103_125 - 31_500
    with pytest.raises(sh.StrongholdError):
        sh.advance_month(s, sid, data)


def test_begin_refusals_change_nothing(data):
    s = cleric(stashed=1_000)
    sid = plan(s, data, *P123)
    before = s.model_copy(deep=True)
    with pytest.raises(sh.StrongholdError, match="Not enough coin"):
        sh.begin(s, sid, data, strict=False, hire_engineers=True)
    assert s == before                                          # no engineers, no coins moved
    with pytest.raises(sh.StrongholdError, match="Hire 3 more engineers"):
        sh.begin(s, sid, data, strict=False, hire_engineers=False)
    with pytest.raises(sh.StrongholdError, match="referee approves"):
        sh.begin(s, sid, data, strict=True, hire_engineers=True)
    assert s == before


def test_waived_engineers_build_for_free(data):
    s = cleric(carried=4_000)
    sid = plan(s, data, {"kind": "structure", "structure_id": "civilian_stone"}, interior="none")
    sh.set_waiver(s, sid, True, data)
    sh.begin(s, sid, data, strict=False, hire_engineers=True, delivery_months=1)
    assert s.specialists == [] and gp(s, "carried") == 1_000
    results = [sh.advance_month(s, sid, data) for _ in range(2)]
    assert [r.wages_gp for r in results] == [0, 0] and results[-1].complete


def test_negotiated_wage_extra_engineers_and_dismissal_mid_build(data):
    s = cleric(carried=100_000)
    sid = plan(s, data, {"kind": "structure", "structure_id": "keep"}, interior="none")   # 75,000: 1 engineer
    eng = sp.hire(s, data, "engineer", project=sid, wage_gp=600)
    sh.begin(s, sid, data, strict=False, hire_engineers=True)
    assert sp.engineers_for(s, data, sid) == 1                 # hired beforehand: no more
    assert sh.advance_month(s, sid, data).wages_gp == 600
    sp.update(s, data, eng.instance_id, count=2)
    assert sh.advance_month(s, sid, data).wages_gp == 1_200    # extra engineers are paid too
    sp.dismiss(s, data, eng.instance_id)
    with pytest.raises(sh.StrongholdError, match="Hire 1 more engineer"):
        sh.advance_month(s, sid, data)
    sp.hire(s, data, "engineer", project=sid)
    assert sh.advance_month(s, sid, data).wages_gp == 750


def test_short_wages_change_nothing(data):
    s = cleric(carried=76_000)
    sid = plan(s, data, {"kind": "structure", "structure_id": "keep"}, interior="none")
    sh.begin(s, sid, data, strict=False, hire_engineers=True)
    assert sh.advance_month(s, sid, data).wages_gp == 750      # 250gp left
    before = s.model_copy(deep=True)
    with pytest.raises(sh.StrongholdError, match="Not enough coin"):
        sh.advance_month(s, sid, data)
    assert s == before


def test_delivery_retiming_and_waiver_mid_build(data):
    s = cleric(carried=100_000)
    sid = plan(s, data, {"kind": "structure", "structure_id": "keep"}, interior="none")
    sh.begin(s, sid, data, strict=False, hire_engineers=True, delivery_months=3)
    sh.advance_month(s, sid, data)
    with pytest.raises(sh.StrongholdError):
        sh.set_delivery(s, sid, 0)                             # a month has passed
    with pytest.raises(sh.StrongholdError, match="already takes 3 months"):
        sh.set_delivery(s, sid, 3)                             # no change: no receipt either
    stale = sh.position(sh.get(s, sid))
    sh.set_delivery(s, sid, 1)
    with pytest.raises(sh.StrongholdError):
        sh.advance_month(s, sid, data, expect=stale)           # the page showed a delivery month
    assert sh.advance_month(s, sid, data).phase == "construction"
    sh.set_waiver(s, sid, True, data)
    assert sh.get(s, sid).construction.engineers_required == 0
    assert s.specialists == []                                 # waived engineers go: no more wages
    paid = sh.get(s, sid).construction.wages_paid_gp
    assert sh.advance_month(s, sid, data).wages_gp == 0
    sh.set_waiver(s, sid, False, data)
    assert sh.get(s, sid).construction.engineers_required == 1
    with pytest.raises(sh.StrongholdError, match="Hire 1 more engineer"):
        sh.advance_month(s, sid, data)
    assert sh.get(s, sid).construction.wages_paid_gp == paid


def test_abandon_keeps_nothing_and_buy_completes_at_once(data):
    s = cleric(carried=100_000)
    sid = plan(s, data, {"kind": "structure", "structure_id": "keep"}, interior="none")
    sh.begin(s, sid, data, strict=False, hire_engineers=True)
    sh.advance_month(s, sid, data)
    with pytest.raises(sh.StrongholdError):
        sh.remove_stronghold(s, sid)
    sh.abandon(s, sid, data)
    st = sh.get(s, sid)
    assert st.status == "plan" and st.construction is None and s.specialists == []
    assert st.notes == "Abandoned after 1 month; 75,750gp paid."
    assert gp(s, "carried") == 100_000 - 75_750

    s = cleric(carried=1_000)
    sid = plan(s, data, {"kind": "other", "label": "The old mill", "cost_gp": 800})
    sh.update_settings(s, sid, interior="none")
    sh.buy(s, sid, data, strict=False)
    st = sh.get(s, sid)
    assert st.status == "complete" and st.construction.bought and st.construction.price_paid_gp == 800
    assert gp(s, "carried") == 200 and s.specialists == []


def test_strict_approval_locks_the_plan_until_withdrawn(data):
    s = cleric(carried=100)
    sid = plan(s, data, {"kind": "structure", "structure_id": "civilian_stone"}, interior="none")
    sh.approve(s, sid, data, by="Ref", engineers_waived=True, delivery_months=0)
    with pytest.raises(sh.StrongholdError):
        sh.add_line(s, sid, {"kind": "delving", "sections": 1}, data)
    with pytest.raises(sh.StrongholdError):
        sh.update_settings(s, sid, site="town")
    with pytest.raises(sh.StrongholdError):
        sh.set_waiver(s, sid, False, data)
    assert sh.update_settings(s, sid, notes="ok").notes == "ok"
    sh.withdraw_approval(s, sid)
    sh.add_line(s, sid, {"kind": "delving", "sections": 1}, data)


def test_an_approval_is_to_build_or_to_buy(data):
    s = cleric(carried=100_000)
    sid = plan(s, data, {"kind": "structure", "structure_id": "keep"}, interior="none")
    ahead = sp.hire(s, data, sp.engineer_type(data).id, project=sid)    # hired ahead of the build
    sh.approve(s, sid, data, by="Ref", engineers_waived=False, delivery_months=2)
    with pytest.raises(sh.StrongholdError, match="not buying it outright"):
        sh.buy(s, sid, data, strict=True)
    sh.withdraw_approval(s, sid)
    assert s.specialists == [ahead]                     # a plan may keep engineers hired ahead
    sh.approve(s, sid, data, by="Ref", engineers_waived=False, delivery_months=2, buy=True)
    assert sh.get(s, sid).approval.delivery_months == 0
    with pytest.raises(sh.StrongholdError, match="not building it"):
        sh.begin(s, sid, data, strict=True, hire_engineers=True)
    assert gp(s, "carried") == 100_000
    sh.buy(s, sid, data, strict=True)
    assert sh.get(s, sid).status == "complete" and gp(s, "carried") == 100_000 - 75_000


def test_spend_cp_still_pays_from_carried_only():
    s = cleric(stashed=50, carried=5)
    shop.spend_cp(s, 150)
    assert gp(s, "stashed") == 50 and shop.coins_at_cp(s, "carried") == 350
    with pytest.raises(shop.InsufficientFunds):
        shop.spend_cp(s, 400)
    assert shop.payment_preview(s, 5_200) == {"stashed": 5_000, "carried": 200}
    assert gp(s, "stashed") == 50


# ── Referee (Strict Mode campaign) ──────────────────────────────────────────

def _plan_for_alice(database, data):
    with database.transaction() as conn:
        row = conn.execute("SELECT spec FROM characters WHERE id='char-alice'").fetchone()
        spec = CharacterSpec.model_validate_json(row["spec"])
        sid = plan(spec, data, {"kind": "structure", "structure_id": "keep"}, interior="none")
        spec.coins.append(CoinStack(denom="gp", count=80_000, location=STASHED))
        conn.execute("UPDATE characters SET spec=? WHERE id='char-alice'", (spec.model_dump_json(),))
        return sid


def _owner_begins(database, data, sid):
    with database.transaction() as conn:
        row = conn.execute("SELECT spec FROM characters WHERE id='char-alice'").fetchone()
        spec = CharacterSpec.model_validate_json(row["spec"])
        sh.begin(spec, sid, data, strict=True, hire_engineers=True)
        conn.execute("UPDATE characters SET spec=?, revision=revision+1 WHERE id='char-alice'",
                     (spec.model_dump_json(),))


def test_referee_approves_advances_and_abandons_with_receipts(party, data):
    database, service = party
    sid = _plan_for_alice(database, data)
    _, rev = character(database)
    error_status(lambda: service.stronghold("camp", "alice", "pc-alice", sid, "approve", rev, "op-0",
                                            delivery_months=1), 403)
    receipt = service.stronghold("camp", "ref", "pc-alice", sid, "approve", rev, "op-1",
                                 waived=False, delivery_months=1)
    assert receipt["kind"] == "stronghold"
    detail = receipt["recipients"][0]["details"]["strongholds"][0]
    assert detail["before"]["status"] == "plan" and detail["after"]["status"] == "approved"
    error_status(lambda: service.stronghold("camp", "ref", "pc-alice", sid, "withdraw", rev, "op-2"), 409)
    spec, rev = character(database)
    assert spec.strongholds[0].approval.by == "Ref" and spec.strongholds[0].approval.delivery_months == 1

    _owner_begins(database, data, sid)
    _, rev = character(database)
    service.stronghold("camp", "ref", "pc-alice", sid, "advance", rev, "op-3")       # delivery
    spec, rev = character(database)
    assert spec.strongholds[0].construction.delivery_done == 1
    error_status(lambda: service.stronghold("camp", "ref", "pc-alice", sid, "delivery", rev, "op-4",
                                            delivery_months=0), 400)
    error_status(lambda: service.stronghold("camp", "ref", "pc-alice", sid, "delivery", rev, "op-4b",
                                            delivery_months=1), 400)    # unchanged: no receipt
    receipt = service.stronghold("camp", "ref", "pc-alice", sid, "advance", rev, "op-5")
    after = receipt["recipients"][0]["details"]["strongholds"][0]["after"]
    assert after["status"] == "building" and after["days_done"] == 30 and after["wages_paid_gp"] == 750
    from aose.campaigns.awards import operation_text
    import json
    with database.transaction() as conn:
        payload = json.loads(conn.execute("SELECT payload FROM operations WHERE id='op-5'").fetchone()[0])
    assert payload["wages_gp"] == 750
    text = operation_text("stronghold", payload, receipt["recipients"][0])
    assert text.endswith("day 30 of 150. 750gp in engineers' wages paid."), text
    _, rev = character(database)
    service.stronghold("camp", "ref", "pc-alice", sid, "abandon", rev, "op-6", reason="Ran out of coin")
    spec, _ = character(database)
    assert spec.strongholds[0].status == "plan" and spec.specialists == []
    assert "Abandoned after 2 months; 75,750gp paid." in spec.strongholds[0].notes
