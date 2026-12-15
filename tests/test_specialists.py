"""Hired specialists engine (PB p120-121; CC1 p25; CC2 p27) and the coin
helper that pays wages from Stashed, then Carried."""
from pathlib import Path

import pytest

from aose.data.loader import GameData
from aose.engine import shop
from aose.engine import specialists as sp
from aose.engine import strongholds
from aose.models import CharacterSpec, ClassEntry, CoinStack, RuleSet
from aose.models.storage import StorageLocation
from aose.sheet.specialists_view import specialists_block

from aose.paths import game_dir

DATA_DIR = game_dir("ose")
STASHED = StorageLocation(kind="stashed")


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def spec(gp=0, stashed=0, **rules):
    coins = [CoinStack(denom="gp", count=gp)] if gp else []
    if stashed:
        coins.append(CoinStack(denom="gp", count=stashed, location=STASHED))
    return CharacterSpec(name="Lord", abilities={"STR": 12, "INT": 12, "WIS": 12, "DEX": 12, "CON": 12, "CHA": 12},
                         race_id="human", alignment="law", ruleset=RuleSet(**rules), coins=coins,
                         classes=[ClassEntry(class_id="fighter", level=9, hp_rolls=[8] * 9)])


def gp_at(s, kind):
    return shop.coins_at_cp(s, kind) / 100


def test_every_type_has_a_wage_and_a_card(data):
    s = spec(energy_weapons=True, black_powder_firearms=True)
    for t in data.specialists.values():
        kw = {"speciality": "Horses"} if t.speciality and t.speciality.required else {}
        sp.hire(s, data, t.id, **kw)
    block = specialists_block(s, data)
    assert len(block.rows) == len(data.specialists) == 17
    wages = {r.specialist_id: r.wage_gp for r in block.rows}
    assert wages == {
        "alchemist": 1000, "animal_trainer": 500, "armourer": 100, "assistant_armourer": 15,
        "blacksmith": 25, "engineer": 750, "navigator": 150, "rower": 2, "sage": 2000,
        "sailor": 10, "ship_captain": 250, "spell_caster": None, "spy": 500,
        "gunsmith": 100, "assistant_gunsmith": 15,
        "energy_weapon_technician": 150, "energy_weapon_assistant_technician": 35,
    }
    assert all(r.text for r in block.rows)
    # The payroll leaves out the spy (per mission) and the spell caster (per service).
    assert block.bill.total_gp == 1000 + 500 + 100 + 15 + 25 + 750 + 150 + 2 + 2000 + 10 + 250 + 100 + 15 + 150 + 35


def test_counts_and_negotiated_wages(data):
    s = spec()
    sp.hire(s, data, "rower", count=20)
    sp.hire(s, data, "sage", wage_gp=1500)
    assert sp.monthly_bill(s, data).total_gp == 40 + 1500


def test_armourer_output_and_helper_caps(data):
    s = spec()
    boss = sp.hire(s, data, "armourer").instance_id
    out = sp.output(s, data, boss)
    assert (out.factor, out.products, out.troops) == (1, ["5 weapons", "3 shields", "1 suit of armour"], 50)
    assert out.next_tier == "Add 2 assistant armourers and 1 blacksmith for ×2"
    sp.hire(s, data, "assistant_armourer", count=2, works_under=boss)
    sp.hire(s, data, "blacksmith", works_under=boss)
    out = sp.output(s, data, boss)
    assert out.text == "10 weapons, 6 shields, or 2 suits of armour a month" and out.troops == 100
    sp.hire(s, data, "assistant_armourer", count=2, works_under=boss)
    assert sp.output(s, data, boss).factor == 2         # 4 assistants, still 1 blacksmith
    smith = sp.hire(s, data, "blacksmith", works_under=boss)
    out = sp.output(s, data, boss)
    assert out.factor == 4 and out.products[0] == "20 weapons" and out.troops == 200 and out.next_tier is None
    with pytest.raises(sp.SpecialistError):              # a 5th assistant
        sp.hire(s, data, "assistant_armourer", works_under=boss)
    with pytest.raises(sp.SpecialistError):              # nobody works under a sage
        sage = sp.hire(s, data, "sage").instance_id
        sp.update(s, data, smith.instance_id, works_under=sage)
    # Dismissing the boss leaves the helpers hired, under no one.
    sp.dismiss(s, data, boss)
    assert all(h.works_under is None for h in s.specialists)


def test_a_row_of_bosses_scales_output_and_helpers(data):
    s = spec()
    boss = sp.hire(s, data, "armourer", count=2).instance_id
    sp.hire(s, data, "assistant_armourer", count=4, works_under=boss)
    assert sp.output(s, data, boss).factor == 1          # needs 2 blacksmiths for 2 armourers
    sp.hire(s, data, "blacksmith", count=2, works_under=boss)
    out = sp.output(s, data, boss)
    assert out.factor == 2 and out.products[0] == "20 weapons" and out.troops == 200
    sp.hire(s, data, "assistant_armourer", count=2, works_under=boss)     # 6: over one's cap of 4
    with pytest.raises(sp.SpecialistError):
        sp.dismiss(s, data, boss, 1)
    with pytest.raises(sp.SpecialistError):
        sp.update(s, data, boss, count=1)


