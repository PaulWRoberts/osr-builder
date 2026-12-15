"""Dolmenwood class, kindred, spell and equipment text is the book's, word for word (spec section 9).

Two checks:

- **Feature lists** (always run): each class has exactly the features and
  choice groups the book prints headings for, in order. A missing feature or
  an invented one fails here.
- **Wording** (runs only when the Player's Book PDF is in ``import/pdfs/`` and
  PyMuPDF is installed, so CI skips it): every paragraph, sub-entry and table
  cell of every feature, choice group and option text must appear in the
  class's printed pages. Spacing, line-break hyphenation and the markdown
  markup (``**``, ``▶``, ``###``, table pipes) are ignored; every word and
  every other character must match.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import pytest

from aose.data.loader import GameData
from aose.paths import game_dir

ROOT = Path(__file__).resolve().parent.parent
PDF = ROOT / "import" / "pdfs" / "Dolmenwood_Player_s_Book.pdf"

# Class id -> PDF pages (1-based, inclusive) holding its entry. Book page =
# PDF page - 2. Extra pages hold text a class entry points to (runes p92).
PAGES: dict[str, tuple[int, ...]] = {
    "bard": (60, 61),
    "cleric": (62, 63),
    "enchanter": (64, 65, 94),
    "fighter": (66, 67),
    "friar": (68, 69),
    "hunter": (70, 71),
    "knight": (72, 73),
    "magician": (74, 75),
    "thief": (76, 77),
    "breggle": (182, 183),
    "elf": (184, 185, 94),
    "grimalkin": (186, 187),
    "mossling": (188, 189),
    "woodgrue": (190, 191),
}

# Class id -> its feature names then its choice-group names, as printed.
EXPECTED_FEATURES: dict[str, list[str]] = {
    "bard": ["Bard Skills", "Counter Charm", "Enchantment"],
    "cleric": ["Restrictions", "Cleric Tenets", "Detect Holy Magic Items", "Holy Magic",
               "Languages", "Turning the Undead", "Cleric Holy Symbols", "Holy Order"],
    "enchanter": ["Restrictions", "Enchanter Skills", "Fairy Runes", "Magic Items",
                  "Resistance to Divine Aid", "Glamours", "Lesser Runes", "Greater Runes",
                  "Mighty Runes"],
    "fighter": ["Combat Talents"],
    "friar": ["Restrictions", "Friar Tenets", "Armour of Faith", "Culinary Implements",
              "Friar Skills", "Herbalism", "Holy Magic", "Languages", "Poverty",
              "Turning the Undead", "Friar Holy Symbols"],
    "hunter": ["Animal Companion", "Hunter Skills", "Missile Attacks", "Trophies", "Wayfinding"],
    "knight": ["Restrictions", "Chivalric Code", "Horsemanship (Assessing Steeds)",
               "Horsemanship (Urging Great Speed)", "Knighthood", "Monster Slayer",
               "Mounted Combat", "Strength of Will", "Liege"],
    "magician": ["Arcane Magic", "Magician Skills"],
    "thief": ["Back-stab", "Thief Skills", "Thieves' Cant"],
    "breggle": ["Arcane Magic", "Fur", "Gaze", "Horns", "Horn Length and Social Standing",
                "Longhorn Status"],
    "elf": ["Elf Skills", "Fairy Runes", "Immortality", "Magic Items", "Resistance to Divine Aid",
            "Unearthly Beauty", "Vulnerable to Cold Iron", "Glamours", "Lesser Runes",
            "Greater Runes", "Mighty Runes"],
    "grimalkin": ["Armour Tailoring", "Defensive Bonus", "Eating Giant Rodents",
                  "Eating Giant Rodents (Fur Balls)", "Grimalkin Skills", "Immortality",
                  "Shape-Shifting (Chester)", "Shape-Shifting (Wilder)",
                  "Vulnerable to Cold Iron", "Glamours"],
    "mossling": ["Armour", "Fungal Symbiosis", "Mossling Skills", "Resilience", "Knacks",
                 "Symbiotic Flesh"],
    "woodgrue": ["Armour Tailoring", "Compulsive Jubilation", "Defensive Bonus", "Mad Revelry",
                 "Moon Sight", "Musical Instruments", "Vulnerable to Cold Iron",
                 "Woodgrue Skills"],
}


@pytest.fixture(scope="module")
def data():
    return GameData.load(game_dir("dolmenwood"))


def _names(cls) -> list[str]:
    return [f.name for f in cls.features] + [g.name for g in cls.feature_choices]


def test_every_class_is_listed(data):
    assert sorted(data.classes) == sorted(EXPECTED_FEATURES)
    assert sorted(PAGES) == sorted(EXPECTED_FEATURES)


@pytest.mark.parametrize("class_id", sorted(EXPECTED_FEATURES))
def test_feature_list_matches_the_book(data, class_id):
    assert _names(data.classes[class_id]) == EXPECTED_FEATURES[class_id]


# --- wording against the PDF ------------------------------------------------

_DROP = re.compile(r"[\s\-­‐‑–−|▶*#]")
_SAME = str.maketrans({"'": "’", "‘": "’", '"': "”", "“": "”"})


def _norm(s: str) -> str:
    """Words and punctuation only: no spacing, hyphenation, dashes or markup."""
    return _DROP.sub("", s.translate(_SAME))


@lru_cache(maxsize=None)
def _page_text(pages: tuple[int, ...]) -> str:
    fitz = pytest.importorskip("fitz")
    doc = fitz.open(PDF)
    out = []
    for n in pages:
        page = doc[n - 1]
        r = page.rect
        for x0, x1 in ((0, .5), (.5, 1)):   # left column, then right
            clip = fitz.Rect(r.width * x0, 0, r.width * x1, r.height)
            out.append(page.get_text("text", sort=True, clip=clip))
    return _norm("\n".join(out))


def _chunks(text: str) -> list[str]:
    """A text's paragraphs, sub-entries and table cells, each checked alone
    (a table's or a sidebar's layout order needn't match the page's)."""
    out = []
    lines = [ln.strip() for ln in text.splitlines()]
    rule = re.compile(r"\|?[\s:|-]+\|?")
    for i, line in enumerate(lines):
        if rule.fullmatch(line):                        # table rule row
            continue
        cells = line.strip("|").split("|") if line.startswith("|") else [line]
        if i + 1 < len(lines) and line.startswith("|") and rule.fullmatch(lines[i + 1]):
            # A header row: the book may print a header cell over two lines,
            # so its words are checked one by one.
            cells = [w for c in cells for w in c.split()]
        out.extend(c for c in cells if _norm(c))
    return out


def _texts(cls):
    for f in cls.features:
        yield f.name, f.text
    for g in cls.feature_choices:
        yield g.name, g.text
        if g.options_from is None:            # shared tables are checked on their own pages
            for o in g.options:
                yield f"{g.name}: {o.name}", o.text


@pytest.mark.skipif(not PDF.is_file(), reason="the Dolmenwood Player's Book PDF is not in import/pdfs/")
@pytest.mark.parametrize("class_id", sorted(PAGES))
def test_text_is_the_books_wording(data, class_id):
    page = _page_text(PAGES[class_id])
    missing = [f"{name}: {chunk[:80]!r}"
               for name, text in _texts(data.classes[class_id])
               for chunk in _chunks(text or "")
               if _norm(chunk) not in page]
    assert not missing, "not in the book's text:\n" + "\n".join(missing)


# --- kindreds (races) -------------------------------------------------------

# Kindred id -> PDF pages of its chapter (book page = PDF page - 2).
KINDRED_PAGES: dict[str, tuple[int, ...]] = {
    "breggle": (34, 35, 36, 37),
    "elf": (38, 39, 40, 41),
    "grimalkin": (42, 43, 44, 45),
    "human": (46, 47, 48, 49),
    "mossling": (50, 51, 52, 53),
    "woodgrue": (54, 55, 56, 57),
}

# Kindred id -> its feature names then its choice-group names, as printed.
EXPECTED_KINDRED_FEATURES: dict[str, list[str]] = {
    # "Height and Weight" holds the chapter header's printed Height and Weight
    # rows (spec D7); every other name is a printed trait heading.
    "breggle": ["Height and Weight", "Choosing a Class", "Fur", "Gaze", "Horns"],
    "elf": ["Height and Weight", "Choosing a Class", "Elf Skills", "Immortality",
            "Magic Resistance", "Unearthly Beauty", "Vulnerable to Cold Iron", "Glamours"],
    "grimalkin": ["Height and Weight", "Choosing a Class", "Armour and Weapons", "Defensive Bonus",
                  "Eating Giant Rodents", "Grimalkin Skills", "Immortality", "Magic Resistance",
                  "Shape-Shifting (Chester)", "Shape-Shifting (Wilder)", "Vulnerable to Cold Iron",
                  "Glamours"],
    "human": ["Height and Weight", "Choosing a Class", "Decisiveness", "Leadership", "Spirited"],
    "mossling": ["Height and Weight", "Choosing a Class", "Armour and Weapons", "Mossling Skills",
                 "Resilience", "Knacks", "Symbiotic Flesh"],
    "woodgrue": ["Height and Weight", "Choosing a Class", "Armour and Weapons",
                 "Compulsive Jubilation", "Defensive Bonus", "Mad Revelry", "Moon Sight",
                 "Musical Instruments", "Starting Equipment", "Vulnerable to Cold Iron",
                 "Woodgrue Skills"],
}


def test_every_kindred_is_listed(data):
    assert sorted(data.races) == sorted(EXPECTED_KINDRED_FEATURES)
    assert sorted(KINDRED_PAGES) == sorted(EXPECTED_KINDRED_FEATURES)


@pytest.mark.parametrize("race_id", sorted(EXPECTED_KINDRED_FEATURES))
def test_kindred_feature_list_matches_the_book(data, race_id):
    assert _names(data.races[race_id]) == EXPECTED_KINDRED_FEATURES[race_id]


@pytest.mark.skipif(not PDF.is_file(), reason="the Dolmenwood Player's Book PDF is not in import/pdfs/")
@pytest.mark.parametrize("race_id", sorted(KINDRED_PAGES))
def test_kindred_text_is_the_books_wording(data, race_id):
    page = _page_text(KINDRED_PAGES[race_id])
    missing = [f"{name}: {chunk[:80]!r}"
               for name, text in _texts(data.races[race_id])
               for chunk in _chunks(text or "")
               if _norm(chunk) not in page]
    assert not missing, "not in the book's text:\n" + "\n".join(missing)


# --- spells -----------------------------------------------------------------

import yaml  # noqa: E402

SPELL_DIR = game_dir("dolmenwood") / "spells"

# Spell file -> PDF pages of its Rank's spells (book page = PDF page - 2).
SPELL_PAGES: dict[str, tuple[int, ...]] = {
    **{f"dpb_arcane_rank_{n}": (80 + 2 * n, 81 + 2 * n) for n in range(1, 7)},
    **{f"dpb_holy_rank_{n}": (102 + 2 * n, 103 + 2 * n) for n in range(1, 6)},
}

# Spell file -> the spell names the book prints for that Rank, in file order.
EXPECTED_SPELLS: dict[str, list[str]] = {
    "dpb_arcane_rank_1": ["Crystal Resonance", "Decipher", "Fairy Servant", "Firelight",
                          "Floating Disc", "Glyph of Sealing", "Ignite / Extinguish", "Ingratiate",
                          "Ioun Shard", "Shield of Force", "Vapours of Dream", "Ventriloquism"],
    "dpb_arcane_rank_2": ["Arcane Cypher", "Dweomerlight", "Flaming Spirit", "Glyph of Locking",
                          "Invisibility", "Knock", "Levitate", "Mind Crystal", "Mirror Image",
                          "Perceive the Invisible", "Phantasm", "Web"],
    "dpb_arcane_rank_3": ["Circle of Invisibility", "Crystal Vision", "Dark Sight", "Dispel Magic",
                          "Fireball", "Fly", "Haste", "Lightning Bolt", "Missile Ward",
                          "Paralysation", "Serpent Glyph", "Water Breathing"],
    "dpb_arcane_rank_4": ["Acid Globe", "Arcane Eye", "Confusion", "Dimension Door", "Dominate",
                          "Hallucinatory Terrain", "Hex Weaving", "Plant Growth", "Polymorph",
                          "Wall of Fire", "Wall of Ice", "Woodland Veil"],
    "dpb_arcane_rank_5": ["Air Sphere", "Animate Dead", "Cloudkill", "Conjure Elemental",
                          "Fabricate", "Feeblemind", "Mire", "Passwall", "Sending", "Telekinesis",
                          "Teleport", "Wall of Stone"],
    "dpb_arcane_rank_6": ["Anti-Magic Ward", "Control Weather", "Disintegrate", "Dweomerfire",
                          "Geas", "Invisible Stalker", "Move Terrain", "Oracle", "Petrification",
                          "Project Image", "Wave of Force", "Word of Doom"],
    "dpb_holy_rank_1": ["Detect Evil", "Detect Magic", "Frost Ward", "Lesser Healing", "Light",
                        "Mantle of Protection", "Purify Food and Drink", "Rally"],
    "dpb_holy_rank_2": ["Bless", "Charm Serpents", "Find Traps", "Flame Ward", "Hold Person",
                        "Reveal Alignment", "Silence", "Speak With Animals"],
    "dpb_holy_rank_3": ["Animal Growth", "Bless Weapon", "Cure Affliction", "Holy Light",
                        "Locate Object", "Remove Curse"],
    "dpb_holy_rank_4": ["Circle of Protection", "Create Water", "Greater Healing", "Remove Poison",
                        "Speak With Plants", "Serpent Transformation"],
    "dpb_holy_rank_5": ["Communion", "Create Food", "Holy Fire", "Holy Quest", "Insect Plague",
                        "Raise Dead"],
}


def _spell_file(stem: str) -> list[dict]:
    return yaml.safe_load((SPELL_DIR / f"{stem}.yaml").read_text(encoding="utf-8"))


def test_every_spell_file_is_listed():
    assert sorted(p.stem for p in SPELL_DIR.glob("*.yaml")) == sorted(EXPECTED_SPELLS)
    assert sorted(SPELL_PAGES) == sorted(EXPECTED_SPELLS)


@pytest.mark.parametrize("stem", sorted(EXPECTED_SPELLS))
def test_spell_list_matches_the_book(stem):
    assert [s["name"] for s in _spell_file(stem)] == EXPECTED_SPELLS[stem]


@pytest.mark.skipif(not PDF.is_file(), reason="the Dolmenwood Player's Book PDF is not in import/pdfs/")
@pytest.mark.parametrize("stem", sorted(SPELL_PAGES))
def test_spell_text_is_the_books_wording(stem):
    page = _page_text(SPELL_PAGES[stem])
    missing = [f"{s['name']}: {chunk[:80]!r}"
               for s in _spell_file(stem)
               for field in ("description", "range", "duration")
               for chunk in _chunks(str(s.get(field) or ""))
               if _norm(chunk) not in page]
    assert not missing, "not in the book's text:\n" + "\n".join(missing)


# --- equipment --------------------------------------------------------------

EQUIPMENT_DIR = game_dir("dolmenwood") / "equipment"

# Equipment file -> PDF pages holding its tables and descriptions.
EQUIPMENT_PAGES: dict[str, tuple[int, ...]] = {
    "adventuring_gear": (118, 119),
    "ammunition": (120, 121),
    "animals": (122, 123, 124, 125),
    "armour": (120, 121),
    "tack": (122, 123, 124, 125),
    "vehicles": (122, 123),
    "weapon_qualities": (120, 121),
    "weapons": (120, 121),
}

EXPECTED_ITEMS: dict[str, list[str]] = {
    'adventuring_gear': ['Backpack', 'Barrel', 'Belt Pouch', 'Bucket', 'Casket (iron, large)', 'Casket (iron, small)', 'Chest (wooden, large)', 'Chest (wooden, small)', 'Sack', 'Scroll Case', 'Vial (glass)', 'Waterskin', 'Candles (10)', 'Lantern (hooded)', 'Lantern (bullseye)', 'Tinder Box', 'Torches (3)', 'Holy Water (vial)', 'Oil (flask)', 'Bedroll', 'Cooking Pots', 'Firewood (bundle, 8 hours)', 'Fishing Rod and Tackle', 'Rations (preserved, 1 day)', 'Rations (fresh, 1 day)', 'Tent', 'Holy Symbol (gold)', 'Holy Symbol (silver)', 'Holy Symbol (wooden)', 'Bell (miniature)', 'Block and Tackle', 'Caltrops (bag of 20)', 'Chain (10′ long)', 'Chalk (10 sticks)', 'Chisel', 'Crowbar', 'Grappling Hook', 'Hammer (small)', 'Hammer (sledgehammer)', 'Ink (vial)', 'Iron Spikes (12)', 'Lock', 'Magnifying Glass', 'Manacles', 'Marbles (bag of 20)', 'Mining Pick', 'Mirror (small)', 'Musical Instrument (stringed)', 'Musical Instrument (wind)', 'Paper or Parchment (2 sheets)', 'Pole (10′ long, wooden)', 'Quill', 'Rope (50′ long)', 'Rope Ladder (25′ long)', 'Saw', 'Shovel', 'Spell Book (blank)', "Thieves' Tools", 'Twine (100′ ball)', 'Whistle', 'Clothes, Common', 'Clothes, Extravagant', 'Clothes, Fine', "Habit, Friar's", 'Robes, Ritual', 'Winter Cloak'],
    'ammunition': ['Arrows (quiver of 20)', 'Quarrels (case of 20)', 'Sling Stones'],
    'animals': ['Charger', 'Dapple-doff', 'Hop-clopper', 'Mule', 'Prigwort prancer', 'Yellow-flank', 'Bloodhound', 'Dapper', 'Dolmen pincher', 'Lankston mastiff', 'Lichhound', 'Pisker', 'Seelie dog', 'Spookhound'],
    'armour': ['Leather Armour', 'Bark Armour', 'Chainmail', 'Pinecone Armour', 'Plate Mail', 'Full Plate', 'Shield'],
    'tack': ['Feed (horse, 1 day)', 'Horse barding', 'Pack saddle and bridle', 'Riding saddle and bridle', 'Riding saddle bags', 'Dog armour', 'Feed (dog, 1 day)'],
    'vehicles': ['Cart', 'Wagon', 'Barge', 'Canoe', 'Fishing boat', 'Raft', 'Raft, makeshift', 'Rowing boat'],
    'weapon_qualities': ['Armour piercing', 'Brace', 'Charge', 'Melee', 'Missile', 'Reach', 'Reload', 'Splash', 'Two-handed'],
    'weapons': ['Battle Axe', 'Club', 'Crossbow', 'Dagger', 'Hand Axe', 'Lance', 'Longbow', 'Longsword', 'Mace', 'Polearm', 'Shortbow', 'Shortsword', 'Sling', 'Spear', 'Staff', 'Two-handed Sword', 'War Hammer'],
}


def _equipment_file(stem: str) -> list[dict]:
    return yaml.safe_load((EQUIPMENT_DIR / f"{stem}.yaml").read_text(encoding="utf-8"))


def test_every_equipment_file_is_listed():
    assert sorted(p.stem for p in EQUIPMENT_DIR.glob("*.yaml")) == sorted(EXPECTED_ITEMS)
    assert sorted(EQUIPMENT_PAGES) == sorted(EXPECTED_ITEMS)


@pytest.mark.parametrize("stem", sorted(EXPECTED_ITEMS))
def test_item_list_matches_the_book(stem):
    assert [i["name"] for i in _equipment_file(stem)] == EXPECTED_ITEMS[stem]


@pytest.mark.skipif(not PDF.is_file(), reason="the Dolmenwood Player's Book PDF is not in import/pdfs/")
@pytest.mark.parametrize("stem", sorted(EQUIPMENT_PAGES))
def test_item_text_is_the_books_wording(stem):
    page = _page_text(EQUIPMENT_PAGES[stem])
    missing = [f"{i['name']}: {chunk[:80]!r}"
               for i in _equipment_file(stem)
               for chunk in _chunks(str(i.get("description") or ""))
               if _norm(chunk) not in page]
    assert not missing, "not in the book's text:\n" + "\n".join(missing)


# --- shared choice tables (glamours, runes, knacks, symbiotic flesh) ---------

CHOICE_DIR = game_dir("dolmenwood") / "choice_tables"

# Table -> PDF pages holding its entries (and the rules intro it quotes).
CHOICE_PAGES: dict[str, tuple[int, ...]] = {
    "glamours": (94, 95, 96, 97, 98),
    "lesser_runes": (94, 95, 99),
    "greater_runes": (94, 95, 100),
    "mighty_runes": (94, 95, 101),
    "knacks": (114, 115),
    "symbiotic_flesh": (50, 51, 52, 53),
}

EXPECTED_CHOICE_OPTIONS: dict[str, list[str]] = {
    'glamours': ['Awe', 'Beguilement', 'Breath of the Wind', 'Cloak of Darkness', 'Conjure Treats', 'Dancing Flame', 'Disguise Object', 'Fairy Dust', 'Flame Charm', 'Fool’s Gold', 'Forgetting', 'Masquerade', 'Mirth and Malice', 'Moon Sight', 'Seeming', 'Silver Tongue', 'Subtle Sight', 'Through the Keyhole', 'Vanishing', 'Walk in Shadows'],
    'greater_runes': ['Arcane Unbinding', 'Fairy Gold', 'Fairy Steed', 'Ice Storm', 'Rune of Invisibility', 'Sway the Mind'],
    'knacks': ['Bird friend', 'Lock singer', 'Root friend', 'Thread whistling', 'Wood kenning', 'Yeast master'],
    'lesser_runes': ['Deathly Blossom', 'Fog Cloud', 'Gust of Wind', 'Proof Against Deadly Harm', 'Rune of Vanishing', 'Sway the Mortal Mind'],
    'mighty_runes': ['Dream Ship', 'Eternal Slumber', 'Rune of Death', 'Rune of Wishing', 'Summon Wild Hunt', 'Unravel Death'],
    'symbiotic_flesh': ['Outer parts of ears replaced by jelly fungus', 'Patches of lichen', 'Dainty flowers bloom in the beard in springtime', 'Yeast infections in moist places', 'Toadstools growing from joints', 'Covered in slimy, green jelly', 'Miniature tree growing from ear', 'Skin riddled with mycelia', 'Eyes fur over with transparent, yellow mould', 'Edible toe cheese', 'Growths of woody, bracket fungus in the armpits', 'Mossy feet', 'Climbing vines wrapped around limbs and torso', 'Radical fern growth around groin', 'Mossy biceps', 'Puffball growths around the buttocks and knees', 'Parsley chest hair', 'Blackberry brambles tangled in the hair', 'Edible mushrooms growing in hair', 'Semi-sentient mushroom growing from top of head'],
}


def _choice_table(stem: str) -> dict:
    return yaml.safe_load((CHOICE_DIR / f"{stem}.yaml").read_text(encoding="utf-8"))


def test_every_choice_table_is_listed():
    assert sorted(p.stem for p in CHOICE_DIR.glob("*.yaml")) == sorted(EXPECTED_CHOICE_OPTIONS)
    assert sorted(CHOICE_PAGES) == sorted(EXPECTED_CHOICE_OPTIONS)


@pytest.mark.parametrize("stem", sorted(EXPECTED_CHOICE_OPTIONS))
def test_choice_options_match_the_book(stem):
    assert [o["name"] for o in _choice_table(stem)["options"]] == EXPECTED_CHOICE_OPTIONS[stem]


@pytest.mark.skipif(not PDF.is_file(), reason="the Dolmenwood Player's Book PDF is not in import/pdfs/")
@pytest.mark.parametrize("stem", sorted(CHOICE_PAGES))
def test_choice_text_is_the_books_wording(stem):
    page = _page_text(CHOICE_PAGES[stem])
    texts = [(o["name"], o.get("text")) for o in _choice_table(stem)["options"]]
    texts += [(f"{o['name']}: {t['name']}", t.get("text"))
              for o in _choice_table(stem)["options"] for t in o.get("tiers") or []]
    missing = [f"{name}: {chunk[:80]!r}"
               for name, text in texts
               for chunk in _chunks(text or "")
               if _norm(chunk) not in page]
    assert not missing, "not in the book's text:\n" + "\n".join(missing)


# --- optional rules ---------------------------------------------------------

def _optional_rules() -> list[dict]:
    raw = yaml.safe_load((game_dir("dolmenwood") / "optional_rules.yaml").read_text(encoding="utf-8"))
    out = []
    def walk(node):
        if isinstance(node, dict):
            if "description" in node and "name" in node:
                out.append(node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(raw)
    return out


@pytest.mark.skipif(not PDF.is_file(), reason="the Dolmenwood Player's Book PDF is not in import/pdfs/")
def test_optional_rule_text_is_the_books_wording():
    missing = []
    for rule in _optional_rules():
        pages = [int(p) for p in re.findall(r"\d+", str(rule.get("page") or ""))]
        assert pages, f"{rule['name']}: no page"
        page = _page_text(tuple(n + 2 + d for n in pages for d in (-1, 0, 1)))
        missing += [f"{rule['name']}: {chunk[:80]!r}"
                    for chunk in _chunks(rule.get("description") or "")
                    if _norm(chunk) not in page]
    assert not missing, "not in the book's text:\n" + "\n".join(missing)
