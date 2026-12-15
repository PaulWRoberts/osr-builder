"""User rules presets: storage, resolution and the Settings preset builder."""
import json
import re

import pytest
from fastapi.testclient import TestClient

from aose.characters import (
    UserPreset,
    UserSettings,
    all_presets,
    default_preset_id,
    load_user_settings,
    resolve_preset,
    save_user_settings,
)
from aose.characters import load_draft
from aose.data.loader import GameData
from aose.models import RuleSet
from aose.web.app import create_app
from aose.paths import game_dir

DATA_DIR = game_dir("ose")


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


@pytest.fixture
def client(tmp_path):
    settings_path = tmp_path / "settings.json"
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir()
    app = create_app(data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=examples_dir,
                     settings_path=settings_path)
    client = TestClient(app, follow_redirects=False)
    client._settings_path = settings_path  # noqa: SLF001 — test convenience
    client._drafts_dir = tmp_path / "drafts"  # noqa: SLF001
    return client


def create_preset(client, name, **rules):
    form = {"name": name, "ac_system": "ascending", **rules}
    r = client.post("/settings/presets", data=form)
    assert r.status_code == 303
    assert r.headers["location"] == "/settings?saved=1"
    mine = load_user_settings(client._settings_path).presets
    return next(p.id for p in reversed(mine) if p.name == name)


# ── storage ─────────────────────────────────────────────────────────────────

def test_missing_file_is_empty_settings(tmp_path, data):
    us = load_user_settings(tmp_path / "nope.json")
    assert us == UserSettings()
    assert us.presets == [] and default_preset_id(data, us) == "beginner"


def test_old_shape_settings_file_is_discarded(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"ruleset": {"ascending_ac": True, "separate_race_class": False,
                                            "strict_mode": True}}), encoding="utf-8")
    assert load_user_settings(path) == UserSettings()


def test_old_shape_with_current_ruleset_is_discarded(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"ruleset": RuleSet(ac_system="ascending").model_dump()}),
                    encoding="utf-8")
    assert load_user_settings(path) == UserSettings()


@pytest.mark.parametrize("raw", ["", "not json", "[1, 2]", '{"presets": 7}'])
def test_unparsable_settings_file_is_empty(tmp_path, raw):
    path = tmp_path / "settings.json"
    path.write_text(raw, encoding="utf-8")
    assert load_user_settings(path) == UserSettings()


def test_save_then_load_round_trip(tmp_path):
    path = tmp_path / "sub" / "settings.json"
    us = UserSettings(presets=[UserPreset(id="abc", name="Mine",
                                          ruleset=RuleSet(ac_system="ascending"))],
                      default_preset="abc")
    save_user_settings(path, us)
    assert load_user_settings(path) == us
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["default_presets"] == {"ose": "abc"}
    assert raw["presets"][0]["ruleset"]["ac_system"] == "ascending"


def test_save_is_atomic(tmp_path, monkeypatch):
    """A failed write leaves the old file intact and no temp file behind."""
    path = tmp_path / "settings.json"
    save_user_settings(path, UserSettings(default_preset="adnd_hybrid"))
    import aose.characters.settings as settings_mod

    def boom(*_a, **_k):
        raise OSError("disk full")
    monkeypatch.setattr(settings_mod.os, "replace", boom)
    with pytest.raises(OSError):
        save_user_settings(path, UserSettings(default_preset="pure_bx"))
    assert load_user_settings(path).default_presets == {"ose": "adnd_hybrid"}
    assert [p.name for p in tmp_path.iterdir()] == ["settings.json"]


def test_one_bad_preset_does_not_discard_the_rest(tmp_path):
    path = tmp_path / "settings.json"
    good = {"id": "g", "name": "Good", "ruleset": RuleSet().model_dump()}
    bad = {"id": "b", "name": "Bad", "ruleset": {"ac_system": "sideways"}}
    path.write_text(json.dumps({"presets": [bad, good], "last_used": "g"}), encoding="utf-8")
    us = load_user_settings(path)
    assert [p.id for p in us.presets] == ["g"]
    # An old file's last-used preset becomes the default.
    assert us.default_presets == {"ose": "g"}


# ── resolution ──────────────────────────────────────────────────────────────

