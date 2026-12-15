"""Hireable characters in two games (main's PR #23 merged into the two-games
integration; rulings A90-A92 of the Phase 4a ledger).

- A90: random names are per pack (``data/ose/names.yaml``); a pack without
  a names table (Dolmenwood) names a quick-made hire by kindred and class.
- A91: a for-hire character is hired only by an employer of the same game.
  The for-hire list doesn't offer other-game characters, and every hire
  path (the sheet's list, a campaign player hiring their own, the referee's
  Retainers for hire) refuses one with the reason, converting nothing.
- A92: hiring a for-hire character takes the same terms as the quick maker:
  Dolmenwood's wage offers in copper and its six shares. A quick-made
  Dolmenwood caster is saved with its premade book and rolled magic.
- Check-out and check-in keep 4a's state: the retainer twins act on the
  working copy (never the locked record), and what they roll goes home."""
import random

import pytest
from fastapi.testclient import TestClient

from aose.campaigns.retainer_pool import RetainerPoolService
from aose.campaigns.service import CampaignError
from aose.characters import hiring, load_character, save_character
from aose.characters.database import HostedCharacters
from aose.data.games import Games, apply_pins, pinned_spec
from aose.engine import retainers as engine
from aose.engine.retainers import build_retainer_spec
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT
from aose.web.app import create_app
from tests.test_campaign_awards import character, data, party  # noqa: F401
from tests.twin import EXAMPLES_DIR

SPA = {"X-AOSE-SPA": "1"}
ABILITIES = {"STR": 13, "INT": 13, "WIS": 10, "DEX": 13, "CON": 10, "CHA": 13}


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
def client(tmp_path, games):
    """A local app offering both games."""
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.dir = tmp_path / "characters"
    return c


def _pc(game_data, name="Wren", level=3, game="dolmenwood", race="human"):
    return pinned_spec(CharacterSpec(
        name=name, abilities=dict(ABILITIES), race_id=race, alignment="neutral",
        classes=[ClassEntry(class_id="fighter", level=level, hp_rolls=[8] * level)],
        ruleset=RuleSet(game=game)), game_data)


def _merc(game_data, name="Tib", game="dolmenwood"):
    spec = _pc(game_data, name=name, level=1, game=game)
    spec.abilities["CHA"] = 9
    spec.for_hire = True
    return spec


def _dw_caster(dw, class_id="enchanter", *, race="elf", level=2, seed=1):
    spec = build_retainer_spec(name="Ilse", class_id=class_id, level=level, race_id=race,
                               alignment="neutral", ruleset=apply_pins(RuleSet(game="dolmenwood"), dw),
                               race_method="race_and_class", data=dw, rng=random.Random(seed))
    spec.for_hire = True
    return spec


def _candidates(client, cid):
    return client.get(f"/character/{cid}", headers=SPA).json()["data"]["hire"]["candidates"]


# ── A90: names per pack ─────────────────────────────────────────────────────

def test_names_are_read_per_pack(ose, dw):
    assert ose.names and "dwarf" in ose.names
    assert dw.names == {}


def test_a_dolmenwood_quick_hire_is_named_by_kindred_and_class(client, dw):
    save_character("wren", _pc(dw), client.dir)
    response = client.post("/character/wren/retainer/add", data={
        "name": "", "class_id": "fighter", "level": "1", "race_id": "breggle",
        "alignment": "neutral"})
    assert response.status_code == 303
    [ret] = load_character("wren", client.dir).retainers
    record = load_character(ret.character_id, client.dir)
    assert record.name == ret.spec.name == "Breggle Fighter"
    # a townsfolk takes its stat block's name
    response = client.post("/character/wren/retainer/add", data={
        "name": "", "class_id": "townsfolk", "race_id": "human", "alignment": "law",
        "offer": "mean"})
    assert response.status_code == 303
    hob = load_character("wren", client.dir).retainers[1]
    assert hob.spec.name == "Townsfolk" and load_character(hob.character_id, client.dir).monster
    assert (hob.wage_cp, hob.share) == (20, "none")


# ── A91: same game only ─────────────────────────────────────────────────────

def test_another_games_character_is_refused_with_the_reason(ose, dw):
    for employer, npc, data_ in ((_pc(ose, "Boss", game="ose"), _merc(dw), ose),
                                 (_pc(dw), _merc(ose, game="ose"), dw)):
        reason = engine.hire_refusal(employer, npc, data_)
        assert reason and "another game" in reason, reason
    assert engine.hire_refusal(_pc(dw), _merc(dw), dw) is None


