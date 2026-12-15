"""Dolmenwood XP awards (4c Task 3).

* Foe XP is typed by the referee per foe (Ruling A87: the DPB defers its
  table to the Campaign Book), so a line is ``{name, xp, count}``.
* No XP for magic items (the profile offers no such rule).
* Townsfolk retainers "do not gain XP, so are not counted as party members for
  the purposes of XP division" (DPB p25; p135).
* Coins are the game's own denominations (no electrum)."""
import json
import random
import re
import uuid

import pytest

from aose.campaigns.repository import read_snapshot
from aose.campaigns.service import CampaignError, CampaignService
from aose.campaigns import treasure_xp
from aose.characters.database import HostedCharacters
from aose.characters.storage import new_character_id, save_character
from aose.data.games import Games
from aose.engine import retainers as retainers_engine
from aose.engine import xp_awards
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT
from tests.conftest import create_campaign_as, request_join_as
from tests.test_campaign_dolmenwood import SPA, both  # noqa: F401  (fixture)
from tests.test_campaign_routes import complete_created_character

TENS = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10}


def _csrf(client, url="/campaigns"):
    return re.search(r'name="csrf" value="([^"]+)"', client.get(url).text).group(1)


def _pc(name):
    return CharacterSpec(
        name=name, abilities=dict(TENS), race_id="breggle", alignment="neutral",   # no +10% (a human's)
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        ruleset=RuleSet(game="dolmenwood"))


class Wood:
    def __init__(self, app, clients, cid, aids):
        self.app, self.cid, self.aids = app, cid, aids
        self.bob, self.eve = clients["bob"], clients["eve"]
        self.data = app.state.games.get("dolmenwood")
        self.service = CampaignService(app.state.database, app.state.games)

    def spec(self, aid):
        with self.app.state.database.connect() as conn:
            row = conn.execute("SELECT c.spec FROM assignments a JOIN characters c "
                               "ON c.id=a.character_id WHERE a.id=?", (aid,)).fetchone()
        return CharacterSpec.model_validate_json(row["spec"])

    def hire(self, aid, retainer):
        with self.app.state.database.transaction() as conn:
            row = conn.execute("SELECT c.id,c.spec FROM assignments a JOIN characters c "
                               "ON c.id=a.character_id WHERE a.id=?", (aid,)).fetchone()
            spec = CharacterSpec.model_validate_json(row["spec"])
            spec.retainers.append(retainer)
            conn.execute("UPDATE characters SET spec=?,revision=revision+1 WHERE id=?",
                         (spec.model_dump_json(), row["id"]))
        return retainer.id

    def adventurer(self, aid, name):
        ret = retainers_engine.generate_retainer(
            name=name, class_ids=["fighter"], level=1, race_id="breggle", alignment="neutral",
            hiring_spec=self.spec(aid), data=self.data, rng=random.Random(3))
        ret.spec.abilities = dict(TENS)          # no prime XP modifier
        ret.id = uuid.uuid4().hex
        return self.hire(aid, ret)

    def townsfolk(self, aid, name):
        ret = retainers_engine.generate_monster_retainer(
            name=name, monster_id="townsfolk", alignment="neutral",
            hiring_spec=self.spec(aid), data=self.data, rng=random.Random(4))
        ret.id = uuid.uuid4().hex
        return self.hire(aid, ret)

    def roster(self):
        with read_snapshot(self.app.state.database) as conn:
            return treasure_xp.roster(conn, self.cid, self.data)

    def confirm(self, location):
        cid, _, op = location.removeprefix("/campaigns/").split("/")
        r = self.bob.post(f"/campaigns/{cid}/awards/{op}/confirm", data={"csrf": _csrf(self.bob)})
        assert r.status_code == 303, r.text


def _wood(both, pcs=1):  # noqa: F811
    app, clients = both
    service = CampaignService(app.state.database, app.state.games)
    cid = create_campaign_as(service, "uid-bob", "The Wood", "Bob", game="dolmenwood")["id"]
    token = service.invite(cid, "uid-bob")["token"]
    service.review_join(cid, "uid-bob", request_join_as(service, token, "uid-eve", "Eve")["id"], True)
    owner = HostedCharacters(app.state.database, "uid-eve", games=app.state.games)
    aids = []
    for n in range(pcs):
        character_id = new_character_id()
        save_character(character_id, _pc(f"PC {n + 1}"), owner)
        complete_created_character(app, cid, "uid-eve", character_id)
        with app.state.database.connect() as conn:
            aids.append(conn.execute("SELECT id FROM assignments WHERE character_id=?",
                                     (character_id,)).fetchone()["id"])
    return Wood(app, clients, cid, aids)


