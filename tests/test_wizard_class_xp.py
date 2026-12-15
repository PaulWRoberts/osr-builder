"""The class step shows why: each class row's prime requisite and XP
adjustment (PB p21), the best the next step's ability adjustments could make
of it (PB p18), and a struck row names the score it needs."""
import pytest
from fastapi.testclient import TestClient

from aose.characters.drafts import load_draft, save_draft
from aose.data.games import Games
from aose.data.loader import GameData
from aose.engine.leveling import best_prime_req_bonus_pct, prime_req_bonus_pct
from aose.models import RuleSet
from aose.paths import DATA_ROOT, game_dir
from aose.web.app import create_app
from aose.web.wizard import _unmet_requirements
from aose.models.ability import Ability
from tests.settings_helpers import use_ruleset
from tests.twin import EXAMPLES_DIR

OSE = GameData.load(game_dir("ose"))
DW = GameData.load(game_dir("dolmenwood"))
SPA = {"X-AOSE-SPA": "1"}
BASE = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10}


def _scores(**kw):
    return {**BASE, **kw}


@pytest.mark.parametrize("class_id, scores, now, best", [
    # INT 8 is -10%; lowering STR 12 -> 10 and WIS 11 -> 9 buys INT +2 -> 10: ±0
    ("magic_user", _scores(STR=12, INT=8, WIS=11), -10, 0),
    # STR 12 ±0; INT 11 and WIS 11 each give one point: STR 14, +5%
    ("fighter", _scores(STR=12, INT=11, WIS=11), 0, 5),
    # a thief's STR can't be lowered (non-reducible), and DEX isn't lowerable
    ("thief", _scores(STR=18, DEX=12, INT=9, WIS=9), 0, 0),
    # WIS 4 is -20%; STR 13 gives two points: WIS 6, -10%
    ("cleric", _scores(STR=13, INT=9, WIS=4), -20, -10),
    # scores under the floor (INT 8) give nothing
    ("fighter", _scores(STR=10, INT=8, WIS=9), 0, 0),
    # already at the cap: nothing to raise
    ("fighter", _scores(STR=18, INT=15, WIS=15), 10, 10),
])
def test_best_prime_bonus_reachable_by_adjusting_ose(class_id, scores, now, best):
    cls = OSE.classes[class_id]
    assert prime_req_bonus_pct(cls, scores) == now
    assert best_prime_req_bonus_pct(cls, scores, OSE.game.adjustment) == best


def test_two_primes_need_their_tier_together():
    """The elf's tiers (+5% at INT 13, +10% at INT 16 and STR 13): four points
    from WIS 17 can't buy both INT 12 -> 16 and STR 12 -> 13 (five)."""
    elf = OSE.classes["elf"]
    scores = _scores(STR=12, INT=12, WIS=17)
    assert prime_req_bonus_pct(elf, scores) == 0
    assert best_prime_req_bonus_pct(elf, scores, OSE.game.adjustment) == 5


def test_dolmenwood_raise_cap_holds():
    """Dolmenwood lowers any score, floor 9, and raises a prime to 13 at most."""
    rules = DW.game.adjustment
    cls = next(c for c in DW.classes.values() if c.prime_requisites and not c.xp_bonus_tiers)
    prime = cls.prime_requisites[0].value
    others = {a: 17 for a in BASE if a != prime}
    best = best_prime_req_bonus_pct(cls, {**others, prime: 10}, rules)
    assert best == prime_req_bonus_pct(cls, {**others, prime: rules.raise_cap})


def test_unmet_requirements_name_the_score_and_the_players_own():
    assert _unmet_requirements({Ability.CON: 9}, _scores(CON=6)) == "Needs CON 9 (you have 6)"
    assert (_unmet_requirements({Ability.INT: 9, Ability.DEX: 9}, _scores(INT=8, DEX=7))
            == "Needs INT 9 (you have 8), DEX 9 (you have 7)")
    assert _unmet_requirements({Ability.CON: 9}, _scores(CON=9)) is None