def test_all_presets_lists_builtins_then_user_presets(data):
    us = UserSettings(presets=[UserPreset(id="u1", name="Mine", ruleset=RuleSet())])
    presets = all_presets(data, us)
    assert [p.id for p in presets] == ["beginner", "pure_bx",
                                       "adnd_hybrid", "u1"]
    assert presets[-1].builtin is False and presets[0].builtin is True


def test_resolve_preset(data):
    us = UserSettings(presets=[UserPreset(id="u1", name="Mine",
                                          ruleset=RuleSet(encumbrance="detailed"))])
    assert resolve_preset(data, us, "u1").ruleset.encumbrance == "detailed"
    assert resolve_preset(data, us, "beginner").ruleset.ac_system == "ascending"
    assert resolve_preset(data, us, "gone") is None


def test_default_preset_id(data):
    assert default_preset_id(data, UserSettings()) == "beginner"
    assert default_preset_id(data, UserSettings(default_preset="adnd_hybrid")) == "adnd_hybrid"
    assert default_preset_id(data, UserSettings(default_preset="deleted")) == "beginner"


# ── the Settings page ───────────────────────────────────────────────────────

def test_settings_lists_builtin_presets_and_new_link(client):
    r = client.get("/settings")
    assert r.status_code == 200
    for name in ("Beginner", "Pure B/X", "AD&amp;D hybrid"):
        assert name in r.text
    assert 'action="/settings/presets/copy/beginner"' in r.text
    assert 'href="/settings?new=1"' in r.text
    # The list is not the editor: no rule form until a preset is opened.
    assert 'name="ac_system"' not in r.text
    # Built-ins are read-only: no edit or delete for them.
    assert "/settings/presets/beginner/delete" not in r.text
    assert "edit=beginner" not in r.text


def test_settings_shows_preset_summaries_not_tags(client):
    r = client.get("/settings")
    assert "Ascending AC" in r.text          # Beginner's choose-one summary
    # Each summary leads with the preset's content.
    assert "All core content" in r.text and "B/X content only" in r.text


def test_new_preset_editor_seeded_from_beginner(client):
    r = client.get("/settings?new=1")
    assert r.status_code == 200
    assert 'action="/settings/presets"' in r.text
    assert 'name="name"' in r.text
    m = re.search(r'<input[^>]*name="ac_system"[^>]*value="ascending"[^>]*>', r.text)
    assert m and "checked" in m.group(0)
    assert re.search(r'name="variable_weapon_damage"[^>]*\bchecked\b', r.text)
    assert "Strict Mode" not in r.text


def test_create_preset_round_trip(client):
    pid = create_preset(client, "Mine", reroll_1s_2s_hp_l1="on", encumbrance="detailed")
    us = load_user_settings(client._settings_path)
    preset = next(p for p in us.presets if p.id == pid)
    assert re.fullmatch(r"[0-9a-f]{32}", pid)
    assert preset.name == "Mine"
    assert preset.ruleset.ac_system == "ascending"
    assert preset.ruleset.reroll_1s_2s_hp_l1 is True
    assert preset.ruleset.encumbrance == "detailed"
    r = client.get("/settings?saved=1")
    assert "Mine" in r.text
    assert f'href="/settings?edit={pid}"' in r.text
    assert f'action="/settings/presets/{pid}/delete"' in r.text


def test_create_preset_blank_name_gets_a_name(client):
    client.post("/settings/presets", data={"name": "   "})
    [preset] = load_user_settings(client._settings_path).presets
    assert preset.name == "Untitled preset"


def test_edit_preset_round_trip(client):
    pid = create_preset(client, "Mine", secondary_skills="on")
    r = client.get(f"/settings?edit={pid}")
    assert r.status_code == 200
    assert f'action="/settings/presets/{pid}"' in r.text
    assert 'value="Mine"' in r.text
    assert re.search(r'name="secondary_skills"[^>]*\bchecked\b', r.text)

    r = client.post(f"/settings/presets/{pid}",
                    data={"name": "Renamed", "ac_system": "descending_matrix"})
    assert r.status_code == 303
    assert r.headers["location"] == "/settings?saved=1"
    [preset] = load_user_settings(client._settings_path).presets
    assert preset.id == pid and preset.name == "Renamed"
    assert preset.ruleset.ac_system == "descending_matrix"
    assert preset.ruleset.secondary_skills is False     # unticked on save


