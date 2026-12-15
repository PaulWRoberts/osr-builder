"""Settings and rules presets per game (Phase 0, Task 8)."""
import json
import re
from dataclasses import replace

import pytest

from aose.characters import (
    UserPreset,
    UserSettings,
    default_preset_id,
    load_draft,
    load_user_settings,
    save_draft,
    save_user_settings,
)
from aose.data.games import Games, apply_pins
from aose.data.loader import GameData
from aose.engine.presets import builtin_presets
from aose.models import RuleSet
from aose.models.optional_rules import RuleCatalogue, validate_catalogue
from aose.paths import game_dir
from aose.web.settings_routes import parse_ruleset_from_form
from tests.conftest import page_markup
from tests.twin import TWIN_ID, spy, twin_client, twin_games

PRESET_NO_GAME = "This preset belongs to a game this site doesn't have."


@pytest.fixture
def twin(tmp_path):
    client = twin_client(tmp_path)
    client.path = tmp_path / "settings.json"
    return client


def _payload(client, url):
    r = client.get(url, headers={"X-AOSE-SPA": "1"})
    assert r.status_code == 200, r.text
    return r.json()


def _twin_preset(client, name="Twin mine"):
    r = client.post(f"/settings/presets?game={TWIN_ID}", data={"name": name},
                    follow_redirects=False)
    assert r.status_code == 303 and f"game={TWIN_ID}" in r.headers["location"]
    return next(p for p in load_user_settings(client.path).presets if p.name == name)


def test_old_settings_default_reads_as_ose_default(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"presets": [], "default_preset": "adnd_hybrid"}), encoding="utf-8")
    assert load_user_settings(path).default_presets == {"ose": "adnd_hybrid"}
    path.write_text(json.dumps({"presets": [], "last_used": "pure_bx"}), encoding="utf-8")
    assert load_user_settings(path).default_presets == {"ose": "pure_bx"}
    assert UserSettings(default_preset="x").default_presets == {"ose": "x"}


def test_legacy_default_edge_cases(tmp_path):
    path = tmp_path / "settings.json"

    def load(**keys):
        path.write_text(json.dumps({"presets": [], **keys}), encoding="utf-8")
        return load_user_settings(path).default_presets

    assert load(default_preset="a", last_used="b") == {"ose": "a"}
    assert load(default_presets={TWIN_ID: "t"}, default_preset="a") == {TWIN_ID: "t"}
    assert load(default_presets={TWIN_ID: 5, "ose": "o", "3": None}) == {"ose": "o"}
    assert load(default_preset=7) == {}
    assert UserSettings(default_presets={TWIN_ID: "t"}, last_used="z").default_presets == {TWIN_ID: "t"}


def test_twin_edit_get_resolves_only_the_twin(twin):
    preset = _twin_preset(twin)
    calls = spy(twin.app.state.games)
    assert twin.get(f"/settings?edit={preset.id}").status_code == 200
    assert twin.post(f"/settings/presets?game={TWIN_ID}", data={"name": "n2"}).status_code == 200
    assert set(calls) == {TWIN_ID}


def test_presets_listed_per_game(twin):
    mine_ose = UserPreset(id="o1", name="Ose mine", ruleset=RuleSet())
    mine_twin = UserPreset(id="t1", name="Twin mine",
                           ruleset=RuleSet(game=TWIN_ID))
    save_user_settings(twin.path, UserSettings(presets=[mine_ose, mine_twin]))
    ose = _payload(twin, "/settings")["data"]
    assert [p["id"] for p in ose["mine"]] == ["o1"]
    other = _payload(twin, f"/settings?game={TWIN_ID}")
    assert [p["id"] for p in other["data"]["mine"]] == ["t1"]
    assert other["data"]["builtin"], "the twin lists its own built-ins"
    assert other["game"]["id"] == TWIN_ID
    assert twin.get("/settings?game=nope").status_code == 404


def test_preset_edit_keeps_its_game(twin):
    preset = _twin_preset(twin)
    assert preset.ruleset.game == TWIN_ID
    calls = spy(twin.app.state.games)
    r = twin.post(f"/settings/presets/{preset.id}",
                  data={"name": "Renamed", "game": "ose", "ac_system": "ascending"},
                  follow_redirects=False)
    assert r.status_code == 303 and f"game={TWIN_ID}" in r.headers["location"]
    assert set(calls) == {TWIN_ID}
    saved = next(p for p in load_user_settings(twin.path).presets if p.id == preset.id)
    assert saved.name == "Renamed" and saved.ruleset.game == TWIN_ID


