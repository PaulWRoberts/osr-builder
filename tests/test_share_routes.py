from pathlib import Path

from fastapi.testclient import TestClient
from aose.characters.database import HostedCharacters
from aose.characters.storage import list_character_ids, load_character, save_character

from aose.web.app import create_app
from aose.web.auth.config import AuthConfig
from aose.web.auth.verify import FakeVerifier, VerifiedUser
from tests.conftest import give_username
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")


def test_print_render_has_no_forms_or_links():
    """Read-only is a property of this template, not of hidden buttons."""
    from aose.data.loader import GameData
    from aose.characters.storage import load_character
    from aose.sheet.view import build_sheet
    from aose.web.print_render import render_print_sheet

    game_data = GameData.load(DATA_DIR)
    example = sorted((PROJECT_ROOT / "examples").glob("*.json"))[0]
    spec = load_character(example.stem, PROJECT_ROOT / "examples")
    html = render_print_sheet(build_sheet(spec, game_data), game=game_data.game, auto_print=False)

    assert "<form" not in html
    assert "action=" not in html
    assert "href=" not in html
    assert "onload=" not in html


def test_print_render_shared_view_adds_a_banner_but_no_controls():
    from aose.data.loader import GameData
    from aose.characters.storage import load_character
    from aose.sheet.view import build_sheet
    from aose.web.print_render import render_print_sheet

    game_data = GameData.load(DATA_DIR)
    example = sorted((PROJECT_ROOT / "examples").glob("*.json"))[0]
    spec = load_character(example.stem, PROJECT_ROOT / "examples")
    html = render_print_sheet(build_sheet(spec, game_data), game=game_data.game, auto_print=False, shared_view=True)

    assert "Read-only shared view" in html
    assert "<form" not in html
    assert "href=" not in html


def _make(tmp_path, whitelist=("alice@gmail.com", "bob@example.org")):
    """An auth-on app with a fake verifier, all state under tmp_path."""
    (tmp_path / "whitelist.txt").write_text("\n".join(whitelist), encoding="utf-8")
    cfg = AuthConfig(
        session_secret="test-session-secret",
        whitelist_path=tmp_path / "whitelist.txt",
        users_root=tmp_path / "users",
        firebase_project_id="demo", firebase_api_key="k",
        firebase_auth_domain="demo.firebaseapp.com",
        use_emulator=True, emulator_host="localhost:9099", cookie_secure=False,
    )
    tokens = {
        "tok-alice": VerifiedUser(uid="uid-alice", email="alice@gmail.com", email_verified=True),
        "tok-bob": VerifiedUser(uid="uid-bob", email="bob@example.org", email_verified=True),
    }
    app = create_app(
        data_dir=DATA_DIR,
        auth_config=cfg,
        auth_verifier=FakeVerifier(tokens),
        examples_dir=PROJECT_ROOT / "examples",
    )
    # Both users have already chosen usernames, so they pass the /welcome gate.
    give_username(app.state.database, "uid-alice", "Alice")
    give_username(app.state.database, "uid-bob", "Bob")
    return app, TestClient(app)


def _alice_with_a_character(tmp_path):
    """Sign Alice in (which seeds her workspace from examples) and return a
    client plus one of her character ids."""
    app, client = _make(tmp_path)
    client.post("/login/session", json={"idToken": "tok-alice"})
    cids = list_character_ids(HostedCharacters(app.state.database, "uid-alice"))
    assert cids, "login should have seeded example characters"
    return app, client, cids[0]


def _owner_form(app, cid, uid="uid-alice", **fields):
    row = HostedCharacters(app.state.database, uid).row(cid)
    return {"revision": row["revision"], "character_identity": row["id"], **fields}




def _bob(app):
    bob = TestClient(app)
    bob.post("/login/session", json={"idToken": "tok-bob"})
    return bob


def _share(app, client, cid):
    resp = client.post(f"/character/{cid}/share/enable", data=_owner_form(app, cid),
                       follow_redirects=False)
    assert resp.status_code == 303


