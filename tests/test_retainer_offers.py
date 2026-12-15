"""Dolmenwood's wage offers (DPB p135, Typical Wages): Mean, Poor, Standard,
Decent and Lavish. "Townsfolk expect a daily rate of pay, while adventurers ask
for a share": a classless retainer takes the offer's daily rate and no share, a
classed one its share and no fee. Hires start on Standard; under Strict Mode
only Standard may be chosen (the OSE precedent: Strict allows only the default
terms). OSE keeps its free fee and share fields (two games, Phase 4a Task 3)."""
import shutil

import pytest
import yaml
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.games import Games, pinned_spec
from aose.data.loader import GameData
from aose.engine import retainer_pay as rp
from aose.engine import retainers as retainers_engine
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.models.character import MonsterEntry
from aose.paths import DATA_ROOT
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR, FIXTURE_PACK

SPA = {"X-AOSE-SPA": "1"}
ABILITIES = {"STR": 13, "INT": 10, "WIS": 10, "DEX": 13, "CON": 10, "CHA": 10}


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


@pytest.fixture(scope="module")
def ose(games):
    return games.get("ose")


@pytest.fixture
def client_dw(tmp_path, games):
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.characters_dir = tmp_path / "characters"
    return c


def _pc(data, game="dolmenwood"):
    spec = CharacterSpec(
        name="Wren", abilities=dict(ABILITIES), race_id="human", alignment="neutral",
        classes=[ClassEntry(class_id="fighter", level=3, hp_rolls=[8, 5, 5])],
        ruleset=RuleSet(game=game))
    return pinned_spec(spec, data)


def _townsfolk_spec():
    """A classless NPC: a monster stat block (DPB p134's townsfolk)."""
    return CharacterSpec(name="Hob", abilities=dict(ABILITIES), race_id="human", alignment="neutral",
                         monster=MonsterEntry(monster_id="townsfolk", hp_roll=2))


def _fighter(data, pc):
    return retainers_engine.generate_retainer(
        name="Tib", class_ids=["fighter"], level=1, race_id="human", alignment="neutral",
        hiring_spec=pc, data=data)


def test_the_dolmenwood_offers_load(dw):
    terms = dw.game.retainer_terms
    assert terms.default_offer == "standard" and terms.page == "DPB p135"
    assert [(o.id, o.reaction, o.wage_cp, o.share) for o in terms.offers] == [
        ("mean", -2, 20, "quarter"), ("poor", -1, 50, "third"), ("standard", 0, 100, "half"),
        ("decent", 1, 500, "two_thirds"), ("lavish", 2, 1000, "full")]
    assert rp.share_unit(dw) == 12


def test_dw_hire_defaults_by_kind(dw):
    pc = _pc(dw)
    tib = _fighter(dw, pc)
    assert (tib.wage_cp, tib.share) == (0, "half")
    hob = retainers_engine.hire(_townsfolk_spec(), pc, dw)
    assert (hob.wage_cp, hob.share) == (100, "none")
    assert rp.offer_of(tib, dw) == rp.offer_of(hob, dw) == "standard"


def test_ose_hire_defaults_unchanged(ose):
    pc = _pc(ose, game="ose")
    tib = _fighter(ose, pc)
    assert (tib.wage_cp, tib.share) == (0, "half") and rp.offer_of(tib, ose) is None
    assert rp.default_terms(_townsfolk_spec(), ose) == (0, "half")
    assert "wage_cp" not in tib.model_dump(mode="json") and tib.model_dump(mode="json")["wage_gp"] == 0


def test_offer_sets_terms_by_kind(dw):
    lavish = next(o for o in dw.game.retainer_terms.offers if o.id == "lavish")
    assert rp.takes_daily_rate(_townsfolk_spec())
    assert rp.offer_terms(_townsfolk_spec(), lavish) == (1000, "none")
    adventurer = _fighter(dw, _pc(dw)).spec
    assert not rp.takes_daily_rate(adventurer)
    assert rp.offer_terms(adventurer, lavish) == (0, "full")


