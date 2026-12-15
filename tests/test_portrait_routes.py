"""Portrait routes: serving a game's library, choosing a portrait on the
sheet and at the wizard's identity step."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_draft
from aose.characters.storage import load_character, save_character
from aose.paths import game_dir
from aose.web.app import create_app
from tests.test_wizard_identity import _drive_to_identity, _make_client

SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}
EXAMPLES = game_dir("ose").parents[1] / "examples"


def _client(tmp_path, sites=None):
    chars = tmp_path / "characters"
    save_character("thorin", load_character("thorin", EXAMPLES), chars)
    app = create_app(games_root=game_dir("ose").parent, characters_dir=chars,
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES, seed_from_examples=False, sites=sites)
    client = TestClient(app, follow_redirects=False)
    client.chars = chars
    return client


@pytest.fixture
def client(tmp_path):
    return _client(tmp_path)


def _sheet(client):
    r = client.get("/character/thorin", headers=SPA)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def test_a_portrait_is_served_as_a_cacheable_webp(client):
    r = client.get("/portraits/ose/dwarf-male.webp")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/webp"
    assert r.headers["cache-control"] == "private, max-age=31536000, immutable"
    assert r.content[:4] == b"RIFF"
    assert client.get("/portraits/dolmenwood/breggle-male.thumb.webp").status_code == 200


@pytest.mark.parametrize("path", [
    "/portraits/dolmenwood/dwarf-male.webp",      # an OSE portrait under the other game
    "/portraits/ose/breggle-male.webp",           # and the other way round
    "/portraits/ose/portraits.yaml",              # the manifest isn't a portrait
    "/portraits/ose/dwarf-male.png",
    "/portraits/ose/..%2Fgame.yaml",
    "/portraits/nogame/dwarf-male.webp",
])
def test_only_a_listed_file_of_the_games_own_library_is_served(client, path):
    assert client.get(path).status_code == 404


def test_a_single_game_site_serves_no_other_games_portraits(tmp_path):
    client = _client(tmp_path, sites={"testserver": "ose"})
    assert client.get("/portraits/ose/dwarf-male.webp").status_code == 200
    assert client.get("/portraits/dolmenwood/breggle-male.webp").status_code == 404


def test_the_sheet_shows_the_race_default_then_a_pick(client):
    data = _sheet(client)
    assert data["portrait"]["id"] == "dwarf-male"
    assert data["portrait"]["url"].startswith("/portraits/ose/dwarf-male.webp?v=")
    ids = [p["id"] for p in data["portraits"]]
    assert ids[:3] == ["dwarf-male", "dwarf-female", "dwarf-female-bearded"]
    assert all(p["own"] for p in data["portraits"][:3]) and not data["portraits"][3]["own"]
    assert not any(i.startswith("breggle") for i in ids)

    r = client.post("/character/thorin/portrait", data={"portrait": "elf-female"})
    assert r.status_code == 303 and r.headers["location"] == "/character/thorin"
    assert load_character("thorin", client.chars).portrait == "elf-female"
    assert _sheet(client)["portrait"]["id"] == "elf-female"


@pytest.mark.parametrize("pick", ["breggle-male", "nobody", ""])
def test_a_pick_outside_the_games_library_is_refused(client, pick):
    assert client.post("/character/thorin/portrait", data={"portrait": pick}).status_code == 400
    assert load_character("thorin", client.chars).portrait is None


def _identity_form(**extra):
    return {"name": "Gimli", "alignment": "law", **extra}


def test_the_wizard_offers_the_race_first_and_keeps_a_pick(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _drive_to_identity(client, race="dwarf")
    data = client.get(f"/wizard/{draft_id}/identity", headers=SPA).json()["data"]
    assert data["portrait_selected"] == "dwarf-male"
    assert [p["id"] for p in data["portraits"][:2]] == ["dwarf-male", "dwarf-female"]

    r = client.post(f"/wizard/{draft_id}/identity", data=_identity_form(portrait="dwarf-female"))
    assert r.status_code == 303
    draft = load_draft(draft_id, client._drafts_dir)
    assert draft["portrait"] == "dwarf-female" and draft["portrait_race"] == "dwarf"
    data = client.get(f"/wizard/{draft_id}/identity", headers=SPA).json()["data"]
    assert data["portrait_selected"] == "dwarf-female"


def test_the_race_default_stores_nothing(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _drive_to_identity(client, race="dwarf")
    client.post(f"/wizard/{draft_id}/identity", data=_identity_form(portrait="dwarf-male"))
    assert "portrait" not in load_draft(draft_id, client._drafts_dir)
    assert client.post(f"/wizard/{draft_id}/identity",
                       data=_identity_form(portrait="nobody")).status_code == 400


def test_a_race_change_drops_the_pick(tmp_path):
    from aose.web.wizard import _draft_portrait

    client = _make_client(tmp_path)
    draft_id = _drive_to_identity(client, race="dwarf")
    client.post(f"/wizard/{draft_id}/identity", data=_identity_form(portrait="dwarf-female"))
    draft = load_draft(draft_id, client._drafts_dir)
    assert _draft_portrait(draft) == "dwarf-female"
    draft["race_id"] = "elf"
    assert _draft_portrait(draft) is None


def test_a_pick_is_remembered_as_it_is_made(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _drive_to_identity(client, race="dwarf")
    r = client.post(f"/wizard/{draft_id}/picks/identity", json={"portrait": "gnome-female"})
    assert r.status_code == 204
    data = client.get(f"/wizard/{draft_id}/identity", headers=SPA).json()["data"]
    assert data["portrait_selected"] == "gnome-female"


def test_signed_in_portraits_keep_their_cache_header(tmp_path, monkeypatch):
    """Sign-in marks every response no-store, except a private cache header a
    route chose: portraits carry a fingerprint, so they may be kept."""
    from tests.twin import dev_client, twin_hosted_app

    client = dev_client(twin_hosted_app(tmp_path), monkeypatch, name="Referee")
    r = client.get("/portraits/ose/dwarf-male.webp")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "private, max-age=31536000, immutable"
    assert client.get("/").headers["cache-control"] == "private, no-store"


def test_a_race_change_through_the_wizard_brings_back_its_default(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _drive_to_identity(client, race="dwarf")
    client.post(f"/wizard/{draft_id}/identity", data=_identity_form(portrait="dwarf-female"))
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "halfling"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    client.post(f"/wizard/{draft_id}/hp/roll")
    client.post(f"/wizard/{draft_id}/hp")
    data = client.get(f"/wizard/{draft_id}/identity", headers=SPA).json()["data"]
    assert data["portrait_selected"] == "halfling-male"
    client.post(f"/wizard/{draft_id}/identity", data=_identity_form())
    client.post(f"/wizard/{draft_id}/equipment/roll-gold")
    client.post(f"/wizard/{draft_id}/equipment")
    location = client.post(f"/wizard/{draft_id}/finalize").headers["location"]
    character = load_character(location.rsplit("/", 1)[1], client._characters_dir)
    assert character.race_id == "halfling" and character.portrait is None
