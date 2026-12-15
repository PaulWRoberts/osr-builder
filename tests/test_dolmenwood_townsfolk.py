"""Dolmenwood townsfolk retainers (DPB p134-135; two games, Phase 4a Task 4):
"Everyday folk (without a Class)", printed stats ("Level 1 AC 10 HP 1d4 (2)
Saves D12 R13 H14 B15 S16 Att Weapon (-1) Speed 40 Morale 6 XP 10"), no
starting equipment, no XP, and promoted to a Class by the referee."""
import random
import shutil

import pytest
import yaml
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.games import Games, pinned_spec
from aose.data.loader import GameData
from aose.engine import alignment
from aose.engine import retainer_pay as rp
from aose.engine import retainers as retainers_engine
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT, PROJECT_ROOT
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR, FIXTURE_PACK

SPA = {"X-AOSE-SPA": "1"}
ABILITIES = {"STR": 13, "INT": 10, "WIS": 10, "DEX": 13, "CON": 10, "CHA": 10}
TOWNSFOLK = PROJECT_ROOT / "data" / "dolmenwood" / "monsters" / "townsfolk.yaml"


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


@pytest.fixture
def client_dw(tmp_path, games):
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.characters_dir = tmp_path / "characters"
    return c


def _pc(dw):
    spec = CharacterSpec(
        name="Wren", abilities=dict(ABILITIES), race_id="human", alignment="neutral",
        classes=[ClassEntry(class_id="fighter", level=3, hp_rolls=[8, 5, 5])],
        ruleset=RuleSet(game="dolmenwood"))
    return pinned_spec(spec, dw)


def hire_townsfolk(dw, pc=None, seed=1):
    pc = pc or _pc(dw)
    ret = retainers_engine.generate_monster_retainer(
        name="Hob", monster_id="townsfolk", alignment="neutral", hiring_spec=pc, data=dw,
        rng=random.Random(seed))
    # fixed abilities, so a test reads the same whatever the 3d6 rolled
    ret.spec.abilities = {**ret.spec.abilities, "DEX": 10, "CON": 10}
    return ret


@pytest.mark.parametrize("dex", [3, 5, 10, 16, 18])
def test_townsfolk_ac_is_the_printed_ac_whatever_its_dex(dw, dex):
    """DPB p134 prints AC 10 for townsfolk: its rolled DEX never moves it
    (4a review M2), unarmoured or in armour."""
    ret = hire_townsfolk(dw)
    ret.spec.abilities = {**ret.spec.abilities, "DEX": dex}
    s = build_sheet(ret.spec, dw)
    assert (s.ac_ascending, s.unarmored_ac_ascending) == (10, 10)
    assert "Dexterity" not in [line.source for line in s.ac_lines]


def test_townsfolk_stat_block(dw):
    s = build_sheet(hire_townsfolk(dw).spec, dw)
    assert (s.ac_ascending, s.attack_bonus) == (10, -1)
    assert {r.name: r.modified for r in s.saves} == {
        "death": 12, "wands": 13, "paralysis": 14, "breath": 15, "spells": 16}
    assert 1 <= s.max_hp <= 4
    townsfolk = dw.monsters["townsfolk"]
    assert (townsfolk.morale, townsfolk.xp, townsfolk.race_id) == (6, 10, "human")


def test_townsfolk_have_no_kit(dw):
    for seed in range(5):
        spec = hire_townsfolk(dw, seed=seed).spec
        assert spec.items == [] and spec.coins == []


def test_townsfolk_take_the_daily_rate(dw):
    r = hire_townsfolk(dw)
    assert (r.wage_cp, r.share) == (100, "none") and rp.offer_of(r, dw) == "standard"


def test_townsfolk_gain_no_xp(dw, client_dw):
    r = hire_townsfolk(dw)
    with pytest.raises(ValueError, match="Townsfolk retainers gain no XP."):
        retainers_engine.grant_retainer_xp(r, dw, 100)
    pc = _pc(dw)
    pc.retainers = [r]
    save_character("pc", pc, client_dw.characters_dir)
    refused = client_dw.post(f"/character/pc/retainer/{r.id}/xp", data={"amount": "100"})
    assert refused.status_code == 400 and "gain no XP" in refused.text
    card = client_dw.get("/character/pc", headers=SPA).json()["data"]["sheet"]["companions"]["retainers"][0]
    assert card["earns_xp"] is False and card["monster"] is True
    assert card["terms_text"] == "1gp a day · no share"