@pytest.fixture
def client(tmp_path):
    settings = tmp_path / "settings.json"
    use_ruleset(settings, RuleSet())
    app = create_app(games=Games.load(DATA_ROOT), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=settings,
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.tmp = tmp_path
    return c


def _draft(client, abilities, query=""):
    draft_id = client.get(f"/wizard/new{query}").headers["location"].strip("/").split("/")[1]
    drafts = client.tmp / "drafts"
    draft = load_draft(draft_id, drafts)
    draft["abilities"] = abilities
    save_draft(draft_id, draft, drafts)
    assert client.post(f"/wizard/{draft_id}/abilities", data={}).status_code == 303
    return draft_id


def _rows(client, draft_id, step):
    data = client.get(f"/wizard/{draft_id}/{step}", headers=SPA).json()["data"]
    return {row["id"]: row for row in data["races" if step == "race" else "classes"]}


def test_ose_class_rows_carry_prime_xp_and_reasons(client):
    draft_id = _draft(client, {"STR": 12, "INT": 8, "WIS": 11, "DEX": 13, "CON": 6, "CHA": 10})
    races = _rows(client, draft_id, "race")
    assert races["dwarf"]["select_reason"] == "Needs CON 9 (you have 6)"
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    classes = _rows(client, draft_id, "class")
    mage = classes["magic_user"]
    assert mage["prime_scores"] == [{"ability": "INT", "score": 8}]
    assert (mage["xp_pct"], mage["xp_best_pct"]) == (-10, 0)
    thief = classes["thief"]                       # DEX 13: +5%, nothing to gain
    assert (thief["xp_pct"], thief["xp_best_pct"]) == (5, None)
    assert classes["bard"]["select_reason"] == "Needs INT 9 (you have 8)"


def test_dolmenwood_human_row_counts_spirited_like_the_sheet(client):
    """A human gains +10% XP on top of the prime bonus (DPB p45, Spirited)."""
    draft_id = _draft(client, {"STR": 13, "INT": 10, "WIS": 10, "DEX": 13, "CON": 13, "CHA": 10},
                      "?game=dolmenwood")
    if client.get(f"/wizard/{draft_id}/race").status_code == 303:
        client.post(f"/wizard/{draft_id}/method", data={"race_method": "race_and_class"})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    classes = _rows(client, draft_id, "class")
    checked = 0
    for row in classes.values():
        cls = DW.classes[row["id"]]
        scores = {p["ability"]: p["score"] for p in row["prime_scores"]}
        if not scores or not row["available"]:
            continue
        assert row["xp_pct"] == prime_req_bonus_pct(cls, {**BASE, **scores}) + 10, row["id"]
        checked += 1
    assert checked >= 3


def test_the_adjusted_class_row_shows_its_adjusted_xp(client):
    """Back on the class step after adjusting, the chosen class shows the XP
    its adjusted scores give and no "by adjusting"; the others, which a class
    change would reset to unadjusted scores, keep both figures."""
    draft_id = _draft(client, {"STR": 12, "INT": 8, "WIS": 11, "DEX": 13, "CON": 6, "CHA": 10})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "magic_user"})
    # STR 12 -> 10 pays for INT 8 -> 9 (2 for 1, PB p18): -10% becomes 0%.
    r = client.post(f"/wizard/{draft_id}/adjust", data={"lower_STR": 2, "raise_INT": 1})
    assert r.status_code == 303, r.text
    classes = _rows(client, draft_id, "class")
    mage = classes["magic_user"]
    assert mage["prime_scores"] == [{"ability": "INT", "score": 9}]
    assert (mage["xp_pct"], mage["xp_best_pct"]) == (0, None)
    assert classes["cleric"]["prime_scores"] == [{"ability": "WIS", "score": 11}]
