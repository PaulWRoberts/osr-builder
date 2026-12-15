"""The public tier: a grant that sees the safe view of OSE (aose/data/public.py)
instead of the books' text, and never a private source or Dolmenwood. Off
unless AOSE_PUBLIC_TIER is set (``AuthConfig.public_tier``).

These tests run on a copy of the data whose OSE pack keeps Carcass Crawler
private (tests/restricted.py), so there is private content to refuse."""
from __future__ import annotations

import dataclasses
import json

from fastapi.testclient import TestClient

from aose.characters import access
from aose.characters.database import HostedCharacters
from aose.characters.storage import list_character_ids, load_character, save_character
from aose.data.games import Games, view_lacks
from aose.models.character import CharacterSpec
from aose.paths import PROJECT_ROOT
from aose.web.app import create_app
from aose.web.auth.verify import FakeVerifier, VerifiedUser
from tests.conftest import give_username
from tests.restricted import restricted_data_root
from tests.test_access import _config

OSE_HOST = "ose.test"
DW_HOST = "dw.test"
SITES = {OSE_HOST: "ose", DW_HOST: "dolmenwood"}
SPA = {"X-AOSE-SPA": "1"}
USERS = {
    "tok-pat": VerifiedUser(uid="uid-pat", email="pat@example.org", email_verified=True),
    "tok-fay": VerifiedUser(uid="uid-fay", email="fay@example.org", email_verified=True),
}
# Book text from the dwarf race: the full view shows it, the safe view never.
BOOK_TEXT = "has a 2-in-6 chance to detect new construction"


def _app(tmp_path, *, public_tier=True, sites=None, data_root=None, public_sites=None):
    (tmp_path / "whitelist.txt").write_text("", encoding="utf-8")
    config = dataclasses.replace(_config(tmp_path), public_tier=public_tier)
    app = create_app(games=Games.load(data_root or restricted_data_root(),
                                      available=["ose", "dolmenwood"]),
                     auth_config=config, auth_verifier=FakeVerifier(USERS),
                     examples_dir=PROJECT_ROOT / "examples", sites=sites or {},
                     public_sites=public_sites)
    with app.state.database.transaction() as conn:
        access.grant(conn, "pat@example.org", packs=["ose"], tier="public", actor="test")
        access.grant(conn, "fay@example.org", packs=["*"], tier="full", actor="test")
    give_username(app.state.database, "uid-pat", "Pat")
    give_username(app.state.database, "uid-fay", "Fay")
    return app


def _sign_in(app, token, host="testserver"):
    client = TestClient(app, base_url=f"http://{host}", follow_redirects=False)
    response = client.post("/login/session", json={"idToken": token})
    return client, response


def _thorin(app, uid):
    owner = HostedCharacters(app.state.database, uid)
    return next(c for c in list_character_ids(owner) if load_character(c, owner).name == "Thorin")


def _store(app, uid, spec: CharacterSpec) -> str:
    owner = HostedCharacters(app.state.database, uid, app.state.games)
    return save_character("c" + "0" * 31, spec, owner)


def _acolyte() -> CharacterSpec:
    data = json.loads((PROJECT_ROOT / "examples" / "thorin.json").read_text(encoding="utf-8"))
    data["name"] = "Brother Ash"
    data["race_id"] = "human"
    data["classes"] = [{"class_id": "acolyte", "level": 1, "xp": 0, "hp_rolls": [4]}]
    return CharacterSpec.model_validate(data)


def test_a_public_grant_is_refused_while_the_tier_is_off(tmp_path):
    app = _app(tmp_path, public_tier=False)
    _, response = _sign_in(app, "tok-pat")
    assert response.status_code == 403 and response.json() == {"error": "not invited"}