def test_default_preset_is_per_game(twin):
    calls = spy(twin.app.state.games)
    r = twin.post(f"/settings/default/pure_bx?game={TWIN_ID}", follow_redirects=False)
    assert r.status_code == 303 and "game=dolmenwood" in r.headers["location"]
    assert set(calls) == {TWIN_ID}
    settings = load_user_settings(twin.path)
    assert settings.default_presets == {TWIN_ID: "pure_bx"}
    games = twin.app.state.games
    assert default_preset_id(games.get("ose"), settings) == "beginner"
    assert default_preset_id(games.get(TWIN_ID), settings) == "pure_bx"
    # An OSE default leaves the twin's alone.
    twin.post("/settings/default/adnd_hybrid")
    settings = load_user_settings(twin.path)
    assert settings.default_presets == {TWIN_ID: "pure_bx", "ose": "adnd_hybrid"}


def test_builtin_ids_resolve_per_game(twin):
    r = twin.post(f"/settings/presets/copy/adnd_hybrid?game={TWIN_ID}", follow_redirects=False)
    assert r.status_code == 303 and "game=dolmenwood" in r.headers["location"]
    copies = load_user_settings(twin.path).presets
    assert len(copies) == 1 and copies[0].ruleset.game == TWIN_ID
    twin.post("/settings/presets/copy/adnd_hybrid")
    assert [p.ruleset.game for p in load_user_settings(twin.path).presets] == [TWIN_ID, "ose"]
    assert twin.post("/settings/default/nope?game=nope").status_code == 404


def test_deleting_a_preset_resets_only_its_games_default(twin):
    preset = _twin_preset(twin)
    twin.post(f"/settings/default/{preset.id}?game={TWIN_ID}")
    twin.post("/settings/default/adnd_hybrid")
    r = twin.post(f"/settings/presets/{preset.id}/delete", follow_redirects=False)
    assert r.status_code == 303 and "game=dolmenwood" in r.headers["location"]
    assert load_user_settings(twin.path).default_presets == {"ose": "adnd_hybrid"}


def test_parsed_form_applies_pins():
    games = twin_games(pinned_rules={"ac_system": "ascending"})
    rs = parse_ruleset_from_form({"ac_system": "descending_thac0"}, games.get(TWIN_ID))
    assert rs.ac_system == "ascending" and rs.game == TWIN_ID
    rs = parse_ruleset_from_form({"ac_system": "descending_thac0"}, games.get("ose"))
    assert rs.ac_system == "descending_thac0" and rs.game == "ose"


def test_settings_page_urls_carry_the_game(twin):
    preset = _twin_preset(twin)
    q = f"game={TWIN_ID}"
    listing = page_markup(twin.get(f"/settings?{q}").text)
    section = listing[listing.index("rules-page"):]
    assert 'class="game-switch"' in section      # the switch names every game, qualified or not
    section = re.sub(r"<nav class=\"game-switch\".*?</nav>", "", section, flags=re.S)
    for expected in (
        f'action="/settings/default/pure_bx?{q}"',
        f'action="/settings/presets/copy/beginner?{q}"',
        f'href="/settings?{q}&amp;new=1"',
        f'href="/settings?{q}&amp;edit={preset.id}"',
        f'action="/settings/presets/{preset.id}/delete?{q}"',
        'class="mini"><span class="gem"></span>Back',
    ):
        assert expected in section, expected
    assert 'href="/"' in section  # Back from the list view leaves settings
    # Every /settings URL on the page is qualified.
    for url in re.findall(r'(?:action|href)="(/settings[^"]*)"', section):
        assert q in url, url

    new = page_markup(twin.get(f"/settings?{q}&new=1").text)
    new = new[new.index("rules-page"):]
    assert f'action="/settings/presets?{q}"' in new            # create
    assert new.count(f'href="/settings?{q}"') == 2             # Back and Cancel

    edit = page_markup(twin.get(f"/settings?edit={preset.id}").text)
    edit = edit[edit.index("rules-page"):]
    assert f'action="/settings/presets/{preset.id}"' in edit   # update keeps its game
    assert edit.count(f'href="/settings?{q}"') == 2            # Back and Cancel

    # Posting through the page's own URLs changes only the twin's default.
    twin.post(f"/settings/default/pure_bx?{q}")
    assert load_user_settings(twin.path).default_presets == {TWIN_ID: "pure_bx"}