def test_gunsmith_takes_core_blacksmiths(data):
    s = spec(black_powder_firearms=True)
    boss = sp.hire(s, data, "gunsmith").instance_id
    assert sp.output(s, data, boss).products == ["5 matchlock firearms", "1 wheellock firearm", "2 flintlock firearms"]
    sp.hire(s, data, "assistant_gunsmith", count=2, works_under=boss)
    sp.hire(s, data, "blacksmith", works_under=boss)
    assert sp.output(s, data, boss).products[0] == "10 matchlock firearms"
    sp.hire(s, data, "assistant_gunsmith", count=2, works_under=boss)
    sp.hire(s, data, "blacksmith", works_under=boss)
    out = sp.output(s, data, boss)
    assert out.products[0] == "20 matchlock firearms" and out.troops == 200
    with pytest.raises(sp.SpecialistError):
        sp.hire(s, data, "assistant_armourer", works_under=boss)


def test_technician_needs_no_blacksmith_and_a_laser_gun_takes_two_months(data):
    s = spec(energy_weapons=True)
    boss = sp.hire(s, data, "energy_weapon_technician").instance_id
    assert sp.output(s, data, boss).products[-1] == "½ a laser gun"
    sp.hire(s, data, "energy_weapon_assistant_technician", count=2, works_under=boss)
    assert sp.output(s, data, boss).products[-1] == "1 laser gun"
    sp.hire(s, data, "energy_weapon_assistant_technician", count=2, works_under=boss)
    out = sp.output(s, data, boss)
    assert out.products[-1] == "2 laser guns" and out.products[0] == "16 ion blades" and out.troops == 200
    with pytest.raises(sp.SpecialistError):
        sp.hire(s, data, "energy_weapon_assistant_technician", works_under=boss)
    with pytest.raises(sp.SpecialistError):
        sp.hire(s, data, "blacksmith", works_under=boss)


def test_speciality_required_for_the_animal_trainer(data):
    s = spec()
    with pytest.raises(sp.SpecialistError):
        sp.hire(s, data, "animal_trainer")
    assert sp.hire(s, data, "animal_trainer", speciality="Hawks").speciality == "Hawks"
    assert sp.hire(s, data, "engineer").speciality == ""          # optional


def test_pay_month_from_stash_then_carried_skips_project_hires(data):
    s = spec(gp=100, stashed=50)
    sp.hire(s, data, "armourer")
    sp.hire(s, data, "blacksmith")
    keep = strongholds.new_plan(s, "Keep").instance_id
    sp.hire(s, data, "engineer", project=keep)
    with pytest.raises(sp.SpecialistError):              # only engineers build
        sp.hire(s, data, "sage", project=keep)
    bill = sp.pay_month(s, data)
    assert bill.total_gp == 125
    assert gp_at(s, "stashed") == 0 and gp_at(s, "carried") == 25
    assert [h.months_paid for h in s.specialists] == [1, 1, 0]
    before = [c.model_copy() for c in s.coins]
    with pytest.raises(sp.SpecialistError):                       # 125 owed, 25 on hand
        sp.pay_month(s, data)
    assert s.coins == before and s.specialists[0].months_paid == 1
    assert sp.engineers_for(s, data, keep) == 1


def test_pay_a_service_and_a_mission(data):
    s = spec(gp=700)
    caster = sp.hire(s, data, "spell_caster").instance_id
    sp.pay_service(s, data, caster, 250, "Cure disease")
    spy = sp.hire(s, data, "spy").instance_id
    sp.pay_service(s, data, spy, 450, "")
    assert gp_at(s, "carried") == 0
    assert sp.get(s, caster).paid_gp == 250 and "Cure disease" in sp.get(s, caster).notes
    with pytest.raises(sp.SpecialistError):
        sp.pay_service(s, data, spy, 1)
    with pytest.raises(sp.SpecialistError):
        sp.pay_month(s, data)                                     # no monthly wages


def test_spend_across_locations_is_exact_and_atomic():
    s = spec(gp=10, stashed=5)
    s.coins.append(CoinStack(denom="sp", count=5, location=STASHED))
    assert shop.spend_cp_across(s, 300) == {"stashed": 300}       # stash covers it: change stays there
    assert gp_at(s, "stashed") == 2.5 and gp_at(s, "carried") == 10
    assert shop.spend_cp_across(s, 500) == {"stashed": 250, "carried": 250}
    assert gp_at(s, "stashed") == 0 and gp_at(s, "carried") == 7.5
    with pytest.raises(shop.InsufficientFunds, match="need 8 gp; only 7.5 gp on hand"):
        shop.spend_cp_across(s, 800)
    assert gp_at(s, "carried") == 7.5