def test_the_public_tier_sees_names_and_numbers_but_no_book_text(tmp_path):
    app = _app(tmp_path)
    pat, signed = _sign_in(app, "tok-pat")
    assert signed.status_code == 200
    thorin = _thorin(app, "uid-pat")
    safe = pat.get(f"/character/{thorin}", headers=SPA)
    assert safe.status_code == 200
    body = safe.text
    assert "Detect Construction Tricks" in body       # the feature's name stays
    assert BOOK_TEXT not in body                      # its text doesn't
    assert "See Old-School Essentials" in body
    # Full access, same character data: the text is there, and the numbers match.
    fay, _ = _sign_in(app, "tok-fay")
    fay_thorin = _thorin(app, "uid-fay")
    full = fay.get(f"/character/{fay_thorin}", headers=SPA)
    assert BOOK_TEXT in full.text
    for key in ("ac_ascending", "max_hp", "saves", "attacks"):
        assert safe.json()["data"]["sheet"][key] == full.json()["data"]["sheet"][key], key


def test_a_character_with_private_content_is_refused_whole(tmp_path):
    app = _app(tmp_path)
    pat, _ = _sign_in(app, "tok-pat")
    cid = _store(app, "uid-pat", _acolyte())
    page = pat.get(f"/character/{cid}")
    assert page.status_code == 403 and "isn't available on this site" in page.text
    assert pat.get(f"/character/{cid}", headers=SPA).status_code == 403
    cards = pat.get("/", headers=SPA).json()["data"]["characters"]
    card = next(c for c in cards if c["id"] == cid)
    assert card["unavailable"] and card["name"] == "Brother Ash"
    assert "Acolyte" not in json.dumps(cards)
    # Nothing was saved through the view: the stored spec still names its class.
    owner = HostedCharacters(app.state.database, "uid-pat")
    with app.state.database.connect() as conn:
        stored = conn.execute("SELECT spec FROM characters WHERE id = ?", (cid,)).fetchone()[0]
    assert '"acolyte"' in stored and owner is not None


def test_importing_private_content_is_refused(tmp_path):
    app = _app(tmp_path)
    pat, _ = _sign_in(app, "tok-pat")
    body = _acolyte().model_dump_json().encode()
    response = pat.post("/import", files={"file": ("ash.json", body, "application/json")})
    assert response.status_code == 403


def test_the_public_tier_never_reaches_dolmenwood(tmp_path):
    app = _app(tmp_path, sites=SITES)
    pat, signed = _sign_in(app, "tok-pat", DW_HOST)
    assert pat.get("/").status_code == 403
    ose, _ = _sign_in(app, "tok-pat", OSE_HOST)
    assert ose.get("/").status_code == 200


def test_view_lacks_spots_private_classes_and_rules():
    games = Games.load(restricted_data_root(), available=["ose", "dolmenwood"])
    view = games.public_registry()
    thorin = CharacterSpec.model_validate_json(
        (PROJECT_ROOT / "examples" / "thorin.json").read_text(encoding="utf-8"))
    assert not view_lacks(thorin, view)
    assert view_lacks(_acolyte(), view)
    slots = thorin.model_copy(update={"ruleset": thorin.ruleset.model_copy(
        update={"encumbrance": "slots"})})
    assert view_lacks(slots, view)
    ysolde = CharacterSpec.model_validate_json(
        (PROJECT_ROOT / "examples" / "ysolde_fennick.json").read_text(encoding="utf-8"))
    assert view_lacks(ysolde, view)
    assert not view_lacks(_acolyte(), games)  # the full registry lacks nothing


def _campaign(app, campaign_id, character_id):
    from aose.campaigns.repository import ensure_schema
    ensure_schema(app.state.database)
    with app.state.database.transaction() as conn:
        conn.execute("""INSERT INTO campaigns(id, name, referee_uid, status, ruleset, game)
            VALUES (?, 'Test', 'uid-fay', 'active', '{}', 'ose')""", (campaign_id,))
        for uid, name, member in (("uid-fay", "Fay", "m1" + campaign_id),
                                  ("uid-pat", "Pat", "m2" + campaign_id)):
            conn.execute("INSERT INTO members(campaign_id, uid, display_name, id) VALUES (?,?,?,?)",
                         (campaign_id, uid, name, member))
        conn.execute("INSERT INTO assignments(id, campaign_id, character_id) VALUES (?,?,?)",
                     ("a" + campaign_id, campaign_id, character_id))


