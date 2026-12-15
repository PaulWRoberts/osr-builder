"""X-in-6 chances as d6 skills: everyone hears and searches at 1-in-6
(PB p228-229), and a race, class or choice that improves one, or gives a
chance nobody else has, grants it as a ``skill:<id>`` modifier. A
``granted`` general skill has a row only for a character granted it."""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from aose.engine.skills import skills_detail
from aose.models.character import CharacterSpec
from aose.paths import game_dir
from aose.web.app import create_app
from tests.settings_helpers import ose_data

ROOT = Path(__file__).resolve().parents[1]
SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}


def _raw(race="human", class_id="fighter", level=1):
    raw = json.loads((ROOT / "examples" / "thorin.json").read_text())
    raw["race_id"] = race
    raw["classes"] = [{"class_id": class_id, "level": level, "xp": 0, "hp_rolls": [3] * level}]
    return raw


def _rows(**kw):
    rows = skills_detail(CharacterSpec.model_validate(_raw(**kw)), ose_data())
    return {r.id: (r.display, r.when) for r in rows}


def test_a_human_fighter_has_the_three_general_chances():
    assert _rows() == {"hear_noise": ("1-in-6", None), "find_secret_doors": ("1-in-6", None),
                       "find_room_traps": ("1-in-6", None)}


def test_a_dwarf_finds_traps_and_construction_at_2_in_6():
    rows = _rows(race="dwarf")
    assert rows["hear_noise"] == rows["find_room_traps"] == ("2-in-6", None)
    assert rows["detect_construction"] == ("2-in-6", None)
    assert rows["find_secret_doors"] == ("1-in-6", None)


def test_a_chance_held_only_under_a_condition_says_when():
    # PB: a duergar moves silently at 3-in-6 underground; a svirfneblin goes
    # unnoticed in stone at 4-in-6 in gloom (2-in-6 well lit)
    assert _rows(race="duergar")["stealth"] == ("3-in-6", "underground")
    assert _rows(race="svirfneblin")["hiding"] == ("4-in-6", "in stone, in gloom")


def test_a_race_as_class_grants_its_own_chances():
    rows = _rows(class_id="elf")
    assert rows["find_secret_doors"] == rows["hear_noise"] == ("2-in-6", None)


def test_a_class_chance_arrives_at_its_level():
    # PB: a bard knows lore at 2-in-6 from 2nd level
    assert "lore" not in _rows(class_id="bard", level=1)
    assert _rows(class_id="bard", level=2)["lore"] == ("2-in-6", None)
    assert _rows(class_id="ranger")["forage"] == ("2-in-6", None)
    assert _rows(class_id="ranger")["hunt"] == ("5-in-6", None)


def test_open_doors_rolls_strengths_chance(tmp_path):
    raw = _raw()
    raw["abilities"]["STR"] = 16       # PB p20: STR 16-17 opens doors 4-in-6
    (tmp_path / "characters").mkdir()
    (tmp_path / "characters" / "thorin.json").write_text(json.dumps(raw))
    client = TestClient(create_app(data_dir=game_dir("ose"), characters_dir=tmp_path / "characters",
                                   drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                                   settings_path=tmp_path / "settings.json"), follow_redirects=False)
    post = lambda key: client.post("/character/thorin/roll", headers=SPA,  # noqa: E731
                                   data={"kind": "column", "key": key})
    body = post("STR:Open Doors").json()
    (die,) = body["dice"]
    assert die["sides"] == 6
    verdict = "success" if die["value"] <= 4 else "failure"
    assert body["rolled"] == f"Open Doors: 1d6 → {die['value']} — {verdict} (needs 1–4)"
    assert post("STR:Melee").status_code == 400


def test_a_dolmenwood_hunter_finds_the_lost_path_at_target_4():
    # DPB p69 Wayfinding: 3-in-6, shown as Dolmenwood's "Target 4"
    from aose.data.loader import GameData
    from aose.models import ClassEntry
    data = GameData.load(game_dir("dolmenwood"))
    kindred = next(iter(data.races))
    spec = CharacterSpec(name="Ash", abilities={a: 10 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
                         race_id=kindred, alignment="neutral",
                         classes=[ClassEntry(class_id="hunter", level=1, hp_rolls=[6])])
    rows = {r.id: r.display for r in skills_detail(spec, data)}
    assert rows["wayfinding"] == "Target 4"
    spec.classes = [ClassEntry(class_id="fighter", level=1, hp_rolls=[6])]
    assert "wayfinding" not in {r.id for r in skills_detail(spec, data)}
