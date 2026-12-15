"""The portrait library: manifest loading and which portrait a character shows."""
from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest

from aose.data.loader import _load_portraits
from aose.engine.portraits import (character_portrait, chosen_portrait, default_portrait,
                                   portrait_choices)
from aose.models import Portrait

RACES = {"dwarf": object(), "elf": object(), "human": object()}


def _library(tmp_path, manifest: str, files=("dwarf-male", "dwarf-female", "elf-female")):
    folder = tmp_path / "portraits"
    folder.mkdir()
    (folder / "portraits.yaml").write_text(manifest, encoding="utf-8")
    for stem in files:
        (folder / f"{stem}.webp").write_bytes(stem.encode())
        (folder / f"{stem}.thumb.webp").write_bytes(b"t" + stem.encode())
    return tmp_path


MANIFEST = """
- id: dwarf-male
  races: [dwarf]
- id: dwarf-female
  races: [dwarf]
  label: Female
- id: elf-female
  races: [elf]
"""


def test_manifest_order_folder_and_version(tmp_path):
    portraits, folder = _load_portraits(_library(tmp_path, MANIFEST), RACES)
    assert list(portraits) == ["dwarf-male", "dwarf-female", "elf-female"]
    assert folder == tmp_path / "portraits"
    assert portraits["dwarf-female"].label == "Female"
    # both files: a thumbnail re-encoded alone gets a new URL too
    assert portraits["dwarf-male"].version == hashlib.sha256(b"dwarf-male" + b"tdwarf-male").hexdigest()[:12]


def test_no_manifest_means_no_library(tmp_path):
    assert _load_portraits(tmp_path, RACES) == ({}, None)


@pytest.mark.parametrize("manifest, message", [
    ("- id: dwarf-male\n  races: [goblin]\n", "unknown race"),
    ("- id: dwarf-male\n  races: []\n", "races"),
    ("- id: orc-male\n  races: [dwarf]\n", "missing file"),
    ("- id: dwarf-male\n  races: [dwarf]\n- id: dwarf-male\n  races: [dwarf]\n", "twice"),
])
def test_bad_manifests_fail_loudly(tmp_path, manifest, message):
    with pytest.raises(ValueError, match=message):
        _load_portraits(_library(tmp_path, manifest), RACES)


def _data():
    return SimpleNamespace(portraits={
        "dwarf-male": Portrait(id="dwarf-male", races=["dwarf"]),
        "dwarf-female": Portrait(id="dwarf-female", races=["dwarf"]),
        "elf-female": Portrait(id="elf-female", races=["elf", "dwarf"]),
        "human-male": Portrait(id="human-male", races=["human"]),
    })


def test_default_is_the_races_first_portrait():
    assert default_portrait(_data(), "dwarf").id == "dwarf-male"
    assert default_portrait(_data(), "gnome") is None


def test_a_stored_pick_wins_and_a_stale_one_falls_back():
    data = _data()
    assert chosen_portrait(data, "dwarf", "human-male").id == "human-male"
    assert chosen_portrait(data, "dwarf", "gone-now").id == "dwarf-male"
    assert chosen_portrait(data, "dwarf", None).id == "dwarf-male"
    spec = SimpleNamespace(race_id="elf", portrait=None)
    assert character_portrait(spec, data).id == "elf-female"


def test_choices_list_the_race_first_then_the_rest_in_order():
    choices = [(p.id, own) for p, own in portrait_choices(_data(), "dwarf")]
    assert choices == [("dwarf-male", True), ("dwarf-female", True), ("elf-female", True),
                       ("human-male", False)]


def test_a_character_without_a_pick_dumps_no_portrait_key():
    from pathlib import Path

    from aose.models import CharacterSpec
    spec = CharacterSpec.model_validate_json(
        (Path(__file__).parents[1] / "examples" / "thorin.json").read_text(encoding="utf-8"))
    assert spec.portrait is None
    assert "portrait" not in spec.model_dump()
    spec.portrait = "dwarf-female"
    assert spec.model_dump()["portrait"] == "dwarf-female"


def test_build_script_names():
    from tools.portraits import races_for_stem, split_name
    assert split_name("dwarf-female-bearded") == ("dwarf", "Female, bearded")
    assert split_name("half-elf-male") == ("half-elf", "Male")
    assert split_name("ratling") == ("ratling", None)
    races = ["tiefling", "tiefling_demonic_grimoire", "elf", "wood_elf", "half_elf"]
    assert races_for_stem("tiefling", races) == ["tiefling", "tiefling_demonic_grimoire"]
    assert races_for_stem("elf", races) == ["elf"]
    assert races_for_stem("half-elf", races) == ["half_elf"]


def test_white_paper_becomes_transparent_and_ink_keeps_its_colour():
    from PIL import Image

    from tools.portraits import white_to_alpha
    img = Image.new("RGB", (3, 1))
    img.putpixel((0, 0), (255, 255, 255))   # paper
    img.putpixel((1, 0), (0, 0, 0))         # black ink
    img.putpixel((2, 0), (255, 128, 128))   # half-strength red wash
    out = white_to_alpha(img)
    assert out.getpixel((0, 0))[3] == 0
    assert out.getpixel((1, 0)) == (0, 0, 0, 255)
    r, g, b, a = out.getpixel((2, 0))
    assert a == 127 and r == 255 and g < 5 and b < 5
