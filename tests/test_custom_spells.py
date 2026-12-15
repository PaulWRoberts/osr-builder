"""A player's own spells (phase 3r Task 3): written on the character, overlaid
on the game data for that character only, known and memorised like any other
once learned, and always shown as text, never HTML."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.loader import GameData
from aose.engine import spells as spell_engine
from aose.engine.custom_spells import (
    CustomSpellError, approve, as_spell, decline, delete, edit, in_research, is_custom,
    learned, markdown_inert, max_level, research_ready, with_custom_spells, write, written,
)
from aose.models import CharacterSpec, ClassEntry, ResearchProject, RuleSet, SpellSlot
from aose.paths import game_dir
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from aose.web.print_render import render_print_sheet
from tests.conftest import page_markup
from tests.test_spell_book_rules import fx, fx_ruleset  # noqa: F401  (fixtures)

ABILITIES = {"STR": 10, "INT": 13, "WIS": 13, "DEX": 10, "CON": 10, "CHA": 10}


@pytest.fixture(scope="module")
def ose():
    return GameData.load(game_dir("ose"))


def character(class_id="magic_user", level=3, **entry):
    return CharacterSpec(
        name="Caster", abilities=ABILITIES, race_id="human", alignment="neutral",
        classes=[ClassEntry(class_id=class_id, level=level, hp_rolls=[3] * level, **entry)],
        ruleset=RuleSet(advanced_spell_books=False),
    )


def magic_user(level=3, **entry):
    return character("magic_user", level, **entry)


def cleric(level=2, **entry):
    return character("cleric", level, **entry)


def learn_custom(spec, cs):
    spec.classes[0].spellbook.append(cs.id)


@pytest.fixture
def client(tmp_path):
    app = create_app(
        data_dir=game_dir("ose"), characters_dir=tmp_path / "characters",
        drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
        settings_path=tmp_path / "settings.json",
    )
    (tmp_path / "examples").mkdir()
    c = TestClient(app, follow_redirects=False)
    c._characters_dir = tmp_path / "characters"
    return c


# ── Writing ───────────────────────────────────────────────────────────────

def test_writing_a_spell_outside_a_campaign_approves_it(ose):
    spec = magic_user(level=3)
    cs = write(spec, ose, "magic_user", name="Ember Ward", level=2,
               description="A ring of warm air.", in_campaign=False)
    assert cs.id.startswith("custom_") and is_custom(cs.id)
    assert (cs.status, cs.approved_by) == ("approved", "")
    assert spec.custom_spells == [cs]
    other = write(magic_user(level=3), ose, "magic_user", name="X", level=1,
                  description="d", in_campaign=True)
    assert other.status == "proposed"


def test_a_spell_level_must_fit_the_class(ose):
    assert max_level(ose.classes["magic_user"]) == 6
    assert max_level(ose.classes["cleric"]) == 5
    spec = magic_user(level=3)
    for level in (0, 7):
        with pytest.raises(CustomSpellError, match="level 1 to 6"):
            write(spec, ose, "magic_user", name="Too Far", level=level, description="d",
                  in_campaign=False)
    with pytest.raises(CustomSpellError, match="no class"):
        write(spec, ose, "cleric", name="Prayer", level=1, description="d", in_campaign=False)
    fighter = character("fighter", 3)
    with pytest.raises(CustomSpellError, match="can't research"):
        write(fighter, ose, "fighter", name="Shout", level=1, description="d", in_campaign=False)
    assert spec.custom_spells == []


def test_names_and_reverse_names_are_checked(ose):
    spec = magic_user(level=3, spellbook=["magic_user_magic_missile"])
    write(spec, ose, "magic_user", name="Ember Ward", level=1, description="d", in_campaign=False)
    with pytest.raises(CustomSpellError, match="already has a spell named"):
        write(spec, ose, "magic_user", name="ember ward", level=1, description="d",
              in_campaign=False)
    with pytest.raises(CustomSpellError, match="already has a spell named"):
        write(spec, ose, "magic_user", name="MAGIC MISSILE", level=1, description="d",
              in_campaign=False)
    with pytest.raises(CustomSpellError, match="reversible"):
        write(spec, ose, "magic_user", name="Chill", level=1, description="d",
              reverse_name="Warmth", in_campaign=False)
    cs = write(spec, ose, "magic_user", name="Chill", level=1, description="d",
               reversible=True, reverse_name="Warmth", in_campaign=False)
    assert as_spell(cs, ose).reverse_name == "Warmth"


def test_a_grant_not_yet_reached_refuses(ose):
    data = with_custom_spells(ose, magic_user())
    cls = data.classes["magic_user"].model_copy(update={
        "research": data.classes["magic_user"].research.model_copy(update={"from_level": 4})})
    shifted = type(data)(**{**data.__dict__, "classes": {**data.classes, "magic_user": cls}})
    with pytest.raises(CustomSpellError, match="from level 4"):
        write(magic_user(level=3), shifted, "magic_user", name="Early", level=1,
              description="d", in_campaign=False)
    assert write(magic_user(level=4), shifted, "magic_user", name="Early", level=1,
                 description="d", in_campaign=False).status == "approved"


# ── The overlay ───────────────────────────────────────────────────────────

def test_overlay_adds_only_this_characters_spells(ose):
    spec = magic_user(level=3)
    assert with_custom_spells(ose, spec) is ose
    cs = write(spec, ose, "magic_user", name="Ember Ward", level=2,
               description="A ring of warm air.", in_campaign=False)
    shown = with_custom_spells(ose, spec)
    spell = shown.spells[cs.id]
    assert (spell.name, spell.level, spell.spell_lists) == ("Ember Ward", 2, [])
    assert spell.source == ose.game.core_source and spell.core_source == ose.game.core_source
    assert spell.reverse_name is None
    assert cs.id not in ose.spells
    assert with_custom_spells(shown, spec).spells == shown.spells   # idempotent


def test_learned_custom_spell_is_known_and_memorised(ose, client):
    spec = magic_user(level=3)
    cs = write(spec, ose, "magic_user", name="Ember Ward", level=2,
               description="A ring of warm air.", in_campaign=False)
    learn_custom(spec, cs)
    block = build_sheet(spec, ose).spells[0]
    assert "Ember Ward" in [s.name for s in block.known]
    save_character("mu", spec, client._characters_dir)
    r = client.post("/character/mu/spells/assign",
                    data={"class_id": "magic_user", "level": 2, "spell_id": cs.id})
    assert r.status_code == 303
    saved = load_character("mu", client._characters_dir)
    assert [(s.level, s.spell_id) for s in saved.classes[0].slots] == [(2, cs.id)]
    r = client.get("/character/mu")
    assert r.status_code == 200 and "Ember Ward" in r.text


def test_divine_caster_knows_a_learned_custom_spell(ose):
    spec = cleric(level=2)
    cs = write(spec, ose, "cleric", name="Hearth Blessing", level=1, description="Warmth.",
               in_campaign=False)
    data = with_custom_spells(ose, spec)
    entry, cls = spec.classes[0], data.classes["cleric"]
    assert cs.id not in {s.id for s in spell_engine.known_spells(entry, cls, data)}
    learn_custom(spec, cs)
    known = spell_engine.known_spells(spec.classes[0], cls, data)
    assert cs.id in {s.id for s in known}
    assert len(known) == len({s.id for s in known})


def test_custom_spells_are_never_learnable(ose):
    spec = magic_user(level=3)
    cs = write(spec, ose, "magic_user", name="Ember Ward", level=1, description="d",
               in_campaign=False)
    data = with_custom_spells(ose, spec)
    entry, cls = spec.classes[0], data.classes["magic_user"]
    assert cs.id not in {s.id for s in spell_engine.learnable_spells(entry, cls, data)}
    with pytest.raises(spell_engine.SpellError, match="spell list"):
        spell_engine.learn(entry, cls, data, spec.ruleset, cs.id)


def test_add_refusal_matches_learn_for_listed_spells(ose):
    cls = ose.classes["magic_user"]
    full = magic_user(level=1, spellbook=["magic_user_magic_missile"]).classes[0]
    rules = RuleSet(advanced_spell_books=False)
    message = spell_engine.add_refusal(full, cls, ose, rules, "magic_user_sleep")
    assert message == ("Standard spell-book rules: only 1 level-1 spell(s) may be known "
                       "at this level")
    with pytest.raises(spell_engine.SpellError) as err:
        spell_engine.learn(full, cls, ose, rules, "magic_user_sleep")
    assert str(err.value) == message
    assert spell_engine.add_refusal(full, cls, ose, rules, "magic_user_magic_missile") == \
        "'magic_user_magic_missile' is already known"
    empty = magic_user(level=1).classes[0]
    assert spell_engine.add_refusal(empty, cls, ose, rules, "magic_user_sleep") is None
    # Research is allowed under the Advanced rules: no copy-only refusal.
    assert spell_engine.add_refusal(empty, cls, ose, RuleSet(advanced_spell_books=True),
                                    "magic_user_sleep") is None


def test_add_refusal_for_custom_and_divine_spells(ose):
    spec = magic_user(level=1, spellbook=["magic_user_magic_missile"])
    cs = write(spec, ose, "magic_user", name="Ember Ward", level=1, description="d",
               in_campaign=False)
    data = with_custom_spells(ose, spec)
    entry, cls = spec.classes[0], data.classes["magic_user"]
    # The cap counts every level-1 spell known, so a full book refuses a custom one too.
    assert "only 1 level-1" in spell_engine.add_refusal(entry, cls, data, spec.ruleset, cs.id,
                                                       custom=True)
    roomy = magic_user(level=1).classes[0]
    assert spell_engine.add_refusal(roomy, cls, data, spec.ruleset, cs.id, custom=True) is None
    priest = cleric(level=2)
    hymn = write(priest, ose, "cleric", name="Hymn", level=1, description="d", in_campaign=False)
    pdata = with_custom_spells(ose, priest)
    pentry, pcls = priest.classes[0], pdata.classes["cleric"]
    assert spell_engine.add_refusal(pentry, pcls, pdata, priest.ruleset, "cleric_cure_light_wounds") \
        == "Cure Light Wounds is already known: a divine caster knows its whole list"
    assert spell_engine.add_refusal(pentry, pcls, pdata, priest.ruleset, hymn.id, custom=True) is None
    learn_custom(priest, hymn)
    assert "already known" in spell_engine.add_refusal(
        priest.classes[0], pcls, pdata, priest.ruleset, hymn.id, custom=True)


# ── Editing, deleting, rulings ────────────────────────────────────────────

def test_edit_and_delete_refused_once_learned_or_researching(ose):
    spec = magic_user(level=3)
    cs = write(spec, ose, "magic_user", name="Ember Ward", level=1, description="d",
               in_campaign=False)
    learn_custom(spec, cs)
    assert learned(spec, cs)
    with pytest.raises(CustomSpellError, match="learned"):
        edit(spec, ose, cs.id, in_campaign=False, name="Other")
    with pytest.raises(CustomSpellError, match="learned"):
        delete(spec, cs.id)
    # Forget it but keep it memorised: still learned, still not deletable.
    spec.classes[0].slots = [SpellSlot(level=1, spell_id=cs.id)]
    spec.classes[0].spellbook = []
    assert learned(spec, cs)
    with pytest.raises(CustomSpellError, match="learned"):
        delete(spec, cs.id)
    spec.classes[0].slots = []
    spec.research = [ResearchProject(id="a" * 12, kind="spell", class_id="magic_user",
                                     spell_ids=[cs.id], weeks=2, gp=1000)]
    assert in_research(spec, cs.id)
    with pytest.raises(CustomSpellError, match="researched"):
        delete(spec, cs.id)
    with pytest.raises(CustomSpellError, match="researched"):
        approve(spec, ose, cs.id, by="ref")
    with pytest.raises(CustomSpellError, match="researched"):
        decline(spec, cs.id, by="ref")
    spec.research[0] = spec.research[0].model_copy(update={"outcome": "failed"})
    assert not in_research(spec, cs.id)
    delete(spec, cs.id)
    assert spec.custom_spells == []


def test_forgetting_a_custom_spell_clears_its_slots_and_the_sheet_survives_delete(ose):
    spec = magic_user(level=3)
    cs = write(spec, ose, "magic_user", name="Ember Ward", level=1, description="d",
               in_campaign=False)
    learn_custom(spec, cs)
    spec.classes[0].slots = [SpellSlot(level=1, spell_id=cs.id),
                             SpellSlot(level=1, spell_id="magic_user_sleep")]
    spec.classes[0] = spell_engine.forget(spec.classes[0], cs.id)
    assert [s.spell_id for s in spec.classes[0].slots] == ["magic_user_sleep"]
    delete(spec, cs.id)
    build_sheet(spec, ose)   # no KeyError
    # A stale slot left by a hand-made save still renders.
    spec.classes[0].slots.append(SpellSlot(level=1, spell_id=cs.id))
    build_sheet(spec, ose)


def test_a_forgotten_spell_still_written_in_a_book_is_locked(fx):
    """I5: where learning writes a book (A74), forgetting a researched own
    spell leaves it in the book; it can't then be edited, approved or
    deleted (which would leave the book holding a dangling id)."""
    from aose.engine.spell_sources import new_spell_source
    spec = CharacterSpec(
        name="Scribe", abilities=ABILITIES, race_id="fx_kin", alignment="neutral",
        classes=[ClassEntry(class_id="fx_scribe", level=1, hp_rolls=[3])],
        ruleset=fx_ruleset())
    cs = write(spec, fx, "fx_scribe", name="Moth Call", level=1, description="d",
               in_campaign=False)
    learn_custom(spec, cs)
    spec.spell_sources.append(new_spell_source("spellbook", "arcane", [cs.id],
                                               with_custom_spells(fx, spec)))
    spec.classes[0] = spell_engine.forget(spec.classes[0], cs.id)
    assert not learned(spec, cs) and written(spec, cs)
    for attempt in (lambda: edit(spec, fx, cs.id, in_campaign=False, description="x"),
                    lambda: approve(spec, fx, cs.id, by="Ref"),
                    lambda: delete(spec, cs.id)):
        with pytest.raises(CustomSpellError, match="is written in a spell book"):
            attempt()
    assert [c.id for c in spec.custom_spells] == [cs.id]
    from aose.sheet.research_view import research_panel
    assert research_panel(spec, fx, in_campaign=False).custom_spells[0].editable is False


def test_edit_in_a_campaign_returns_it_to_proposed(ose):
    spec = magic_user(level=5)
    cs = write(spec, ose, "magic_user", name="Ember Ward", level=1, description="d",
               in_campaign=True)
    assert not research_ready(cs, in_campaign=True)
    ok = approve(spec, ose, cs.id, by="uid-ref", level=2, fail_at_or_below=20, note="Fine.")
    assert (ok.status, ok.approved_by, ok.level, ok.fail_at_or_below) == ("approved", "uid-ref", 2, 20)
    assert research_ready(ok, in_campaign=True)
    again = edit(spec, ose, cs.id, in_campaign=True, description="Hotter.")
    assert (again.status, again.approved_by, again.referee_note, again.fail_at_or_below) == (
        "proposed", "", "", None)
    assert (again.level, again.description) == (2, "Hotter.")
    assert research_ready(again, in_campaign=False)
    with pytest.raises(CustomSpellError, match="failure chance is 15 to 99"):
        approve(spec, ose, cs.id, by="uid-ref", fail_at_or_below=10)
    with pytest.raises(CustomSpellError, match="level 1 to 6"):
        approve(spec, ose, cs.id, by="uid-ref", level=7)
    no = decline(spec, cs.id, by="uid-ref", note="Too strong.")
    assert (no.status, no.referee_note) == ("declined", "Too strong.")
    assert not research_ready(no, in_campaign=True)


# ── Safe text ─────────────────────────────────────────────────────────────

HOSTILE = {
    "img": "<img src=x onerror=alert(1)>",
    "link": "[x](javascript:alert(1))",
    "script": "<script>alert(1)</script>",
}


def test_markdown_inert_escapes_html_and_markdown():
    assert markdown_inert("<b>") == "&lt;b&gt;"
    assert markdown_inert("[x](javascript:alert(1))") == r"\[x\]\(javascript\:alert\(1\)\)"


def _assert_inert(html: str) -> None:
    assert "<img src=x" not in html
    assert 'href="javascript:' not in html
    assert "<script>alert(1)" not in html


def test_custom_spell_text_is_never_html(ose, client):
    spec = magic_user(level=5)
    for i, text in enumerate(HOSTILE.values()):
        cs = write(spec, ose, "magic_user", name=f"Spell {i}", level=i + 1, description=text,
                   in_campaign=False)
        learn_custom(spec, cs)
    save_character("mu", spec, client._characters_dir)
    html = client.get("/character/mu").text
    _assert_inert(html)
    assert "Spell 0" in page_markup(html)
    assert "&lt;img" in html     # the text is there, escaped
    printed = client.get("/character/mu/print").text
    _assert_inert(printed)
    # The campaign sheet shows descriptions as plain, escaped text.
    campaign = render_print_sheet(build_sheet(spec, ose), game=ose.game, auto_print=False,
                                  campaign_view=True, projected_spec=spec)
    _assert_inert(campaign)
    assert "&lt;img src=x onerror=alert(1)&gt;" in campaign
    assert "[x](javascript:alert(1))" in campaign


LIVE_HANDLER = re.compile(r"<[^<>]*\bon(mouseover|error)\s*=")
PLAIN = "The caster's hand glows for 60' around, \"warm\" & bright."


def test_markdown_inert_keeps_ordinary_punctuation():
    """Quotes need no escaping in HTML text (I3): an apostrophe stays an
    apostrophe, so no backslash can break an entity; a setext rule is inert."""
    assert markdown_inert("The caster's 60' ward") == "The caster's 60' ward"
    assert markdown_inert('a "b"') == 'a "b"'
    assert markdown_inert("Heading\n===") == "Heading\n\\=\\=\\="


def test_ordinary_punctuation_reads_as_written(ose, client):
    spec = magic_user(level=5)
    cs = write(spec, ose, "magic_user", name="Glow", level=1, description=PLAIN,
               in_campaign=False)
    learn_custom(spec, cs)
    save_character("mu", spec, client._characters_dir)
    for url in ("/character/mu", "/character/mu/print"):
        html = client.get(url).text
        assert "&#x27;" not in html and "&amp;#" not in html and "\\#" not in html, url
    sheet = client.get("/character/mu").text                    # the print sheet shows no descriptions
    assert "caster's hand glows for 60' around" in sheet.replace("&#39;", "'")
    campaign = render_print_sheet(build_sheet(spec, ose), game=ose.game, auto_print=False,
                                  campaign_view=True, projected_spec=spec)
    assert "&amp;#" not in campaign
    assert "caster&#39;s hand glows for 60&#39; around" in campaign


def test_quote_payloads_stay_text(ose, client):
    """With quotes left raw, an attribute-breaking payload is still only text."""
    spec = magic_user(level=5)
    payload = '" onmouseover="alert(1)" x=\'<img src=x onerror=alert(1)>'
    cs = write(spec, ose, "magic_user", name="Trap", level=1, description=payload,
               in_campaign=False)
    learn_custom(spec, cs)
    save_character("mu", spec, client._characters_dir)
    for url in ("/character/mu", "/character/mu/print"):
        html = client.get(url).text
        _assert_inert(html)
        assert not LIVE_HANDLER.search(html), url               # text only, never a tag
    assert "onmouseover" in client.get("/character/mu").text   # shown, as text
    campaign = render_print_sheet(build_sheet(spec, ose), game=ose.game, auto_print=False,
                                  campaign_view=True, projected_spec=spec)
    _assert_inert(campaign)
    assert not LIVE_HANDLER.search(campaign) and "onmouseover" in campaign


def test_custom_spell_routes(client):
    save_character("mu", magic_user(level=3), client._characters_dir)
    r = client.post("/character/mu/custom-spells", data={
        "class_id": "magic_user", "name": "Ember Ward", "level": 2,
        "description": "A ring of warm air.", "range": "30'", "duration": "1 turn"})
    assert r.status_code == 303 and r.headers["location"] == "/character/mu"
    (cs,) = load_character("mu", client._characters_dir).custom_spells
    assert (cs.name, cs.level, cs.range, cs.status) == ("Ember Ward", 2, "30'", "approved")
    r = client.post(f"/character/mu/custom-spells/{cs.id}", data={
        "name": "Ember Ward", "level": 3, "description": "Hotter.",
        "reversible": "on", "reverse_name": "Frost Ward"})
    assert r.status_code == 303
    (cs,) = load_character("mu", client._characters_dir).custom_spells
    assert (cs.level, cs.description, cs.reversible, cs.reverse_name) == (
        3, "Hotter.", True, "Frost Ward")
    bad = client.post("/character/mu/custom-spells", data={
        "class_id": "magic_user", "name": "Far", "level": 9, "description": "d"})
    assert bad.status_code == 400
    r = client.post(f"/character/mu/custom-spells/{cs.id}/delete")
    assert r.status_code == 303
    assert load_character("mu", client._characters_dir).custom_spells == []
    assert client.post(f"/character/mu/custom-spells/{cs.id}/delete").status_code == 400


@pytest.mark.parametrize("field, value, message", [
    ("reverse_name", "R" * 81, "Reversed name is at most 80 characters"),        # M1
    ("range", "r" * 81, "Range is at most 80 characters"),                       # M2
    ("duration", "d" * 81, "Duration is at most 80 characters"),
    ("description", "x" * 4001, "Description is at most 4000 characters"),
], ids=["reverse_name", "range", "duration", "description"])
def test_an_overlong_field_is_refused_by_name(client, field, value, message):
    save_character("mu", magic_user(level=3), client._characters_dir)
    form = {"class_id": "magic_user", "name": "Ember Ward", "level": 1,
            "description": "A ring of warm air.", "reversible": "true", field: value}
    r = client.post("/character/mu/custom-spells", data=form)
    assert r.status_code == 400 and r.json()["detail"] == message
    assert load_character("mu", client._characters_dir).custom_spells == []
