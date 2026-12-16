"""The Sheaf's global chrome: stylesheets, tokens, desk, plaque, overlays."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters.storage import save_character
from aose.models.character import CharacterSpec, ClassEntry
from aose.models.ruleset import RuleSet
from aose.web.app import create_app
from aose.web.auth.config import AuthConfig
from aose.web.auth.verify import FakeVerifier, VerifiedUser
from tests.conftest import give_username
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")
CSS_DIR = PROJECT_ROOT / "aose" / "web" / "static" / "sheaf"
SHEAF = ["/static/sheaf/tokens.css", "/static/sheaf/chrome.css", "/static/sheaf/parts.css"]


@pytest.fixture
def client(tmp_path):
    characters_dir = tmp_path / "characters"
    characters_dir.mkdir()
    spec = CharacterSpec(
        name="Thorin", race_id="dwarf",
        abilities={"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10},
        alignment="law", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[7])],
        ruleset=RuleSet(),
    )
    save_character("thorin", spec, characters_dir)
    app = create_app(data_dir=DATA_DIR, characters_dir=characters_dir,
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples")
    return TestClient(app, follow_redirects=False)


def _auth_client(tmp_path):
    (tmp_path / "whitelist.txt").write_text("alice@gmail.com", encoding="utf-8")
    cfg = AuthConfig(
        session_secret="test-session-secret", whitelist_path=tmp_path / "whitelist.txt",
        users_root=tmp_path / "users", firebase_project_id="demo", firebase_api_key="k",
        firebase_auth_domain="demo.firebaseapp.com", use_emulator=True,
        emulator_host="localhost:9099", cookie_secure=False,
    )
    tokens = {"tok-alice": VerifiedUser(uid="uid-alice", email="alice@gmail.com", email_verified=True)}
    app = create_app(data_dir=DATA_DIR, auth_config=cfg, auth_verifier=FakeVerifier(tokens))
    give_username(app.state.database, "uid-alice", "Alice")
    return TestClient(app)


def _css():
    return "".join((CSS_DIR / f).read_text(encoding="utf-8")
                   for f in ("tokens.css", "chrome.css", "parts.css"))


def test_sheaf_stylesheets_load_last_on_spa_pages(client):
    html = client.get("/").text
    positions = [html.index(href) for href in ["/static/sheaf/components.css", *SHEAF]]
    assert positions == sorted(positions)


def test_sheaf_stylesheets_load_on_jinja_pages(tmp_path):
    html = _auth_client(tmp_path).get("/login").text
    assert all(href in html for href in SHEAF)


def test_tokens_match_the_spec():
    css = _css().replace(" ", "")
    for decl in ["--ink:#1b1009", "--ink-2:#3f2a18", "--paper:#ecdcb2", "--paper-hi:#f6ebcc",
                 "--paper-lo:#d6bd86", "--rubric:#a3160d", "--rubric-dk:#6e0c06",
                 "--mute:#5e4428", "--rule:#2a1a0e", "--unc:'UncialAntiqua'", "--num:'Alegreya'",
                 "--body:'IMFellEnglish'", "--cap:'AlegreyaSansSC'"]:
        assert decl in css, decl


def test_old_tokens_alias_to_sheaf_values():
    css = _css().replace(" ", "")
    for decl in ["--stamp:var(--rubric)", "--stamp-dk:var(--rubric-dk)", "--display:var(--cap)",
                 "--sheet:var(--paper-hi)", "--gray:var(--mute)"]:
        assert decl in css, decl


def test_no_remote_urls_or_forbidden_effects():
    css = _css()
    assert "http://" not in css and "https://" not in css
    assert "feTurbulence" not in css and "mix-blend-mode" not in css


def test_closed_overlays_do_not_capture_clicks():
    css = _css().replace(" ", "")
    assert re.search(r"\.overlay\{[^}]*pointer-events:none", css)
    assert re.search(r"\.overlay\.on\{[^}]*pointer-events:auto", css)


def test_print_hides_desk_chrome_and_reduced_motion_stops_flicker():
    css = _css().replace(" ", "").replace("\n", "")
    assert re.search(r"@mediaprint\{[^@]*\.plaque[^}]*display:none", css)
    assert re.search(r"@media\(prefers-reduced-motion:reduce\)\{[^@]*\.glow\{animation:none", css)


# ── Task 4: desk, plaque, parchment page, credits ───────────────────────────

def test_spa_shell_has_plaque_parchment_page_and_credits(client):
    html = client.get("/").text
    assert 'class="plaque"' in html and 'class="brass" href="/"' in html
    assert re.search(r'class="page-paper lay"[^>]*>\s*<div class="parch" style="clip-path:\s*polygon\(', html)
    assert re.search(r'<main class="page"', html)
    assert "game-icons.net" in html and "CC BY 3.0" in html
    assert 'class="topbar"' not in html


def test_current_page_is_marked_in_the_plaque(client):
    html = client.get("/settings").text
    assert re.search(r'<a href="/settings" class="on"', html)


def test_phone_menu_is_present(client):
    html = client.get("/settings").text
    assert '<details class="menu">' in html and 'aria-label="Menu"' in html


def test_page_wrapper_never_traps_fixed_overlays():
    # Overlays live inside <main>; a filter/clip-path/z-index on <main> or its
    # wrapper would clip them or sink them below the scrim.
    css = _css().replace(" ", "")
    for sel in (r"main\.page[^{,]*", r"\.page-lay"):
        for block in re.findall(sel + r"\{([^}]*)\}", css.split("@mediaprint")[0]):
            assert "filter:" not in block and "clip-path:" not in block and "z-index:" not in block, block


def test_jinja_shell_matches(tmp_path):
    html = _auth_client(tmp_path).get("/login").text
    assert 'class="plaque"' in html and 'class="page-paper lay"' in html
    assert '<main class="page"' in html and "CC BY 3.0" in html
    assert 'class="topbar"' not in html


# ── Task 5: overlays are torn parchment cards ───────────────────────────────

def test_overlays_render_as_torn_parchment_cards(client):
    html = client.get("/character/thorin").text
    card = re.search(r'id="modal-rest"[^>]*>\s*<div class="ov-card parch" style="clip-path:\s*polygon\(', html)
    assert card, "modal-rest should wrap its content in a torn .ov-card"


def test_overlay_cards_keep_the_body_scrolling_and_seal_the_close():
    css = _css().replace(" ", "").replace("\n", "")
    assert re.search(r"\.ov-card\{[^}]*display:flex[^}]*flex-direction:column", css)
    assert re.search(r"\.ov-body\{[^}]*min-height:0", css)
    assert re.search(r"\.overlay\[data-close\]\.x\{[^}]*border-radius:50%", css) or \
        re.search(r"\.ov-head\.x\{[^}]*border-radius:50%", css)


def test_phone_overlays_go_full_screen():
    css = _css().replace(" ", "").replace("\n", "")
    phone = css.split("@media(max-width:900px)")[1:]
    assert any(re.search(r"\.overlay\.modal[^{]*\{[^}]*inset:0", p) for p in phone)


# ── Final-review fixes ──────────────────────────────────────────────────────

def test_digits_prime_and_minus_in_body_text_come_from_alegreya():
    # IM Fell has old-style figures only, and no ′ or −; the old sheet sets numbers in
    # the body face, so remap those code points to Alegreya under the IM Fell name.
    css = _css().replace(" ", "").replace("\n", "")
    faces = re.findall(r"@font-face\{([^}]*)\}", css)
    remaps = [f for f in faces if "font-family:'IMFellEnglish'" in f and "alegreya-variable.woff2" in f]
    assert {("font-style:italic" in f) for f in remaps} == {True, False}
    for f in remaps:
        assert "unicode-range:" in f
        rng = f.split("unicode-range:")[1].split(";")[0].upper()
        for needed in ("U+0030-0039", "U+2032", "U+2212"):
            assert needed in rng, (needed, rng)


def test_phone_page_scrolls_sideways_on_the_parchment_not_onto_the_desk():
    css = _css().replace(" ", "").replace("\n", "")
    phone = "".join(css.split("@media(max-width:900px)")[1:])
    assert re.search(r"main\.page\{[^}]*overflow-x:auto", phone)


def test_plaque_menu_stacks_above_page_content_but_below_overlays():
    css = _css().replace(" ", "")
    z = int(re.search(r"\.plaque\{[^}]*z-index:(\d+)", css).group(1))
    assert 10 <= z < 40  # scrim is 40, overlays 50


def test_menu_icon_is_drawn_not_a_fallback_glyph(client, tmp_path):
    for html in (client.get("/settings").text, _auth_client(tmp_path).get("/login").text):
        assert "☰" not in html
        assert '<span class="burger"' in html


def test_plaque_fits_the_narrowest_phones():
    css = _css().replace(" ", "").replace("\n", "")
    narrow = "".join(css.split("@media(max-width:380px)")[1:])
    assert re.search(r"\.brass\{[^}]*font-size", narrow)
    # on phones the ☰ menu never shrinks and a long title ellipsizes instead
    phone = css.split("@media(max-width:480px)")[1].split("@media")[0]
    assert re.search(r"\.plaquenav\{[^}]*flex:none", phone)
    assert re.search(r"\.brass\{[^}]*text-overflow:ellipsis", phone)


def test_menu_list_floats_even_though_it_is_parchment():
    # .parch (parts.css, loaded later) sets position:relative; the dropdown must out-rank it
    # or it joins the flow and widens the plaque past a phone screen.
    css = _css().replace(" ", "").replace("\n", "")
    assert re.search(r"\.plaque\.menu-list\{[^}]*position:absolute", css)


def _hover_rules():
    """Every (file, selector, body) whose selector has a :hover, across the sheaf stylesheets."""
    out = []
    for path in sorted(CSS_DIR.glob("*.css")):
        css = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
            if ":hover" in sel:
                out.append((path.name, " ".join(sel.split()), body.replace(" ", "")))
    return out


def test_generic_button_hover_cannot_outrank_sheaf_controls():
    # The legacy `button:hover{background:var(--ink);color:#f7f5ed}` (0,1,1) beat the
    # `.sheaf :where(button.sv,…)` reset (0,1,0): saves, HP, AC, gem actions turned into
    # ink slabs and hot cells lost their text. Generic hovers must sit inside :where().
    bare = re.compile(r"(^|,)\s*(button|\.button|\.primary|\.danger|button\.primary|button\.danger"
                      r"|\.button\.primary|\.button\.danger)(:disabled)?:hover\b")
    for name, sel, _ in _hover_rules():
        assert not bare.search(sel), f"{name}: unscoped generic hover `{sel}`"
    generic = [b for n, s, b in _hover_rules()
               if n == "components.css" and s == ":where(button, .button):hover"]
    assert generic and "rgba(163,22,13" in generic[0] and "color:var(--ink)" in generic[0]


def test_no_hover_paints_an_ink_slab_or_light_text_on_parchment():
    light = re.compile(r"(?<![-\w])color:(#f7f5ed|#fff\b|#ffffff|white|#d8d2bf)", re.I)
    dark_bg = re.compile(r"background(-color)?:var\(--ink(-2)?\)")
    for name, sel, body in _hover_rules():
        if sel.startswith(".plaque"):  # the walnut plaque is dark wood, not parchment
            continue
        if light.search(body):
            assert dark_bg.search(body), f"{name}: `{sel}` turns text light on parchment"
        if re.search(r"background(-color)?:var\(--ink\)", body):
            raise AssertionError(f"{name}: `{sel}` paints an ink slab on hover")


# ── favicon: a red d20 like the rolling dice, never a 404 ─────────────────────────

FAVICON_LINK = '<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">'


def test_favicon_is_linked_from_the_shell_and_the_jinja_base(client, tmp_path):
    assert FAVICON_LINK in client.get("/").text
    assert FAVICON_LINK in client.get("/character/thorin").text
    assert FAVICON_LINK in _auth_client(tmp_path).get("/login").text


def test_favicon_is_served_locally(client):
    svg = client.get("/static/favicon.svg")
    assert svg.status_code == 200 and svg.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in svg.text and "http" not in svg.text.replace("http://www.w3.org/2000/svg", "")
    ico = client.get("/favicon.ico")
    assert ico.status_code == 200 and ico.headers["content-type"].startswith("image/svg+xml")
    assert ico.content == svg.content


# ── owner review: Uncial off controls, Characters nav, seeded ring stain ────

def _all_rules():
    """(file, selector, body) for every rule in the sheaf stylesheets, comments stripped."""
    out = []
    for path in sorted(CSS_DIR.glob("*.css")):
        css = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
            out.append((path.name, " ".join(sel.split()), body.replace(" ", "")))
    return out


# Plaque/campaign nav, wizard step tabs and sheet divider tabs are click targets too
# ("Settings" read "Sectings" and "Particulars" read "Darciculars" in Uncial).
ACTION = re.compile(r"\.mini\b|\.gbtn\b|\.btn\b|button\.primary|\.button\.primary|\.levelup\b"
                    r"|\.plaque nav a\b|\.campaign-nav\b|\.wizard-steps\b|\.ltab\b")


def test_action_labels_are_set_in_fell_small_caps_not_uncial():
    # Uncial's letterforms mislead on short verbs ("Hire" reads "Dire"): every clickable
    # action label is IM Fell English SC; Uncial stays on titles, names and banners.
    for name, sel, body in _all_rules():
        if ACTION.search(sel) and "font-family:" in body:
            assert "font-family:var(--unc)" not in body, f"{name}: `{sel}` sets an action in Uncial"
    for want in (r"(^|,)\.mini$", r"(^|,)\.gbtn$", r"\.sheaf \.mini$", r"\.ledger \.btn$", r"\.sheaf \.ltab$"):
        bodies = [b for _, s, b in _all_rules() if re.search(want, s.split(",")[-1].strip()) or re.search(want, s)]
        assert any("font-family:var(--sc)" in b for b in bodies), want


def test_fell_small_caps_digits_come_from_alegreya():
    css = _css().replace(" ", "").replace("\n", "")
    faces = re.findall(r"@font-face\{([^}]*)\}", css)
    assert any("font-family:'IMFellEnglishSC'" in f and "alegreya-variable.woff2" in f
               and "U+0030-0039" in f.upper() for f in faces)


def _nav(html):
    return re.search(r"<nav>(.*?)<details", html, re.S).group(1)


def test_plaque_has_characters_and_marks_it_on_character_pages(client):
    roster = _nav(client.get("/").text)
    assert re.search(r'<a href="/" class="on">Characters</a>', roster)
    sheet = _nav(client.get("/character/thorin").text)
    assert re.search(r'<a href="/" class="on">Characters</a>', sheet)
    settings = _nav(client.get("/settings").text)
    assert re.search(r'<a href="/">Characters</a>', settings)
    assert re.search(r'<a href="/settings" class="on">Settings</a>', settings)


def test_local_plaque_never_offers_a_dead_campaigns_link(client):
    html = client.get("/").text
    assert 'href="/campaigns"' not in html


def test_hosted_plaque_offers_campaigns_in_the_bar_and_the_menu(tmp_path):
    c = _auth_client(tmp_path)
    assert c.post("/login/session", json={"idToken": "tok-alice"}).status_code == 200
    html = c.get("/").text
    nav, menu = html.split("<details", 1)
    assert nav.count('href="/campaigns"') == 1 and menu.count('href="/campaigns"') == 1
    assert nav.index(">Characters<") < nav.index(">Campaigns<") < nav.index(">Settings<")


def test_jinja_plaque_has_characters_and_no_campaigns_signed_out(tmp_path):
    html = _auth_client(tmp_path).get("/login").text
    assert html.count('<a href="/">Characters</a>') == 2  # bar + ☰ menu
    assert 'href="/campaigns"' not in html


def test_active_plaque_link_is_underlined_in_rubric():
    css = _css().replace(" ", "")
    assert re.search(r"\.plaquenava\.on\{[^}]*border-bottom:2pxsolidvar\(--rubric\)", css)


def test_ring_stain_is_not_baked_into_every_parchment():
    css = _css().replace(" ", "")
    parch = re.search(r"(?:^|\})\s*\.parch\{([^}]*)\}", css).group(1)
    assert "circle70pxat64%71%" not in parch
    assert "var(--ring," in parch and "var(--ring2," in parch
    # a nested .parch (overlay inside a sheet) must not inherit its parent's ring
    assert re.search(r"--ring:linear-gradient\(transparent,transparent\)", parch)