def test_ose_settings_urls_stay_unqualified(twin):
    save_user_settings(twin.path, UserSettings(
        presets=[UserPreset(id="o1", name="Ose mine", ruleset=RuleSet())]))
    for url in ("/settings", "/settings?new=1", "/settings?edit=o1"):
        markup = re.sub(r"<nav class=\"game-switch\".*?</nav>", "", page_markup(twin.get(url).text),
                        flags=re.S)           # the game switch links to the other games
        assert "game=" not in markup, url
    r = twin.post("/settings/presets/o1", data={"name": "n"}, follow_redirects=False)
    assert r.headers["location"] == "/settings?saved=1"


def test_edit_page_of_an_unavailable_game_links_to_a_live_page(tmp_path):
    games = twin_games()
    games = Games.from_packs({"ose": games.get("ose"), TWIN_ID: games.get(TWIN_ID)},
                             available=["ose"])
    client = twin_client(tmp_path, games=games)
    save_user_settings(tmp_path / "settings.json", UserSettings(
        presets=[UserPreset(id="t1", name="Twin", ruleset=RuleSet(game=TWIN_ID))]))
    markup = page_markup(client.get("/settings?edit=t1").text)
    section = markup[markup.index("rules-page"):]
    assert "game=" not in section and section.count('href="/settings"') == 2
    assert client.get("/settings?game=dolmenwood").status_code == 404
    r = client.post("/settings/presets/t1", data={"name": "n"}, follow_redirects=False)
    assert r.headers["location"] == "/settings?saved=1"
    r = client.post("/settings/presets/t1/delete", follow_redirects=False)
    assert r.headers["location"] == "/settings?deleted=1"


# ── Pins rule out what they forbid ──────────────────────────────────────────

PIN = {"demihumans": "demihuman_classes"}


def test_parsed_form_drops_rules_a_pin_rules_out():
    data = twin_games(pinned_rules=PIN).get(TWIN_ID)
    rs = parse_ruleset_from_form(
        {"multiclassing": "on", "lift_demihuman_restrictions": "on",
         "human_racial_abilities": "on"}, data)
    assert rs.demihumans == "demihuman_classes"
    assert not (rs.multiclassing or rs.lift_demihuman_restrictions or rs.human_racial_abilities)


def test_a_pin_that_allows_a_rule_keeps_it():
    data = twin_games(pinned_rules={"demihumans": "both"}).get(TWIN_ID)
    rs = parse_ruleset_from_form({"demihumans": "demihuman_classes", "multiclassing": "on"}, data)
    assert rs.demihumans == "both" and rs.multiclassing


def test_apply_pins_switches_off_ruled_out_rules():
    data = twin_games(pinned_rules=PIN).get(TWIN_ID)
    pinned = apply_pins(RuleSet(game=TWIN_ID, multiclassing=True, lift_demihuman_restrictions=True,
                                human_racial_abilities=True), data)
    assert pinned.demihumans == "demihuman_classes"
    assert not (pinned.multiclassing or pinned.lift_demihuman_restrictions
                or pinned.human_racial_abilities)
    ose = twin_games().get("ose")
    kept = apply_pins(RuleSet(demihumans="demihuman_classes", multiclassing=True), ose)
    assert kept.multiclassing is True  # OSE pins nothing: untouched


def test_builtin_presets_respect_pins():
    plain = {p.id: p.ruleset for p in builtin_presets(twin_games().get("ose"))}
    assert plain["adnd_hybrid"].multiclassing
    pinned = {p.id: p.ruleset for p in builtin_presets(twin_games(pinned_rules=PIN).get(TWIN_ID))}
    assert pinned["adnd_hybrid"].demihumans == "demihuman_classes"
    assert not pinned["adnd_hybrid"].multiclassing


BOTH = {"demihumans": "both"}


def test_the_twin_is_a_valid_pack():
    """A pinned field is not offered by the twin's catalogue (as in a real
    pack, which ``validate_catalogue`` refuses otherwise)."""
    data = twin_games(pinned_rules=BOTH).get(TWIN_ID)
    assert "demihumans" not in {f for f, _n, _o in data.optional_rules.choices()}
    assert all("demihumans" not in p.choices for p in data.optional_rules.presets)
    assert "demihumans" in {f for f, _n, _o in twin_games().get(TWIN_ID).optional_rules.choices()}


