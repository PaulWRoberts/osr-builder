from aose.characters.storage import new_character_id, save_character
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.sheet.view import build_sheet
from tests.settings_helpers import ose_data
from tests.test_talent_levelup import client  # noqa: F401
from tests.twin import TWIN_ID, twin_games, twin_spec

ABILS = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 14, "CON": 10, "CHA": 10}


def _thief(on=True, points=None):
    return CharacterSpec(name="Nim", abilities=ABILS, race_id="human", alignment="neutral",
                         classes=[ClassEntry(class_id="thief", level=1)],
                         ruleset=RuleSet(d6_thief_skills=on), expertise_points=points or {})


def test_only_the_general_chances_without_the_rule():
    rows = build_sheet(_thief(on=False), ose_data()).model_dump()["skills"]
    assert [r["id"] for r in rows] == ["find_secret_doors", "find_room_traps"]


def test_dormant_points_change_nothing():
    with_points = build_sheet(_thief(on=False, points={"thief": {"open_locks": 2}}), ose_data())
    assert with_points.model_dump() == build_sheet(_thief(on=False), ose_data()).model_dump()


def test_sheet_carries_rows_and_the_capacity():
    sheet = build_sheet(_thief(points={"thief": {"open_locks": 2}}), ose_data())
    rows = {r.id: r.display for r in sheet.skills}
    assert (rows["open_locks"], rows["hear_noise"]) == ("3-in-6", "1-in-6")
    assert [(c.group_id, c.remaining) for c in sheet.level_choices if c.kind == "skills"] == [("thief", 2)]


def test_twin_thief_gets_the_same_skills_box():
    twin = twin_games().get(TWIN_ID)
    rows = build_sheet(twin_spec(_thief(points={"thief": {"open_locks": 2}})), twin).skills
    assert [r.display for r in rows] == [r.display for r in
                                         build_sheet(_thief(points={"thief": {"open_locks": 2}}), ose_data()).skills]


def test_print_sheet_lists_skills(client):  # noqa: F811
    cid = new_character_id()
    save_character(cid, _thief(points={"thief": {"open_locks": 2}}), client._characters_dir)
    html = client.get(f"/character/{cid}/print").text
    section = html.split("<h2>Skills</h2>", 1)[1].split("</section>", 1)[0]
    assert "Open locks" in section and "3-in-6" in section and "1-in-6" in section
