"""Labels, save names and coins come from the subject's game (Phase 0, Task 11).

The twin game (``tests/twin.py``) is OSE's data with its own words: Kindred for
race, Speed for movement, Prime ability for prime requisite, a Doom death save,
a Ray (R) wands save and no electrum. Every assertion on shown text reads the
page markup (``page_markup``), never the payload JSON, which would carry the
labels whatever the components render.
"""
import json
import re

from aose.characters.storage import load_character, save_character
from aose.data.games import Games
from aose.paths import DATA_ROOT
from aose.models import Retainer
from aose.models.storage import StorageLocation
from aose.engine import storage as engine_storage
from aose.web.app import create_app
from fastapi.testclient import TestClient
from tests.conftest import page_markup
from tests.test_campaign_game import (
    _campaign_character, _csrf, _hosted, _stored_campaign, _twin_rules)
from tests.twin import EXAMPLES_DIR, TWIN_ID, twin_client

SPA = {"X-AOSE-SPA": "1"}


def _markup(client, url):
    response = client.get(url)
    assert response.status_code == 200, response.text
    return page_markup(response.text)


def _give_coins(tmp_path, character_id):
    characters = tmp_path / "characters"
    spec = load_character(character_id, characters)
    for denom, count in (("gp", 12), ("sp", 5)):
        engine_storage.add_coins(spec, denom, count, StorageLocation(kind="carried"))
    save_character(character_id, spec, characters)


def _hire(tmp_path, character_id):
    """A retainer (a copy of the character) so the print sheet lists save letters."""
    characters = tmp_path / "characters"
    spec = load_character(character_id, characters)
    hireling = spec.model_copy(deep=True)
    hireling.name, hireling.retainers = "Gimli", []
    spec.retainers.append(Retainer(id="r" * 32, spec=hireling, loyalty=7))
    save_character(character_id, spec, characters)


# ── the sheet ───────────────────────────────────────────────────────────────

def test_twin_sheet_html_says_kindred_and_doom(tmp_path):
    client = twin_client(tmp_path)
    html = _markup(client, f"/character/{client.twin_id}")
    assert '<span class="k">Kindred:</span>' in html
    assert '<span class="k">Race:</span>' not in html
    assert 'aria-label="Doom — breakdown">Doom<' in html and "Death / Poison" not in html
    # the Ray save, the Speed heading and the Prime ability tooltip
    assert 'aria-label="Ray — breakdown">Ray<' in html and '— breakdown">Wands<' not in html
    assert '<h2 class="sech small">Speed</h2>' in html
    assert '<h2 class="sech small">Movement</h2>' not in html
    assert 'title="Prime ability"' in html and 'title="Prime requisite"' not in html


def test_ose_sheet_html_unchanged_labels(tmp_path):
    client = twin_client(tmp_path)
    html = _markup(client, f"/character/{client.ose_id}")
    assert '<span class="k">Race:</span>' in html
    # The twin's save is labelled Doom; OSE's is Death / Poison (the shop's
    # Scarab of Doom is an item, not a save label).
    assert "Death / Poison" in html and not re.search(r">\s*Doom\s*<", html)
    assert '<h2 class="sech small">Movement</h2>' in html
    assert 'title="Prime requisite"' in html


def test_twin_race_features_still_listed_by_name(tmp_path):
    """ParticularsSheet strips the game's own "Kindred: " source prefix."""
    client = twin_client(tmp_path)
    for character_id in (client.ose_id, client.twin_id):
        sheet = client.get(f"/character/{character_id}", headers=SPA).json()["data"]["sheet"]
        sources = {f["source"] for f in sheet["race_features"]}
        prefix = "Kindred: " if character_id == client.twin_id else "Race: "
        assert sources and all(s.startswith(prefix) for s in sources), sources
    # the face strips the prefix and names the race inline
    for character_id in (client.ose_id, client.twin_id):
        html = _markup(client, f"/character/{character_id}")
        assert "Kindred: Dwarf" not in html and "Race: Dwarf" not in html
        assert 'Ability Modifiers <em class="src">dwarf</em>' in html


