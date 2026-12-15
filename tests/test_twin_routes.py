"""Character routes and storage resolve the character's own game (Phase 0, Task 7)."""
import json

import pytest
from fastapi.testclient import TestClient

from aose.characters.database import HostedCharacters
from aose.characters.storage import list_character_ids, load_character, save_character
from aose.data.games import GameChangeError, Games, pinned_spec
from aose.data.loader import GameData
from aose.models import AnimalInstance, CoinStack, ItemInstance, Retainer
from aose.paths import game_dir
from aose.web.app import create_app
from tests.acquire_helpers import acquire_item
from tests.conftest import page_markup
from tests.twin import TWIN_ID, dev_client, spy, twin_client, twin_games, twin_hosted_app

NO_GAME = "This character belongs to a game this site doesn't have."


@pytest.fixture
def twin(tmp_path):
    client = twin_client(tmp_path)
    client.characters_dir = tmp_path / "characters"
    return client


def test_twin_sheet_routes_touch_only_twin(twin):
    cid = twin.twin_id
    spec = load_character(cid, twin.characters_dir)
    spec.classes[0].xp = 100000
    spec.coins = [c for c in spec.coins if c.denom != "gp"] + [CoinStack(denom="gp", count=500)]
    spec.items.append(ItemInstance(instance_id="torch1", catalog_id="torch"))
    spec.animals.append(AnimalInstance(instance_id="a1", catalog_id="mule"))
    save_character(cid, spec, twin.characters_dir)
    calls = spy(twin.app.state.games)

    assert twin.get(f"/character/{cid}").status_code == 200
    assert twin.post(f"/character/{cid}/rest/night").status_code == 200
    class_id = spec.classes[0].class_id
    assert twin.post(f"/character/{cid}/level-up/{class_id}/roll").status_code == 200
    assert acquire_item(twin, f"/character/{cid}", "torch", mode="buy").status_code == 200
    after_buy = load_character(cid, twin.characters_dir)
    assert sum(c.count for c in after_buy.coins if c.denom == "gp") < 500
    r = twin.post(f"/character/{cid}/inventory/move", data={
        "category": "item", "item_id": "torch1",
        "src_kind": "carried", "dest_kind": "animal", "dest_id": "a1"})
    assert r.status_code == 200
    assert twin.post(f"/character/{cid}/loadout/1/save").status_code == 200
    assert twin.post(f"/character/{cid}/loadout/1/apply").status_code == 200
    r = twin.post(f"/character/{cid}/retainer/add", data={
        "name": "Hob", "class_id": "fighter", "level": 1, "alignment": "neutral"})
    assert r.status_code == 200
    export = twin.get(f"/character/{cid}/export")
    assert export.status_code == 200
    assert json.loads(export.content)["ruleset"]["game"] == TWIN_ID

    assert set(calls) == {TWIN_ID}
    saved = load_character(cid, twin.characters_dir)
    assert saved.retainers and saved.retainers[0].spec.ruleset.game == TWIN_ID


def test_spec_and_game_applies_pins(tmp_path):
    games = twin_games(pinned_rules={"ac_system": "ascending"})
    client = twin_client(tmp_path, games=games)
    directory = tmp_path / "characters"
    spec = load_character(client.twin_id, directory)
    spec.ruleset = spec.ruleset.model_copy(update={"ac_system": "descending_thac0"})
    save_character(client.twin_id, spec, directory)
    assert load_character(client.twin_id, directory).ruleset.ac_system == "descending_thac0"

    from starlette.requests import Request
    from aose.web.routes import spec_and_game
    request = Request({"type": "http", "app": client.app, "headers": [], "state": {}})
    request.state.characters_dir = directory
    loaded, data = spec_and_game(request, client.twin_id)
    assert loaded.ruleset.ac_system == "ascending"
    assert data.game.id == TWIN_ID


def _payload(html):
    marker = '<script id="aose-initial" type="application/json">'
    start = html.index(marker) + len(marker)
    return json.loads(html[start:html.index("</script>", start)])


def test_index_names_classes_from_each_pack(twin):
    calls = spy(twin.app.state.games)
    payload = _payload(twin.get("/").text)
    rows = {c["id"]: c for c in payload["data"]["characters"]}
    assert rows[twin.ose_id]["class_name"] == "Fighter"
    assert rows[twin.twin_id]["class_name"] == "Fighter"
    assert {"ose", TWIN_ID} <= set(calls)


