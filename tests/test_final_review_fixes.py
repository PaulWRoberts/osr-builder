"""Fixes from the final whole-branch review of stable ids / sheet identity."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters.storage import save_character
from aose.models.character import CharacterSpec, ClassEntry
from aose.models.ruleset import RuleSet
from aose.web.app import create_app
from tests.test_share_routes import _alice_with_a_character, _share
from tests.test_usernames import _make as _username_app
from aose.paths import game_dir

ROOT = Path(__file__).resolve().parents[1]


def _spec(name):
    return CharacterSpec(
        name=name, race_id="dwarf",
        abilities={"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10},
        alignment="law", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[7])],
        ruleset=RuleSet())


def _local(tmp_path, *named):
    chars = tmp_path / "characters"
    chars.mkdir()
    for cid, name in named:
        save_character(cid, _spec(name), chars)
    app = create_app(data_dir=game_dir("ose"), characters_dir=chars,
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples")
    return TestClient(app, follow_redirects=False)


# 1. index order
def test_index_is_alphabetical_by_name(tmp_path):
    client = _local(tmp_path, ("00" * 16, "Zed"), ("11" * 16, "Abe"))
    html = client.get("/").text
    assert html.index("Abe") < html.index("Zed")


# 3. hosted player identity
def _forget_username(app, uid):
    with app.state.database.transaction() as conn:
        conn.execute("DELETE FROM usernames WHERE uid = ?", (uid,))


def test_hosted_shared_sheet_without_owner_username_hides_player(tmp_path):
    app, client, cid = _alice_with_a_character(tmp_path)
    _share(app, client, cid)
    _forget_username(app, "uid-alice")
    html = TestClient(app, follow_redirects=False).get(f"/character/{cid}").text
    assert "Local player" not in html and "Player:" not in html


def test_hosted_shared_sheet_shows_owner_username(tmp_path):
    app, client, cid = _alice_with_a_character(tmp_path)
    _share(app, client, cid)
    from tests.test_share_routes import _bob
    html = _bob(app).get(f"/character/{cid}").text
    assert "Player:" in html and "Alice" in html and "Local player" not in html


def test_auth_off_sheet_still_local_player(tmp_path):
    client = _local(tmp_path, ("00" * 16, "Zed"))
    assert "Local player" in client.get("/character/" + "00" * 16).text


def test_print_template_hides_empty_player():
    from aose.data.loader import GameData
    from aose.sheet.view import build_sheet
    from aose.web.print_render import render_print_sheet
    data = GameData.load(game_dir("ose"))
    sheet = build_sheet(_spec("Zed"), data)
    ident = {"assigned": False, "player": "", "campaign": "", "campaign_id": None, "is_referee": False}
    assert "Player:" not in render_print_sheet(sheet, game=data.game, auto_print=False, identity=ident)
    ident["player"] = "Alice"
    assert "Player: Alice" in render_print_sheet(sheet, game=data.game, auto_print=False, identity=ident)


# 4. export filenames
@pytest.mark.parametrize("name,expected", [
    ("Thorin the  Bold!", "Thorin-the-Bold"),
    ("Zoë/../x\"y", "Zo-x-y"),
    ("***", None),
    ("a" * 100, "a" * 60),
])
def test_export_filename(tmp_path, name, expected):
    cid = "ab" * 16
    client = _local(tmp_path, (cid, name))
    resp = client.get(f"/character/{cid}/export")
    assert resp.headers["content-disposition"] == f'attachment; filename="{expected or cid}.json"'


def test_pdf_filename(tmp_path, monkeypatch):
    import aose.web.pdf as pdf
    monkeypatch.setattr(pdf, "is_available", lambda: True)
    monkeypatch.setattr(pdf, "render_pdf", lambda html: b"%PDF")
    cid = "ab" * 16
    resp = _local(tmp_path, (cid, "Thorin Bold")).get(f"/character/{cid}/pdf")
    assert resp.headers["content-disposition"] == 'attachment; filename="Thorin-Bold.pdf"'


# 5. campaign name length
def test_campaign_name_max_is_80():
    from aose.campaigns.service import CAMPAIGN_NAME_MAX
    assert CAMPAIGN_NAME_MAX == 80


def test_create_campaign_rejects_81_chars(tmp_path):
    from tests.conftest import give_username
    from tests.test_usernames import _csrf as csrf
    app, clients = _username_app(tmp_path)
    give_username(app.state.database, "uid-alice", "Alice")
    alice = clients["alice"]
    resp = alice.post("/campaigns", data={"csrf": csrf(alice), "name": "x" * 81})
    assert resp.status_code == 400


# 6. gate keeps shared-link destination
def test_gate_keeps_shared_character_destination(tmp_path):
    app, clients = _username_app(tmp_path)
    path = "/character/0123456789abcdef0123456789abcdef"
    resp = clients["alice"].get(path)
    assert resp.status_code == 303 and resp.headers["location"] == f"/welcome?next={path}"
    assert clients["alice"].get(path + "/print").headers["location"] == "/welcome"
