"""Sheaf Sheets II (Particulars) and IV (Grimoire): notes from the first rule,
special abilities without creation-time referee options and with their source
inline, and the C5 Grimoire (memorise circles, the "Memorised today" strip, the
caster level in the header)."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters.storage import save_character
from aose.models.character import CharacterSpec, ClassEntry, SpellSlot
from aose.models.ruleset import RuleSet
from aose.web.app import create_app
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")
SHEET_CSS = PROJECT_ROOT / "aose" / "web" / "static" / "sheaf" / "sheet.css"
ABIL = {"STR": 15, "INT": 16, "WIS": 15, "DEX": 13, "CON": 14, "CHA": 10}


def _entry(class_id, level=1, **kw):
    return ClassEntry(class_id=class_id, level=level, hp_rolls=[4] * level, **kw)


@pytest.fixture
def client(tmp_path):
    chars = tmp_path / "characters"
    chars.mkdir()
    save_character("thorin", CharacterSpec(
        name="Thorin", race_id="dwarf", abilities=ABIL, alignment="law",
        classes=[_entry("fighter")], ruleset=RuleSet(), notes="Owes the temple 50 gp."), chars)
    save_character("mira", CharacterSpec(
        name="Mira", race_id="human", abilities=ABIL, alignment="law",
        classes=[_entry("magic_user", 3, spellbook=["magic_user_sleep", "magic_user_light"])],
        ruleset=RuleSet()), chars)
    save_character("mira2", CharacterSpec(
        name="Mira", race_id="human", abilities=ABIL, alignment="law",
        classes=[_entry("magic_user", 1, spellbook=["magic_user_sleep", "magic_user_light"],
                        slots=[SpellSlot(level=1, spell_id="magic_user_sleep")])],
        ruleset=RuleSet()), chars)
    save_character("anselm", CharacterSpec(
        name="Anselm", race_id="human", abilities=ABIL, alignment="law",
        classes=[_entry("cleric", 2, slots=[SpellSlot(level=1, spell_id="cleric_cure_light_wounds")])],
        ruleset=RuleSet()), chars)
    save_character("aerin", CharacterSpec(
        name="Aerin", race_id="elf", abilities=ABIL, alignment="neutral",
        classes=[_entry("fighter", 1), _entry("magic_user", 2, spellbook=["magic_user_sleep"])],
        ruleset=RuleSet(multiclassing=True)), chars)
    app = create_app(data_dir=DATA_DIR, characters_dir=chars,
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples")
    return TestClient(app, follow_redirects=False)


def _leaf(html, n):
    start = html.index(f'id="sheet-{n}"')
    nxt = html.find('<section class="leaf', start)
    return html[start:nxt if nxt > 0 else len(html)]


# ── Particulars ──────────────────────────────────────────────────────────

def test_referee_options_stay_off_the_sheet_face_but_reach_print(client):
    face = _leaf(client.get("/character/thorin").text, 2)
    assert "NPC-Only Classes" not in face
    assert "Detect Room Traps" in face
    assert "NPC-Only Classes" in client.get("/character/thorin/print").text


def test_same_named_abilities_carry_their_source_inline(client):
    face = _leaf(client.get("/character/thorin").text, 2)
    srcs = re.findall(r'>Combat <em class="src">(\w+)</em>', face)
    assert srcs == ["dwarf", "fighter"]
    # the rules text is still behind each entry's modal
    assert face.count('data-title="Combat"') == 2


def test_notes_start_on_the_first_rule(client):
    face = _leaf(client.get("/character/thorin").text, 2)
    assert re.search(r'class="notes-body"[^>]*><span class="notes-text">Owes the temple', face)
    css = SHEET_CSS.read_text(encoding="utf-8")
    rule = re.search(r"\.sheaf \.notes-body\{([^}]*)\}", css).group(1)
    assert "align-items:flex-start" in rule and "text-align:left" in rule


# ── Grimoire ─────────────────────────────────────────────────────────────

def test_grimoire_header_names_the_caster_level(client):
    assert "arcane caster · level 3" in _leaf(client.get("/character/mira").text, 4)
    assert "divine caster · level 2" in _leaf(client.get("/character/anselm").text, 4)
    assert "arcane caster · level 2" in _leaf(client.get("/character/aerin").text, 4)


def test_empty_slate_and_memorise_circles(client):
    face = _leaf(client.get("/character/mira").text, 4)
    assert "Memorised today" in face and "0 of 3" in face
    assert "the slate is clean — Memorise ☞" in face
    assert "In the spell book · 1st circle" in face
    # each unmemorised book spell has a hollow circle that memorises it in place
    forms = re.findall(r'<form method="post" action="/character/mira/spells/assign" class="mem-f">(.*?)</form>', face, re.S)
    assert len(forms) == 2
    assert all('class="mem"' in f and 'name="spell_id"' in f for f in forms)


def test_memorised_spell_fills_its_circle(client):
    face = _leaf(client.get("/character/mira2").text, 4)
    assert "1 of 1" in face and "the slate is clean" not in face
    assert re.search(r'class="mem on"', face)
    # no free 1st-circle slot left: Light's circle opens the drawer rather than POSTing
    assert 'class="mem-f"' not in face
    assert re.search(r'class="mem"[^>]*data-drawer="drawer-spells"', face)


def test_divine_caster_shows_only_memorised(client):
    face = _leaf(client.get("/character/anselm").text, 4)
    assert "Cure Light Wounds" in face and "In the spell book" not in face
    assert "Memorised today" in face and "1 of 1" in face


def test_optional_rule_moves_from_the_name_into_the_source(client):
    face = _leaf(client.get("/character/mira").text, 2)
    assert 'Magic-Users and Staves <em class="src">magic-user · optional rule</em>' in face
    assert 'data-title="Magic-Users and Staves (Optional Rule)"' in face