def test_the_for_hire_list_offers_no_other_game_character(client, ose, dw):
    save_character("boss", _pc(ose, "Boss", game="ose"), client.dir)
    save_character("tib", _merc(dw), client.dir)
    save_character("sten", _merc(ose, "Sten", game="ose"), client.dir)
    assert [c["id"] for c in _candidates(client, "boss")] == ["sten"]
    save_character("wren", _pc(dw), client.dir)
    assert [c["id"] for c in _candidates(client, "wren")] == ["tib"]


def test_hiring_another_games_character_converts_nothing(client, ose, dw):
    save_character("boss", _pc(ose, "Boss", game="ose"), client.dir)
    tib = _merc(dw)
    save_character("tib", tib, client.dir)
    response = client.post("/character/boss/retainer/hire",
                           data={"record_id": "tib", "wage_gp": "1", "share": "half"})
    assert response.status_code == 400 and "another game" in response.json()["detail"]
    assert load_character("boss", client.dir).retainers == []
    assert load_character("tib", client.dir) == tib


def test_a_campaign_player_hiring_their_own_sees_only_their_game(tmp_path, ose, dw):
    """The players_hire_own path: the roster list in a campaign, and the
    check-out it posts to."""
    boss = _pc(ose, "Boss", game="ose")
    save_character("tib", _merc(dw), tmp_path)
    save_character("sten", _merc(ose, "Sten", game="ose"), tmp_path)
    listed = hiring.roster_candidates("boss", boss, tmp_path, ose,
                                      campaign_id="camp", players_hire_own=True)
    assert [c["id"] for c in listed] == ["sten"]
    with pytest.raises(ValueError, match="another game"):
        hiring.check_out("boss", boss, "tib", tmp_path, ose)
    assert boss.retainers == [] and load_character("tib", tmp_path).employment is None


def test_the_referees_offer_of_another_game_is_refused(party, data):
    """The referee's Retainers for hire: an offer whose record is another
    game's (made by hand: the pool only rolls the campaign's game) is refused
    and stays on offer, its record unlocked."""
    database, _ = party
    service = RetainerPoolService(database, data)
    offer = service.generate("camp", "ref", name="Sten", class_id="fighter", race_id="human",
                             level=1, alignment="law", rng=random.Random(1))
    games = Games.load(DATA_ROOT)
    other = _merc(games.get("dolmenwood"), "Sten")
    with database.transaction() as conn:
        conn.execute("UPDATE characters SET spec=? WHERE id=(SELECT character_id FROM "
                     "campaign_retainers WHERE id=?)", (other.model_dump_json(), offer))
    alice = HostedCharacters(database, "alice", Games.from_packs({"ose": data}))
    with pytest.raises(CampaignError) as error:
        service.hire(alice, "camp", "char-alice", offer)
    assert error.value.status == 400 and "another game" in error.value.message
    with database.connect() as conn:
        row = conn.execute("SELECT r.status, ch.spec FROM campaign_retainers r JOIN characters ch "
                           "ON ch.id=r.character_id WHERE r.id=?", (offer,)).fetchone()
    assert row["status"] == "offered"
    assert CharacterSpec.model_validate_json(row["spec"]).employment is None
    assert character(database, "alice")[0].retainers == []


# ── A92: one terms path ─────────────────────────────────────────────────────

def test_a_dolmenwood_for_hire_character_is_hired_on_an_offer(client, dw):
    save_character("wren", _pc(dw), client.dir)
    save_character("tib", _merc(dw), client.dir)
    [cand] = _candidates(client, "wren")
    assert (cand["id"], cand["refusal"], cand["monster"]) == ("tib", None, False)
    # a fee or share is not a Dolmenwood hire: it takes an offer
    response = client.post("/character/wren/retainer/hire",
                           data={"record_id": "tib", "wage_gp": "1", "share": "half"})
    assert response.status_code == 400 and "Choose an offer." in response.text
    assert client.post("/character/wren/retainer/hire",
                       data={"record_id": "tib", "offer": "decent"}).status_code == 303
    [ret] = load_character("wren", client.dir).retainers
    assert (ret.wage_cp, ret.share, ret.character_id) == (0, "two_thirds", "tib")
    assert load_character("tib", client.dir).employment.employer_id == "wren"


