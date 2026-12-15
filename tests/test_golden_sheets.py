"""The Phase 0 gate: every OSE sheet is byte-for-byte what it was before the
game seam. Regenerate deliberately with AOSE_UPDATE_GOLDEN=1 (both files).

``ose_sheets.json`` covers every class; ``ose_sheets_magic.json`` covers magic
items. Both come from the pre-refactor code: re-baselined on main at ee419c2
(the Task 1 commit rebased; originally 3817625)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from aose.data.loader import GameData
from aose.models import Armor
from aose.sheet.view import build_sheet
from tests.golden_specs import (
    DATA_DIR, MAGIC_CATEGORIES, golden_magic_specs, golden_specs)

GOLDEN = Path(__file__).parent / "golden" / "ose_sheets.json"
GOLDEN_MAGIC = Path(__file__).parent / "golden" / "ose_sheets_magic.json"


def _sheet(spec, data) -> dict:
    return build_sheet(spec, data).model_dump(mode="json")


def first_difference(actual, expected, path: str = "") -> tuple[str, object, object] | None:
    """The first path at which two JSON-shaped values differ, with both values."""
    if isinstance(actual, dict) and isinstance(expected, dict):
        for key in sorted(set(actual) | set(expected)):
            sub = f"{path}.{key}" if path else str(key)
            if key not in actual:
                return sub, "<missing>", expected[key]
            if key not in expected:
                return sub, actual[key], "<missing>"
            found = first_difference(actual[key], expected[key], sub)
            if found:
                return found
        return None
    if isinstance(actual, list) and isinstance(expected, list):
        for i, (a, e) in enumerate(zip(actual, expected)):
            found = first_difference(a, e, f"{path}[{i}]")
            if found:
                return found
        if len(actual) != len(expected):
            return f"{path}.length", len(actual), len(expected)
        return None
    if actual != expected or type(actual) is not type(expected):
        return path, actual, expected
    return None


# Character-independent blocks: the same on every sheet of a game (the
# stronghold and specialist catalogues). The golden pins each once, under
# CATALOGUES, and strips it from the per-sheet entries.
CATALOGUE_PATHS = (("strongholds", "catalog"), ("specialists", "types"),
                   ("specialists", "animal_names"), ("specialists", "race_names"),
                   ("effects", "catalog"), ("effects", "targets"))
CATALOGUES = "__catalogues__"


def split_catalogues(sheets: dict) -> tuple[dict, dict]:
    """``(per_sheet, catalogues)``: each catalogue block pulled out of every
    sheet, asserting it is the same on all of them (so a per-character
    difference in one still fails)."""
    per_sheet = json.loads(json.dumps(sheets))
    catalogues: dict = {}
    for parent, child in CATALOGUE_PATHS:
        name = f"{parent}.{child}"
        seen: dict[str, object] = {}
        for key, sheet in per_sheet.items():
            block = sheet.get(parent)
            if not isinstance(block, dict) or child not in block:
                continue
            seen[key] = block.pop(child)
        if not seen:
            continue
        first_key, first = next(iter(seen.items()))
        for key, value in seen.items():
            found = first_difference(value, first)
            assert found is None, (
                f"{name} differs between {key} and {first_key} at {found[0]}: "
                "a character-independent block must be the same on every sheet")
        catalogues[name] = first
    return per_sheet, catalogues


def _check(actual: dict, golden: Path) -> None:
    expected = json.loads(golden.read_text(encoding="utf-8"))
    expected_catalogues = expected.pop(CATALOGUES, {})
    actual, catalogues = split_catalogues(actual)
    assert sorted(catalogues) == sorted(expected_catalogues)
    for name in expected_catalogues:
        found = first_difference(catalogues[name], expected_catalogues[name])
        assert found is None, (
            f"{CATALOGUES}.{name}: first difference at {found[0]}: "
            f"now {found[1]!r}, golden {found[2]!r}")
    assert sorted(actual) == sorted(expected)
    for key in expected:
        found = first_difference(actual[key], expected[key])
        assert found is None, (
            f"{key}: first difference at {found[0]}: now {found[1]!r}, golden {found[2]!r}")


def _rewrite(actual: dict, golden: Path) -> None:
    per_sheet, catalogues = split_catalogues(actual)
    if catalogues:
        per_sheet[CATALOGUES] = catalogues
    golden.write_text(json.dumps(per_sheet, indent=1, sort_keys=True), encoding="utf-8")


def test_golden_ose_sheets_unchanged():
    data = GameData.load(DATA_DIR)
    actual = {k: _sheet(s, data) for k, s in golden_specs(data).items()}
    if os.environ.get("AOSE_UPDATE_GOLDEN") == "1":
        _rewrite(actual, GOLDEN)
        pytest.skip("golden sheets rewritten")
    _check(actual, GOLDEN)


def test_golden_magic_sheets_unchanged():
    data = GameData.load(DATA_DIR)
    actual = {k: _sheet(s, data) for k, s in golden_magic_specs(data).items()}
    if os.environ.get("AOSE_UPDATE_GOLDEN") == "1":
        _rewrite(actual, GOLDEN_MAGIC)
        pytest.skip("golden magic sheets rewritten")
    _check(actual, GOLDEN_MAGIC)


def test_golden_specs_are_deterministic():
    data = GameData.load(DATA_DIR)
    for make in (golden_specs, golden_magic_specs):
        a = {k: s.model_dump(mode="json") for k, s in make(data).items()}
        b = {k: s.model_dump(mode="json") for k, s in make(data).items()}
        assert a == b


def test_first_difference_names_the_path():
    assert first_difference({"a": [{"b": 1}]}, {"a": [{"b": 1}]}) is None
    assert first_difference({"a": [{"b": 1}]}, {"a": [{"b": 2}]}) == ("a[0].b", 1, 2)
    assert first_difference({"a": [1]}, {"a": [1, 2]}) == ("a.length", 1, 2)
    assert first_difference({"a": 1}, {}) == ("a", 1, "<missing>")
    assert first_difference({}, {"a": 1}) == ("a", "<missing>", 1)
    assert first_difference({"a": 1}, {"a": True}) == ("a", 1, True)
    assert first_difference({"a": 1}, {"a": 1.0}) == ("a", 1, 1.0)


def test_split_catalogues_pins_a_shared_block_and_refuses_a_differing_one():
    sheets = {"a": {"strongholds": {"catalog": [1], "grant": "x"}},
              "b": {"strongholds": {"catalog": [1], "grant": "y"}},
              "c": {"strongholds": None}}
    per_sheet, catalogues = split_catalogues(sheets)
    assert catalogues == {"strongholds.catalog": [1]}
    assert per_sheet["a"] == {"strongholds": {"grant": "x"}}
    assert sheets["a"]["strongholds"]["catalog"] == [1]          # input untouched
    sheets["b"]["strongholds"]["catalog"] = [2]
    with pytest.raises(AssertionError, match="strongholds.catalog differs"):
        split_catalogues(sheets)


def test_golden_magic_specs_are_substantive():
    """A data change must not quietly hollow out the magic gate."""
    data = GameData.load(DATA_DIR)
    specs = golden_magic_specs(data)
    assert sorted(specs) == sorted(f"magic-{c}" for c in
                                   ("fighter", "magic_user", "cleric", "thief", "dwarf"))
    for key, spec in specs.items():
        cats = [data.items[m.catalog_id].category for m in spec.magic_items if m.identified]
        assert sorted(cats) == sorted(MAGIC_CATEGORIES), key
        assert sum(not m.identified for m in spec.magic_items) == 1, key
        enchanted = [i for i in spec.items if i.enchantment_id]
        assert any(not isinstance(data.items[i.catalog_id], Armor) for i in enchanted), key
        if key != "magic-magic_user":
            assert any(isinstance(data.items[i.catalog_id], Armor) for i in enchanted), key
    for key in ("magic-magic_user", "magic-cleric"):
        assert specs[key].spell_sources, key
