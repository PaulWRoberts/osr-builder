"""Training optional rule (PB p91): XP freeze, weekly paid training, routes,
retainers exempt, and the referee's campaign actions."""
import random

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.engine import training
from aose.engine.leveling import class_advancement, confirm_level_up, grant_xp, level_up, xp_frozen
from aose.models import CharacterSpec, ClassEntry, CoinStack, RuleSet
from aose.paths import game_dir
from aose.web.app import create_app
from tests.settings_helpers import use_ruleset
from tests.test_campaign_awards import character, data, error_status, party  # noqa: F401

DATA_DIR = game_dir("ose")
ABILITIES = {"STR": 12, "INT": 12, "WIS": 12, "DEX": 12, "CON": 12, "CHA": 10}
ON = RuleSet(training=True, multiclassing=True)


def spec_with(xp=0, level=1, gp=0, multi=False, rules=ON):
    classes = [ClassEntry(class_id="fighter", level=level, xp=xp, hp_rolls=[8] * level)]
    if multi:
        classes.append(ClassEntry(class_id="magic_user", level=level, xp=xp, hp_rolls=[4] * level))
    return CharacterSpec(name="T", abilities=dict(ABILITIES), race_id="elf" if multi else "human",
                         classes=classes, alignment="law", ruleset=rules,
                         coins=[CoinStack(denom="gp", count=gp)] if gp else [])


def gp(spec):
    return sum(c.count for c in spec.coins if c.denom == "gp")


def threshold(data, cid="fighter", level=2):
    return data.classes[cid].progression[level].xp_required


# ── XP freeze ───────────────────────────────────────────────────────────────

def test_xp_caps_at_threshold_and_then_freezes(data):
    t = threshold(data)
    spec = spec_with(xp=t - 100)
    grant_xp(spec, data, 5000)
    assert spec.classes[0].xp == t                 # excess lost
    adv = class_advancement(spec, data, spec.classes[0])
    assert adv.training_required and not adv.can_level
    grant_xp(spec, data, 50)
    assert spec.classes[0].xp == t                 # frozen
    grant_xp(spec, data, -10)                      # clawbacks still apply
    assert spec.classes[0].xp == t - 10


def test_rule_off_is_unchanged(data):
    t = threshold(data)
    spec = spec_with(xp=t - 100, rules=RuleSet())
    grant_xp(spec, data, 5000)
    assert spec.classes[0].xp == t + 4900
    assert class_advancement(spec, data, spec.classes[0]).can_level


def test_multiclass_freezes_the_whole_character(data):
    t = threshold(data)
    spec = spec_with(xp=t, multi=True)             # fighter at threshold, magic-user not
    assert xp_frozen(spec, data)
    mu_before = spec.classes[1].xp
    grant_xp(spec, data, 1000)
    assert spec.classes[1].xp == mu_before


def test_levelling_is_blocked_until_trained(data):
    spec = spec_with(xp=threshold(data))
    with pytest.raises(ValueError, match="training"):
        level_up(spec, data, "fighter", rng=random.Random(1))


# ── Training a week at a time ───────────────────────────────────────────────

def test_mentor_training_paid_per_week_then_level_up(data):
    spec = spec_with(xp=threshold(data), gp=1000)
    t = training.start_training(spec, data, "fighter", mentor=True, mentor_name="Aldric", weeks=2)
    assert (t.weeks, t.weeks_done, t.mentor_name) == (2, 0, "Aldric")
    assert gp(spec) == 1000                        # nothing paid at the start
    assert training.train_week(spec, data, "fighter") == 40000    # copper (4b Task 4)
    assert gp(spec) == 600
    assert not class_advancement(spec, data, spec.classes[0]).can_level
    training.train_week(spec, data, "fighter")
    assert gp(spec) == 200
    adv = class_advancement(spec, data, spec.classes[0])
    assert adv.can_level and adv.training.complete and adv.training.gp_paid == 800
    with pytest.raises(training.TrainingError, match="complete"):
        training.train_week(spec, data, "fighter")
    level_up(spec, data, "fighter", rng=random.Random(1))
    assert spec.classes[0].level == 2 and spec.classes[0].training is None
    grant_xp(spec, data, 100)                      # thawed
    assert spec.classes[0].xp == threshold(data) + 100


def test_alone_doubles_time_and_halves_total_cost(data):
    spec = spec_with(level=3, xp=threshold(data, level=4), gp=10_000)
    training.start_training(spec, data, "fighter", mentor=False, mentor_name="ignored", weeks=3)
    adv = class_advancement(spec, data, spec.classes[0])
    assert adv.training.weeks_total == 6 and adv.training.week_cost_gp == 300
    assert adv.training.mentor_name == ""
    for _ in range(6):
        training.train_week(spec, data, "fighter")
    # 400gp x 3 weeks x level 3 = 3,600 with a mentor; alone half that.
    assert 10_000 - gp(spec) == 1_800
    assert class_advancement(spec, data, spec.classes[0]).can_level