def test_a_dolmenwood_for_hire_character_hires_on_the_default_offer(client, dw):
    save_character("wren", _pc(dw), client.dir)
    save_character("tib", _merc(dw), client.dir)
    assert client.post("/character/wren/retainer/hire",
                       data={"record_id": "tib"}).status_code == 303
    [ret] = load_character("wren", client.dir).retainers
    assert (ret.wage_cp, ret.share) == (0, "half")             # Standard (DPB p135)


def test_the_for_hire_list_shows_the_offer_select(client, dw):
    save_character("wren", _pc(dw), client.dir)
    save_character("tib", _merc(dw), client.dir)
    html = client.get("/character/wren").text
    form = html[html.index('data-testid="for-hire-tib"'):]
    form = form[:form.index("</li>")]
    assert 'name="offer"' in form and 'name="wage_gp"' not in form
    assert "Decent" in form


def test_a_quick_made_dolmenwood_caster_keeps_its_book_and_rolls(client, dw):
    save_character("wren", _pc(dw), client.dir)
    for class_id, race in (("magician", "human"), ("enchanter", "elf")):
        response = client.post("/character/wren/retainer/add", data={
            "name": "", "class_id": class_id, "level": "1", "race_id": race,
            "alignment": "random"})
        assert response.status_code == 303, response.text
    mage, enchanter = load_character("wren", client.dir).retainers
    books = {b.name: list(b.spell_ids) for b in dw.classes["magician"].starting_spell_books.books}
    record = load_character(mage.character_id, client.dir)
    [src] = [s for s in record.spell_sources if s.kind == "spellbook"]
    assert src.name in books and record.classes[0].spellbook == books[src.name]
    assert [s.name for s in mage.spec.spell_sources] == [src.name]
    record = load_character(enchanter.character_id, client.dir)
    fc = record.feature_choices
    assert len(fc["kindred_glamour"]) == 1 and len(fc["glamours"]) == 1
    assert len(fc["lesser_runes"]) == 1
    assert enchanter.spec.feature_choices == fc


# ── check-out and check-in with 4a's state ──────────────────────────────────

def test_the_retainer_twins_act_on_the_working_copy_and_roll_home(client, dw):
    save_character("wren", _pc(dw), client.dir)
    save_character("ilse", _dw_caster(dw), client.dir)
    assert client.post("/character/wren/retainer/hire",
                       data={"record_id": "ilse", "offer": "poor"}).status_code == 303
    wren = load_character("wren", client.dir)
    [ret] = wren.retainers
    ret.spec.classes[0].xp = dw.classes["enchanter"].progression[3].xp_required
    save_character("wren", wren, client.dir)
    locked = load_character("ilse", client.dir)
    base = f"/character/wren/retainer/{ret.id}"
    assert client.post(f"{base}/levelup", data={"class_id": "enchanter"}).status_code == 303
    assert client.post(f"{base}/talent/roll", data={"group_id": "glamours"}).status_code == 303
    assert client.post(f"{base}/grant-roll", data={"roll_id": "rune_granted"}).status_code == 303
    # the locked record is untouched, and its own routes refuse
    assert load_character("ilse", client.dir) == locked
    assert client.post("/character/ilse/xp", data={"amount": "10"}).status_code == 409
    working = next(r for r in load_character("wren", client.dir).retainers if r.id == ret.id)
    assert (working.wage_cp, working.share) == (0, "third")
    assert working.spec.classes[0].level == 3
    assert set(working.spec.grant_rolls["rune_granted"]) == {2, 3}
    # dismissed, the working copy goes home: its Level, rolls and book
    assert client.post(f"{base}/remove").status_code == 303
    home = load_character("ilse", client.dir)
    assert home.employment is None and home.for_hire
    assert home.ruleset == locked.ruleset
    assert home.classes[0].level == 3
    assert home.feature_choices == working.spec.feature_choices
    assert home.grant_rolls == working.spec.grant_rolls
    assert home.spell_sources == working.spec.spell_sources
    # and is hired again on the same terms path
    assert client.post("/character/wren/retainer/hire",
                       data={"record_id": "ilse", "offer": "lavish"}).status_code == 303
    [again] = load_character("wren", client.dir).retainers
    assert (again.wage_cp, again.share) == (0, "full")