def test_save_refuses_game_change(twin):
    spec = load_character(twin.twin_id, twin.characters_dir)
    ose_spec = spec.model_copy(update={"ruleset": spec.ruleset.model_copy(update={"game": "ose"})})
    with pytest.raises(GameChangeError):
        save_character(twin.twin_id, ose_spec, twin.characters_dir)
    assert load_character(twin.twin_id, twin.characters_dir).ruleset.game == TWIN_ID


def test_game_change_answers_409_through_a_real_write(twin, monkeypatch):
    from aose.web import routes

    def flip(spec, data, amount):
        spec.ruleset = spec.ruleset.model_copy(update={"game": "ose"})

    monkeypatch.setattr(routes, "_grant_xp", flip)
    r = twin.post(f"/character/{twin.twin_id}/xp", data={"amount": 5}, follow_redirects=False)
    assert r.status_code == 409
    assert "cannot change game" in r.json()["detail"]
    assert load_character(twin.twin_id, twin.characters_dir).ruleset.game == TWIN_ID


def test_import_unknown_game_refused(twin):
    spec = load_character(twin.ose_id, twin.characters_dir).model_dump(mode="json")
    spec["ruleset"]["game"] = "nowhere"
    before = sorted(p.name for p in twin.characters_dir.iterdir())
    r = twin.post("/import", files={"file": ("x.json", json.dumps(spec), "application/json")})
    assert r.status_code == 400
    assert NO_GAME in r.text
    assert sorted(p.name for p in twin.characters_dir.iterdir()) == before


def test_import_game_not_loaded_in_registry(tmp_path):
    ose = GameData.load(game_dir("ose"))
    client = twin_client(tmp_path, games=Games.from_packs({"ose": ose}))
    spec = load_character(client.ose_id, tmp_path / "characters").model_dump(mode="json")
    spec["ruleset"]["game"] = "dolmenwood"
    before = sorted(p.name for p in (tmp_path / "characters").iterdir())
    r = client.post("/import", files={"file": ("x.json", json.dumps(spec), "application/json")})
    assert r.status_code == 400
    assert NO_GAME in r.text
    assert sorted(p.name for p in (tmp_path / "characters").iterdir()) == before


def test_import_game_not_available(tmp_path):
    games = twin_games()
    games = Games.from_packs({"ose": games.get("ose"), TWIN_ID: games.get(TWIN_ID)},
                             available=["ose"])
    client = twin_client(tmp_path, games=games)
    spec = load_character(client.twin_id, tmp_path / "characters").model_dump(mode="json")
    before = sorted(p.name for p in (tmp_path / "characters").iterdir())
    r = client.post("/import", files={"file": ("x.json", json.dumps(spec), "application/json")})
    assert r.status_code == 400
    assert NO_GAME in r.text
    assert sorted(p.name for p in (tmp_path / "characters").iterdir()) == before


def test_import_available_twin_succeeds(twin):
    spec = load_character(twin.twin_id, twin.characters_dir).model_dump(mode="json")
    before = set(list_character_ids(twin.characters_dir))
    r = twin.post("/import", files={"file": ("x.json", json.dumps(spec), "application/json")})
    assert r.status_code == 200
    (new_id,) = set(list_character_ids(twin.characters_dir)) - before
    assert load_character(new_id, twin.characters_dir).ruleset.game == TWIN_ID


def test_import_applies_pins(tmp_path):
    client = twin_client(tmp_path, games=twin_games(pinned_rules={"ac_system": "ascending"}))
    directory = tmp_path / "characters"
    spec = load_character(client.twin_id, directory).model_dump(mode="json")
    spec["ruleset"]["ac_system"] = "descending_thac0"
    before = set(list_character_ids(directory))
    r = client.post("/import", files={"file": ("x.json", json.dumps(spec), "application/json")})
    assert r.status_code == 200
    (new_id,) = set(list_character_ids(directory)) - before
    assert load_character(new_id, directory).ruleset.ac_system == "ascending"


def test_import_non_mapping_ruleset_is_a_400(twin):
    spec = load_character(twin.ose_id, twin.characters_dir).model_dump(mode="json")
    spec["ruleset"] = "ose"
    r = twin.post("/import", files={"file": ("x.json", json.dumps(spec), "application/json")})
    assert r.status_code == 400