@pytest.fixture
def dw_campaign(both):  # noqa: F811
    return _wood(both)


def test_dolmenwood_award_division_matches_dpb_p25(both):  # noqa: F811
    """DPB p25's example: 4 PCs, 3 adventurer retainers and 2 townsfolk share
    7,000 XP: divided by 7, the PCs gain 1,000 each, the retainers 500."""
    w = _wood(both, pcs=4)
    adventurers = [w.adventurer(w.aids[i], f"Hireling {i}") for i in range(3)]
    w.townsfolk(w.aids[0], "Hob")
    w.townsfolk(w.aids[3], "Nell")
    roster = w.roster()
    assert sum(1 for r in roster if r["earns_xp"]) == 7
    assert [r["name"] for r in roster if not r["earns_xp"]] == ["Hob", "Nell"]
    page = w.bob.get(f"/campaigns/{w.cid}/xp/monsters", headers=SPA).json()["data"]
    assert page["monster_table"] is False and page["magic_item_xp_offered"] is False
    keys = [r["key"] for r in roster if r["earns_xp"]]
    response = w.bob.post(f"/campaigns/{w.cid}/xp/monsters", data={"timing": "immediate",
        "csrf": _csrf(w.bob), "participant": keys, "session_label": "Session 1",
        "monsters": json.dumps([{"name": "Bog troll", "xp": 1750, "count": 4}])})
    assert response.status_code == 303, response.text
    preview = w.bob.get(response.headers["location"], headers=SPA).json()["data"]["preview"]
    assert preview["source"]["total"] == 7000 and preview["source"]["each"] == 1000
    assert preview["source"]["monsters"][0] == {"name": "Bog troll", "count": 4, "each": 1750,
                                                "xp": 7000, "hd": "", "peril": False, "row": ""}
    assert "Bog troll" in preview["reason"] and "1,750 XP each" in preview["reason"]
    w.confirm(response.headers["location"])
    specs = [w.spec(aid) for aid in w.aids]
    assert [s.classes[0].xp for s in specs] == [1000] * 4
    gains = {r.id: r.spec.classes[0].xp for s in specs for r in s.retainers if r.spec.classes}
    assert [gains[rid] for rid in adventurers] == [500] * 3
    townsfolk = [r for s in specs for r in s.retainers if r.spec.monster]
    assert [r.spec.monster.xp for r in townsfolk] == [0, 0]


def test_typed_foe_xp():
    result = xp_awards.encounter_xp([{"name": "Bog troll", "xp": 300, "count": 2}], table=False)
    assert result["total"] == 600
    assert result["monsters"] == [{"name": "Bog troll", "count": 2, "each": 300, "xp": 600,
                                   "hd": "", "peril": False, "row": ""}]
    assert xp_awards.encounter_xp([{"name": "Wisp", "xp": 0}], 50, table=False)["total"] == 0
    for bad in ({"name": "Troll"}, {"xp": -1}, {"xp": "300"}, {"xp": True}, {"xp": 1.5}):
        with pytest.raises(xp_awards.XpError, match="Give each foe's XP."):
            xp_awards.encounter_xp([bad], table=False)


def test_typed_foe_xp_names_its_range():
    """Phase 4c review M9: too much XP says what is allowed, and which foe."""
    ok = [{"name": "Wisp", "xp": 10}]
    assert xp_awards.encounter_xp([{"xp": xp_awards.MAX_TYPED_XP}], table=False)["total"] == 10_000_000
    with pytest.raises(xp_awards.XpError,
                       match=r"a whole number from 0 to 10,000,000 \(foe 2\)"):
        xp_awards.encounter_xp(ok + [{"name": "Dragon", "xp": 20_000_000}], table=False)


def test_ose_monster_xp_unchanged():
    assert xp_awards.encounter_xp([{"name": "Orc", "hd": "1", "count": 3}])["total"] == 30
    ose = Games.load(DATA_ROOT).get("ose")
    assert ose.game.xp_awards.monster_table is True and ose.game.xp_awards.magic_item_xp is True
    result = xp_awards.encounter_xp([{"name": "Scorpion", "hd": "4*", "count": 2}], 50)
    assert (result["subtotal"], result["total"], result["monsters"][0]["row"]) == (250, 125, "4")


