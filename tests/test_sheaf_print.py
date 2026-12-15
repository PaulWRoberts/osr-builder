"""Sheaf stage 6: the read-only render (print, shares, campaign view) as sheets."""
import re
from pathlib import Path

from aose.data.loader import GameData
from aose.models.character import CharacterSpec, ClassEntry
from aose.models.ruleset import RuleSet
from aose.sheet.view import build_sheet
from aose.web.print_render import render_print_sheet
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))


def _render(class_id="fighter", **kw):
    spec = CharacterSpec(
        name="Thorin", race_id="human",
        abilities={"STR": 15, "INT": 16, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10},
        alignment="law", classes=[ClassEntry(class_id=class_id, level=1, hp_rolls=[6], **kw)],
        ruleset=RuleSet())
    return render_print_sheet(build_sheet(spec, DATA), game=DATA.game, auto_print=False)


def test_saves_print_their_numbers():
    html = _render()
    rows = re.findall(r'<tr><td>([^<]+)</td><td class="num">(\d+)</td></tr>', html)
    assert len(rows) == 5, rows


def test_render_is_grouped_into_sheets():
    html = _render()
    assert re.findall(r'data-sheet="([^"]+)"', html) == ["I", "II", "III"]
    assert "Sheet I</span> The Record" in html


def test_caster_render_adds_the_grimoire():
    html = _render("magic_user", spellbook=["magic_user_magic_missile"])
    assert 'data-sheet="IV"' in html and "Magic Missile" in html


def test_print_is_one_landscape_sheet_per_page():
    css = (Path(__file__).parent.parent / "aose/web/static/print.css").read_text(encoding="utf-8")
    assert "size: letter landscape" in css and "break-after: page" in css


def test_campaign_ledger_css_is_linked_and_clean():
    from aose.web.spa import _STYLESHEETS
    root = Path(__file__).parent.parent / "aose/web/static"
    assert "/static/sheaf/ledger.css" in _STYLESHEETS
    css = (root / "sheaf/ledger.css").read_text(encoding="utf-8")
    assert "http" not in css and "mix-blend-mode" not in css
    shell = (Path(__file__).parent.parent / "frontend/src/pages/campaigns/Shell.svelte").read_text(encoding="utf-8")
    assert 'class="campaign-shell leafpage ledger"' in shell


def test_print_shows_innate_use_periods_and_grant_roll_results():
    """3b fix wave M2: the paper sheet carries each innate ability's uses in the
    live sheet's words (DPB p93: a lesser rune 2/day and a greater rune once a
    week at Level 5) and every Rune Granted result, "no rune" included (p92)."""
    from aose.data.games import pinned_spec
    dw = GameData.load(game_dir("dolmenwood"))
    spec = pinned_spec(CharacterSpec(
        name="Wren", race_id="human", race_method="race_and_class", alignment="neutral",
        abilities={"STR": 10, "INT": 13, "WIS": 10, "DEX": 13, "CON": 10, "CHA": 13},
        ruleset=RuleSet(game="dolmenwood"),
        classes=[ClassEntry(class_id="enchanter", level=5, hp_rolls=[4] * 5)],
        feature_choices={"glamours": ["awe", "beguilement", "cloak_of_darkness", "conjure_treats"],
                         "lesser_runes": ["deathly_blossom", "fog_cloud", "gust_of_wind"],
                         "greater_runes": ["fairy_gold"]},
        grant_rolls={"rune_granted": {2: 9, 3: 5, 4: 2, 5: 6}}), dw)
    html = render_print_sheet(build_sheet(spec, dw), game=dw.game, auto_print=False)
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    assert "Deathly Blossom — 2/day" in text
    assert "Fairy Gold — 1 per week" in text
    assert "Level 4: 2 · Fickle displeasure" in text
    assert "Level 2: 9 ·" in text


def test_print_uses_per_matches_the_live_sheets_words():
    """``uses_per`` twins ``usesPer`` (frontend/tests/uses.test.js holds the same table)."""
    from types import SimpleNamespace as Row
    from aose.web.print_render import uses_per
    assert uses_per(Row(max_uses=2, period="day")) == "2/day"
    assert [uses_per(Row(max_uses=1, period=p)) for p in ("level", "week", "year", "ever")] == [
        "1 per Level", "1 per week", "1 per year", "1 ever"]
