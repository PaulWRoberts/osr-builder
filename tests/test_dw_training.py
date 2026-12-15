"""Training in Dolmenwood (DPB p25: 250gp per week per Level with a mentor;
alone, half the total cost over twice the time) on OSE's Training rule
(PB p91), with GameProfile.training parameters in copper (A85, D-4b-3)."""
import pytest
from fastapi.testclient import TestClient

from aose.characters import save_character
from aose.data.games import Games, pinned_spec
from aose.engine.leveling import class_advancement
from aose.engine.training import start_training, train_week, week_cost_cp
from aose.models import CharacterSpec, ClassEntry, CoinStack, RuleSet, TrainingState
from aose.paths import DATA_ROOT
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR

GAMES = Games.load(DATA_ROOT)
ABILITIES = {"STR": 12, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10}
SPA = {"X-AOSE-SPA": "1"}


@pytest.fixture(scope="module")
def dw():
    return GAMES.get("dolmenwood")


@pytest.fixture(scope="module")
def ose():
    return GAMES.get("ose")


@pytest.fixture
def client_dw(tmp_path):
    app = create_app(games=GAMES, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.characters_dir = tmp_path / "characters"
    return c


def entry(level=3):
    return ClassEntry(class_id="fighter", level=level, hp_rolls=[8] * level)


def dw_fighter(dw, level=3, gp=1000, training=True):
    xp = dw.classes["fighter"].progression[level + 1].xp_required
    spec = CharacterSpec(
        name="Wendel", race_id="human", alignment="neutral", abilities=dict(ABILITIES),
        classes=[ClassEntry(class_id="fighter", level=level, xp=xp, hp_rolls=[8] * level)],
        coins=[CoinStack(denom="gp", count=gp)],
        ruleset=RuleSet(game="dolmenwood", training=training))
    return pinned_spec(spec, dw)


def ose_fighter(ose, level=3, gp=2000, training=True):
    xp = ose.classes["fighter"].progression[level + 1].xp_required
    return CharacterSpec(
        name="Bran", race_id="human", alignment="neutral", abilities=dict(ABILITIES),
        classes=[ClassEntry(class_id="fighter", level=level, xp=xp, hp_rolls=[8] * level)],
        coins=[CoinStack(denom="gp", count=gp)], ruleset=RuleSet(training=training))


def test_profile_blocks(ose, dw):
    assert (ose.game.training.mentor_cp_per_level, ose.game.training.alone_cp_per_level) == (
        40000, 10000)
    t = dw.game.training
    assert (t.page, t.mentor_cp_per_level, t.alone_cp_per_level) == ("DPB p25", 25000, 6250)


def test_dw_training_costs(dw):
    assert week_cost_cp(entry(level=3), dw) == 75000              # 750gp a week with a mentor
    spec = dw_fighter(dw, level=3)
    start_training(spec, dw, "fighter", mentor=False, weeks=1)
    assert train_week(spec, dw, "fighter") == 18750               # 62.5 x 3 = 187.5gp alone
    assert spec.classes[0].training.model_dump()["cp_paid"] == 18750
    assert "gp_paid" not in spec.classes[0].training.model_dump()
    adv = class_advancement(spec, dw, spec.classes[0])
    assert (adv.training.week_cost_gp, adv.training.gp_paid) == (187.5, 187.5)


def test_ose_training_costs_unchanged(ose):                       # L3: mentor 1,200, alone 300
    assert week_cost_cp(entry(level=3), ose) == 120000
    spec = ose_fighter(ose, level=3)
    start_training(spec, ose, "fighter", mentor=False, weeks=1)
    assert train_week(spec, ose, "fighter") == 30000
    dumped = spec.classes[0].training.model_dump()
    assert dumped == {"mentor": False, "mentor_name": "", "weeks": 1, "weeks_done": 1,
                      "gp_paid": 300}
    assert list(TrainingState().model_dump()) == ["mentor", "mentor_name", "weeks",
                                                  "weeks_done", "gp_paid"]
    adv = class_advancement(spec, ose, spec.classes[0])
    assert (adv.training.week_cost_gp, adv.training.gp_paid) == (300, 300)


def test_legacy_gp_paid_reads_as_copper():
    t = TrainingState.model_validate({"weeks": 2, "weeks_done": 1, "gp_paid": 400})
    assert t.cp_paid == 40000
    assert t.model_dump()["gp_paid"] == 400
    odd = TrainingState(cp_paid=18750)
    assert TrainingState.model_validate(odd.model_dump()).cp_paid == 18750


def test_advancement_rates_only_under_the_rule(dw, ose):
    sheet = build_sheet(dw_fighter(dw, level=3), dw)
    assert sheet.advancement[0].training_rates == {"mentor": 750, "alone": 187.5}
    off = build_sheet(dw_fighter(dw, training=False), dw).model_dump()
    assert "training_rates" not in off["advancement"][0]
    below = dw_fighter(dw, level=3)
    below.classes[0].xp = 0                                       # not yet at the threshold
    assert "training_rates" not in build_sheet(below, dw).model_dump()["advancement"][0]
    assert "training_rates" not in build_sheet(
        ose_fighter(ose, training=False), ose).model_dump()["advancement"][0]
    assert build_sheet(ose_fighter(ose), ose).advancement[0].training_rates == {
        "mentor": 1200, "alone": 300}


def test_dw_catalogue_binds_training(dw):
    assert "training" not in dw.game.pinned_rules
    group = next(g for g in dw.optional_rules.groups if g.id == "dw_character_creation")
    row = next(r for r in group.rules if r.id == "dw_training")
    assert row.setting == "training"
    assert "250gp" in row.description


def test_training_modal_reads_the_rates(client_dw, dw):
    save_character("wendel", dw_fighter(dw, level=3), client_dw.characters_dir)
    body = client_dw.get("/character/wendel", headers=SPA).json()
    adv = body["data"]["sheet"]["advancement"][0]
    assert adv["training_rates"] == {"mentor": 750, "alone": 187.5}