def test_twin_coin_choices_have_no_electrum(tmp_path):
    client = twin_client(tmp_path)
    _give_coins(tmp_path, client.twin_id)
    _give_coins(tmp_path, client.ose_id)
    html = _markup(client, f"/character/{client.twin_id}")
    selects = re.findall(r"<select.*?</select>", html, flags=re.S)
    coin_selects = [s for s in selects if 'name="denom"' in s or 'name="to"' in s]
    assert len(coin_selects) >= 2            # the add-coins form and a convert form
    assert all('value="ep"' not in s for s in coin_selects)
    assert 'name="denom"><option value="gp" selected' in html
    # the purse lists the twin's coins only
    purse = html[html.index('class="purse"'):]
    purse = purse[:purse.index("purse-note")]
    assert re.findall(r'class="cap">(\w+)<', purse) == ["pp", "gp", "sp", "cp"]
    # OSE keeps its electrum, in the same order as ever
    ose = _markup(client, f"/character/{client.ose_id}")
    assert '<option value="ep">ep</option>' in ose
    ose_purse = ose[ose.index('class="purse"'):]
    ose_purse = ose_purse[:ose_purse.index("purse-note")]
    assert re.findall(r'class="cap">(\w+)<', ose_purse) == ["pp", "gp", "ep", "sp", "cp"]


def test_twin_refuses_to_make_a_coin_its_game_lacks(tmp_path):
    """Adding electrum, or converting to it, is a 400 that writes nothing; a
    stray ep stack can still be dropped or converted away (Ruling A31)."""
    client = twin_client(tmp_path)
    _give_coins(tmp_path, client.twin_id)
    _give_coins(tmp_path, client.ose_id)
    characters = tmp_path / "characters"
    before = load_character(client.twin_id, characters).model_dump_json()
    for url, data in (
        ("coins/add", {"denom": "ep", "count": "5", "loc_kind": "carried"}),
        ("coins/convert", {"frm": "gp", "to": "ep", "count": "1", "loc_kind": "carried"}),
    ):
        refused = client.post(f"/character/{client.twin_id}/{url}", data=data,
                              follow_redirects=False)
        assert refused.status_code == 400, (url, data)
    assert load_character(client.twin_id, characters).model_dump_json() == before
    # its own coins still work, and so does OSE's electrum
    ok = client.post(f"/character/{client.twin_id}/coins/add",
                     data={"denom": "gp", "count": "3", "loc_kind": "carried"},
                     follow_redirects=False)
    assert ok.status_code == 303
    ose = client.post(f"/character/{client.ose_id}/coins/add",
                      data={"denom": "ep", "count": "5", "loc_kind": "carried"},
                      follow_redirects=False)
    assert ose.status_code == 303
    carried = {c.denom: c.count for c in load_character(client.ose_id, characters).coins}
    assert carried["ep"] == 5


def test_twin_stray_electrum_can_be_cleared(tmp_path):
    client = twin_client(tmp_path)
    characters = tmp_path / "characters"
    spec = load_character(client.twin_id, characters)
    engine_storage.add_coins(spec, "ep", 10, StorageLocation(kind="carried"))
    save_character(client.twin_id, spec, characters)

    def carried():
        return {c.denom: c.count for c in load_character(client.twin_id, characters).coins}

    dropped = client.post(f"/character/{client.twin_id}/coins/add",
                          data={"denom": "ep", "count": "-4", "loc_kind": "carried"},
                          follow_redirects=False)
    assert dropped.status_code == 303 and carried()["ep"] == 6
    converted = client.post(f"/character/{client.twin_id}/coins/convert",
                            data={"frm": "ep", "to": "gp", "count": "2", "loc_kind": "carried"},
                            follow_redirects=False)
    assert converted.status_code == 303
    assert carried()["ep"] == 4 and carried()["gp"] == 1


# ── print ───────────────────────────────────────────────────────────────────

def test_print_sheet_uses_terms(tmp_path):
    client = twin_client(tmp_path)
    _hire(tmp_path, client.twin_id)
    _hire(tmp_path, client.ose_id)
    html = _markup(client, f"/character/{client.twin_id}/print")
    assert "<h2>Kindred Features</h2>" in html and "Race Features" not in html
    assert "<h2>Speed</h2>" in html and "<h2>Movement</h2>" not in html
    # a retainer's save line takes the twin's letters: R for the wands save
    assert re.search(r"Save D\d+ R\d+ P\d+\s+B\d+ S\d+\.", html)
    assert "W" not in re.search(r"Save D[^.]*\.", html).group(0)
    ose = _markup(client, f"/character/{client.ose_id}/print")
    assert "<h2>Race Features</h2>" in ose and "<h2>Movement</h2>" in ose
    assert re.search(r"Save D\d+ W\d+ P\d+\s+B\d+ S\d+\.", ose)