def test_rolled_weeks_and_refusals(data):
    spec = spec_with(xp=threshold(data), gp=100)
    with pytest.raises(training.TrainingError):
        training.train_week(spec, data, "fighter")      # not started
    t = training.start_training(spec, data, "fighter", mentor=True, rng=random.Random(3))
    assert 1 <= t.weeks <= 4
    with pytest.raises(training.TrainingError, match="already"):
        training.start_training(spec, data, "fighter", mentor=True)
    with pytest.raises(training.TrainingError, match="400gp"):
        training.train_week(spec, data, "fighter")      # 100gp carried
    assert spec.classes[0].training.weeks_done == 0 and gp(spec) == 100
    nothing = spec_with(xp=10)
    with pytest.raises(training.TrainingError, match="nothing to train"):
        training.start_training(nothing, data, "fighter", mentor=True)


def test_set_weeks_and_abandon(data):
    spec = spec_with(xp=threshold(data), gp=2000)
    training.start_training(spec, data, "fighter", mentor=True, weeks=4)
    training.train_week(spec, data, "fighter")
    training.set_weeks(spec, data, "fighter", 1)
    assert class_advancement(spec, data, spec.classes[0]).can_level
    training.abandon_training(spec, data, "fighter")
    assert spec.classes[0].training is None and gp(spec) == 1600   # no refund


def test_name_level_confirm_clears_training(data):
    cls = data.classes["fighter"]
    lvl = cls.name_level
    spec = spec_with(level=lvl, xp=threshold(data, level=lvl + 1), gp=100_000)
    training.start_training(spec, data, "fighter", mentor=True, weeks=1)
    training.train_week(spec, data, "fighter")
    confirm_level_up(spec, data, "fighter")
    assert spec.classes[0].level == lvl + 1 and spec.classes[0].training is None


def test_retainers_never_train(data):
    from aose.engine.retainers import generate_retainer, grant_retainer_xp
    pc = spec_with()
    hired = generate_retainer(name="Hob", class_ids=["fighter"], level=1, race_id="human",
                              alignment="law", hiring_spec=pc, data=data, rng=random.Random(1))
    assert not hired.spec.ruleset.training and pc.ruleset.training
    grant_retainer_xp(hired, data, threshold(data) * 4)
    assert class_advancement(hired.spec, data, hired.spec.classes[0]).can_level


# ── Routes ──────────────────────────────────────────────────────────────────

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
    return c


def test_routes_train_and_show_on_sheet(client, data):
    save_character("t", spec_with(xp=threshold(data) - 1, gp=500), client._dir)
    client.post("/character/t/xp", data={"amount": "900"})
    spec = load_character("t", client._dir)
    assert spec.classes[0].xp == threshold(data)
    sheet = client.get("/character/t", headers={"X-AOSE-SPA": "1"}).json()["data"]["sheet"]
    assert sheet["advancement"][0]["training_required"]
    assert client.post("/character/t/training/fighter/start",
                       data={"method": "mentor", "mentor_name": "Ser Brynn", "weeks": "1"}).status_code == 303
    assert client.post("/character/t/training/fighter/week").status_code == 303
    spec = load_character("t", client._dir)
    assert spec.classes[0].training.weeks_done == 1 and gp(spec) == 100
    assert client.post("/character/t/training/fighter/week").status_code == 400
    assert client.post("/character/t/training/fighter/weeks", data={"weeks": "3"}).status_code == 303
    assert client.post("/character/t/training/fighter/week").status_code == 400   # 100gp left
    assert client.post("/character/t/training/fighter/abandon").status_code == 303
    assert client.post("/character/t/training/fighter/start",
                       data={"method": "sideways"}).status_code == 400


# ── Campaign referee actions ────────────────────────────────────────────────

def _train_alice(database, data):
    with database.transaction() as conn:
        row = conn.execute("SELECT spec FROM characters WHERE id='char-alice'").fetchone()
        spec = CharacterSpec.model_validate_json(row["spec"])
        spec.ruleset = spec.ruleset.model_copy(update={"training": True})
        spec.classes[0].xp = threshold(data)
        conn.execute("UPDATE characters SET spec=? WHERE id='char-alice'", (spec.model_dump_json(),))


def test_referee_training_actions_with_receipts(party, data):
    database, service = party
    _train_alice(database, data)
    _, revision = character(database)
    error_status(lambda: service.training("camp", "alice", "pc-alice", "fighter", "start", revision, "op-0", weeks=2), 403)
    receipt = service.training("camp", "ref", "pc-alice", "fighter", "start", revision, "op-1",
                               weeks=2, mentor=True, mentor_name="Old Garth", reason="Good play")
    assert receipt["kind"] == "training"
    detail = receipt["recipients"][0]["details"]["training"][0]
    assert detail["before"] is None and detail["after"]["weeks"] == 2
    spec, revision = character(database)
    assert spec.classes[0].training.mentor_name == "Old Garth"
    service.training("camp", "ref", "pc-alice", "fighter", "set_weeks", revision, "op-2", weeks=1)
    spec, revision = character(database)
    assert spec.classes[0].training.weeks == 1
    error_status(lambda: service.training("camp", "ref", "pc-alice", "fighter", "set_weeks", revision, "op-3"), 400)
    error_status(lambda: service.training("camp", "ref", "pc-alice", "fighter", "fly", revision, "op-4"), 400)
    error_status(lambda: service.training("camp", "ref", "pc-alice", "magic_user", "start", revision, "op-5", weeks=1), 400)
    service.training("camp", "ref", "pc-alice", "fighter", "abandon", revision, "op-6")
    assert character(database)[0].classes[0].training is None
    mine = service.receipt(receipt["id"], "alice")
    assert mine["recipients"][0]["details"]["training"]