def test_terms_route_takes_an_offer(client_dw, dw):
    pc = _pc(dw)
    pc.retainers = [_fighter(dw, pc)]
    rid = pc.retainers[0].id
    save_character("pc", pc, client_dw.characters_dir)
    assert client_dw.post(f"/character/pc/retainer/{rid}/terms", data={"offer": "lavish"}).status_code == 303
    r = load_character("pc", client_dw.characters_dir).retainers[0]
    assert (r.wage_cp, r.share) == (0, "full")
    page = client_dw.get("/character/pc", headers=SPA).json()
    card = page["data"]["sheet"]["companions"]["retainers"][0]
    assert card["terms_text"] == "no fee · full share" and card["offer"] == "lavish"
    terms = page["game"]["retainer_terms"]           # game data, in the game block (audit 4a-2.3, 3.2)
    assert (terms["share_unit"], terms["default_offer"]) == (12, "standard")
    assert [(o["id"], o["reaction"], o["wage_gp"], o["share_label"]) for o in terms["offers"]][::4] == [
        ("mean", -2, 0.2, "quarter share"), ("lavish", 2, 10, "full share")]
    assert "offers" not in page["data"]["sheet"]["companions"]
    bad = client_dw.post(f"/character/pc/retainer/{rid}/terms", data={"offer": "generous"})
    assert bad.status_code == 400 and "Choose an offer." in bad.text
    assert client_dw.post(f"/character/pc/retainer/{rid}/terms", data={"offer": ""}).status_code == 400
    assert client_dw.post(f"/character/pc/retainer/{rid}/terms",
                          data={"wage_gp": "2", "share": "full"}).status_code == 400


def test_the_hire_form_posts_an_offer(client_dw, dw):
    save_character("pc", _pc(dw), client_dw.characters_dir)
    assert client_dw.post("/character/pc/retainer/add", data={
        "name": "Tib", "class_id": "fighter", "level": "1", "race_id": "human",
        "alignment": "neutral", "offer": "decent"}).status_code == 303
    assert client_dw.post("/character/pc/retainer/add", data={
        "name": "Ned", "class_id": "fighter", "level": "1", "race_id": "human",
        "alignment": "neutral"}).status_code == 303
    tib, ned = load_character("pc", client_dw.characters_dir).retainers
    assert (tib.wage_cp, tib.share) == (0, "two_thirds")
    assert (ned.wage_cp, ned.share) == (0, "half")          # Standard
    assert client_dw.post("/character/pc/retainer/add", data={
        "name": "Bo", "class_id": "fighter", "level": "1", "race_id": "human",
        "alignment": "neutral", "offer": "princely"}).status_code == 400


def test_strict_allows_only_the_standard_offer(client_dw, dw, strict):
    """The hire form may post only Standard; the /terms route refuses every
    change, as it does in OSE (the referee sets pay; plan audit 4a-3.3)."""
    pc = _pc(dw)
    pc.retainers = [_fighter(dw, pc)]
    rid = pc.retainers[0].id
    save_character("pc", pc, client_dw.characters_dir)
    for offer in ("mean", "standard"):
        refused = client_dw.post(f"/character/pc/retainer/{rid}/terms", data={"offer": offer})
        assert refused.status_code == 400 and "Strict Mode" in refused.text
    assert client_dw.post("/character/pc/retainer/add", data={
        "name": "Bo", "class_id": "fighter", "level": "1", "race_id": "human",
        "alignment": "neutral", "offer": "lavish"}).status_code == 400
    assert client_dw.post("/character/pc/retainer/add", data={
        "name": "Bo", "class_id": "fighter", "level": "1", "race_id": "human",
        "alignment": "neutral", "offer": "standard"}).status_code == 303


def _with_terms(pack, terms):
    path = pack / "game.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["retainer_terms"] = terms
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")


def test_loader_rejects_bad_offers(tmp_path):
    pack = tmp_path / "pack"
    shutil.copytree(FIXTURE_PACK, pack)
    good = {"shares": ["none", "half"], "default_offer": "fair",
            "offers": [{"id": "fair", "name": "Fair", "reaction": 0, "wage_cp": 100, "share": "half"}]}
    _with_terms(pack, good)
    assert GameData.load(pack).game.retainer_terms.default_offer == "fair"
    _with_terms(pack, {**good, "default_offer": "generous"})
    with pytest.raises(ValueError, match="default_offer"):
        GameData.load(pack)
    _with_terms(pack, {**good, "offers": [{**good["offers"][0], "share": "third"}]})
    with pytest.raises(ValueError, match="third"):
        GameData.load(pack)
    _with_terms(pack, {**good, "default_offer": None})
    with pytest.raises(ValueError, match="default_offer"):
        GameData.load(pack)


def test_the_hire_form_offers_the_wages(client_dw, dw):
    save_character("pc", _pc(dw), client_dw.characters_dir)
    html = client_dw.get("/character/pc").text
    assert 'name="offer"' in html and "Standard (half share)" in html and 'name="wage_gp"' not in html


