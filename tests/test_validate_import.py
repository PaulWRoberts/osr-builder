"""Tests for tools/validate_import.py — built slice by slice."""
from pathlib import Path

from tools.validate_import import (
    validate_file,
    duplicate_ids_in_dir,
    load_game_data,
    iter_units,
    load_manifest,
    mark_validated,
    main,
)
from aose.paths import game_dir


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_validate_file_good_class(tmp_path):
    f = _write(tmp_path / "fighter.yaml", """
id: fighter
name: Fighter
prime_requisites: [STR]
hit_die: 1d8
weapons_allowed: all
armor_allowed: all
shields_allowed: true
""")
    assert validate_file(f, "class") == []


def test_validate_file_bad_class_extra_field(tmp_path):
    f = _write(tmp_path / "bad.yaml", """
id: bad
name: Bad
prime_requisites: [STR]
hit_die: 1d8
weapons_allowed: all
armor_allowed: all
shields_allowed: true
nonsense_field: 1
""")
    errors = validate_file(f, "class")
    assert errors
    assert any("nonsense_field" in e for e in errors)


def test_validate_file_list_of_items(tmp_path):
    f = _write(tmp_path / "items.yaml", """
- id: club
  item_type: weapon
  name: Club
  category: weapons
  cost_gp: 3
  weight_cn: 50
  damage: {default: "1d6", variable: "1d4"}
- id: torch
  item_type: gear
  name: Torch
  category: adventuring_gear
  cost_gp: 1
  weight_cn: 20
""")
    assert validate_file(f, "item") == []


# ---------------------------------------------------------------------------
# Slice 2: cross-file ID uniqueness + full loader check
# ---------------------------------------------------------------------------

def test_duplicate_ids_in_dir(tmp_path):
    (tmp_path / "a.yaml").write_text(
        "- {id: x, item_type: gear, name: X, category: g, cost_gp: 1}\n",
        encoding="utf-8",
    )
    (tmp_path / "b.yaml").write_text(
        "- {id: x, item_type: gear, name: X2, category: g, cost_gp: 1}\n",
        encoding="utf-8",
    )
    dupes = duplicate_ids_in_dir(tmp_path)
    assert "x" in dupes
    assert {p.name for p in dupes["x"]} == {"a.yaml", "b.yaml"}


def test_duplicate_ids_clean(tmp_path):
    (tmp_path / "a.yaml").write_text("- {id: x}\n", encoding="utf-8")
    (tmp_path / "b.yaml").write_text("- {id: y}\n", encoding="utf-8")
    assert duplicate_ids_in_dir(tmp_path) == {}


def test_load_game_data_real_dir():
    # The shipped data/ must load cleanly.
    assert load_game_data() == []


# ---------------------------------------------------------------------------
# Slice 3: manifest read/write + unit iteration
# ---------------------------------------------------------------------------

_MANIFEST_TEXT = """
- unit: class/fighter
  type: class
  yaml: data/classes/fighter.yaml
  validated: false
- unit: spell/ose-advanced-arcane
  type: spell
  yaml: data/spells/ose_advanced_spells.yaml
  validated: true
"""


def test_load_and_filter_units(tmp_path):
    mpath = tmp_path / "manifest.yaml"
    mpath.write_text(_MANIFEST_TEXT, encoding="utf-8")
    manifest = load_manifest(mpath)

    assert [u["unit"] for u in iter_units(manifest)] == [
        "class/fighter", "spell/ose-advanced-arcane",
    ]
    assert [u["unit"] for u in iter_units(manifest, only_incomplete=True)] == [
        "class/fighter",
    ]
    assert [u["unit"] for u in iter_units(manifest, type_="spell")] == [
        "spell/ose-advanced-arcane",
    ]
    assert [u["unit"] for u in iter_units(manifest, unit="class/fighter")] == [
        "class/fighter",
    ]


def test_mark_validated_round_trips(tmp_path):
    mpath = tmp_path / "manifest.yaml"
    mpath.write_text(_MANIFEST_TEXT, encoding="utf-8")
    mark_validated(mpath, "class/fighter")
    reloaded = load_manifest(mpath)
    fighter = next(u for u in reloaded if u["unit"] == "class/fighter")
    assert fighter["validated"] is True