def test_a_campaign_with_private_content_is_refused_to_the_public_tier(tmp_path):
    app = _app(tmp_path)
    pat, _ = _sign_in(app, "tok-pat")
    fay, _ = _sign_in(app, "tok-fay")
    ash = _store(app, "uid-fay", _acolyte())
    _campaign(app, "camp1", ash)
    _campaign(app, "camp2", _thorin(app, "uid-fay"))
    refused = pat.get("/campaigns/camp1", headers=SPA)
    assert refused.status_code == 403 and "isn't available" in refused.json()["detail"]
    assert pat.get("/campaigns/camp1/activity", headers=SPA).status_code == 403
    assert pat.get("/campaigns/camp2", headers=SPA).status_code == 200
    assert fay.get("/campaigns/camp1", headers=SPA).status_code == 200


def test_a_portrait_the_view_lacks_refuses_nothing_and_falls_back():
    """A portrait is cosmetic: one of a private race (the CC changeling) never
    makes the public view refuse the character; it shows the race's default."""
    from aose.engine.portraits import character_portrait
    games = Games.load(restricted_data_root(), available=["ose"])
    view = games.public_registry()
    thorin = CharacterSpec.model_validate_json(
        (PROJECT_ROOT / "examples" / "thorin.json").read_text(encoding="utf-8"))
    thorin.portrait = "changeling-female"
    assert "changeling-female" not in view.get("ose").portraits
    assert not view_lacks(thorin, view)
    assert character_portrait(thorin, view.get("ose")).id == "dwarf-male"


# ── The real pack: every Necrotic Gnome book, and the licence's notices ─────

NOTICE = "This is an independent product not affiliated with Necrotic Gnome."


def test_the_public_site_carries_its_own_title_and_the_licence_notices(tmp_path):
    """The OSE Third-Party License: a title without "OSE", the trademark
    note, and "Requires Old-School Essentials"; full access keeps its own."""
    from aose.paths import DATA_ROOT
    app = _app(tmp_path, data_root=DATA_ROOT)
    pat, _ = _sign_in(app, "tok-pat")
    fay, _ = _sign_in(app, "tok-fay")
    game = pat.get("/", headers=SPA).json()["game"]
    assert "OSE" not in game["title"] and "Old-School Essentials" not in game["title"]
    assert "Requires Old-School Essentials." in game["notices"]
    assert any(NOTICE in n for n in game["notices"])
    page = pat.get("/").text
    assert f"<title>Characters - {game['title']}</title>" in page and NOTICE in page
    full = fay.get("/", headers=SPA).json()["game"]
    assert full["title"] == "OSE Character Builder" and full["notices"] == []
    login = TestClient(app).get("/login").text
    assert game["title"] in login and NOTICE in login


def test_the_public_site_offers_carcass_crawler_with_page_pointers(tmp_path):
    from aose.paths import DATA_ROOT
    app = _app(tmp_path, data_root=DATA_ROOT)
    pat, _ = _sign_in(app, "tok-pat")
    cid = _store(app, "uid-pat", _acolyte())
    sheet = pat.get(f"/character/{cid}", headers=SPA)
    assert sheet.status_code == 200
    assert "Acolyte" in sheet.text and "See Carcass Crawler Issue 1, p. 6." in sheet.text


# A public site beside the full one (AOSE_SITES "builder.test=ose:public").
PUBLIC_HOST = "builder.test"
PUBLIC_SITES = {PUBLIC_HOST: "ose", **SITES}


