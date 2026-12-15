"""Kindred size and creature type, barred languages, age multipliers and
immortality (Dolmenwood Player's Book p16, p27, p36, p48; plan 2a Task 5)."""
import shutil

import pytest
import yaml
from fastapi.testclient import TestClient

from aose.characters import load_character, load_draft, save_draft
from aose.data.loader import GameData
from aose.engine import age as age_engine
from aose.engine.age import is_immortal, roll_lifespan, roll_starting_age
from aose.engine.languages import LanguageError, available_additional, validate_languages
from aose.models import RuleSet
from aose.models.race import AgeLifespan, AgeRoll, Race
from aose.paths import game_dir
from aose.web.app import create_app
from tests.conftest import set_strict
from tests.settings_helpers import use_ruleset
from tools.validate_import import validate_file

SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}
ON = RuleSet(age_lifespan=True)

# The elf's row on DPB p36: 1d100 × 10 years, Immortal; a Medium fairy that
# can't learn Liturgic (DPB p27).
DW_ELF = {
    "size": "medium",
    "creature_type": "Fairy",
    "barred_languages": ["liturgic"],
    "age_lifespan": {"starting": {"base": 0, "dice": "1d100", "times": 10}, "lifespan": None},
}


def fix_rolls(monkeypatch, values):
    seq = iter(values)
    monkeypatch.setattr(age_engine, "roll", lambda dice, rng=None: next(seq))


# ── model and engine ───────────────────────────────────────────────────────

def test_age_roll_text():
    assert str(AgeRoll(base=15, dice="1d4")) == "15 + 1d4"
    assert str(AgeRoll(base=0, dice="1d100", times=10)) == "1d100 × 10"
    assert str(AgeRoll(base=200, dice="5d8", times=10)) == "200 + 5d8 × 10"


def test_age_roll_times_multiplies_the_dice(monkeypatch):
    fix_rolls(monkeypatch, [37])
    table = AgeLifespan(starting=AgeRoll(base=0, dice="1d100", times=10), lifespan=None)
    assert roll_starting_age(table) == 370


def test_mossling_lifespan_multiplies_the_dice_not_the_base(monkeypatch):
    fix_rolls(monkeypatch, [20])
    table = AgeLifespan(starting=AgeRoll(base=50, dice="3d6"),
                        lifespan=AgeRoll(base=200, dice="5d8", times=10))
    assert roll_lifespan(table, secret=False) == 400


def test_immortal_needs_the_rule_and_rolls_no_lifespan():
    race = Race(id="elf", name="Elf", **DW_ELF)
    assert is_immortal(race, ON) is True
    assert is_immortal(race, RuleSet()) is False
    assert roll_lifespan(race.age_lifespan) is None
    mortal = Race(id="human", name="Human", age_lifespan={
        "starting": {"base": 15, "dice": "2d10"}, "lifespan": {"base": 50, "dice": "2d20"}})
    assert is_immortal(mortal, ON) is False


def test_ose_races_set_no_kindred_fields():
    data = GameData.load(game_dir("ose"))
    for race in data.races.values():
        assert (race.size, race.creature_type, race.barred_languages) == (None, None, [])
        if race.age_lifespan:
            assert race.age_lifespan.lifespan is not None
            assert {race.age_lifespan.starting.times, race.age_lifespan.lifespan.times} == {1}


def test_barred_language_is_not_offered_and_is_refused():
    langs = GameData.load(game_dir("dolmenwood")).languages
    race = Race(id="elf", name="Elf", languages=["woldish", "sylvan", "high_elfish"], **DW_ELF)
    assert "liturgic" in available_additional(langs, set())
    assert "liturgic" not in available_additional(langs, set(), barred=race.barred_languages)
    with pytest.raises(LanguageError, match="(?i)liturgic"):
        validate_languages(["liturgic"], race, None, 13, langs)
    validate_languages(["gaffe"], race, None, 13, langs)


