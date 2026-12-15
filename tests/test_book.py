
from aose.data.loader import GameData
from aose.web.book import class_entry, race_entry, spell_entry
from aose.paths import game_dir

DATA_DIR = game_dir("ose")


def _data():
    return GameData.load(DATA_DIR)


def _stat(entry, label):
    for s in entry["stats"]:
        if s["label"] == label:
            return s["value"]
    raise AssertionError(f"no stat {label!r} in {[s['label'] for s in entry['stats']]}")


def test_class_entry_has_header_and_features():
    cls = _data().classes["assassin"]
    e = class_entry(cls)
    assert e["kind"] == "class"
    assert e["name"] == "Assassin"
    assert _stat(e, "Prime requisite") == "DEX"
    assert _stat(e, "Hit Dice") == "1d4 (Advanced 1d6)"
    assert _stat(e, "Maximum level") == "14"
    assert "Leather" in _stat(e, "Armour")
    assert _stat(e, "Weapons") == "Any"
    # Features carry their markdown text verbatim for the macro to render.
    names = [f["name"] for f in e["features"]]
    assert "Combat" in names
    assert any("master of the art" in f["text"].lower() or "masters of the art" in f["text"].lower()
               for f in e["features"])
    assert e["body"] is None


def test_race_entry_trims_to_deltas_and_languages():
    race = _data().races["drow"]
    e = race_entry(race)
    assert e["kind"] == "race"
    assert _stat(e, "Requirements") == "INT 9"
    mods = _stat(e, "Ability modifiers")
    assert "DEX +1" in mods and "CON -1" in mods
    assert "Elvish" in _stat(e, "Languages")
    feat_names = [f["name"] for f in e["features"]]
    assert "Innate Magic" in feat_names


def test_demonic_grimoire_demihuman_limits():
    """Demonic Grimoire p128: demihuman class & level restrictions."""
    races = _data().races
    expected = {
        "drow": {"chaos_knight": 9, "cultist": 11, "demon_hunter": 9},
        "elf": {"demon_hunter": 9},
        "half_elf": {"chaos_knight": 10, "cultist": 9, "demon_hunter": 10},
        "half_orc": {"chaos_knight": 10, "cultist": 6, "demon_hunter": 8},
    }
    for rid, caps in expected.items():
        for cid, cap in caps.items():
            assert cid in races[rid].allowed_classes, (rid, cid)
            assert races[rid].class_level_caps[cid] == cap, (rid, cid)
    assert "cultist" not in races["elf"].allowed_classes


def test_race_entry_hides_classes_not_in_play():
    race = _data().races["drow"]
    assert "Chaos Knight 9" in _stat(race_entry(race), "Available classes")
    shown = _stat(race_entry(race, {"fighter", "thief"}), "Available classes")
    assert shown == "Fighter 7, Thief 11"


def test_spell_entry_carries_meta_and_body():
    spell = _data().spells["cleric_light"]
    e = spell_entry(spell)
    assert e["kind"] == "spell"
    assert _stat(e, "Range") == spell.range
    assert _stat(e, "Duration") == spell.duration
    assert e["features"] == []
    assert e["body"] == spell.description


def test_class_entry_lists_feature_choice_groups():
    # The Dolmenwood fighter's only feature is a choice group (DPB p64): the
    # class picker shows it with every talent, not an empty entry.
    data = GameData.load(game_dir("dolmenwood"))
    e = class_entry(data.classes["fighter"])
    talents = next(f for f in e["features"] if f["name"] == "Combat Talents")
    assert "Levels 2, 6, 10, and 14" in talents["text"]
    assert "**Battle rage:**" in talents["text"]
    assert "**Weapon specialist:**" in talents["text"]
    # A shared table (glamours) is listed by option name only.
    glamours = next(f for f in class_entry(data.classes["elf"])["features"]
                    if f["name"] == "Glamours")
    assert "Options: " in glamours["text"]