def test_print_sheet_requires_a_game():
    import inspect

    from aose.web.print_render import render_print_sheet
    parameter = inspect.signature(render_print_sheet).parameters["game"]
    assert parameter.default is inspect.Parameter.empty


# ── the wizard ──────────────────────────────────────────────────────────────

def _twin_draft(client, tmp_path, demihumans=None, game=TWIN_ID):
    from aose.characters.drafts import load_draft, save_draft
    response = client.get(f"/wizard/new?game={game}", follow_redirects=False)
    draft_id = response.headers["location"].strip("/").split("/")[1]
    draft = load_draft(draft_id, tmp_path / "drafts")
    if demihumans:
        draft["ruleset"]["demihumans"] = demihumans
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, tmp_path / "drafts")
    client.post(f"/wizard/{draft_id}/abilities", data={})
    return draft_id


def test_twin_wizard_says_kindred(tmp_path):
    client = twin_client(tmp_path)
    draft_id = _twin_draft(client, tmp_path)
    html = _markup(client, f"/wizard/{draft_id}/race")
    assert "Choose Kindred" in html and "Choose Race" not in html
    assert "Select one kindred" in html and "Highlight a kindred" in html
    labels = re.findall(r'<span class="step-label">([^<]*)</span>', html)
    assert "Kindred" in labels and "Race" not in labels
    # the method step (rules leaving the choice to the player) and the class step
    method_id = _twin_draft(client, tmp_path, demihumans="both")
    method = _markup(client, f"/wizard/{method_id}/method")
    assert "Kindred and class" in method and "Choose a kindred, then a class" in method
    assert "Race and class" not in method
    refused = client.post(f"/wizard/{method_id}/method", data={"race_method": "nonsense"})
    assert refused.status_code == 400
    assert refused.json()["detail"] == "Choose kindred and class, or a demihuman class."
    unknown = client.post(f"/wizard/{draft_id}/race", data={"race_id": "nowhere"})
    assert unknown.status_code == 400 and "Unknown kindred" in unknown.text
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    cls = _markup(client, f"/wizard/{draft_id}/class")
    assert "Filtered by your kindred" in cls and "your race" not in cls


def test_ose_wizard_keeps_race_wording(tmp_path):
    client = twin_client(tmp_path)
    draft_id = client.get("/wizard/new", follow_redirects=False).headers[
        "location"].strip("/").split("/")[1]
    from aose.characters.drafts import load_draft, save_draft
    draft = load_draft(draft_id, tmp_path / "drafts")
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, tmp_path / "drafts")
    client.post(f"/wizard/{draft_id}/abilities", data={})
    html = _markup(client, f"/wizard/{draft_id}/race")
    assert "Choose Race" in html and "Select one race" in html and "Kindred" not in html


# ── the character list ──────────────────────────────────────────────────────

def test_index_names_each_characters_game_when_there_are_several(tmp_path):
    client = twin_client(tmp_path)
    html = _markup(client, "/")
    cards = re.findall(r'<li class="rcard" data-char="(\w+)">(.*?)</li>', html, flags=re.S)
    by_id = {cid: card for cid, card in cards}
    assert "Fighter · Dwarf · Twin</span>" in by_id[client.twin_id]
    assert "Fighter · Dwarf · Old-School Essentials</span>" in by_id[client.ose_id]


