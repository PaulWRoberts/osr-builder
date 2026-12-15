"""The Sheaf's self-hosted assets: fonts cover what the sheet prints, files exist, credits are complete."""
from pathlib import Path
from xml.etree import ElementTree

from fontTools.ttLib import TTFont

STATIC = Path(__file__).parent.parent / "aose" / "web" / "static"
FONTS = ["uncial-antiqua-400", "im-fell-english-400", "im-fell-english-400italic",
         "im-fell-english-sc-400", "alegreya-variable", "alegreya-sans-sc-500",
         "alegreya-sans-sc-700", "alegreya-sans-sc-800"]
REQUIRED_GLYPHS = {  # marks the sheet prints in each face
    "im-fell-english-400": "’“”–—·×",
    "alegreya-variable": "′×·–—",
}
ICONS = ["wizard-staff", "lantern-flame", "backpack", "evil-book", "scroll-unfurled"]
IMAGES = ["desk-wood.jpg", "banderole.svg", "rail-v.svg",
          "rail-h.svg", "ink-arrow.svg", "ink-knot.svg"]


def test_every_font_covers_printable_ascii():
    for name in FONTS:
        cmap = TTFont(STATIC / "fonts" / f"{name}.woff2").getBestCmap()
        missing = [chr(c) for c in range(32, 127) if c not in cmap]
        assert not missing, f"{name} lacks {missing}"


def test_faces_carry_the_marks_the_sheet_uses():
    for name, marks in REQUIRED_GLYPHS.items():
        cmap = TTFont(STATIC / "fonts" / f"{name}.woff2").getBestCmap()
        assert [m for m in marks if ord(m) not in cmap] == [], name


def test_alegreya_is_variable():
    assert "fvar" in TTFont(STATIC / "fonts" / "alegreya-variable.woff2")


def test_svgs_parse_and_images_exist():
    for name in ICONS:
        ElementTree.parse(STATIC / "icons" / f"{name}.svg")
    for name in IMAGES:
        path = STATIC / "img" / name
        assert path.stat().st_size > 0, name
        if name.endswith(".svg"):
            ElementTree.parse(path)


def test_credits_name_every_third_party_source():
    text = (STATIC / "CREDITS.md").read_text(encoding="utf-8")
    for needle in ["Uncial Antiqua", "IM Fell", "Alegreya", "SIL Open Font License",
                   "game-icons.net", "CC BY 3.0", "Lorc", "Delapouite", "Poly Haven", "CC0"]:
        assert needle in text, needle