def test_delete_preset(client):
    keep = create_preset(client, "Keep")
    gone = create_preset(client, "Gone")
    r = client.post(f"/settings/presets/{gone}/delete")
    assert r.status_code == 303
    assert [p.id for p in load_user_settings(client._settings_path).presets] == [keep]
    assert "Gone" not in client.get("/settings").text


def test_copy_builtin_preset(client, data):
    r = client.post("/settings/presets/copy/pure_bx")
    assert r.status_code == 303
    [preset] = load_user_settings(client._settings_path).presets
    assert r.headers["location"] == f"/settings?edit={preset.id}"
    assert preset.name == "Copy of Pure B/X"
    assert preset.ruleset == resolve_preset(data, UserSettings(), "pure_bx").ruleset


def test_builtin_presets_cannot_be_edited_or_deleted(client):
    assert client.post("/settings/presets/beginner", data={"name": "x"}).status_code == 404
    assert client.post("/settings/presets/beginner/delete").status_code == 404
    assert client.get("/settings?edit=beginner").status_code == 404
    assert load_user_settings(client._settings_path) == UserSettings()


def test_unknown_ids_are_404(client):
    assert client.post("/settings/presets/nope", data={"name": "x"}).status_code == 404
    assert client.post("/settings/presets/nope/delete").status_code == 404
    assert client.post("/settings/presets/copy/nope").status_code == 404
    assert client.get("/settings?edit=nope").status_code == 404


def test_old_post_settings_route_is_gone(client):
    assert client.post("/settings", data={"ac_system": "ascending"}).status_code in (404, 405)


def test_settings_page_with_old_shape_file_renders(client):
    client._settings_path.write_text(json.dumps({"ruleset": {"ascending_ac": True}}),
                                     encoding="utf-8")
    r = client.get("/settings")
    assert r.status_code == 200
    assert "Beginner" in r.text


# ── The default preset ──────────────────────────────────────────────────────

def test_make_default_sets_the_default(client, data):
    pid = create_preset(client, "Mine")
    r = client.post(f"/settings/default/{pid}")
    assert r.status_code == 303 and r.headers["location"] == "/settings?default=1"
    assert load_user_settings(client._settings_path).default_presets == {"ose": pid}
    # Built-ins can be the default too.
    client.post("/settings/default/pure_bx")
    assert load_user_settings(client._settings_path).default_presets == {"ose": "pure_bx"}


def test_make_default_unknown_is_404(client):
    assert client.post("/settings/default/nope").status_code == 404


def test_settings_marks_the_default(client):
    r = client.get("/settings")
    # One seal (Beginner), a "Make default" button on every other built-in.
    assert r.text.count("is-default") == 1
    assert 'action="/settings/default/adnd_hybrid"' in r.text
    assert 'action="/settings/default/beginner"' not in r.text


def test_deleting_the_default_falls_back_to_beginner(client, data):
    pid = create_preset(client, "Mine")
    client.post(f"/settings/default/{pid}")
    assert default_preset_id(data, load_user_settings(client._settings_path)) == pid
    client.post(f"/settings/presets/{pid}/delete")
    assert default_preset_id(data, load_user_settings(client._settings_path)) == "beginner"
    # And a new character starts from Beginner, without a 500.
    r = client.get("/wizard/new")
    assert r.status_code == 303
    draft_id = r.headers["location"].split("/")[2]
    beginner = resolve_preset(data, UserSettings(), "beginner").ruleset
    assert load_draft(draft_id, client._drafts_dir)["ruleset"] == beginner.model_dump()


def test_new_character_uses_the_default_preset(client, data):
    pid = create_preset(client, "Mine", encumbrance="detailed")
    client.post(f"/settings/default/{pid}")
    r = client.get("/wizard/new")
    draft_id = r.headers["location"].split("/")[2]
    rs = load_draft(draft_id, client._drafts_dir)["ruleset"]
    assert rs["ac_system"] == "ascending" and rs["encumbrance"] == "detailed"