def test_dolmenwood_has_no_magic_item_xp(dw_campaign):
    w = dw_campaign
    with pytest.raises(CampaignError) as e:
        create_campaign_as(w.service, "uid-bob", "Magic", "Bob", game="dolmenwood", magic_item_xp=True)
    assert e.value.status_code == 400
    with pytest.raises(CampaignError) as e:
        w.service.set_magic_item_xp(w.cid, "uid-bob", True)
    assert e.value.status_code == 400
    assert w.service.set_magic_item_xp(w.cid, "uid-bob", False)["magic_item_xp"] is False
    page = w.bob.get(f"/campaigns/{w.cid}/xp/treasure/new", headers=SPA).json()["data"]
    assert page["magic_types"] == [] and page["magic_item_xp_offered"] is False
    rules = w.bob.get(f"/campaigns/{w.cid}/rules", headers=SPA).json()["data"]
    assert rules["magic_item_xp_offered"] is False
    assert 'name="magic_item_xp"' not in w.bob.get(f"/campaigns/{w.cid}/rules").text
    index = w.bob.get("/campaigns?game=dolmenwood", headers=SPA).json()["data"]
    assert index["magic_item_xp_offered"] is False
    assert 'name="magic_item_xp"' not in w.bob.get("/campaigns?game=dolmenwood").text
    assert 'name="magic_item_xp"' in w.bob.get("/campaigns?game=ose").text


def test_townsfolk_xp_share_refused(dw_campaign):
    w = dw_campaign
    aid = w.aids[0]
    rid = w.townsfolk(aid, "Hob")
    key = f"r:{aid}:{rid}"
    response = w.bob.post(f"/campaigns/{w.cid}/xp/monsters", data={"timing": "immediate",
        "csrf": _csrf(w.bob), "participant": [f"a:{aid}", key],
        "monsters": json.dumps([{"name": "Bog troll", "xp": 300}])})
    assert response.status_code == 400 and "Townsfolk retainers gain no XP." in response.text
    awards = treasure_xp.AwardsService(w.app.state.database, w.data)
    with pytest.raises(CampaignError) as e:      # a share posted straight to the service
        awards.preview(w.cid, "uid-bob", [{"assignment_id": aid, "retainer_xp": {rid: 100}}])
    assert e.value.status_code == 400 and "Townsfolk retainers gain no XP." in e.value.message
    page = w.bob.get(f"/campaigns/{w.cid}/xp/monsters", headers=SPA).json()["data"]
    assert {p["key"]: p["earns_xp"] for p in page["participants"]}[key] is False
    html = w.bob.get(f"/campaigns/{w.cid}/xp/monsters").text
    assert f'value="{key}"' not in html and f'value="a:{aid}"' in html
    assert "Foe 1 XP each" in html and "Hit Dice" not in html.split("Monsters defeated")[1].split("<script")[0]


def test_retainer_coins_use_the_games_denominations(dw_campaign):
    w = dw_campaign
    aid = w.aids[0]
    rid = w.adventurer(aid, "Hireling")
    awards = treasure_xp.AwardsService(w.app.state.database, w.data)
    for allocation in ({"assignment_id": aid, "retainer_coins": {rid: {"ep": 10}}},
                       {"assignment_id": aid, "coins": {"ep": 10}}):
        with pytest.raises(CampaignError) as e:
            awards.preview(w.cid, "uid-bob", [allocation])
        assert e.value.status_code == 400 and "coin denominations" in e.value.message
    with pytest.raises(CampaignError) as e:
        awards.preview(w.cid, "uid-bob", [], stash={"coins": {"ep": 10}})
    assert e.value.status_code == 400
    from aose.campaigns.packages import validate_package_fields
    with pytest.raises(CampaignError) as e:
        validate_package_fields("Hoard", "", 0, {"ep": 5}, [], w.data, RuleSet(game="dolmenwood"))
    assert e.value.status_code == 400
    with pytest.raises(CampaignError) as e:
        treasure_xp.XpService(w.app.state.database, w.data).create(
            w.cid, "uid-bob", name="Hoard", participants=[f"a:{aid}"],
            entries=[{"kind": "coins", "coins": {"ep": 5}}])
    assert e.value.status_code == 400
    # the game's own coins are fine
    preview = awards.preview(w.cid, "uid-bob", [{"assignment_id": aid, "coins": {"gp": 3},
                                                 "retainer_coins": {rid: {"sp": 4}}}])
    assert preview["id"]
