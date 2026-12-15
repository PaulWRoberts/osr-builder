"""Which classes may research spells (phase 3r Task 7): one ``research`` grant
per class whose text lets it add or create spells, with the page that says so.
The breggle kindred-class's grant (DPB p180, from Level 4) came with 3b Task 10."""
import pytest

from aose.data.loader import GameData
from aose.paths import game_dir
from tools.validate_import import validate_file

OSE_GRANTS = {
    "cleric": "PB p50", "druid": "PB p52", "illusionist": "PB p56",
    "magic_user": "PB p60", "drow": "PB p70", "elf": "PB p76", "gnome": "PB p78",
    "wood_elf": "CC2 p8", "cultist": "DG p120",
}


@pytest.fixture(scope="module")
def ose():
    return GameData.load(game_dir("ose"))


@pytest.fixture(scope="module")
def dw():
    return GameData.load(game_dir("dolmenwood"))


def test_ose_research_classes(ose):
    assert {c.id for c in ose.classes.values() if c.research} == set(OSE_GRANTS)
    assert ose.classes["magic_user"].research.page == "PB p60"
    for cid, page in OSE_GRANTS.items():
        assert (ose.classes[cid].research.from_level, ose.classes[cid].research.page) == (1, page)


def test_effect_only_researchers_get_no_grant(ose):
    # Acolyte and mage (CC1) research "other magical effects" and scrolls only.
    for cid in ("acolyte", "mage", "fighter", "thief"):
        if cid in ose.classes:
            assert ose.classes[cid].research is None


def test_dolmenwood_research_classes(dw):
    assert {c.id for c in dw.classes.values() if c.research} == {"magician", "breggle"}
    assert dw.classes["magician"].research.page == "DPB p78"
    assert dw.classes["magician"].research.from_level == 1
    assert (dw.classes["breggle"].research.from_level, dw.classes["breggle"].research.page) == (4, "DPB p180")


def test_validator_refuses_a_custom_prefixed_spell(tmp_path):
    f = tmp_path / "custom_glow.yaml"
    f.write_text(
        "id: custom_glow\nname: Glow\nlevel: 1\nspell_lists: [magic_user]\n"
        "duration: 1 turn\nrange: 30'\ndescription: A glow.\n",
        encoding="utf-8",
    )
    errors = validate_file(f, "spell")
    assert any("spell ids may not start with custom_" in e for e in errors)


def test_validator_accepts_an_ordinary_spell(tmp_path):
    f = tmp_path / "glow.yaml"
    f.write_text(
        "id: glow\nname: Glow\nlevel: 1\nspell_lists: [magic_user]\n"
        "duration: 1 turn\nrange: 30'\ndescription: A glow.\n",
        encoding="utf-8",
    )
    assert validate_file(f, "spell") == []