def test_new_character_defaults_to_beginner(client, data):
    r = client.get("/wizard/new")
    draft_id = r.headers["location"].split("/")[2]
    beginner = resolve_preset(data, UserSettings(), "beginner").ruleset
    assert load_draft(draft_id, client._drafts_dir)["ruleset"] == beginner.model_dump()


# ── Hosted: each user's presets live in their own users/<uid>/settings.json ──

def _csrf(client, url="/settings"):
    r = client.get(url)
    assert r.status_code == 200, r.text
    return re.search(r'name="csrf" value="([^"]+)"', r.text).group(1)


def _hosted(tmp_path):
    from tests.test_share_routes import _make
    app, alice = _make(tmp_path)
    bob = TestClient(app)
    alice.post("/login/session", json={"idToken": "tok-alice"})
    bob.post("/login/session", json={"idToken": "tok-bob"})
    return alice, bob


def test_hosted_presets_are_per_user(tmp_path):
    alice, bob = _hosted(tmp_path)
    r = alice.post("/settings/presets", data={"name": "Alice's table", "csrf": _csrf(alice)},
                   follow_redirects=False)
    assert r.status_code == 303
    [preset] = load_user_settings(tmp_path / "users" / "uid-alice" / "settings.json").presets
    assert preset.name == "Alice's table"
    assert f'data-preset="{preset.id}"' in alice.get("/settings").text
    assert f'data-preset="{preset.id}"' not in bob.get("/settings").text
    assert bob.post(f"/settings/presets/{preset.id}/delete", data={"csrf": _csrf(bob)},
                    follow_redirects=False).status_code == 404


def test_hosted_preset_posts_require_csrf(tmp_path):
    alice, bob = _hosted(tmp_path)
    path = tmp_path / "users" / "uid-alice" / "settings.json"
    token = _csrf(alice)
    # Every preset form on the list and in the editor carries the token.
    page_text = alice.get("/settings").text
    assert 'action="/settings/presets/copy/beginner"' in page_text
    assert page_text.count('name="csrf"') >= 4          # one per built-in copy form
    assert 'name="csrf"' in alice.get("/settings?new=1").text

    for url in ("/settings/presets", "/settings/presets/copy/beginner"):
        for form in ({"name": "X"}, {"name": "X", "csrf": "wrong"}, {"name": "X", "csrf": _csrf(bob)}):
            assert alice.post(url, data=form, follow_redirects=False).status_code == 403
    assert load_user_settings(path).presets == []

    r = alice.post("/settings/presets", data={"name": "Mine", "csrf": token},
                   follow_redirects=False)
    assert r.status_code == 303
    [preset] = load_user_settings(path).presets
    assert 'name="csrf"' in alice.get(f"/settings?edit={preset.id}").text
    assert alice.post(f"/settings/presets/{preset.id}", data={"name": "Renamed"},
                      follow_redirects=False).status_code == 403
    assert alice.post(f"/settings/presets/{preset.id}/delete",
                      follow_redirects=False).status_code == 403
    assert [p.name for p in load_user_settings(path).presets] == ["Mine"]
    assert alice.post(f"/settings/presets/{preset.id}", data={"name": "Renamed", "csrf": token},
                      follow_redirects=False).status_code == 303
    assert alice.post("/settings/presets/copy/beginner", data={"csrf": token},
                      follow_redirects=False).status_code == 303
    assert alice.post(f"/settings/presets/{preset.id}/delete", data={"csrf": token},
                      follow_redirects=False).status_code == 303
    assert [p.name for p in load_user_settings(path).presets] == ["Copy of Beginner"]


def test_local_settings_have_no_csrf_token(client):
    assert 'name="csrf"' not in client.get("/settings").text
    assert 'name="csrf"' not in client.get("/settings?new=1").text


def test_old_shape_preset_is_upgraded_not_dropped(tmp_path):
    path = tmp_path / "settings.json"
    old = {"id": "o", "name": "Old", "ruleset": {
        "ascending_ac": True, "disabled_content": ["carcass_crawler_3:classes"]}}
    path.write_text(json.dumps({"presets": [old]}), encoding="utf-8")
    [preset] = load_user_settings(path).presets
    assert preset.ruleset.ac_system == "ascending"
    assert "carcass_crawler_3" not in preset.ruleset.content_sources
    assert "carcass_crawler_1" in preset.ruleset.content_sources