def test_builtin_presets_judge_requires_on_the_pins():
    """Multiple classes requires ``demihumans`` race_and_class or both. The
    twin pins ``both`` (and so offers no demihumans choice): the AD&D hybrid
    preset keeps multiclassing."""
    presets = {p.id: p.ruleset for p in builtin_presets(twin_games(pinned_rules=BOTH).get(TWIN_ID))}
    assert presets["adnd_hybrid"].demihumans == "both"
    assert presets["adnd_hybrid"].multiclassing


def _pack_whose_rule_needs_the_pin():
    """A valid twin pinning ``demihumans: both`` whose multiclassing requires
    ``[both]`` only, which the RuleSet default (race_and_class) fails."""
    data = twin_games(pinned_rules=BOTH).get(TWIN_ID)
    raw = data.optional_rules.model_dump()
    for group in raw["groups"]:
        for rule in group["rules"]:
            if rule.get("setting") == "multiclassing":
                rule["requires"] = {"demihumans": ["both"]}
    catalogue = RuleCatalogue.model_validate(raw)
    validate_catalogue(catalogue, pinned={**data.game.pinned_rules, **BOTH},
                       sources=set(data.sources))
    return replace(data, optional_rules=catalogue)


def test_a_ticked_rule_the_pin_allows_survives_the_form():
    data = _pack_whose_rule_needs_the_pin()
    rs = parse_ruleset_from_form({"multiclassing": "on"}, data)
    assert rs.demihumans == "both" and rs.multiclassing


def test_a_preset_rule_the_pin_allows_stays_on():
    presets = {p.id: p.ruleset for p in builtin_presets(_pack_whose_rule_needs_the_pin())}
    assert presets["adnd_hybrid"].multiclassing


def test_rule_forms_carry_the_pinned_values(tmp_path):
    """The rule form (``RulesetFields.svelte``) greys a rule whose ``requires``
    fails under ``data.ruleset``, so every form's ruleset carries the pins,
    even one stored before the pin: here a customised draft."""
    client = twin_client(tmp_path, games=twin_games(pinned_rules=BOTH))
    r = client.get(f"/wizard/new?game={TWIN_ID}", follow_redirects=False)
    draft_id = r.headers["location"].split("/")[2]
    draft = load_draft(draft_id, tmp_path / "drafts")
    draft.update(ruleset={"game": TWIN_ID, "demihumans": "race_and_class"},
                 preset_id="custom", customised=True)
    save_draft(draft_id, draft, tmp_path / "drafts")
    data = _payload(client, f"/wizard/{draft_id}/rules")["data"]
    assert data["ruleset"]["demihumans"] == "both"


def test_catalogue_ruled_out_by():
    catalogue = twin_games().get("ose").optional_rules
    out = catalogue.ruled_out_by(PIN)
    assert {"multiclassing", "lift_demihuman_restrictions", "human_racial_abilities"} <= out
    assert catalogue.ruled_out_by({}) == set()
    assert catalogue.ruled_out_by({"demihumans": "both"}) == set()
    assert catalogue.ruled_out_by({"ac_system": "ascending"}) == set()


def test_preset_of_a_missing_game_is_404_on_edit_and_update(tmp_path):
    ose = GameData.load(game_dir("ose"))
    client = twin_client(tmp_path, games=Games.from_packs({"ose": ose}))
    path = tmp_path / "settings.json"
    save_user_settings(path, UserSettings(
        presets=[UserPreset(id="x1", name="Ghost", ruleset=RuleSet(game=TWIN_ID))],
        default_presets={TWIN_ID: "x1"}))
    r = client.get("/settings?edit=x1")
    assert r.status_code == 404 and PRESET_NO_GAME in r.text
    r = client.post("/settings/presets/x1", data={"name": "n"})
    assert r.status_code == 404 and PRESET_NO_GAME in r.text
    assert "Ghost" not in client.get("/settings").text
    r = client.post("/settings/presets/x1/delete")
    assert r.status_code == 200
    assert load_user_settings(path).presets == []
    assert load_user_settings(path).default_presets == {}