def _ose_only_with_dolmenwood_character(tmp_path):
    ose = GameData.load(game_dir("ose"))
    games = Games.from_packs({"ose": ose})
    characters = tmp_path / "characters"
    app = create_app(games=games, characters_dir=characters, drafts_dir=tmp_path / "drafts",
                     settings_path=tmp_path / "settings.json",
                     examples_dir=tmp_path / "examples", seed_from_examples=False)
    from aose.paths import PROJECT_ROOT
    raw = json.loads((PROJECT_ROOT / "examples" / "thorin.json").read_text(encoding="utf-8"))
    raw["ruleset"]["game"] = "dolmenwood"
    characters.mkdir(parents=True, exist_ok=True)
    (characters / "ghost.json").write_text(json.dumps(raw), encoding="utf-8")
    return TestClient(app, follow_redirects=True)


def test_index_lists_character_without_pack(tmp_path):
    client = _ose_only_with_dolmenwood_character(tmp_path)
    r = client.get("/")
    assert r.status_code == 200
    markup = page_markup(r.text)
    assert "Game not available on this site" in markup
    assert "Thorin" in markup
    assert "Game not available on this site · " not in markup


def test_character_routes_404_without_pack(tmp_path):
    client = _ose_only_with_dolmenwood_character(tmp_path)
    for method, path in (("get", "/character/ghost"), ("post", "/character/ghost/rest/night"),
                         ("get", "/character/ghost/export"), ("get", "/character/ghost/print")):
        r = getattr(client, method)(path)
        assert r.status_code == 404, path
        assert NO_GAME in r.text, path


def test_twin_training_routes_use_the_twin_pack(twin, monkeypatch):
    """The Training routes (merged from main after Task 7) hand the engine the
    character's own pack, and the whole flow touches only the twin game."""
    from aose.engine import training
    cid = twin.twin_id
    spec = load_character(cid, twin.characters_dir)
    spec.ruleset = spec.ruleset.model_copy(update={"training": True})
    entry = spec.classes[0]
    entry.xp = twin.app.state.games.get(TWIN_ID).classes[entry.class_id].progression[2].xp_required
    spec.coins = [CoinStack(denom="gp", count=1000)]
    save_character(cid, spec, twin.characters_dir)
    calls = spy(twin.app.state.games)
    seen = []
    real = {n: getattr(training, n) for n in
            ("start_training", "train_week", "set_weeks", "abandon_training")}

    def watch(name):
        def wrapped(spec, data, *args, **kwargs):
            seen.append((name, data.game.id))
            return real[name](spec, data, *args, **kwargs)
        return wrapped

    for name in real:
        monkeypatch.setattr(training, name, watch(name))
    base = f"/character/{cid}/training/{entry.class_id}"
    for path, form in (("start", {"method": "mentor"}), ("weeks", {"weeks": 2}),
                       ("week", {}), ("abandon", {})):
        r = twin.post(f"{base}/{path}", data=form, follow_redirects=False)
        assert r.status_code == 303, (path, r.text)
    assert seen == [(n, TWIN_ID) for n in
                    ("start_training", "set_weeks", "train_week", "abandon_training")]
    assert set(calls) == {TWIN_ID}
    saved = load_character(cid, twin.characters_dir)
    assert saved.classes[0].training is None
    assert sum(c.count for c in saved.coins if c.denom == "gp") == 600


def test_unreadable_local_file_counts_as_no_prior_game(twin):
    spec = load_character(twin.twin_id, twin.characters_dir)
    path = twin.characters_dir / f"{twin.twin_id}.json"
    path.write_text("{ not json", encoding="utf-8")
    save_character(twin.twin_id, spec, twin.characters_dir)
    assert load_character(twin.twin_id, twin.characters_dir).ruleset.game == TWIN_ID


def test_spec_and_game_pins_every_retainer(tmp_path):
    client = twin_client(tmp_path, games=twin_games(pinned_rules={"ac_system": "ascending"}))
    directory = tmp_path / "characters"
    assert client.post(f"/character/{client.twin_id}/retainer/add", data={
        "name": "Hob", "class_id": "fighter", "level": 1, "alignment": "neutral"}).status_code == 200
    spec = load_character(client.twin_id, directory)
    spec.ruleset = spec.ruleset.model_copy(update={"ac_system": "descending_thac0"})
    spec.retainers[0].spec.ruleset = spec.retainers[0].spec.ruleset.model_copy(
        update={"ac_system": "descending_thac0"})
    save_character(client.twin_id, spec, directory)

    from starlette.requests import Request
    from aose.web.routes import spec_and_game
    request = Request({"type": "http", "app": client.app, "headers": [], "state": {}})
    request.state.characters_dir = directory
    loaded, _ = spec_and_game(request, client.twin_id)
    assert loaded.ruleset.ac_system == "ascending"
    assert loaded.retainers[0].spec.ruleset.ac_system == "ascending"