def test_a_public_site_shows_everyone_the_safe_view(tmp_path):
    """Full access on the public site sees the safe view; the same account on
    the full site sees the book text. Public-tier accounts get in even with
    AOSE_PUBLIC_TIER off."""
    app = _app(tmp_path, public_tier=False, sites=PUBLIC_SITES, public_sites={PUBLIC_HOST})
    fay, signed = _sign_in(app, "tok-fay", PUBLIC_HOST)
    assert signed.status_code == 200
    thorin = _thorin(app, "uid-fay")
    safe = fay.get(f"/character/{thorin}", headers=SPA)
    assert safe.status_code == 200
    assert "Detect Construction Tricks" in safe.text and BOOK_TEXT not in safe.text
    full_site, _ = _sign_in(app, "tok-fay", OSE_HOST)
    full = full_site.get(f"/character/{thorin}", headers=SPA)
    assert BOOK_TEXT in full.text
    assert safe.json()["data"]["sheet"]["max_hp"] == full.json()["data"]["sheet"]["max_hp"]
    pat, signed = _sign_in(app, "tok-pat", PUBLIC_HOST)
    assert signed.status_code == 200
    assert pat.get("/").status_code == 200


def test_beside_a_public_site_the_full_site_refuses_the_public_tier(tmp_path):
    """With a public site, the OSE site is full-only: a public grant can't sign
    in there or use an old session, even with AOSE_PUBLIC_TIER on."""
    from aose.paths import DATA_ROOT
    app = _app(tmp_path, sites=PUBLIC_SITES, public_sites={PUBLIC_HOST}, data_root=DATA_ROOT)
    _, signed = _sign_in(app, "tok-pat", OSE_HOST)
    assert signed.status_code == 403 and signed.json() == {"error": "not invited"}
    pat = TestClient(app, base_url=f"http://{OSE_HOST}", follow_redirects=False)
    with app.state.database.transaction() as conn:   # an old session from before
        access.grant(conn, "pat@example.org", packs=["ose"], tier="full", actor="test")
    assert pat.post("/login/session", json={"idToken": "tok-pat"}).status_code == 200
    with app.state.database.transaction() as conn:
        access.grant(conn, "pat@example.org", packs=["ose"], tier="public", actor="test")
    assert pat.get("/").status_code == 403
    # No public product on the full site's sign-in page; the public site has it.
    assert NOTICE not in TestClient(app, base_url=f"http://{OSE_HOST}").get("/login").text
    assert NOTICE in TestClient(app, base_url=f"http://{PUBLIC_HOST}").get("/login").text


def test_public_sites_parse_and_redirects_prefer_the_full_site():
    from aose.paths import DATA_ROOT
    from aose.web.sites import SitesError, host_for_game, parse_sites, public_sites, view_for
    games = Games.load(DATA_ROOT)
    value = "builder.test=ose:public,ose.test=ose,dw.test=dolmenwood"
    sites = parse_sites(value, games)
    assert sites == {"builder.test": "ose", "ose.test": "ose", "dw.test": "dolmenwood"}
    assert public_sites(value) == {"builder.test"}
    assert host_for_game(sites, "ose", public_sites(value)) == "ose.test"
    assert host_for_game({"builder.test": "ose"}, "ose", {"builder.test"}) == "builder.test"
    try:
        parse_sites("a.test=ose:secret", games)
        raise AssertionError("expected SitesError")
    except SitesError:
        pass
    assert view_for("full", site_public=True, full_only=False, public_tier_on=False) is True
    assert view_for("public", site_public=False, full_only=True, public_tier_on=True) is None
    assert view_for("public", site_public=False, full_only=False, public_tier_on=True) is True
    assert view_for("full", site_public=False, full_only=True, public_tier_on=True) is False


def test_a_public_site_builds_the_public_view_at_startup(monkeypatch, tmp_path):
    """Building the view takes seconds; done on the first /login it outlasted
    the deploy's smoke check, so an environment-configured app builds it first."""
    from aose.paths import DATA_ROOT
    games = Games.load(DATA_ROOT, available=["ose"])
    monkeypatch.setenv("AOSE_SITES", "a.test=ose:public")
    monkeypatch.setenv("AOSE_STATE_DIR", str(tmp_path))
    create_app(games=games)
    assert getattr(games, "_public", False) not in (False, None)
