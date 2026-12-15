"""The safe-code export (tools/export_public.py): a copy of the app with the
public packs' safe view and no book text."""
from __future__ import annotations

import functools

from aose.data.leaks import LeakCheck
from aose.paths import DATA_ROOT
from tests.test_public_tier import BOOK_TEXT
from tools.export_public import excluded, export, quotes


@functools.cache
def _check() -> LeakCheck:
    return LeakCheck.from_packs(DATA_ROOT)


def test_a_long_quotation_fails_but_a_short_rules_phrase_does_not():
    quote = ("Dwarves are stout, bearded demihumans, about 4 feet tall and weighing "
             "about 150 pounds. Dwarves typically live for 300 to 400 years.")
    check = _check()
    long_runs = [r for r in check.runs if len(r) == 6]
    sample = " ".join(next(iter(long_runs)))
    assert quotes(check, sample) == []                    # six words is a phrase
    assert quotes(check, "nothing from any book here at all, just code comments") == []
    book = BOOK_TEXT + " in stone. " + quote
    assert quotes(check, book, 6)                          # any run, for pack strings


def test_private_folders_are_never_copied():
    for rel in ("data/dolmenwood/game.yaml", "data/ose/classes/fighter.yaml",
                "docs/superpowers/specs/2026-12-08-deities-and-cults-design.md",
                "import/cribs/spell.md", "tests/golden/ose_sheets.json",
                ".claude/skills/import-content/SKILL.md", ".github/workflows/ci.yml"):
        assert excluded(rel), rel
    for rel in ("aose/web/app.py", "frontend/src/main.js", "README.md", "pyproject.toml"):
        assert not excluded(rel), rel


def test_the_export_holds_the_app_and_the_safe_view_only(tmp_path):
    result = export(tmp_path)
    assert result["failed"] == []
    assert [name for name, _ in result["packs"]] == ["ose"]
    assert (tmp_path / "aose" / "web" / "app.py").is_file()
    assert (tmp_path / "data" / "ose" / "game.yaml").is_file()
    assert not (tmp_path / "data" / "dolmenwood").exists()
    assert not (tmp_path / "import").exists()
    # The tests go in, but not the golden sheets (whole sheets of book text);
    # the copy's own list skips the tests that need a private pack.
    assert (tmp_path / "tests" / "conftest.py").is_file()
    assert not (tmp_path / "tests" / "golden" / "ose_sheets.json").exists()
    assert (tmp_path / "tests" / "private_only.txt").is_file()
    dwarf = (tmp_path / "data" / "ose" / "races" / "dwarf.yaml").read_text(encoding="utf-8")
    assert "Detect Construction Tricks" in dwarf and BOOK_TEXT not in dwarf
    # Every Necrotic Gnome book is public: Carcass Crawler too, its text stripped.
    assert (tmp_path / "data" / "ose" / "classes" / "acolyte.yaml").is_file()
    # The public repository's own README and LICENSE: its title, the licence's
    # notices, and no game name or term under the MIT licence.
    readme = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert readme.startswith("# Dungeon Crawl Character Builder") and "Requires Old-School Essentials" in readme
    assert "osr-builder/actions/workflows/ci.yml/badge.svg" in readme
    assert "aose_character_builder" not in readme and "builder.dungeoncrawl.quest" in readme
    license_text = (tmp_path / "LICENSE").read_text(encoding="utf-8")
    assert "any Old-School Essentials material, in any file" in license_text
    assert "used with permission of Necrotic Gnome, under license" in " ".join(license_text.split())
    assert not (tmp_path / "docs" / "superpowers").exists() and not (tmp_path / "tools" / "public").exists()


def test_tools_public_lands_at_the_root_of_the_copy(tmp_path):
    result = export(tmp_path)
    assert (tmp_path / ".github" / "workflows" / "ci.yml").is_file()   # osr-builder's CI
    assert not (tmp_path / "tools" / "public").exists()
    assert ".github/workflows/ci.yml" in result["copied"]
    assert not (tmp_path / ".github" / "workflows" / "deploy.yml").exists()
    assert not (tmp_path / ".github" / "workflows" / "sync-public.yml").exists()
