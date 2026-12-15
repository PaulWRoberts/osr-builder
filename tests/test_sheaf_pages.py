"""Sheaf stage 5: roster, wizard, settings, login and not-found join the sheaf."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters.drafts import load_draft, save_draft
from aose.characters.storage import save_character
from aose.models.character import CharacterSpec, ClassEntry
from aose.models.ruleset import RuleSet
from aose.web.app import create_app
from aose.web.auth.config import AuthConfig
from aose.web.auth.verify import FakeVerifier
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")
PAGES_CSS = PROJECT_ROOT / "aose" / "web" / "static" / "sheaf" / "pages.css"


@pytest.fixture
def client(tmp_path):
    chars = tmp_path / "characters"
    chars.mkdir()
    (tmp_path / "examples").mkdir()
    save_character("thorin", CharacterSpec(
        name="Thorin", race_id="dwarf",
        abilities={"STR": 15, "INT": 10, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10},
        alignment="law", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        ruleset=RuleSet()), chars)
    app = create_app(data_dir=DATA_DIR, characters_dir=chars, drafts_dir=tmp_path / "drafts",
                     examples_dir=tmp_path / "examples", settings_path=tmp_path / "settings.json")
    return TestClient(app, follow_redirects=False)


def _draft(client, tmp_path):
    loc = client.get("/wizard/new").headers["location"]
    draft_id = loc.strip("/").split("/")[1]
    d = load_draft(draft_id, tmp_path / "drafts")
    d["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, d, tmp_path / "drafts")
    client.post(f"/wizard/{draft_id}/abilities", data={})
    return draft_id


def test_roster_lays_each_character_as_a_small_sheaf(client):
    html = client.get("/").text
    assert 'class="page-lay bare"' in html
    assert "The Roll of Characters" in html
    card = re.search(r'<li class="rcard" data-char="thorin">(.*?)</li>', html, re.S).group(1)
    assert 'href="/character/thorin"' in card
    assert 'href="/character/thorin/export"' in card
    assert 'data-modal="modal-delete-thorin"' in card
    # New character and Import sit on a slip at the head of the roster
    slip = html[html.index('class="parch slip"'):html.index('class="roster')]
    assert 'href="/wizard/new"' in slip and 'action="/import"' in slip


def test_wizard_breadcrumb_is_divider_tabs(client, tmp_path):
    draft_id = _draft(client, tmp_path)
    html = client.get(f"/wizard/{draft_id}/race").text
    crumbs = html[html.index("wizard-steps"):html.index("</ol>", html.index("wizard-steps"))]
    assert 'aria-current="step"' in crumbs
    assert f'href="/wizard/{draft_id}/abilities"' in crumbs      # done: pull back
    assert f'href="/wizard/{draft_id}/class"' not in crumbs      # upcoming: blank tab
    assert 'class="tabface"' in crumbs


def test_race_choice_is_a_select_one_menu(client, tmp_path):
    draft_id = _draft(client, tmp_path)
    html = client.get(f"/wizard/{draft_id}/race").text
    assert 'class="select-one"' in html
    assert len(re.findall(r'<input type="radio" name="race_id" value="[a-z_]+"', html)) >= 4
    assert 'class="so-card"' in html and 'class="detail-body"' in html
    assert 'data-role="select"' in html                            # phone modal kept


def test_class_menu_carries_the_unavailable_reason(client, tmp_path):
    draft_id = _draft(client, tmp_path)
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    html = client.get(f"/wizard/{draft_id}/class").text
    assert "Not available to Dwarf" in html
    assert re.search(r'value="magic_user"[^>]*disabled', html)


def test_settings_is_rules_of_the_table(client):
    html = client.get("/settings").text
    assert "Rules of the Table" in html and 'class="leafpage rules-page"' in html
    assert 'href="/settings?new=1"' in html
    editor = client.get("/settings?new=1").text
    assert 'class="leafpage rules-page"' in editor and 'action="/settings/presets"' in editor


def test_pages_css_is_served_everywhere(client):
    assert "/static/sheaf/pages.css" in client.get("/").text
    css = PAGES_CSS.read_text(encoding="utf-8")
    assert "mix-blend-mode" not in css and "http" not in css


def test_login_is_one_card_on_the_desk(tmp_path):
    (tmp_path / "whitelist.txt").write_text("a@b.c", encoding="utf-8")
    cfg = AuthConfig(session_secret="s", whitelist_path=tmp_path / "whitelist.txt",
                     users_root=tmp_path / "users", firebase_project_id="demo",
                     firebase_api_key="k", firebase_auth_domain="demo.firebaseapp.com",
                     use_emulator=True, emulator_host="localhost:9099", cookie_secure=False)
    app = create_app(data_dir=DATA_DIR, auth_config=cfg, auth_verifier=FakeVerifier({}))
    html = TestClient(app).get("/login").text
    assert 'class="page-lay bare"' in html
    assert 'class="parch lost auth-card"' in html
    assert 'id="google-signin"' in html and "Sign in with Google" in html
    assert "/static/sheaf/pages.css" in html


def test_select_one_names_are_legible_not_uncial():
    """Race/class names in the wizard's Select one menu are click targets;
    Uncial misreads them ("Duergar" as "Ouersar"), so they use IM Fell SC."""
    css = (PROJECT_ROOT / "aose" / "web" / "static" / "sheaf" / "pages.css").read_text(encoding="utf-8")
    assert ".so-opt .so-name{font-family:var(--sc)" in css
    assert ".so-opt .so-name{font-family:var(--unc)" not in css