def test_referee_sets_an_offer_in_a_dolmenwood_campaign(tmp_path, dw):
    """Plan audit 4a-3.1: under Strict Mode the referee sets pay from the
    campaign page, by offer in a game with offers."""
    from aose.campaigns.awards import AwardsService, operation_text
    from aose.campaigns.service import CampaignError, CampaignService
    from aose.characters.database import Database
    from aose.models.character import Retainer
    database = Database(tmp_path / "campaign.sqlite3")
    CampaignService(database)
    service = AwardsService(database, dw)
    pc = _pc(dw)
    pc.retainers = [Retainer(id="r1", spec=_townsfolk_spec(), loyalty=7, wage_cp=100, share="none")]
    with database.transaction() as conn:
        conn.execute("INSERT INTO campaigns(id,name,referee_uid,status,revision,ruleset) "
                     "VALUES ('camp','The Wood','ref','active',1,?)", (RuleSet(game="dolmenwood").model_dump_json(),))
        for uid in ("ref", "eve"):
            conn.execute("INSERT INTO members(id,campaign_id,uid,display_name) VALUES (?,?,?,?)",
                         ("member-" + uid, "camp", uid, uid.title()))
        conn.execute("INSERT INTO characters(id,owner_uid,spec,revision) VALUES ('char-eve','eve',?,1)",
                     (pc.model_dump_json(),))
        conn.execute("INSERT INTO assignments(id,campaign_id,character_id,peer_shared) "
                     "VALUES ('pc-eve','camp','char-eve',1)")
    receipt = service.retainer_terms("camp", "ref", "pc-eve", "r1", 1, "op-1", offer="poor")
    with database.connect() as conn:
        spec = CharacterSpec.model_validate_json(
            conn.execute("SELECT spec FROM characters WHERE id='char-eve'").fetchone()["spec"])
    assert rp.terms_text(spec.retainers[0]) == "0.5gp a day · no share"
    assert spec.retainers[0].model_dump(mode="json")["wage_cp"] == 50
    [change] = receipt["recipients"][0]["details"]["retainer_terms"]
    assert change["before"] == {"wage_gp": 1, "share": "none"} and change["after"] == {"wage_gp": 0.5, "share": "none"}
    payload = {"retainer": "Hob", "wage_gp": 0.5, "share": "none"}     # what the live event reads
    assert operation_text("retainer_terms", payload, receipt["recipients"][0]).endswith(
        "Hob: 0.5gp a day and no share of treasure.")
    with pytest.raises(CampaignError) as e:
        service.retainer_terms("camp", "ref", "pc-eve", "r1", 2, "op-2", offer="princely")
    assert e.value.status == 400 and str(e.value) == "Choose an offer."


# --- A96: a quick-made Dolmenwood adventurer is Level 1 (DPB p134) -----------

def test_the_hire_level_is_the_games(dw, ose):
    """DPB p134: applicants are "Independent, Level 1 adventurers". OSE's
    book gives none, so it keeps any Level up to the employer's."""
    assert dw.game.retainer_terms.hire_level == 1
    assert ose.game.retainer_terms.hire_level is None
    assert dw.game.retainer_terms.payload()["hire_level"] == 1
    assert "hire_level" not in ose.game.retainer_terms.payload()


def _quick(client, level, name="Tib"):
    return client.post("/character/pc/retainer/add", data={
        "name": name, "class_id": "fighter", "level": str(level), "race_id": "human",
        "alignment": "neutral"})


def test_outside_strict_the_table_may_pick_a_higher_level(client_dw, dw):
    save_character("pc", _pc(dw), client_dw.characters_dir)
    assert _quick(client_dw, 2).status_code == 303
    assert load_character("pc", client_dw.characters_dir).retainers[0].spec.classes[0].level == 2


def test_strict_caps_the_quick_maker_at_the_hire_level(client_dw, dw, monkeypatch):
    from tests.conftest import set_strict
    set_strict(monkeypatch)
    save_character("pc", _pc(dw), client_dw.characters_dir)
    bad = _quick(client_dw, 2)
    assert bad.status_code == 400 and "Level 1" in bad.text
    assert load_character("pc", client_dw.characters_dir).retainers == []
    assert _quick(client_dw, 1).status_code == 303
    assert load_character("pc", client_dw.characters_dir).retainers[0].spec.classes[0].level == 1


def test_strict_leaves_the_ose_quick_maker_its_range(tmp_path, games, ose, monkeypatch):
    from tests.conftest import set_strict
    set_strict(monkeypatch)
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    save_character("pc", _pc(ose, game="ose"), tmp_path / "characters")
    assert _quick(c, 3).status_code == 303
    assert load_character("pc", tmp_path / "characters").retainers[0].spec.classes[0].level == 3