def test_pinned_spec_copies_and_pins_spec_and_retainers(tmp_path):
    client = twin_client(tmp_path, games=twin_games(pinned_rules={"ac_system": "ascending"}))
    directory = tmp_path / "characters"
    client.post(f"/character/{client.twin_id}/retainer/add", data={
        "name": "Hob", "class_id": "fighter", "level": 1, "alignment": "neutral"})
    spec = load_character(client.twin_id, directory)
    spec.ruleset = spec.ruleset.model_copy(update={"ac_system": "descending_thac0"})
    data = client.app.state.games.get(TWIN_ID)
    result = pinned_spec(spec, data)
    assert result.ruleset.ac_system == "ascending"
    assert result.retainers[0].spec.ruleset.ac_system == "ascending"
    assert spec.ruleset.ac_system == "descending_thac0"   # the original is untouched


def _with_ose_retainer(spec):
    """``spec`` (a twin character) employing an OSE retainer: a mixed spec."""
    npc = spec.model_copy(update={"name": "Hob", "retainers": [],
                                  "ruleset": spec.ruleset.model_copy(update={"game": "ose"})})
    return spec.model_copy(update={"retainers": [Retainer(id="hob", spec=npc, loyalty=7)]})


def test_pinned_spec_refuses_a_retainer_of_another_game(twin):
    """Characters never mix: a retainer of another game is refused, not moved."""
    spec = _with_ose_retainer(load_character(twin.twin_id, twin.characters_dir))
    with pytest.raises(GameChangeError):
        pinned_spec(spec, twin.app.state.games.get(TWIN_ID))
    assert spec.retainers[0].spec.ruleset.game == "ose"


def test_import_refuses_a_retainer_of_another_game(twin):
    spec = _with_ose_retainer(load_character(twin.twin_id, twin.characters_dir))
    raw = spec.model_dump(mode="json")
    assert raw["ruleset"]["game"] == TWIN_ID and "game" not in raw["retainers"][0]["spec"]["ruleset"]
    before = sorted(p.name for p in twin.characters_dir.iterdir())
    r = twin.post("/import", files={"file": ("x.json", json.dumps(raw), "application/json")},
                  follow_redirects=False)
    assert r.status_code == 409, r.text
    assert "cannot take the pins" in r.json()["detail"]
    assert sorted(p.name for p in twin.characters_dir.iterdir()) == before


def test_hosted_save_refuses_game_change_and_foreign_id_is_not_found(tmp_path, monkeypatch):
    app = twin_hosted_app(tmp_path)
    alice = dev_client(app, monkeypatch, "Alice")
    assert alice.get("/").status_code == 200
    owner = HostedCharacters(app.state.database, "dev-alice", app.state.games)
    (cid,) = list_character_ids(owner)[:1]
    spec = load_character(cid, owner)
    moved = spec.model_copy(update={"ruleset": spec.ruleset.model_copy(update={"game": TWIN_ID})})
    with pytest.raises(GameChangeError):
        save_character(cid, moved, owner)
    assert load_character(cid, owner).ruleset.game == "ose"
    stranger = HostedCharacters(app.state.database, "dev-bob", app.state.games)
    with pytest.raises(FileNotFoundError):
        save_character(cid, moved, stranger)


def test_hosted_import_refusal_writes_no_row(tmp_path, monkeypatch):
    app = twin_hosted_app(tmp_path)
    alice = dev_client(app, monkeypatch, "Alice")
    assert alice.get("/").status_code == 200
    owner = HostedCharacters(app.state.database, "dev-alice", app.state.games)
    cid = list_character_ids(owner)[0]
    spec = load_character(cid, owner).model_dump(mode="json")
    spec["ruleset"]["game"] = "nowhere"
    before = list_character_ids(owner)
    r = alice.post("/import", files={"file": ("x.json", json.dumps(spec), "application/json")})
    assert r.status_code == 400
    assert NO_GAME in r.text
    assert list_character_ids(owner) == before
