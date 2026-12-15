"""The wizard's premade starting spell book (DPB p72): a class with
``starting_spell_books`` rolls or chooses one book instead of picking spells,
and the book lands as one carried spell book (3a Task 2)."""
import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character
from aose.characters.drafts import load_draft, save_draft
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR, TWIN_ID, fixture_games
from tests.wizard_helpers import wizard_client

SPA = {"X-AOSE-SPA": "1"}
ABILITIES = {"STR": 11, "INT": 15, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}


def _app_client(tmp_path, **kwargs):
    app = create_app(characters_dir=tmp_path / "characters", drafts_dir=tmp_path / "drafts",
                     settings_path=tmp_path / "settings.json", examples_dir=EXAMPLES_DIR,
                     seed_from_examples=False, **kwargs)
    client = TestClient(app, follow_redirects=False)
    client.tmp = tmp_path
    return client


@pytest.fixture
def fx_client(tmp_path):
    return _app_client(tmp_path, games=fixture_games(tmp_path / "packs"))


def post(client, draft_id, path, form=None):
    r = client.post(f"/wizard/{draft_id}/{path}", data=form)
    assert r.status_code == 303, (path, r.status_code, r.text)
    return r


def _new_draft(client, game):
    r = client.get(f"/wizard/new?game={game}")
    draft_id = r.headers["location"].strip("/").split("/")[1]
    drafts = client.tmp / "drafts"
    draft = load_draft(draft_id, drafts)
    draft["abilities"] = dict(ABILITIES)
    save_draft(draft_id, draft, drafts)
    return draft_id


def draft_at_spells(client, class_id, race_id="fx_kin", game=TWIN_ID):
    draft_id = _new_draft(client, game)
    after_abilities = post(client, draft_id, "abilities", {}).headers["location"]
    if after_abilities.endswith("/method"):              # Dolmenwood: kindred and class (A68)
        post(client, draft_id, "method", {"race_method": "race_and_class"})
    for step, form in (("race", {"race_id": race_id}),
                       ("class", {"class_id": class_id}), ("adjust", {}), ("hp/roll", None)):
        post(client, draft_id, step, form)
    return draft_id


def class_setup(client, draft_id):
    return client.get(f"/wizard/{draft_id}/class_setup", headers=SPA).json()["data"]


def spells_row(client, draft_id):
    return class_setup(client, draft_id)["caster_classes"][0]


def finish(client, draft_id):
    post(client, draft_id, "hp")
    post(client, draft_id, "identity", {"name": "Quill", "alignment": "law"})
    post(client, draft_id, "equipment/roll-gold")
    post(client, draft_id, "equipment")
    r = post(client, draft_id, "finalize")
    char_id = r.headers["location"].rstrip("/").split("/")[-1]
    return load_character(char_id, client.tmp / "characters")


def test_choosing_a_starting_book(fx_client):
    d = draft_at_spells(fx_client, "fx_scribe")
    row = spells_row(fx_client, d)
    assert [b["name"] for b in row["books"]] == ["Fx Primer", "Fx Folio"]
    assert (row["book_die"], row["book_page"], row["candidates"], row["required"]) == ("d2", "fixture", [], 0)
    assert [s["id"] for s in row["books"][0]["spells"]] == ["fx_spark", "fx_ward", "fx_glimmer"]
    html = fx_client.get(f"/wizard/{d}/class_setup").text          # the SSR'd step
    assert html.count('name="book_fx_scribe"') == 2 and "Roll d2" in html
    # Review M4: a space before the page cite; no "carried" (slots stow it).
    assert "premade spell book (fixture)." in html and "the book itself is carried" not in html
    # Review M5: each book spell opens in place, as the other spell cards do.
    assert html.count('aria-expanded="false"') >= 6
    post(fx_client, d, "spells", {"book_fx_scribe": "0"})
    assert spells_row(fx_client, d)["books"][0]["selected"]
    spec = finish(fx_client, d)
    assert spec.classes[0].spellbook == ["fx_spark", "fx_ward", "fx_glimmer"]
    assert [(s.kind, s.name) for s in spec.spell_sources] == [("spellbook", "Fx Primer")]
    book = spec.spell_sources[0]
    assert (book.language, book.location.kind) == ("fx_common", "carried")
    assert [e.spell_id for e in book.entries] == ["fx_spark", "fx_ward", "fx_glimmer"]


def test_rolling_a_starting_book(fx_client):
    d = draft_at_spells(fx_client, "fx_scribe")
    post(fx_client, d, "spells/roll-book", {"class_id": "fx_scribe"})
    draft = load_draft(d, fx_client.tmp / "drafts")
    index = draft["starting_books"]["fx_scribe"]
    expected = (["fx_spark", "fx_ward", "fx_glimmer"], ["fx_hush", "fx_spark", "fx_ward"])[index]
    assert draft["spellbooks"]["fx_scribe"] == expected
    assert [s["name"] for s in draft["spell_sources"]] == [("Fx Primer", "Fx Folio")[index]]
    assert [b["selected"] for b in spells_row(fx_client, d)["books"]] == [index == 0, index == 1]
    # Next with the rolled book still ticked keeps it.
    post(fx_client, d, "hp", {"section": "spells", "book_fx_scribe": str(index)})
    spec = finish(fx_client, d)
    assert spec.classes[0].spellbook == expected
    assert len(spec.spell_sources) == 1