def test_validator_rejects_unknown_size(tmp_path):
    path = tmp_path / "pixie.yaml"
    path.write_text("id: pixie\nname: Pixie\nsize: tiny\n", encoding="utf-8")
    assert any("size" in e for e in validate_file(path, "race"))
    path.write_text(yaml.safe_dump({"id": "elf", "name": "Elf", **DW_ELF}), encoding="utf-8")
    assert validate_file(path, "race") == []


# ── wizard and sheet ───────────────────────────────────────────────────────

@pytest.fixture
def dw_client(tmp_path, monkeypatch):
    """An OSE copy whose elf is Dolmenwood-shaped (a Medium immortal fairy)."""
    set_strict(monkeypatch, False)
    pack = tmp_path / "ose"
    shutil.copytree(game_dir("ose"), pack)
    elf_path = pack / "races" / "elf.yaml"
    elf = yaml.safe_load(elf_path.read_text(encoding="utf-8"))
    elf.update(DW_ELF)
    elf_path.write_text(yaml.safe_dump(elf, sort_keys=False), encoding="utf-8")
    settings_path = tmp_path / "settings.json"
    use_ruleset(settings_path, ON)
    (tmp_path / "examples").mkdir()
    app = create_app(data_dir=pack, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=settings_path)
    client = TestClient(app, follow_redirects=False)
    client.drafts = tmp_path / "drafts"
    client.characters = tmp_path / "characters"
    return client


def _elf_to_identity(client):
    draft_id = client.get("/wizard/new").headers["location"].split("/")[2]
    draft = load_draft(draft_id, client.drafts)
    draft["abilities"] = {"STR": 13, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 13}
    save_draft(draft_id, draft, client.drafts)
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "elf"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    client.post(f"/wizard/{draft_id}/hp/roll")
    client.post(f"/wizard/{draft_id}/hp")
    assert load_draft(draft_id, client.drafts)["race_id"] == "elf"
    return draft_id


def test_identity_step_for_an_immortal_kindred(dw_client):
    draft_id = _elf_to_identity(dw_client)
    data = dw_client.get(f"/wizard/{draft_id}/identity", headers=SPA).json()["data"]
    assert data["immortal"] is True
    assert data["age_roll"]["formula"] == "1d100 × 10"
    assert data["age_roll"]["lifespan_formula"] is None
    assert dw_client.post(f"/wizard/{draft_id}/identity/lifespan-roll",
                          data={"name": "Ithil"}).status_code == 400


def test_immortal_kindred_rolls_no_lifespan(dw_client):
    draft_id = _elf_to_identity(dw_client)
    assert dw_client.post(f"/wizard/{draft_id}/identity/age-roll",
                          data={"name": "Ithil"}).status_code == 303
    age = load_draft(draft_id, dw_client.drafts)["age"]
    assert 10 <= age <= 1000 and age % 10 == 0
    response = dw_client.post(f"/wizard/{draft_id}/identity",
                              data={"name": "Ithil", "alignment": "neutral"})
    assert response.status_code == 303, response.text      # no lifespan to wait for
    dw_client.get(f"/wizard/{draft_id}/equipment")
    dw_client.post(f"/wizard/{draft_id}/equipment")
    response = dw_client.post(f"/wizard/{draft_id}/finalize")
    assert response.status_code == 303, response.text
    character_id = response.headers["location"].split("/")[-1]
    spec = load_character(character_id, dw_client.characters)
    assert spec.age == age and spec.lifespan is None
    sheet = dw_client.get(f"/character/{character_id}", headers=SPA).json()["data"]["sheet"]
    assert sheet["lifespan"] is None
    assert (sheet["race_size"], sheet["race_creature_type"]) == ("Medium", "Fairy")


def test_sheet_leaves_out_size_and_type_for_ose():
    from aose.characters.storage import load_character as load
    from aose.paths import PROJECT_ROOT
    from aose.sheet.view import build_sheet
    spec = load("thorin", PROJECT_ROOT / "examples")
    dumped = build_sheet(spec, GameData.load(game_dir("ose"))).model_dump()
    assert "race_size" not in dumped and "race_creature_type" not in dumped