def _name(app, cid):
    return load_character(cid, HostedCharacters(app.state.database, "uid-alice")).name


def test_owner_sees_editable_sheet(tmp_path):
    _, client, cid = _alice_with_a_character(tmp_path)
    resp = client.get(f"/character/{cid}")
    assert resp.status_code == 200
    assert "Read-only shared view" not in resp.text
    assert f"/character/{cid}/share/enable" in resp.text


def test_anonymous_shared_link_asks_to_sign_in_and_comes_back(tmp_path):
    """Shared sheets are for signed-in users with a grant: an anonymous visit
    is sent to sign in, with the sheet as where to come back to."""
    app, client, cid = _alice_with_a_character(tmp_path)
    _share(app, client, cid)
    resp = TestClient(app, follow_redirects=False).get(f"/character/{cid}", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == f"/login?next=/character/{cid}"
    assert _name(app, cid) not in resp.text


def test_signed_in_shared_read_only(tmp_path):
    app, client, cid = _alice_with_a_character(tmp_path)
    _share(app, client, cid)
    resp = _bob(app).get(f"/character/{cid}", follow_redirects=False)
    assert resp.status_code == 200
    assert _name(app, cid) in resp.text
    assert "Read-only shared view" in resp.text
    assert resp.headers["Cache-Control"] == "private, no-store"


def test_shared_view_has_no_forms(tmp_path):
    app, client, cid = _alice_with_a_character(tmp_path)
    _share(app, client, cid)
    resp = _bob(app).get(f"/character/{cid}")
    assert resp.status_code == 200
    body = resp.text
    assert "<form" not in body
    assert "action=" not in body
    assert "href=" not in body


def test_anonymous_unshared_redirects_login(tmp_path):
    app, _, cid = _alice_with_a_character(tmp_path)
    anon = TestClient(app, follow_redirects=False)
    for path in (f"/character/{cid}", "/character/" + "f" * 32):
        resp = anon.get(path, follow_redirects=False)
        assert resp.status_code == 303
        assert resp.headers["location"] == f"/login?next={path}"


def test_anonymous_cannot_reach_subpaths_of_a_shared_character(tmp_path):
    app, client, cid = _alice_with_a_character(tmp_path)
    _share(app, client, cid)
    anon = TestClient(app, follow_redirects=False)
    for path in (f"/character/{cid}/print", f"/character/{cid}/export"):
        assert anon.get(path, follow_redirects=False).status_code == 303
    assert anon.post(f"/character/{cid}/xp", data={"amount": "5000"},
                     follow_redirects=False).status_code == 303


def test_signed_in_non_owner(tmp_path):
    app, client, cid = _alice_with_a_character(tmp_path)
    bob = _bob(app)
    gone = bob.get(f"/character/{cid}")
    assert gone.status_code == 404
    assert "This link is no longer available" in gone.text

    _share(app, client, cid)
    shared = bob.get(f"/character/{cid}")
    assert shared.status_code == 200
    assert "Read-only shared view" in shared.text
    assert "<form" not in shared.text


def test_non_owner_post_404(tmp_path):
    app, client, cid = _alice_with_a_character(tmp_path)
    _share(app, client, cid)
    owner = HostedCharacters(app.state.database, "uid-alice")
    before = load_character(cid, owner).model_dump()

    resp = _bob(app).post(f"/character/{cid}/xp", data=_owner_form(app, cid, amount="5000"),
                          follow_redirects=False)

    assert resp.status_code == 404
    assert load_character(cid, owner).model_dump() == before


def test_bob_cannot_disable_alices_share(tmp_path):
    from aose.characters import shares

    app, client, cid = _alice_with_a_character(tmp_path)
    _share(app, client, cid)
    _bob(app).post(f"/character/{cid}/share/disable", data=_owner_form(app, cid))
    assert shares.is_shared(app.state.database, "uid-alice", cid)


def test_disable_then_enable_same_url(tmp_path):
    app, client, cid = _alice_with_a_character(tmp_path)
    bob = _bob(app)
    _share(app, client, cid)
    assert bob.get(f"/character/{cid}").status_code == 200

    client.post(f"/character/{cid}/share/disable", data=_owner_form(app, cid))
    assert bob.get(f"/character/{cid}", follow_redirects=False).status_code == 404

    _share(app, client, cid)
    assert bob.get(f"/character/{cid}").status_code == 200


def test_deleted_shared_character_is_no_longer_readable(tmp_path):
    app, client, cid = _alice_with_a_character(tmp_path)
    _share(app, client, cid)
    client.post(f"/character/{cid}/delete", data=_owner_form(app, cid))
    assert TestClient(app, follow_redirects=False).get(f"/character/{cid}", follow_redirects=False).status_code == 303
    assert _bob(app).get(f"/character/{cid}").status_code == 404


def test_share_token_route_gone(tmp_path):
    app, client, cid = _alice_with_a_character(tmp_path)
    _share(app, client, cid)
    anon = TestClient(app, follow_redirects=False).get("/share/anything")
    assert anon.status_code == 303 and anon.headers["location"] == "/login"
    assert client.get("/share/anything").status_code == 404


def test_deleting_a_never_shared_character_does_not_error(tmp_path):
    app, client, cid = _alice_with_a_character(tmp_path)
    assert client.post(f"/character/{cid}/delete", data=_owner_form(app, cid),
                       follow_redirects=False).status_code == 303


def test_enable_on_a_missing_character_is_404(tmp_path):
    _, client, _cid = _alice_with_a_character(tmp_path)
    assert client.post("/character/no-such-character/share/enable").status_code == 404


def test_sheet_offers_share_when_not_yet_shared(tmp_path):
    _, client, cid = _alice_with_a_character(tmp_path)
    body = client.get(f"/character/{cid}").text
    assert f"/character/{cid}/share/enable" in body
    assert f"/character/{cid}/share/disable" not in body


def test_sheet_shows_the_address_and_stop_control_once_shared(tmp_path):
    app, client, cid = _alice_with_a_character(tmp_path)
    _share(app, client, cid)
    body = client.get(f"/character/{cid}").text
    assert f'data-path="/character/{cid}"' in body
    assert f"/character/{cid}/share/disable" in body
    assert f"/character/{cid}/share/enable" not in body
    assert "/share/" not in body.replace("/share/enable", "").replace("/share/disable", "")


def test_sharing_is_inert_when_auth_is_off(tmp_path):
    app = create_app(
        data_dir=DATA_DIR,
        auth_config=None,
        characters_dir=tmp_path / "characters",
        drafts_dir=tmp_path / "drafts",
        settings_path=tmp_path / "settings.json",
        seed_from_examples=True,
        examples_dir=PROJECT_ROOT / "examples",
    )
    client = TestClient(app)
    cid = sorted(p.stem for p in (tmp_path / "characters").glob("*.json"))[0]
    assert "/share/" not in client.get(f"/character/{cid}").text
    assert client.get("/share/anything").status_code == 404
    assert client.get("/character/" + "f" * 32).status_code == 404


def test_index_badges_only_the_shared_character(tmp_path):
    from aose.characters.storage import new_character_id

    app, client, cid = _alice_with_a_character(tmp_path)
    chars = HostedCharacters(app.state.database, "uid-alice")
    save_character(new_character_id(), load_character(cid, chars), chars)
    _share(app, client, cid)

    body = client.get("/").text
    assert len(list_character_ids(chars)) == 2
    assert body.count("char-shared") == 1


def test_index_has_no_badges_when_nothing_is_shared(tmp_path):
    _, client, _cid = _alice_with_a_character(tmp_path)
    assert "char-shared" not in client.get("/").text


def test_shared_print_shows_identity(tmp_path):
    app, client, cid = _alice_with_a_character(tmp_path)
    owner = HostedCharacters(app.state.database, "uid-alice")
    spec = load_character(cid, owner)
    spec.campaign = "Barrows"
    save_character(cid, spec, owner)
    _share(app, client, cid)
    body = _bob(app).get(f"/character/{cid}").text
    assert "Player: Alice" in body and "Campaign: Barrows" in body