def test_changing_the_starting_book_replaces_it(fx_client):
    d = draft_at_spells(fx_client, "fx_scribe")
    post(fx_client, d, "spells", {"book_fx_scribe": "0"})
    first = load_draft(d, fx_client.tmp / "drafts")["spell_sources"][0]["instance_id"]
    post(fx_client, d, "spells", {"book_fx_scribe": "0"})          # unchanged: the same book
    assert load_draft(d, fx_client.tmp / "drafts")["spell_sources"][0]["instance_id"] == first
    post(fx_client, d, "spells", {"book_fx_scribe": "1"})
    spec = finish(fx_client, d)
    assert spec.classes[0].spellbook == ["fx_hush", "fx_spark", "fx_ward"]
    assert [s.name for s in spec.spell_sources] == ["Fx Folio"]


def test_starting_book_index_out_of_range_is_400(fx_client):
    d = draft_at_spells(fx_client, "fx_scribe")
    for form in ({"book_fx_scribe": "2"}, {"book_fx_scribe": "-1"}, {"book_fx_scribe": "x"}, {}):
        assert fx_client.post(f"/wizard/{d}/spells", data=form).status_code == 400, form
    assert fx_client.post(f"/wizard/{d}/spells/roll-book", data={"class_id": "fx_warden"}).status_code == 400
    assert "starting_books" not in load_draft(d, fx_client.tmp / "drafts")


def test_a_class_change_clears_the_starting_book(fx_client):
    d = draft_at_spells(fx_client, "fx_scribe")
    post(fx_client, d, "spells", {"book_fx_scribe": "0"})
    post(fx_client, d, "class", {"class_id": "fx_warden"})
    draft = load_draft(d, fx_client.tmp / "drafts")
    assert not {"starting_books", "spell_sources", "spellbooks"} & set(draft)


def test_free_pick_casters_are_unchanged(tmp_path):
    client = wizard_client(tmp_path)
    client.tmp = tmp_path
    d = draft_at_spells(client, "magic_user", race_id="human", game="ose")
    row = spells_row(client, d)
    assert "books" not in row and row["required"] == 1 and row["candidates"]
    pick = row["candidates"][0]["id"]
    post(client, d, "spells", {"spell_magic_user": pick})
    draft = load_draft(d, tmp_path / "drafts")
    assert draft["spellbooks"]["magic_user"] == [pick]
    assert "spell_sources" not in draft and "starting_books" not in draft


def _kit_magician(client, tmp_path, encumbrance="slots") -> str:
    """A Dolmenwood human magician (under ``encumbrance``; None keeps the
    preset's), book 0 chosen, the rolled kit (DPB p19, p72) applied through
    the equipment step."""
    from tests.test_dolmenwood_kits import roll_feature_choices
    d = draft_at_spells(client, "magician", race_id="human", game="dolmenwood")
    if encumbrance is not None:
        drafts = tmp_path / "drafts"
        draft = load_draft(d, drafts)
        draft["ruleset"]["encumbrance"] = encumbrance
        save_draft(d, draft, drafts)
    post(client, d, "spells", {"book_magician": "0"})
    post(client, d, "hp")
    post(client, d, "identity/age-roll")
    roll_feature_choices(client, d)
    client.post(f"/wizard/{d}/identity/lifespan-roll")        # 400 for immortal kindreds
    post(client, d, "identity", {"name": "Quill", "alignment": "neutral"})
    view = client.get(f"/wizard/{d}/equipment", headers=SPA).json()["data"]
    for part in view["kit"]["parts"]:
        if part["can_roll"]:
            post(client, d, "kit/roll", {"part": part["key"]})
    post(client, d, "kit/apply")
    return d


def _backpack_id(tmp_path, d) -> str:
    draft = load_draft(d, tmp_path / "drafts")
    return next(c["instance_id"] for c in draft["containers"] if c["catalog_id"] == "backpack")


def _finalize(client, tmp_path, d):
    post(client, d, "equipment")
    r = post(client, d, "finalize")
    return load_character(r.headers["location"].rstrip("/").split("/")[-1], tmp_path / "characters")


def test_starting_book_is_stowed_under_slots(tmp_path):
    """Under Slot Encumbrance the book is gear: the kit's backpack takes it, as
    it takes the kit's other loose gear (DPB p149)."""
    client = _app_client(tmp_path)
    d = _kit_magician(client, tmp_path)
    pack = _backpack_id(tmp_path, d)
    spec = _finalize(client, tmp_path, d)
    assert [(s.name, s.location.kind, s.location.id) for s in spec.spell_sources] == [
        ("Charms of the Fey Court", "container", pack)]


def test_a_book_moved_back_to_carried_stays_carried(tmp_path):
    """Phase 3a review M6: a book the player moved out of the backpack keeps
    the place they chose; finalize doesn't stow it again."""
    client = _app_client(tmp_path)
    d = _kit_magician(client, tmp_path)
    book = load_draft(d, tmp_path / "drafts")["spell_sources"][0]
    assert book["location"]["kind"] == "container"
    post(client, d, "inventory/move", {"category": "source", "instance_id": book["instance_id"],
                                       "dest_kind": "carried"})
    spec = _finalize(client, tmp_path, d)
    assert [(s.name, s.location.kind) for s in spec.spell_sources] == [
        ("Charms of the Fey Court", "carried")]