def test_index_has_no_game_label_with_one_game(tmp_path):
    characters = tmp_path / "characters"
    app = create_app(games=Games.load(DATA_ROOT, available=["ose"]),
                     characters_dir=characters, drafts_dir=tmp_path / "drafts",
                     settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    save_character("a" * 32, load_character("thorin", EXAMPLES_DIR), characters)
    client = TestClient(app)
    response = client.get("/", headers=SPA).json()
    assert [c.get("game_label") for c in response["data"]["characters"]] == [None]
    html = page_markup(client.get("/").text)
    meta = html.split('class="char-meta">')[1].split("</span>")[0]
    assert meta == "Fighter · Dwarf"
    assert "Old-School Essentials" not in meta
    assert meta.count("·") == 1          # only the race separator


# ── campaigns ───────────────────────────────────────────────────────────────

def test_twin_campaign_rules_page_says_kindreds(tmp_path, monkeypatch):
    app, client = _hosted(tmp_path, monkeypatch)
    cid = _stored_campaign(app, _twin_rules())
    html = page_markup(client.get(f"/campaigns/{cid}/rules").text)
    assert re.search(r"Kindreds?: ", html)
    assert not re.search(r"\bRaces?: ", html)


def test_twin_treasure_haul_offers_the_campaigns_coins(tmp_path, monkeypatch):
    app, client = _hosted(tmp_path, monkeypatch)
    cid = _stored_campaign(app, _twin_rules())
    _, aid = _campaign_character(app, cid)
    csrf = _csrf(client)
    fresh = client.get(f"/campaigns/{cid}/xp/treasure/new", headers=SPA).json()
    assert "ep" not in fresh["data"]["denoms"]
    entries = [{"kind": "coins", "label": "x", "coins": {"gp": 3}}]
    made = client.post(f"/campaigns/{cid}/xp/treasure", data={
        "csrf": csrf, "name": "Hoard", "participant": [f"a:{aid}"],
        "entries": json.dumps(entries)}, follow_redirects=False)
    assert made.status_code == 303, made.text
    haul, = client.get(f"/campaigns/{cid}/xp/treasure", headers=SPA).json()["data"]["pending"]
    haul_id = haul["id"]
    html = page_markup(client.get(f"/campaigns/{cid}/xp/treasure/{haul_id}").text)
    assert 'aria-label="Treasure 1 gp"' in html
    assert 'aria-label="Treasure 1 ep"' not in html


# ── more converted sites ────────────────────────────────────────────────────

def test_twin_wizard_review_rules_and_race_as_class_text(tmp_path):
    from aose.characters.drafts import load_draft, save_draft
    from tests.wizard_helpers import drive_wizard_to_equipment

    client = twin_client(tmp_path)
    # Review: the movement heading
    draft_id = drive_wizard_to_equipment(client, tmp_path, game=TWIN_ID)
    review = _markup(client, f"/wizard/{draft_id}/review")
    assert "<h4>Speed &amp; XP</h4>" in review and "Movement &amp; XP" not in review

    # Rules: the customise step names the term
    custom = _twin_draft(client, tmp_path)
    draft = load_draft(custom, tmp_path / "drafts")
    draft["customised"] = True
    save_draft(custom, draft, tmp_path / "drafts")
    rules = _markup(client, f"/wizard/{custom}/rules")
    assert "Changing the kindred/class mode clears your kindred and class" in rules
    assert "Changing the race/class mode" not in rules and "clears your race and class" not in rules
    ose_custom = _twin_draft(client, tmp_path, game="ose")
    ose_draft = load_draft(ose_custom, tmp_path / "drafts")
    ose_draft["customised"] = True
    save_draft(ose_custom, ose_draft, tmp_path / "drafts")
    ose_rules = _markup(client, f"/wizard/{ose_custom}/rules")
    assert "Changing the race/class mode clears your race and class" in ose_rules

    # Method: the button once race-and-class is picked
    method_id = _twin_draft(client, tmp_path, demihumans="both")
    client.post(f"/wizard/{method_id}/method", data={"race_method": "race_and_class"})
    method = _markup(client, f"/wizard/{method_id}/method")
    assert "Next: Kindred" in method and "Next: Race" not in method
    assert "a demihuman class, which is both your kindred and your class" in method

    # Class, race-as-class mode: heading, mode name, hint and the card tag
    rac = _twin_draft(client, tmp_path, demihumans="demihuman_classes")
    cls = _markup(client, f"/wizard/{rac}/class")
    assert "Choose Class &amp; Kindred" in cls
    assert "Kindred-as-Class mode is active" in cls
    assert "sets both class and kindred in one step" in cls
    assert "Race" not in cls.split("wiz-body")[1]    # (the card tags render client-side)

    # the class entry's stat row
    sep = _twin_draft(client, tmp_path)
    client.post(f"/wizard/{sep}/race", data={"race_id": "human"})
    entry = client.get(f"/wizard/{sep}/class", headers=SPA).json()["data"]["classes"][0]["entry"]
    assert "Prime ability" in [s["label"] for s in entry["stats"]]
    ose = client.get("/wizard/new", follow_redirects=False)
    oid = ose.headers["location"].strip("/").split("/")[1]
    odraft = load_draft(oid, tmp_path / "drafts")
    odraft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(oid, odraft, tmp_path / "drafts")
    client.post(f"/wizard/{oid}/abilities", data={})
    client.post(f"/wizard/{oid}/race", data={"race_id": "human"})
    entry = client.get(f"/wizard/{oid}/class", headers=SPA).json()["data"]["classes"][0]["entry"]
    assert "Prime requisite" in [s["label"] for s in entry["stats"]]
    picked = client.post(f"/wizard/{sep}/class", data={"class_id": "fighter"})
    assert picked.status_code == 200 and str(picked.url).endswith("/adjust"), picked.text
    adjust = _markup(client, f"/wizard/{sep}/adjust")
    assert "raise a prime ability. Every" in adjust


def test_twin_campaign_gm_toast_uses_the_term(tmp_path, monkeypatch):
    from aose.models import RuleSet

    app, client = _hosted(tmp_path, monkeypatch)
    cid = _stored_campaign(app, RuleSet(game=TWIN_ID, core_content="bx"))
    start = client.post(f"/campaigns/{cid}/characters/new", data={"csrf": _csrf(client)},
                        follow_redirects=False)
    draft_id = client.get(start.headers["location"], follow_redirects=False
                          ).headers["location"].strip("/").split("/")[1]
    refused = client.post(f"/wizard/{draft_id}/race", data={"race_id": "drow"},
                          follow_redirects=False)
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"] == "This kindred is disabled by the campaign's GM."


def test_retainer_hire_unknown_race_says_the_games_term(tmp_path):
    client = twin_client(tmp_path)
    characters = tmp_path / "characters"
    for character_id, word in ((client.twin_id, "Unknown kindred"), (client.ose_id, "Unknown race")):
        before = load_character(character_id, characters).model_dump_json()
        refused = client.post(f"/character/{character_id}/retainer/add", data={
            "name": "Hob", "class_id": "fighter", "level": 1, "alignment": "neutral",
            "race_id": "nowhere"})
        assert refused.status_code == 400, refused.text
        assert word in refused.text and "nowhere" in refused.text
        assert load_character(character_id, characters).model_dump_json() == before


def test_twin_wizard_error_messages_use_the_term(tmp_path):
    from aose.characters.drafts import load_draft, save_draft

    client = twin_client(tmp_path)
    # a race-as-class entry while races are separate
    other = _twin_draft(client, tmp_path)
    client.post(f"/wizard/{other}/race", data={"race_id": "human"})
    locked = client.post(f"/wizard/{other}/class", data={"class_id": "dwarf"})
    assert locked.status_code == 400
    # worded from the pack's race_class term (3b fix wave M6)
    assert locked.json()["detail"] == (
        "Dwarf is a demihuman class: choose demihuman class in the method step to play one.")
    # multi-class with race-as-class
    both = _twin_draft(client, tmp_path, demihumans="demihuman_classes")
    draft = load_draft(both, tmp_path / "drafts")
    draft["ruleset"]["multiclassing"] = True
    save_draft(both, draft, tmp_path / "drafts")
    multi = client.post(f"/wizard/{both}/class", data={"class_id": ["dwarf", "elf"]})
    assert multi.status_code == 400
    assert multi.json()["detail"] == "Multi-class with Kindred-as-Class is not supported in this build."


def test_twin_campaign_award_and_companion_labels(tmp_path, monkeypatch):
    from aose.models import CharacterSpec
    from aose.models.character import AnimalInstance

    app, client = _hosted(tmp_path, monkeypatch)
    cid = _stored_campaign(app, _twin_rules())
    _, aid = _campaign_character(app, cid)
    csrf = _csrf(client)
    # the award preview's encumbrance line
    made = client.post(f"/campaigns/{cid}/awards/preview",
                       data={"csrf": csrf, "recipient": aid, "xp_amount": "10"},
                       follow_redirects=False)
    assert made.status_code == 303, made.text
    html = page_markup(client.get(made.headers["location"]).text)
    assert re.search(r"cn\. Speed: \d+", html) and "Movement:" not in html
    # a companion's line in the campaign print sheet
    with app.state.database.transaction() as conn:
        row = conn.execute("SELECT c.id,c.spec FROM assignments a JOIN characters c "
                           "ON c.id=a.character_id WHERE a.id=?", (aid,)).fetchone()
        spec = CharacterSpec.model_validate_json(row["spec"])
        spec.animals.append(AnimalInstance(instance_id="a1", catalog_id="mule"))
        conn.execute("UPDATE characters SET spec=?,revision=revision+1 WHERE id=?",
                     (spec.model_dump_json(), row["id"]))
    sheet_html = client.get(f"/campaigns/{cid}/characters/{aid}",
                            headers=SPA).json()["data"]["sheet_html"]
    assert re.search(r"<p>Speed .*?; morale", sheet_html) and "<p>Movement " not in sheet_html
    assert "Overland speed:" in sheet_html and "Overland movement:" not in sheet_html


def test_twin_encumbrance_table_and_description(tmp_path):
    client = twin_client(tmp_path)
    from aose.characters.storage import load_character as load
    for character_id, word in ((client.twin_id, "Speed"), (client.ose_id, "Movement")):
        spec = load(character_id, tmp_path / "characters")
        spec.ruleset = spec.ruleset.model_copy(update={"encumbrance": "detailed"})
        save_character(character_id, spec, tmp_path / "characters")
        sheet = client.get(f"/character/{character_id}", headers=SPA).json()["data"]["sheet"]
        assert sheet["encumbrance_table"]["columns"] == [word]
        assert sheet["encumbrance_description"].startswith(f"{word} is set by total weight")
        assert f'<th class="n">{word}</th>' in _markup(client, f"/character/{character_id}")


def test_twin_sheet_reads_terms_not_ose_wording(tmp_path):
    """The brand, the XP adjustment and the prime caption come from the profile."""
    client = twin_client(tmp_path)
    html = _markup(client, f"/character/{client.twin_id}")
    assert "Twin Character Builder" in html and "prime req." not in html
    ose = _markup(client, f"/character/{client.ose_id}")
    assert "OSE Character Builder" in ose and "Twin Character Builder" not in ose
    # the twin's XP adjustment reads "XP", OSE's "prime req."
    game = client.get(f"/character/{client.twin_id}", headers=SPA).json()["game"]
    assert game["short_name"] == "Twin" and game["terms"]["xp_adjustment"] == "XP"
    assert game["terms"]["prime_short"] == "Prime ab."


def test_twin_class_card_uses_the_prime_caption(tmp_path):
    client = twin_client(tmp_path)
    draft_id = _twin_draft(client, tmp_path)
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    cls = _markup(client, f"/wizard/{draft_id}/class")
    assert "Prime ab.: " in cls and "Prime: " not in cls


def test_index_labels_a_character_of_another_game_on_a_one_game_site(tmp_path):
    """Fix wave 2a: an OSE-only site still names a stored Dolmenwood
    character's game; its own OSE characters stay unlabelled."""
    from aose.data.games import pinned_spec
    from aose.models import CharacterSpec, ClassEntry, RuleSet
    characters = tmp_path / "characters"
    games = Games.load(DATA_ROOT, available=["ose"])
    app = create_app(games=games, characters_dir=characters, drafts_dir=tmp_path / "drafts",
                     settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    save_character("a" * 32, load_character("thorin", EXAMPLES_DIR), characters)
    dw = games.get("dolmenwood")
    wren = pinned_spec(CharacterSpec(
        name="Wren", abilities={a: 10 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
        race_id="elf", alignment="neutral", ruleset=RuleSet(game="dolmenwood"),
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])]), dw)
    save_character("b" * 32, wren, characters)
    cards = TestClient(app).get("/", headers=SPA).json()["data"]["characters"]
    assert {c["name"]: c.get("game_label") for c in cards} == {
        "Thorin": None, "Wren": "Dolmenwood"}