def test_mark_validated_leaves_an_already_validated_manifest_untouched(tmp_path):
    """Re-validating a validated unit must not re-dump (and re-wrap) the file."""
    mpath = tmp_path / "manifest.yaml"
    text = (
        "- unit: class/fighter\n  type: class\n  validated: true\n"
        "  notes: A long hand-wrapped note that yaml.safe_dump would re-wrap at a\n"
        "    different column. Keep it.\n"
    )
    mpath.write_text(text, encoding="utf-8")
    mark_validated(mpath, "class/fighter")
    assert mpath.read_text(encoding="utf-8") == text

# ---------------------------------------------------------------------------
# Slice 4: CLI main()
# ---------------------------------------------------------------------------

def test_main_passes_on_clean_repo(tmp_path, monkeypatch):
    # Bare run against the real repo data, on a copy of the manifest (a run
    # rewrites it, and the real one must stay untouched).
    import shutil
    import tools.validate_import as vi
    copy = tmp_path / "manifest.yaml"
    shutil.copy(vi.MANIFEST_PATH, copy)
    monkeypatch.setattr(vi, "MANIFEST_PATH", copy)
    assert main([]) == 0


def test_main_reports_bad_unit(tmp_path, monkeypatch, capsys):
    import tools.validate_import as vi

    root = tmp_path / "data"
    (root / "ose").mkdir(parents=True)
    (root / "ose" / "game.yaml").write_text("id: ose\n", encoding="utf-8")
    bad = root / "ose" / "bad.yaml"
    bad.write_text("id: x\nname: X\n", encoding="utf-8")  # missing required class fields
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text(
        f"- unit: class/x\n  type: class\n  yaml: {bad.as_posix()}\n  validated: false\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(vi, "DATA_ROOT", root)
    monkeypatch.setattr(vi, "MANIFEST_PATH", manifest)
    _stub_repo_checks(monkeypatch, vi)

    rc = main(["--unit", "class/x"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "FAIL class/x" in out
    assert "prime_requisites" in out


def test_unresolved_spell_list_refs_flags_bad_reference(tmp_path):
    from tools.validate_import import unresolved_spell_list_refs
    (tmp_path / "spell_lists.yaml").write_text(
        "- {id: magic_user, name: Magic-User, caster_type: arcane}\n", encoding="utf-8")
    (tmp_path / "classes").mkdir()
    (tmp_path / "classes" / "bard.yaml").write_text(
        "id: bard\nname: Bard\nprime_requisites: [CHA]\nhit_die: 1d6\n"
        "weapons_allowed: all\narmor_allowed: []\nshields_allowed: false\n"
        "spell_lists: [made_up_list]\n", encoding="utf-8")
    errors = unresolved_spell_list_refs(tmp_path)
    assert any("made_up_list" in e for e in errors)


def test_unresolved_spell_list_refs_passes_real_data():
    from tools.validate_import import unresolved_spell_list_refs
    data_dir = game_dir("ose")
    assert unresolved_spell_list_refs(data_dir) == []


# ---------------------------------------------------------------------------
# Games: the pipeline works per game
# ---------------------------------------------------------------------------

def _stub_repo_checks(monkeypatch, vi):
    monkeypatch.setattr(vi, "load_game_data", lambda *a, **k: [])
    monkeypatch.setattr(vi, "all_duplicate_ids", lambda *a, **k: [])
    monkeypatch.setattr(vi, "unresolved_spell_list_refs", lambda *a, **k: [])


def _tmp_root(tmp_path, *games):
    root = tmp_path / "data"
    for g in games:
        (root / g).mkdir(parents=True)
        (root / g / "game.yaml").write_text(f"id: {g}\n", encoding="utf-8")
    return root


def _manifest(tmp_path, text):
    m = tmp_path / "manifest.yaml"
    m.write_text(text, encoding="utf-8")
    return m


_CLASS_BODY = ("id: fighter\nname: Fighter\nprime_requisites: [STR]\nhit_die: 1d8\n"
               "weapons_allowed: all\narmor_allowed: all\nshields_allowed: true\n")


def test_unit_without_game_is_ose():
    from tools.validate_import import unit_game
    assert unit_game({"unit": "class/fighter"}) == "ose"
    assert unit_game({"unit": "dolmenwood/class/fighter", "game": "dolmenwood"}) == "dolmenwood"


def test_pack_dirs_need_game_yaml(tmp_path):
    from tools.validate_import import pack_dirs
    root = _tmp_root(tmp_path, "zeta", "alpha")
    (root / "stray").mkdir()
    assert [p.name for p in pack_dirs(root)] == ["alpha", "zeta"]


def test_unit_yaml_outside_its_pack_fails(tmp_path, monkeypatch, capsys):
    import tools.validate_import as vi
    root = _tmp_root(tmp_path, "ose", "dolmenwood")
    monkeypatch.setattr(vi, "DATA_ROOT", root)
    monkeypatch.setattr(vi, "MANIFEST_PATH", _manifest(
        tmp_path,
        "- unit: dolmenwood/class/x\n  game: dolmenwood\n  type: class\n"
        f"  yaml: {(root / 'ose' / 'classes' / 'x.yaml').as_posix()}\n  validated: false\n"))
    _stub_repo_checks(monkeypatch, vi)
    rc = main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "FAIL dolmenwood/class/x: yaml must live under data/dolmenwood/" in out


def test_unknown_game_fails_cleanly(tmp_path, monkeypatch, capsys):
    import tools.validate_import as vi
    root = _tmp_root(tmp_path, "ose")
    (root / "narnia").mkdir()  # a folder, but no game.yaml: not a pack
    monkeypatch.setattr(vi, "DATA_ROOT", root)
    monkeypatch.setattr(vi, "MANIFEST_PATH", _manifest(
        tmp_path,
        "- unit: narnia/class/x\n  game: narnia\n  type: class\n"
        f"  yaml: {(root / 'narnia' / 'x.yaml').as_posix()}\n  validated: false\n"))
    _stub_repo_checks(monkeypatch, vi)
    rc = main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "FAIL narnia/class/x: no data pack for game 'narnia'" in out


def test_cult_unit_validates(tmp_path, monkeypatch, capsys):
    import tools.validate_import as vi
    real = game_dir("ose") / "cults" / "carcass_crawler_4.yaml"
    monkeypatch.setattr(vi, "MANIFEST_PATH", _manifest(
        tmp_path,
        "- unit: cults/carcass_crawler_4\n  type: cult\n"
        f"  yaml: {real.as_posix()}\n  validated: false\n"))
    _stub_repo_checks(monkeypatch, vi)
    rc = main(["--unit", "cults/carcass_crawler_4"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "OK   cults/carcass_crawler_4" in out


def test_repo_checks_run_per_pack(tmp_path, monkeypatch, capsys):
    import tools.validate_import as vi
    root = _tmp_root(tmp_path, "ose", "dolmenwood")
    monkeypatch.setattr(vi, "DATA_ROOT", root)
    monkeypatch.setattr(vi, "MANIFEST_PATH", _manifest(tmp_path, "[]\n"))
    seen = {"load": [], "dupes": [], "spell_lists": []}

    def fake_load(d):
        seen["load"].append(Path(d).name)
        return ["boom"] if Path(d).name == "dolmenwood" else []

    monkeypatch.setattr(vi, "load_game_data", fake_load)
    monkeypatch.setattr(vi, "all_duplicate_ids",
                        lambda d: seen["dupes"].append(Path(d).name) or [])
    monkeypatch.setattr(vi, "unresolved_spell_list_refs",
                        lambda d: seen["spell_lists"].append(Path(d).name) or [])
    rc = main([])
    out = capsys.readouterr().out
    assert all(v == ["dolmenwood", "ose"] for v in seen.values()), seen
    assert rc == 1
    assert "FAIL repo[dolmenwood]: boom" in out
    assert "repo[ose]" not in out


def test_game_filter(tmp_path, monkeypatch, capsys):
    import tools.validate_import as vi
    root = _tmp_root(tmp_path, "ose", "dolmenwood")
    good = root / "dolmenwood" / "x.yaml"
    good.write_text(_CLASS_BODY.replace("id: fighter", "id: x"), encoding="utf-8")
    ose_good = root / "ose" / "y.yaml"
    ose_good.write_text(_CLASS_BODY.replace("id: fighter", "id: y"), encoding="utf-8")
    done = root / "dolmenwood" / "done.yaml"
    done.write_text("id: broken\n", encoding="utf-8")
    manifest = _manifest(
        tmp_path,
        "- unit: class/y\n  game: ose\n  type: class\n"
        f"  yaml: {ose_good.as_posix()}\n  validated: false\n"
        "- unit: dolmenwood/class/x\n  game: dolmenwood\n  type: class\n"
        f"  yaml: {good.as_posix()}\n  validated: false\n"
        "- unit: dolmenwood/class/done\n  game: dolmenwood\n  type: class\n"
        f"  yaml: {done.as_posix()}\n  validated: true\n")
    monkeypatch.setattr(vi, "DATA_ROOT", root)
    monkeypatch.setattr(vi, "MANIFEST_PATH", manifest)
    seen = {"load": [], "dupes": [], "spell_lists": []}
    monkeypatch.setattr(vi, "load_game_data",
                        lambda d: seen["load"].append(Path(d).name) or [])
    monkeypatch.setattr(vi, "all_duplicate_ids",
                        lambda d: seen["dupes"].append(Path(d).name) or [])
    monkeypatch.setattr(vi, "unresolved_spell_list_refs",
                        lambda d: seen["spell_lists"].append(Path(d).name) or [])

    rc = main(["--game", "dolmenwood"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "OK   dolmenwood/class/x" in out
    assert "class/y" not in out
    assert "dolmenwood/class/done" not in out  # only-incomplete still applies
    assert all(v == ["dolmenwood"] for v in seen.values()), seen

    rc = main(["--game", "narnia"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "FAIL repo[narnia]: no data pack for game 'narnia'" in out


def test_units_keep_games_apart(tmp_path, monkeypatch, capsys):
    import tools.validate_import as vi
    root = _tmp_root(tmp_path, "ose", "dolmenwood")
    o = root / "ose" / "fighter.yaml"
    o.write_text(_CLASS_BODY, encoding="utf-8")
    d = root / "dolmenwood" / "fighter.yaml"
    d.write_text(_CLASS_BODY, encoding="utf-8")
    manifest = _manifest(
        tmp_path,
        "- unit: class/fighter\n  game: ose\n  type: class\n"
        f"  yaml: {o.as_posix()}\n  validated: false\n"
        "- unit: dolmenwood/class/fighter\n  game: dolmenwood\n  type: class\n"
        f"  yaml: {d.as_posix()}\n  validated: false\n")
    # Guard: marking one game's unit leaves the other's row alone.
    mark_validated(manifest, "dolmenwood/class/fighter")
    rows = {u["unit"]: u for u in load_manifest(manifest)}
    assert rows["dolmenwood/class/fighter"]["validated"] is True
    assert rows["class/fighter"]["validated"] is False

    mark_validated(manifest, "dolmenwood/class/fighter", False)
    monkeypatch.setattr(vi, "DATA_ROOT", root)
    monkeypatch.setattr(vi, "MANIFEST_PATH", manifest)
    _stub_repo_checks(monkeypatch, vi)
    rc = main(["--unit", "class/fighter"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "OK   class/fighter" in out
    assert "dolmenwood/class/fighter" not in out
    rows = {u["unit"]: u for u in load_manifest(manifest)}
    assert rows["class/fighter"]["validated"] is True
    assert rows["dolmenwood/class/fighter"]["validated"] is False


def test_unit_prefix_must_match_game(tmp_path, monkeypatch, capsys):
    import tools.validate_import as vi
    root = _tmp_root(tmp_path, "ose", "dolmenwood")
    monkeypatch.setattr(vi, "DATA_ROOT", root)
    _stub_repo_checks(monkeypatch, vi)
    cases = [
        ("class/x", "dolmenwood", "FAIL class/x: unit must start with 'dolmenwood/'"),
        ("ose/class/x", "dolmenwood",
         "FAIL ose/class/x: unit prefix 'ose' does not match game 'dolmenwood'"),
        ("dolmenwood/class/x", "ose",
         "FAIL dolmenwood/class/x: unit prefix 'dolmenwood' does not match game 'ose'"),
        ("ose/class/x", "ose",
         "FAIL ose/class/x: unit prefix 'ose' does not match game 'ose'"),
    ]
    for unit, game, expected in cases:
        # yaml is null: the prefix check must run before the SKIP.
        monkeypatch.setattr(vi, "MANIFEST_PATH", _manifest(
            tmp_path,
            f"- unit: {unit}\n  game: {game}\n  type: class\n  yaml: null\n  validated: false\n"))
        rc = main([])
        out = capsys.readouterr().out
        assert rc == 1, unit
        assert expected in out


def test_unit_shape_is_checked(tmp_path, monkeypatch, capsys):
    import tools.validate_import as vi
    root = _tmp_root(tmp_path, "ose", "dolmenwood")
    monkeypatch.setattr(vi, "DATA_ROOT", root)
    _stub_repo_checks(monkeypatch, vi)
    for unit, game in (("fighter", "ose"), ("dolmenwood/class/x/y", "dolmenwood"),
                       ("null", "ose"), ("''", "ose")):
        monkeypatch.setattr(vi, "MANIFEST_PATH", _manifest(
            tmp_path,
            f"- unit: {unit}\n  game: {game}\n  type: class\n"
            "  yaml: null\n  validated: false\n"))
        assert main([]) == 1, unit
        out = capsys.readouterr().out
        assert "unit must be <type>/<id> or <game>/<type>/<id>" in out, unit


def test_real_manifest_rows_name_their_game():
    rows = load_manifest()
    assert rows
    for r in rows:
        assert r.get("game"), r["unit"]
        segments = r["unit"].split("/")
        if len(segments) == 2:
            assert r["game"] == "ose", r["unit"]
        else:
            assert len(segments) == 3 and segments[0] == r["game"], r["unit"]


def test_import_docs_name_pack_paths():
    import re
    root = Path(__file__).resolve().parent.parent
    files = sorted((root / "import" / "prompts").glob("*.md"))
    files += sorted((root / "import" / "cribs").glob("*.md"))
    files += [root / "import" / "README.md",
              root / ".claude" / "skills" / "import-content" / "SKILL.md"]
    pat = re.compile(r"(?<![A-Za-z0-9_])(?<!aose/)data/(?!ose/|dolmenwood/|<game>/)")
    hits = []
    for f in files:
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if pat.search(line):
                hits.append(f"{f.relative_to(root).as_posix()}:{n}: {line.strip()}")
    assert not hits, "\n".join(hits)


def test_validate_file_slot_fields(tmp_path):
    f = _write(tmp_path / "items.yaml", """
- {id: pole, item_type: gear, name: Pole, category: adventuring_gear, cost_gp: 1, slots: 2}
- {id: spikes, item_type: gear, name: Spikes, category: adventuring_gear, cost_gp: 1,
   bundle_count: 12, slot_bundle: 12}
- {id: charm, item_type: gear, name: Charm, category: adventuring_gear, cost_gp: 1, tiny: true}
- {id: sack, item_type: container, name: Sack, category: adventuring_gear, cost_gp: 1,
   capacity_cn: 200, slot_capacity: 10, held: true, stow_priority: 2}
- {id: brigandine, item_type: armor, name: Brigandine, category: armor, cost_gp: 30,
   ac_descending: 5, movement_impact: medium}
""")
    assert validate_file(f, "item") == []


def test_validate_file_rejects_tiny_with_slots(tmp_path):
    f = _write(tmp_path / "items.yaml", """
- {id: ring, item_type: gear, name: Ring, category: adventuring_gear, cost_gp: 1,
   tiny: true, slots: 1}
""")
    assert any("tiny" in e for e in validate_file(f, "item"))


def test_validate_file_dolmenwood_slot_fields(tmp_path):
    """DPB p149: bulky items and a belt pouch whose contents count as equipped."""
    f = _write(tmp_path / "items.yaml", """
- {id: pole, item_type: gear, name: Pole, category: adventuring_gear, cost_gp: 1, bulky: true}
- {id: chest, item_type: container, name: Chest, category: adventuring_gear, cost_gp: 1,
   bulky: true}
- {id: belt_pouch, item_type: container, name: Belt Pouch, category: adventuring_gear,
   cost_gp: 1, contents_equipped: true}
""")
    assert validate_file(f, "item") == []


def test_validate_file_rejects_bad_dolmenwood_slot_fields(tmp_path):
    f = _write(tmp_path / "items.yaml", """
- {id: bell, item_type: gear, name: Bell, category: adventuring_gear, cost_gp: 1,
   tiny: true, bulky: true}
- {id: rope, item_type: gear, name: Rope, category: adventuring_gear, cost_gp: 1,
   contents_equipped: true}
""")
    errors = validate_file(f, "item")
    assert any("items.yaml[0]" in e and "tiny and bulky" in e for e in errors)
    assert any("items.yaml[1]" in e and "contents_equipped" in e for e in errors)


def test_validate_file_good_kit(tmp_path):
    f = _write(tmp_path / "quick_equipment.yaml", """
name: Quick equipment
page: CC2 p16
steps:
  - {step: items, id: basic, items: [{id: backpack}, {id: torch, n: 1d6}]}
  - {step: gold, id: gold, dice: 3d6}
  - {step: class}
tables:
  gear: {die: 1d20, rows: [{span: 10, grants: [{id: crowbar}]}, {span: 10, text: Twine}]}
""")
    assert validate_file(f, "kit") == []


def test_validate_file_bad_kit_step(tmp_path):
    f = _write(tmp_path / "bad.yaml", "steps:\n  - {step: shop, id: s}\n")
    errors = validate_file(f, "kit")
    assert errors and "steps.0" in errors[0]


def test_validate_file_class_with_a_kit(tmp_path):
    f = _write(tmp_path / "bard.yaml", """
id: bard
name: Bard
prime_requisites: [CHA]
hit_die: 1d6
weapons_allowed: all
armor_allowed: all
shields_allowed: false
kit:
  steps:
    - {step: roll, id: armour, table: bard_armour}
  tables:
    bard_armour: {die: 1d6, rows: [{span: 2, text: None}, {span: 4, grants: [{armor: leather_armor}]}]}
""")
    assert validate_file(f, "class") == []


def test_validate_file_class_skills(tmp_path):
    f = _write(tmp_path / "thief.yaml", """
id: thief
name: Thief
prime_requisites: [DEX]
hit_die: 1d4
weapons_allowed: all
armor_allowed: [leather]
shields_allowed: false
skills:
  requires_rule: d6_thief_skills
  skills:
  - {id: climb, name: Climb}
  - {id: listen, name: Listen}
  targets:
    1: {climb: 4, listen: 5}
  expertise: {start: 4, per_level: 2, floor: 2}
features:
- {id: old_skills, name: Old Skills, text: "d%", excluded_when_rule: d6_thief_skills}
""")
    assert validate_file(f, "class") == []


def test_validate_file_rejects_a_skills_row_missing_a_skill(tmp_path):
    f = _write(tmp_path / "bad.yaml", """
id: bad
name: Bad
prime_requisites: [DEX]
hit_die: 1d4
weapons_allowed: all
armor_allowed: []
shields_allowed: false
skills:
  skills:
  - {id: climb, name: Climb}
  - {id: listen, name: Listen}
  targets:
    1: {climb: 4}
""")
    assert any("listen" in e for e in validate_file(f, "class"))


def test_validate_file_race_with_a_skill_grant(tmp_path):  # 1c review M6
    f = _write(tmp_path / "mossling.yaml", """
id: mossling
name: Mossling
features:
- id: forager
  name: Forager
  text: "Survival Skill Target of 5 when foraging (PDF p51)."
  granted_modifiers:
  - {target: "skill:survival", op: set_max, value: 5, condition: foraging}
""")
    assert validate_file(f, "race") == []


_DW_CLASS = """
id: fx_champion
name: Champion
prime_requisites: [STR]
hit_die: 1d8
max_level: 15
weapons_allowed: all
armor_allowed: all
shields_allowed: true
progression:
  1: {xp_required: 0, %s saves: {death: 12, wands: 13, paralysis: 14, breath: 15, spells: 16}}
feature_choices:
- id: talents
  name: Talents
  pick_by_level: {2: 1}
  options:
  - id: slayer
    name: Slayer
    repeatable: true
    param: {kind: text, label: Enemy type}
"""


def test_validate_file_class_with_attack_rows_and_repeatable_talents(tmp_path):  # 2a Task 10
    f = _write(tmp_path / "fx_champion.yaml", _DW_CLASS % "attack: 1,")
    assert validate_file(f, "class") == []


def test_validate_file_rejects_a_row_with_attack_and_thac0(tmp_path):
    f = _write(tmp_path / "fx_champion.yaml", _DW_CLASS % "attack: 1, thac0: 18,")
    errors = validate_file(f, "class")
    assert any("progression.1" in e and "not both" in e for e in errors), errors


def test_validate_file_kindred_fields(tmp_path):  # 2a Tasks 5 and 6
    f = _write(tmp_path / "breggle.yaml", """
id: breggle
name: Breggle
size: medium
creature_type: Mortal
languages: [woldish, gaffe, caprice]
age_lifespan:
  starting: {base: 15, dice: 2d10}
  lifespan: {base: 50, dice: 2d20}
features:
- id: fur
  name: Fur
  text: "+1 AC unarmoured or in Light armour (PDF p35)."
  granted_modifiers:
  - {target: ac, op: add, value: 1, condition: unarmored_or_light}
- id: gaze
  name: Gaze
  text: "From Level 4 (PDF p35)."
  gained_at_level: 4
  daily_uses: {per_day_by_level: {4: 1, 6: 2, 8: 3, 10: 4}}
""")
    assert validate_file(f, "race") == []
    f = _write(tmp_path / "elf.yaml", """
id: elf
name: Elf
barred_languages: [liturgic]
age_lifespan:
  starting: {base: 0, dice: 1d100, times: 10}
  lifespan: null
""")
    assert validate_file(f, "race") == []


def test_validate_file_rejects_bad_kindred_fields(tmp_path):
    f = _write(tmp_path / "bad.yaml", """
id: bad
name: Bad
size: tiny
features:
- {id: x, name: X, text: x, gained_at_level: 0}
""")
    errors = validate_file(f, "race")
    assert any("size" in e for e in errors) and any("gained_at_level" in e for e in errors)


def test_load_game_data_refuses_a_bad_damage_band(tmp_path):
    import shutil
    pack = tmp_path / "ose"
    shutil.copytree(game_dir("ose"), pack)
    _write(pack / "races" / "zz_goatfolk.yaml", """
id: zz_goatfolk
name: Goatfolk
features:
- id: horns
  name: Horns
  text: x
  mechanical:
    weapon: {name: Horns, melee: true, damage_by_level: {2: 1d4}}
""")
    errors = load_game_data(pack)
    assert errors and "damage_by_level must start at 1" in errors[0]


def test_validate_file_spell_list(tmp_path):  # 3a Task 3 (plan audit)
    f = _write(tmp_path / "spell_lists.yaml", """
- id: arcane
  name: Arcane
  caster_type: arcane
  source: dpb
- id: holy
  name: Holy
  caster_type: divine
  source: dpb
""")
    assert validate_file(f, "spell-list") == []
    bad = _write(tmp_path / "bad_lists.yaml", "- id: x\n  name: X\n  caster_type: psychic\n")
    assert validate_file(bad, "spell-list")
