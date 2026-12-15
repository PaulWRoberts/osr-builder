"""Sheaf stage 2: the live character sheet as a sheaf of fixed sheets."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters.storage import save_character
from aose.models.character import CharacterSpec, ClassEntry
from aose.models.ruleset import RuleSet
from aose.web.app import create_app
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")
SHEET_CSS = PROJECT_ROOT / "aose" / "web" / "static" / "sheaf" / "sheet.css"


def _spec(name, class_id, race_id="human", **kw):
    return CharacterSpec(
        name=name, race_id=race_id,
        abilities={"STR": 15, "INT": 16, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10},
        alignment="law", classes=[ClassEntry(class_id=class_id, level=1, hp_rolls=[6], **kw)],
        ruleset=RuleSet(),
    )


@pytest.fixture
def client(tmp_path):
    chars = tmp_path / "characters"
    chars.mkdir()
    save_character("thorin", _spec("Thorin", "fighter", race_id="dwarf"), chars)
    save_character("mira", _spec("Mira", "magic_user"), chars)
    app = create_app(data_dir=DATA_DIR, characters_dir=chars,
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples")
    return TestClient(app, follow_redirects=False)


def _leaves(html):
    return re.findall(r'<section class="leaf[^"]*"[^>]*id="(sheet-\d)"', html)


def test_non_caster_has_three_sheets_with_tabs(client):
    html = client.get("/character/thorin").text
    assert _leaves(html) == ["sheet-1", "sheet-2", "sheet-3"]
    assert html.count('role="tab"') == 3 and html.count('role="tabpanel"') == 3
    assert "Sheet III of III" in html and "Sheet IV" not in html


def test_caster_gets_the_grimoire(client):
    html = client.get("/character/mira").text
    assert _leaves(html) == ["sheet-1", "sheet-2", "sheet-3", "sheet-4"]
    assert "Sheet IV of IV" in html and ">Grimoire<" in html


def test_only_the_top_sheet_is_live(client):
    """Sheet I starts on top; lower sheets are inert and their tabs unselected."""
    html = client.get("/character/thorin").text
    panels = re.findall(r'<div class="parch folio"[^>]*>', html)
    assert len(panels) == 3
    assert "inert" not in panels[0]
    assert all("inert" in p for p in panels[1:])
    tabs = re.findall(r'<button class="ltab"[^>]*>', html)
    assert 'aria-selected="true"' in tabs[0]
    assert all('aria-selected="false"' in t for t in tabs[1:])


def test_sheet_page_drops_the_backing_page(client):
    html = client.get("/character/thorin").text
    assert re.search(r'class="page-lay bare"', html)
    assert "page-lay bare" not in client.get("/settings").text


def test_record_sheet_triggers_keep_their_overlays(client):
    html = client.get("/character/thorin").text
    for trigger in ('data-modal="modal-rest"', 'data-pop="pop-hp"', 'data-modal="modal-matrix"',
                    'data-modal="modal-ac"', 'data-modal="modal-drain"', 'data-modal="modal-rules"',
                    'data-modal="modal-ability-STR"', 'data-pop="pop-temp"', 'data-modal="modal-notes"',
                    'data-modal="modal-wealth"', 'data-drawer="drawer-equip"'):
        assert trigger in html, trigger
    for overlay in ("modal-rest", "pop-hp", "modal-matrix", "modal-ac", "modal-drain",
                    "modal-rules", "modal-wealth", "drawer-equip", "modal-notes"):
        assert f'id="{overlay}"' in html, overlay
    assert 'action="/character/thorin/xp"' in html


def test_level_up_seal_is_grey_until_the_xp_is_there(client):
    html = client.get("/character/thorin").text
    assert 'class="levelup"' in html and "levelup live" not in html


def test_level_up_seal_goes_live(tmp_path):
    chars = tmp_path / "characters"
    chars.mkdir()
    spec = _spec("Bram", "fighter")
    spec.classes[0].xp = 2500
    save_character("bram", spec, chars)
    app = create_app(data_dir=DATA_DIR, characters_dir=chars,
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples")
    html = TestClient(app).get("/character/bram").text
    assert re.search(r'class="levelup live"[^>]*data-modal="modal-levelup-fighter"', html)
    assert "Level up → 2" in html


def test_delete_lives_on_the_roster_not_the_sheet(client):
    sheet = client.get("/character/thorin").text
    assert "modal-delete" not in sheet
    roster = client.get("/").text
    assert 'data-modal="modal-delete-thorin"' in roster and 'id="modal-delete-thorin"' in roster
    assert "Strike From the Record" in roster
    assert 'action="/character/thorin/delete"' in roster


def test_purse_shows_carried_coins_only(client):
    html = client.get("/character/thorin").text
    assert html.count('class="coin') == 5


def test_the_portrait_frame_shows_the_race_default(client):
    html = client.get("/character/thorin").text
    assert re.search(r'<img[^>]+src="/portraits/ose/dwarf-male\.webp\?v=[0-9a-f]{12}"', html)
    assert "sketch-placeholder" not in html


def test_sheet_css_is_scoped_and_loaded(client):
    html = client.get("/").text
    assert "/static/sheaf/sheet.css" in html
    css = SHEET_CSS.read_text(encoding="utf-8")
    body = re.sub(r"/\*.*?\*/", "", re.sub(r"@media[^{]*\{", "", css), flags=re.S)
    rules = [r.strip() for r in re.findall(r"([^{}]+)\{", body)]
    bare = [r for r in rules if r
            and ".sheaf" not in r and ".page-lay.bare" not in r and ".purse-tag" not in r
            and not re.match(r"^\d", r)]
    assert bare == [], bare
    assert "mix-blend-mode" not in css and "http" not in css


# ── Stage 3: phones ─────────────────────────────────────────────────────────

def test_phone_layout_lives_in_the_sheet_css():
    css = SHEET_CSS.read_text(encoding="utf-8")
    assert "@media (max-width:900px)" in css
    assert ".sa.open" in css and ".qbar.leafbar" in css


# ── Stage 4: companion mini sheets ─────────────────────────────────────────

def test_company_rows_lay_mini_sheets(client, tmp_path):
    from aose.characters.storage import load_character
    from aose.models import AnimalInstance
    chars = tmp_path / "characters"
    spec = load_character("thorin", chars)
    spec.animals = [AnimalInstance(instance_id="a1", catalog_id="mule")]
    save_character("thorin", spec, chars)
    r = client.post("/character/thorin/retainer/add", data={
        "name": "Sten", "class_id": "fighter", "level": "1",
        "race_id": "human", "alignment": "neutral"})
    assert r.status_code == 303
    rid = load_character("thorin", chars).retainers[0].id
    html = client.get("/character/thorin").text
    assert f'data-modal="modal-companion-{rid}"' in html
    assert 'data-modal="modal-companion-a1"' in html
    assert re.search(rf'id="modal-companion-{rid}"[^>]*data-keep-open', html) or \
        re.search(rf'data-keep-open[^>]*id="modal-companion-{rid}"', html)
    assert 'id="modal-companion-a1"' in html
    assert f'action="/character/thorin/retainer/{rid}/hp"' in html
    assert 'action="/character/thorin/animal/a1/hp"' in html


def test_hire_is_a_modal_on_possessions(client):
    html = client.get("/character/thorin").text
    assert 'data-modal="modal-hire"' in html and 'id="modal-hire"' in html
    assert 'action="/character/thorin/retainer/add"' in html


def _phone_css():
    css = SHEET_CSS.read_text(encoding="utf-8")
    return css[css.index("@media (max-width:900px)"):]


def test_pile_lie_is_css_so_phone_tabs_share_one_baseline(client):
    """The pile's per-depth lie lives in sheet.css (keyed by data-depth), not
    inline, so the phone can square the pile and line its bottom tabs up."""
    html = client.get("/character/mira").text
    leaves = re.findall(r'<section class="leaf[^>]*>', html)
    assert [re.search(r'data-depth="(\d)"', s).group(1) for s in leaves] == ["0", "1", "2", "3"]
    assert all("transform" not in s for s in leaves)
    css = SHEET_CSS.read_text(encoding="utf-8")
    assert '.sheaf .leaf[data-depth="1"]{transform:translate(9px,9px) rotate(.55deg)}' in css
    phone = _phone_css()
    assert ".sheaf .leaf[data-depth]{transform:none}" in phone
    assert "env(safe-area-inset-bottom" in phone
    # the tabs hang below the page box: it must not clip them, nor the credits cover them
    assert ".page-lay.bare:has(.sheaf) > main.page{overflow:visible}" in phone
    assert ".page-lay.bare:has(.sheaf) ~ .credits{display:none}" in phone


def test_phone_full_list_escapes_the_leaf(client):
    """An opened list is a full-screen slip: its leaf drops the filter/transform
    and the folio its clip-path, which would otherwise anchor and clip it. The
    folio also stops scrolling: iOS WebKit anchors a fixed box inside a scrolled
    overflow box to that box's content, hiding the slip's × off-screen."""
    phone = _phone_css()
    open_leaf = re.search(r"\.sheaf \.leaf:has\(\.sa\.open\)\{([^}]*)\}", phone).group(1)
    assert "filter:none" in open_leaf and "transform:none !important" in open_leaf
    z = int(re.search(r"z-index:(\d+)", open_leaf).group(1))
    assert 30 < z < 40  # above the plaque, under the overlay scrim
    open_folio = re.search(r"\.sheaf \.leaf:has\(\.sa\.open\) > \.folio\{([^}]*)\}", phone).group(1)
    assert "clip-path:none !important" in open_folio
    assert "overflow:visible !important" in open_folio and "z-index:auto" in open_folio
    assert re.search(r"\.sheaf \.sa\.open\{position:fixed;inset:0;", phone)


# ── Sheet I layout: multiclass XP rows and the ability detail grid ─────────

def _multi_client(tmp_path):
    chars = tmp_path / "characters"
    chars.mkdir()
    spec = CharacterSpec(
        name="Aerin", race_id="elf",
        abilities={"STR": 16, "INT": 15, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 15},
        alignment="neutral",
        classes=[ClassEntry(class_id="fighter", level=1, xp=300, hp_rolls=[6]),
                 ClassEntry(class_id="magic_user", level=1, xp=300, hp_rolls=[3])],
        ruleset=RuleSet(multiclassing=True),
    )
    save_character("aerin", spec, chars)
    app = create_app(data_dir=DATA_DIR, characters_dir=chars,
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples")
    return TestClient(app)


def test_multiclass_xp_is_one_compact_row_per_class(tmp_path):
    """Each class of a multiclass is one grid row: label · xp of next · pips ·
    prime-req note · seal — never the single-class `.f` field whose value
    column squeezed to a sliver and wrapped over five lines (Sheet I clipped)."""
    html = _multi_client(tmp_path).get("/character/aerin").text
    assert re.search(r'class="xprow multi"', html)
    block = html[html.index('class="xps multi"'):html.index('class="xpgrant"')]
    assert re.findall(r'<div class="xp-track" data-class="(\w+)">', block) == ["fighter", "magic_user"]
    for cls in ("fighter", "magic_user"):
        row = block[block.index(f'data-class="{cls}"'):]
        row = row[:row.index("Level up") + 8]
        # label, value, pips, prime-req note, seal — in that order, no `.f` wrapper
        order = [row.index(s) for s in ('class="k"', 'class="xpv"', 'class="xpline"',
                                        'class="pr"', 'class="levelup')]
        assert order == sorted(order), cls
        assert '<div class="f">' not in row
    assert "of 2,000" in block and "+10% prime req." in block
    assert 'data-modal="modal-drain"' in html


def test_single_class_xp_keeps_the_experience_field(client):
    html = client.get("/character/thorin").text
    assert 'class="xprow"' in html and "xps multi" not in html
    assert re.search(r'<div class="f"><span class="k">Experience:</span>', html)


def test_multiclass_xp_css_shares_one_grid():
    css = SHEET_CSS.read_text(encoding="utf-8")
    desk = css[:css.index("@media (max-width:900px)")]
    assert re.search(r"\.sheaf \.xps\.multi\{display:grid;grid-template-columns:max-content max-content "
                     r"minmax\(\d+px,1fr\) max-content max-content", desk)
    assert ".sheaf .xps.multi .xp-track{display:contents}" in desk
    # the phone splits each class over two lines with named areas
    assert 'grid-template-areas:"k v s" "p p r"' in _phone_css()


def test_ability_cells_size_to_content_and_stack_when_dense(tmp_path):
    """Detail cells take content-sized tracks (no equal 1fr squeeze, no
    min-width:0) and rows of four or more cells stack label over value."""
    html = _multi_client(tmp_path).get("/character/aerin").text
    # STR (prime: Melee, Open Doors, XP Modifier + Temp) is dense; WIS is not
    assert re.search(r'<div class="subs dense" style="--cells:4">\s*<div><span class="cap">Melee', html)
    assert re.search(r'<div class="subs" style="--cells:2">\s*<div><span class="cap">Magic Saves', html)
    css = SHEET_CSS.read_text(encoding="utf-8")
    assert ".sheaf .subs{border:1.5px solid var(--ink);display:grid;grid-template-columns:repeat(var(--cells),auto)" in css
    assert "repeat(var(--cells),1fr)" not in css
    subs_items = re.search(r"\.sheaf \.subs > \*\{([^}]*)\}", css).group(1)
    assert "min-width:0" not in subs_items
    assert ".sheaf .subs.dense > *{grid-template-columns:none;grid-template-rows:auto 1fr" in css
    phone = _phone_css()
    assert ".sheaf .subs > *{grid-template-columns:none;grid-template-rows:auto 1fr" in phone
    assert ".sheaf .subs{height:auto;min-height:44px}" in phone


def test_phone_single_class_xp_stacks_so_the_line_does_not_wrap():
    """On a phone the single-class Experience field takes the full width and
    the Level-up seal drops beneath it, instead of the desktop two-column grid
    squeezing "2,500 of 2,000 · +10% prime req." into a narrow column."""
    phone = _phone_css()
    assert ".sheaf .xps:not(.multi) .xp-track{grid-template-columns:1fr}" in phone
    assert ".sheaf .xps:not(.multi) .xp-track .levelup{grid-column:1;grid-row:auto;justify-self:start}" in phone


def test_each_sheet_carries_its_own_seeded_ring_stain(client):
    # Real paper doesn't repeat: the cup ring is seeded per sheet (position, size, echo,
    # sometimes absent) and server rendering stays deterministic.

    first = client.get("/character/mira").text
    again = client.get("/character/mira").text
    rings = re.findall(r'class="parch folio"[^>]*style="([^"]*)"', first)
    assert rings == re.findall(r'class="parch folio"[^>]*style="([^"]*)"', again)
    stains = [re.search(r"--ring:([^;]*)", s) for s in rings]
    assert len(rings) >= 3
    present = [m.group(1) for m in stains if m]
    assert present, "no sheet is stained"
    assert len(set(present)) == len(present), "two sheets share a ring"


# ── Sheet I · The Record: initiative ring, Hit column, meta quadrant, size floor ──

def _record_client(tmp_path, **rules):
    chars = tmp_path / "characters"
    chars.mkdir(parents=True)
    spec = _spec("Brannoc Ironhand", "fighter", race_id="dwarf")
    spec.ruleset = RuleSet(**rules)
    save_character("bran", spec, chars)
    app = create_app(data_dir=DATA_DIR, characters_dir=chars,
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples")
    return TestClient(app)


def _record(html):
    return html[html.index('class="idrow"'):html.index('id="sheet-2"')]


def test_initiative_ring_sits_beside_the_shield_under_group_initiative(tmp_path):
    """C5's Combat block is shield · ring · trapezoid. Without the optional
    individual-initiative rule initiative is a d6 per side with no modifier, so
    the ring says so and rolls the side's d6, opening nothing — and the DEX row
    drops its Initiative cell."""
    rec = _record(_record_client(tmp_path).get("/character/bran").text)
    ring = re.search(r'<div class="cwrap init"[^>]*>\s*<button type="button" class="ring num roll"[^>]*>d6</button>\s*'
                     r'<span class="cap">Initiative</span>\s*<span class="hint">per side', rec)
    assert ring, "group-initiative ring missing"
    assert 'data-modal="modal-init"' not in rec
    dex = rec[rec.index('modal-ability-DEX'):rec.index('modal-ability-CON')]
    assert ">Initiative<" not in dex


def test_initiative_ring_opens_the_breakdown_under_individual_initiative(tmp_path):
    rec = _record(_record_client(tmp_path, individual_initiative=True).get("/character/bran").text)
    # the ring rolls 1d6+1; the label beside it opens the breakdown
    assert re.search(r'<button type="button" class="ring num roll"[^>]*>\+1</button>\s*'
                     r'<button type="button" class="cap hot" data-modal="modal-init"', rec)
    dex = rec[rec.index('modal-ability-DEX'):rec.index('modal-ability-CON')]
    assert ">Initiative<" in dex


def _unarmed_cells(rec):
    row = re.search(r'<tr class="w[^"]*"[^>]*>\s*<td class="l">Unarmed.*?</tr>', rec, re.S).group(0)
    return [re.sub(r"<[^>]+>", "", c).strip()   # Dmg and Hit hold roll buttons
            for c in re.findall(r'<td class="m[^"]*">(.*?)</td>', row, re.S)]


def _attack_line(rec):
    return re.search(r'data-testid="attack-line">.*?</(?:button|span)>\s*</div>', rec, re.S).group(0)


def test_weapon_rows_carry_a_hit_bonus_not_a_repeated_thac0(tmp_path):
    """Descending AC: each weapon row shows its bonus to the d20 roll (STR 15 → +1
    on Unarmed), not its adjusted THAC0; the attack line reads THAC0 · Missile."""
    rec = _record(_record_client(tmp_path).get("/character/bran").text)
    head = re.search(r'<table class="weap flat">.*?</thead>', rec, re.S).group(0)
    assert re.search(r"<th[^>]*>Hit</th>", head) and ">THAC0<" not in head
    assert re.search(r'<th class="nts">Notes</th>', head)
    assert _unarmed_cells(rec) == ["1d2+1", "+1"]   # Dmg and Hit: THAC0 needs no per-AC table
    line = _attack_line(rec)
    assert re.search(r'THAC0</span>\s*<b class="num">19</b>', line)
    assert re.search(r'Missile</span> <b class="num">\+1</b>', line)


def test_only_the_attack_matrix_shows_the_per_ac_hit_table(tmp_path):
    """The roll needed against each AC belongs to the attack matrix; with
    ascending AC or THAC0 the Hit column already gives it (owner's call)."""
    rec = _record(_record_client(tmp_path, ac_system="descending_matrix").get("/character/bran").text)
    head = re.search(r'<table class="weap matrix">.*?</thead>', rec, re.S).group(0)
    assert len(re.findall(r'<th class="acn"', head)) == 13
    assert len(_unarmed_cells(rec)) == 2 + 13      # Dmg, Hit, AC 9 .. -3
    for system in ("ascending", "descending_thac0"):
        rec = _record(_record_client(tmp_path / system, ac_system=system).get("/character/bran").text)
        head = re.search(r'<table class="weap flat">.*?</thead>', rec, re.S).group(0)
        assert 'class="acn"' not in head and "Roll needed to hit" not in rec


def test_ascending_weapon_rows_show_the_total_attack_bonus(tmp_path):
    rec = _record(_record_client(tmp_path, ac_system="ascending").get("/character/bran").text)
    assert _unarmed_cells(rec)[1] == "+1"
    line = _attack_line(rec)
    assert re.search(r'Attack</span>\s*<b class="num">\+0</b>', line)
    assert re.search(r'Missile</span> <b class="num">\+1</b>', line)


def test_meta_quadrant_takes_the_grant_controls(tmp_path):
    """The meta column beside the name holds the Rules and Player/Campaign rows,
    and the XP row's Grant/Drain controls sit at its foot; Print/PDF/Share sit
    beside the name, so the column has a fixed height."""
    html = _record_client(tmp_path).get("/character/bran").text
    idrow = html[html.index('class="idrow"'):html.index('class="hr"')]
    # namebox, fields, xp row and meta block are all direct grid items of .idrow
    assert re.search(r'class="idrow">\s*<div class="namebox"', idrow)
    css = SHEET_CSS.read_text(encoding="utf-8")
    assert re.search(r'\.sheaf \.idrow\{display:grid;grid-template-columns:minmax\(0,1fr\) 280px;'
                     r'grid-template-areas:"name meta" "fields meta" "xp meta"', css)
    assert re.search(r'class="namebox">\s*<h1 class="cname"[^>]*>.*?</h1>\s*<div class="corner', idrow, re.S)
    assert "Player:" in idrow and "Begun" not in idrow


def test_name_lettering_shrinks_to_fit_instead_of_an_ellipsis(tmp_path):
    html = _record_client(tmp_path).get("/character/bran").text
    assert re.search(r'<h1 class="cname" style="--len:16">', html)
    css = SHEET_CSS.read_text(encoding="utf-8")
    cname = re.search(r"\.sheaf \.namebox \.cname\{([^}]*)\}", css).group(1)
    assert "text-overflow:ellipsis" not in cname and "cqi" in cname
    assert re.search(r"\.sheaf \.namebox\{[^}]*container-type:inline-size", css)
    for body in re.findall(r"\.sheaf \.namebox \.cname\{([^}]*)\}", _phone_css()):
        assert "ellipsis" not in body and "font-size:29px" not in body


_RECORD_SELECTORS = (".idrow", ".namebox", ".cname", ".f4", ".xprow", ".xps", ".xp-track", ".xpline",
                     ".xpgrant", ".levelup", ".metab", ".core", ".abrow", ".L", ".score", ".subs",
                     ".sv", ".circ", ".sit", ".combat", ".vit", ".cwrap", ".acshield", ".trap",
                     ".ring", ".arms", ".weap", ".under-table", ".mv")


def _font_sizes(css, selectors):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out = []
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if not any(re.search(re.escape(s) + r"(?![\w-])", sel) for s in selectors):
            continue
        for px in re.findall(r"font-size:([\d.]+)px", body):
            out.append((sel.strip(), float(px)))
    return out


def test_record_sheet_text_meets_the_size_floor():
    """Spec §4.2: captions ≥10px rendered. Sheet I is scaled to k≈0.91 at
    1440×900, so desktop Sheet I text is ≥11px CSS; the phone is unscaled (≥10px)."""
    css = SHEET_CSS.read_text(encoding="utf-8")
    desk = css[:css.index("@media (max-width:900px)")]
    small = [(s, px) for s, px in _font_sizes(desk, _RECORD_SELECTORS) if px < 11]
    assert small == [], small
    phone = [(s, px) for s, px in _font_sizes(_phone_css(), _RECORD_SELECTORS) if px < 10]
    assert phone == [], phone
    # the global .cap caption is 10.5px: Sheet I lifts it
    assert re.search(r"\.sheaf \.(?:idrow|core)[^{]*\.cap[^{]*\{[^}]*font-size:1[1-9]", desk)


def test_local_sheet_shows_local_player(client):
    html = client.get("/character/thorin").text
    assert "Player:" in html and "Local player" in html


def test_blank_campaign_row_present(client):
    assert "Campaign:" in client.get("/character/thorin").text


def test_free_text_campaign_shown(tmp_path):
    chars = tmp_path / "characters"
    chars.mkdir()
    spec = _spec("Thorin", "fighter", race_id="dwarf")
    spec.campaign = "Barrows"
    save_character("thorin", spec, chars)
    app = create_app(data_dir=DATA_DIR, characters_dir=chars,
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples")
    assert "Barrows" in TestClient(app).get("/character/thorin").text


def _load(tmp_path, cid="thorin"):
    from aose.characters.storage import load_character
    return load_character(cid, tmp_path / "characters")


def test_rename_character_keeps_url(client, tmp_path):
    response = client.post("/character/thorin/name", data={"name": "  Thorin Oakenshield "})
    assert response.status_code == 303
    assert response.headers["location"] == "/character/thorin"
    assert _load(tmp_path).name == "Thorin Oakenshield"
    assert "horin Oakenshield" in client.get("/character/thorin").text


def test_rename_empty_rejected(client, tmp_path):
    assert client.post("/character/thorin/name", data={"name": "   "}).status_code == 400
    assert _load(tmp_path).name == "Thorin"


def test_rename_too_long_rejected(client, tmp_path):
    assert client.post("/character/thorin/name", data={"name": "x" * 81}).status_code == 400
    assert _load(tmp_path).name == "Thorin"
    assert client.post("/character/thorin/name", data={"name": "x" * 80}).status_code == 303


def test_set_free_text_campaign(client, tmp_path):
    response = client.post("/character/thorin/campaign", data={"campaign": " Barrows "})
    assert response.status_code == 303
    assert response.headers["location"] == "/character/thorin"
    assert _load(tmp_path).campaign == "Barrows"
    assert "Barrows" in client.get("/character/thorin").text
    assert client.post("/character/thorin/campaign", data={"campaign": ""}).status_code == 303
    assert _load(tmp_path).campaign == ""
    assert client.post("/character/thorin/campaign", data={"campaign": "y" * 81}).status_code == 400


def test_owner_sheet_offers_inline_edits_for_name_and_campaign(client):
    html = client.get("/character/thorin").text
    idrow = html[html.index('class="idrow"'):html.index('class="hr"')]
    # name keeps its drop cap inside the edit button; Player is never editable
    assert re.search(r'<button[^>]*class="hot[^"]*"[^>]*>.*?<h1 class="cname"', idrow, re.S) \
        or re.search(r'<h1 class="cname"[^>]*>\s*<button[^>]*class="hot', idrow, re.S)
    # name, age and the free-text campaign
    assert idrow.count('class="hot') == 3
    assert 'action="/character/thorin/age"' in idrow or 'title="Edit Age"' in idrow
    player = idrow[idrow.index("Player:"):idrow.index("Campaign:")]
    assert "hot" not in player and "<button" not in player
