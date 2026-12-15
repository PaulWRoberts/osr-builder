"""An OSE ruleset is stored exactly as it was before games existed.

``RuleSet`` forbids extra keys, so an older build can't load a ruleset that
carries ``game``. The default game's ruleset therefore leaves the key out of
every dump; any other game's keeps it. A missing key already reads as OSE.
"""
import json

from aose.campaigns.service import CampaignService
from aose.characters import UserPreset, UserSettings, load_user_settings, save_user_settings
from aose.characters.storage import load_character, new_character_id, save_character
from aose.data.games import mapping_game_id
from aose.models import CharacterSpec, Retainer, RuleSet
from tests.conftest import create_campaign_as
from tests.twin import EXAMPLES_DIR, TWIN_ID, twin_client, twin_hosted_app, twin_spec


def test_default_game_is_left_out_of_dumps():
    rules = RuleSet()
    assert "game" not in rules.model_dump()
    assert "game" not in rules.model_dump(mode="json")
    assert '"game"' not in rules.model_dump_json()


def test_other_games_keep_the_key_and_round_trip():
    rules = RuleSet(game=TWIN_ID)
    assert rules.model_dump()["game"] == TWIN_ID
    assert rules.model_dump(mode="json")["game"] == TWIN_ID
    assert RuleSet.model_validate_json(rules.model_dump_json()).game == TWIN_ID
    ose = RuleSet()
    assert RuleSet.model_validate(ose.model_dump()).game == "ose"
    assert RuleSet.model_validate_json(ose.model_dump_json()) == ose


def test_no_field_relies_on_exclude_if():
    """``Field(exclude_if=...)`` is new in Pydantic 2.x: an older 2.x accepts it
    with a warning and ignores it, so every OSE ruleset would gain ``"game":
    "ose"`` and rollback would break. The model's own serializer drops the key,
    which works on every Pydantic 2.x."""
    for name, field in RuleSet.model_fields.items():
        assert getattr(field, "exclude_if", None) is None, name


def _with_retainer(spec):
    npc = spec.model_copy(update={"name": "Hench", "retainers": []})
    return spec.model_copy(update={"retainers": [Retainer(id="hench", spec=npc, loyalty=7)]})


def test_nested_dumps_leave_out_the_default_game():
    thorin = _with_retainer(load_character("thorin", EXAMPLES_DIR))
    for dumped in (thorin.model_dump(), thorin.model_dump(mode="json"),
                   json.loads(thorin.model_dump_json())):
        assert "game" not in dumped["ruleset"]
        assert "game" not in dumped["retainers"][0]["spec"]["ruleset"]
    twin = twin_spec(thorin)
    twin = twin.model_copy(update={"retainers": [r.model_copy(update={"spec": twin_spec(r.spec)})
                                                 for r in twin.retainers]})
    for dumped in (twin.model_dump(), twin.model_dump(mode="json"),
                   json.loads(twin.model_dump_json())):
        assert dumped["ruleset"]["game"] == TWIN_ID
        assert dumped["retainers"][0]["spec"]["ruleset"]["game"] == TWIN_ID
    assert CharacterSpec.model_validate_json(thorin.model_dump_json()) == thorin
    assert CharacterSpec.model_validate_json(twin.model_dump_json()) == twin


def test_dump_options_still_apply():
    rules = RuleSet(ac_system="ascending")
    assert rules.model_dump(include={"game", "ac_system"}) == {"ac_system": "ascending"}
    assert "ac_system" not in rules.model_dump(exclude={"ac_system"})
    assert "game" not in rules.model_dump(exclude_defaults=True)
    assert RuleSet(game=TWIN_ID).model_dump(include={"game"}) == {"game": TWIN_ID}


def test_json_schema_still_lists_the_game():
    for mode in ("validation", "serialization"):
        schema = RuleSet.model_json_schema(mode=mode)
        assert "game" in schema["properties"], mode
        assert "ac_system" in schema["properties"], mode


def _ruleset_of(path):
    return json.loads(path.read_text(encoding="utf-8"))["ruleset"]


def test_saved_character_files(tmp_path):
    thorin = load_character("thorin", EXAMPLES_DIR)
    ose_id, twin_id = new_character_id(), new_character_id()
    save_character(ose_id, thorin, tmp_path)
    save_character(twin_id, twin_spec(thorin), tmp_path)
    assert "game" not in _ruleset_of(tmp_path / f"{ose_id}.json")
    assert _ruleset_of(tmp_path / f"{twin_id}.json")["game"] == TWIN_ID
    assert load_character(ose_id, tmp_path).ruleset.game == "ose"
    assert load_character(twin_id, tmp_path).ruleset.game == TWIN_ID


def test_saved_drafts(tmp_path):
    client = twin_client(tmp_path)
    for game, has_key in (("ose", False), (TWIN_ID, True)):
        r = client.get(f"/wizard/new?game={game}", follow_redirects=False)
        assert r.status_code == 303
        draft_id = r.headers["location"].split("/")[2]
        raw = json.loads((tmp_path / "drafts" / f"{draft_id}.json").read_text(encoding="utf-8"))
        assert ("game" in raw["ruleset"]) is has_key
        assert mapping_game_id(raw) == game


def test_saved_user_presets(tmp_path):
    path = tmp_path / "settings.json"
    save_user_settings(path, UserSettings(presets=[
        UserPreset(id="a", name="A", ruleset=RuleSet()),
        UserPreset(id="b", name="B", ruleset=RuleSet(game=TWIN_ID))]))
    stored = {p["id"]: p["ruleset"] for p in json.loads(path.read_text(encoding="utf-8"))["presets"]}
    assert "game" not in stored["a"] and stored["b"]["game"] == TWIN_ID
    loaded = {p.id: p.ruleset.game for p in load_user_settings(path).presets}
    assert loaded == {"a": "ose", "b": TWIN_ID}


def test_stored_campaign_policies(tmp_path):
    app = twin_hosted_app(tmp_path)
    service = CampaignService(app.state.database, app.state.games)
    rows = {}
    for game in ("ose", TWIN_ID):
        cid = create_campaign_as(service, "ref", game, "Ref", game=game)["id"]
        with app.state.database.connect() as conn:
            rows[game] = json.loads(conn.execute(
                "SELECT ruleset FROM campaigns WHERE id = ?", (cid,)).fetchone()["ruleset"])
    assert "game" not in rows["ose"] and rows[TWIN_ID]["game"] == TWIN_ID