def test_referee_may_promote_townsfolk(dw):
    pc = _pc(dw)
    r = hire_townsfolk(dw, pc)
    options = retainers_engine.promotion_class_ids(r, pc, dw)
    assert "fighter" in options and options <= set(dw.classes)
    assert all(dw.classes[c].race_locked is None for c in options)
    retainers_engine.promote_to_class(r, "fighter", dw, rng=random.Random(2))
    entry = r.spec.classes[0]
    assert (entry.class_id, entry.level, entry.xp, r.spec.monster) == ("fighter", 1, 0, None)
    # the same Standard offer, now an adventurer's: a half share, no fee (audit 4a-3.4)
    assert (r.wage_cp, r.share) == (0, "half")


def test_the_promote_route_and_a_lavish_townsfolk(client_dw, dw):
    pc = _pc(dw)
    r = hire_townsfolk(dw, pc)
    pc.retainers = [r]
    save_character("pc", pc, client_dw.characters_dir)
    assert client_dw.post(f"/character/pc/retainer/{r.id}/terms", data={"offer": "lavish"}).status_code == 303
    card = client_dw.get("/character/pc", headers=SPA).json()["data"]["sheet"]["companions"]["retainers"][0]
    assert card["terms_text"] == "10gp a day · no share" and card["offer"] == "lavish"
    assert "Fighter" in [o["name"] for o in card["promote_options"]]
    assert client_dw.post(f"/character/pc/retainer/{r.id}/promote", data={"class_id": "fighter"}).status_code == 303
    hob = load_character("pc", client_dw.characters_dir).retainers[0]
    assert (hob.spec.classes[0].class_id, hob.wage_cp, hob.share) == ("fighter", 0, "full")


def _villager(pack):
    return pack / "monsters" / "fx_villager.yaml"


def test_loader_requires_monster_saves(tmp_path):
    pack = tmp_path / "pack"
    shutil.copytree(FIXTURE_PACK, pack)
    assert GameData.load(pack).monsters["fx_villager"].saves["death"] == 12
    raw = yaml.safe_load(_villager(pack).read_text(encoding="utf-8"))
    no_saves = {k: v for k, v in raw.items() if k != "saves"}
    _villager(pack).write_text(yaml.safe_dump(no_saves), encoding="utf-8")
    with pytest.raises(ValueError, match="fx_villager.*saves"):
        GameData.load(pack)
    no_attack = {k: v for k, v in raw.items() if k != "attack_bonus"}
    _villager(pack).write_text(yaml.safe_dump(no_attack), encoding="utf-8")
    with pytest.raises(ValueError, match="fx_villager.*attack_bonus"):
        GameData.load(pack)


def test_validate_import_knows_monsters():
    from tools.validate_import import validate_file
    assert validate_file(TOWNSFOLK, "monster") == []


def test_monster_hire_alignment_comes_from_the_engine(client_dw, dw):
    save_character("pc", _pc(dw), client_dw.characters_dir)
    for _ in range(3):
        assert client_dw.post("/character/pc/retainer/add", data={
            "class_id": "townsfolk", "alignment": "random"}).status_code == 303
    hired = load_character("pc", client_dw.characters_dir).retainers
    assert all(r.spec.alignment in alignment.ALL for r in hired)
    assert all((r.wage_cp, r.share, r.spec.items) == (100, "none", []) for r in hired)
    assert alignment.ORDER == ("law", "neutral", "chaos") and set(alignment.ORDER) == alignment.ALL


# --- A97: under Strict Mode only the referee promotes a townsfolk -------------

def test_under_strict_the_owner_cannot_promote_a_townsfolk(client_dw, dw, monkeypatch):
    """4a review I1: the owner's promote route refuses under Strict, the card
    offers no Promote form, and the pay stays the referee's."""
    from tests.conftest import set_strict
    set_strict(monkeypatch)
    pc = _pc(dw)
    r = hire_townsfolk(dw, pc)
    pc.retainers = [r]
    save_character("pc", pc, client_dw.characters_dir)
    card = client_dw.get("/character/pc", headers=SPA).json()["data"]["sheet"]["companions"]["retainers"][0]
    assert card["promote_options"] == []
    bad = client_dw.post(f"/character/pc/retainer/{r.id}/promote", data={"class_id": "fighter"})
    assert bad.status_code == 400 and "Strict Mode: the referee promotes" in bad.text
    hob = load_character("pc", client_dw.characters_dir).retainers[0]
    assert hob.spec.monster.monster_id == "townsfolk" and (hob.wage_cp, hob.share) == (100, "none")


def test_strict_leaves_the_ose_normal_humans_class_to_the_owner():
    """OSE's normal human takes a class on XP by rule (PB p116), not by the
    referee's call: Strict Mode keeps its owner's Promote."""
    from aose.models.character import MonsterEntry, Retainer
    ose = Games.load(DATA_ROOT).get("ose")
    pc = CharacterSpec(name="Ann", abilities=dict(ABILITIES), race_id="human", alignment="neutral",
                       classes=[ClassEntry(class_id="fighter", level=3, hp_rolls=[8, 5, 5])])
    nh = CharacterSpec(name="Linkboy", abilities={**ABILITIES, "STR": 13}, race_id="human",
                       alignment="neutral", monster=MonsterEntry(monster_id="normal_human", hp_roll=2))
    pc.retainers = [Retainer(id="r1", spec=nh, loyalty=7)]
    assert not retainers_engine.referee_promotes(pc.retainers[0], ose)
    card = build_sheet(pc, ose, strict=True).companions.retainers[0]
    assert "fighter" in [o["id"] for o in card.promote_options]


def _wood_campaign(tmp_path, dw, retainer):
    from aose.campaigns.awards import AwardsService
    from aose.campaigns.service import CampaignService
    from aose.characters.database import Database
    database = Database(tmp_path / "campaign.sqlite3")
    CampaignService(database)
    pc = _pc(dw)
    pc.retainers = [retainer]
    with database.transaction() as conn:
        conn.execute("INSERT INTO campaigns(id,name,referee_uid,status,revision,ruleset) "
                     "VALUES ('camp','The Wood','ref','active',1,?)",
                     (RuleSet(game="dolmenwood").model_dump_json(),))
        for uid in ("ref", "eve"):
            conn.execute("INSERT INTO members(id,campaign_id,uid,display_name) VALUES (?,?,?,?)",
                         ("member-" + uid, "camp", uid, uid.title()))
        conn.execute("INSERT INTO characters(id,owner_uid,spec,revision) VALUES ('char-eve','eve',?,1)",
                     (pc.model_dump_json(),))
        conn.execute("INSERT INTO assignments(id,campaign_id,character_id,peer_shared) "
                     "VALUES ('pc-eve','camp','char-eve',1)")
    return database, AwardsService(database, dw)


def _stored(database):
    with database.connect() as conn:
        return CharacterSpec.model_validate_json(
            conn.execute("SELECT spec FROM characters WHERE id='char-eve'").fetchone()["spec"])


def test_the_referee_promotes_a_townsfolk_and_sets_its_terms(tmp_path, dw):
    """A97: the referee's promote action, beside the terms control, makes the
    townsfolk a Level 1 adventurer and sets its new terms, with a receipt."""
    from aose.campaigns.awards import operation_text
    from aose.campaigns.service import CampaignError
    hob = hire_townsfolk(dw)
    database, service = _wood_campaign(tmp_path, dw, hob)
    with pytest.raises(CampaignError) as e:
        service.retainer_promote("camp", "eve", "pc-eve", hob.id, 1, "op-0", class_id="fighter",
                                 offer="decent")
    assert e.value.status == 403
    with pytest.raises(CampaignError) as e:
        service.retainer_promote("camp", "ref", "pc-eve", hob.id, 1, "op-1", class_id="no_such_class",
                                 offer="decent")
    assert e.value.status == 400
    with pytest.raises(CampaignError) as e:
        service.retainer_promote("camp", "ref", "pc-eve", hob.id, 1, "op-2", class_id="fighter",
                                 offer="princely")
    assert e.value.status == 400 and str(e.value) == "Choose an offer."
    receipt = service.retainer_promote("camp", "ref", "pc-eve", hob.id, 1, "op-3",
                                       class_id="fighter", offer="decent", reason="a year's service")
    [r] = _stored(database).retainers
    assert r.spec.monster is None and [(e.class_id, e.level) for e in r.spec.classes] == [("fighter", 1)]
    assert (r.wage_cp, r.share) == (0, "two_thirds")
    [change] = receipt["recipients"][0]["details"]["retainer_terms"]
    assert change["before"] == {"wage_gp": 1, "share": "none"}
    assert change["after"] == {"wage_gp": 0, "share": "two_thirds"}
    payload = {"retainer": "Hob", "class": "Fighter", "wage_gp": 0, "share": "two_thirds"}
    assert operation_text("retainer_promote", payload, receipt["recipients"][0]).endswith(
        "promoted Wren's retainer Hob to a Fighter: no fee and a two-thirds share of treasure.")
    # an adventurer is not promoted again
    with pytest.raises(CampaignError) as e:
        service.retainer_promote("camp", "ref", "pc-eve", hob.id, 2, "op-4", class_id="fighter",
                                 offer="decent")
    assert e.value.status == 400
