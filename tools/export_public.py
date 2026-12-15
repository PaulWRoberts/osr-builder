"""Write a copy of the app that is safe to publish: the code and the public
view of every public pack, with no book text and no private sources.

    python tools/export_public.py OUT_DIR [--force]

What goes in:

- Every file git tracks, apart from the ones :data:`EXCLUDE` names: every pack
  under ``data/`` (book text), the rulebook import pipeline (``import/``,
  ``.claude/``), CI and deployment (``.github/``: the copy has its own CI),
  the golden sheet snapshots (whole sheets of book text) and the deployment's
  private state. The rest of the test suite goes in: a test file that quotes
  the books is left out like a document, and the copy's
  ``tests/private_only.txt`` skips the tests that need a private pack.
- ``tools/public/``, copied to the root of the export rather than under
  ``tools/``: files only the public repository has, or has its own version
  of. Its CI workflow (``tools/public/.github/workflows/ci.yml``), the list
  of tests it skips (``tools/public/tests/private_only.txt``), and its
  ``README.md`` and ``LICENSE``: the public product's own title, legal notices
  and a licence that keeps every game name and term out of the MIT licence,
  as the OSE Third-Party License asks. Keeping them here means every export,
  and so every sync, carries them. The design notes (``docs/superpowers/``)
  stay private: they name the books' content throughout.
- ``data/<pack>/`` for each public pack (one with a ``public.yaml``), written
  by the sanitizer (``aose.data.public.sanitize_pack``): names, numbers and
  page references, prose replaced with a pointer to the book.

Then every text file of the copy is checked for book text, with the leak
check's runs (``aose.data.leaks``: six words in a row from a book's closed
text). A file fails when it quotes :data:`LONG_QUOTE` or more words in a row:
a short rules phrase in a comment ("cannot use longbows or two-handed
swords") is not a quotation. Each string of a written pack is checked on its
own, and any run fails it. A document that fails (a design note quoting a
rule, say) is left out and listed. Code that fails stops the export, since
leaving it out would break the app: fix the code and run again.

Names and page references (a class called Beast Master, "DPB p135" in a
comment, the Dolmenwood game id) are not book text and stay: the app's code
supports every game even though only the public packs' data ships.

The script never pushes anywhere. Check the report, then commit the folder to
the public repository yourself.
"""
from __future__ import annotations

import argparse
import fnmatch
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from aose.data.leaks import RUN, LeakCheck, _strings, words  # noqa: E402
from aose.data.public import is_public_pack, sanitize_pack  # noqa: E402

# Tracked paths never copied (glob patterns, matched against the repo path).
EXCLUDE = (
    "data/*",
    "import/*",
    ".claude/*",
    ".github/*",
    "tests/golden/*_sheets*.json",
    "docs/superpowers/*",
    "deploy/data/*",
    "*.pdf",
    "whitelist.txt",
    ".env",
    "tools/public/*",
)
# Files only the public repository has, copied to the export's root.
OVERLAY = "tools/public/"
# Text files the leak check reads; anything else is copied as is.
TEXT = {".py", ".js", ".mjs", ".svelte", ".ts", ".css", ".html", ".json", ".yaml", ".yml",
        ".md", ".txt", ".toml", ".cfg", ".ini", ".svg", ".sh", ".ps1", ""}
# The longest run of book words a copied file may hold.
LONG_QUOTE = 12
# Files a failed check may leave out (prose), rather than stopping the export.
DROPPABLE = ("docs/*", "*.md", "examples/*", "tests/*")


def tracked_files(root: Path) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True,
                         capture_output=True).stdout.decode("utf-8")
    return [p for p in out.split("\0") if p]


def excluded(rel: str) -> bool:
    return any(fnmatch.fnmatch(rel, pattern) for pattern in EXCLUDE)


def quotes(check: LeakCheck, text: str, longest: int = LONG_QUOTE) -> list[str]:
    """Stretches of ``text`` that repeat ``longest`` or more words of book text
    in a row, each as its first few words."""
    ws = words(text)
    found, start, end = [], None, -1
    for i in range(len(ws) - RUN + 1):
        if tuple(ws[i:i + RUN]) in check.runs:
            if start is None or i > end:
                if start is not None and end - start >= longest:
                    found.append(" ".join(ws[start:start + 4]))
                start = i
            end = i + RUN
    if start is not None and end - start >= longest:
        found.append(" ".join(ws[start:start + 4]))
    return found


def export(out_dir: Path, *, root: Path = ROOT) -> dict:
    data_root = root / "data"
    check = LeakCheck.from_packs(data_root)
    copied, dropped, failed = [], [], []
    for rel in tracked_files(root):
        if excluded(rel):
            continue
        source = root / rel
        if not source.is_file():
            continue
        if source.suffix.lower() in TEXT:
            try:
                findings = quotes(check, source.read_text(encoding="utf-8"))
            except UnicodeDecodeError:
                findings = []
            if findings:
                (dropped if any(fnmatch.fnmatch(rel, p) for p in DROPPABLE) else failed).append(
                    (rel, findings[:3]))
                continue
        target = out_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        copied.append(rel)
    for rel in tracked_files(root):
        if rel.startswith(OVERLAY) and (root / rel).is_file():
            target = out_dir / rel[len(OVERLAY):]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / rel, target)
            copied.append(target.relative_to(out_dir).as_posix())
    packs = []
    for pack in sorted(p for p in data_root.iterdir() if (p / "game.yaml").is_file()):
        if not is_public_pack(pack):
            continue
        report = sanitize_pack(pack, out_dir / "data" / pack.name)
        packs.append((pack.name, len(report.removed_ids)))
        for path in sorted((out_dir / "data" / pack.name).rglob("*.yaml")):
            rel = path.relative_to(out_dir).as_posix()
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
            findings = sorted({hit for _key, text in _strings(raw) for hit in quotes(check, text, RUN)})
            if findings:
                failed.append((rel, findings[:3]))
    return {"copied": copied, "dropped": dropped, "failed": failed, "packs": packs}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--force", action="store_true",
                        help="replace OUT_DIR if it exists (its .git folder is kept)")
    args = parser.parse_args(argv)
    out_dir = args.out_dir.resolve()
    if out_dir == ROOT or ROOT in out_dir.parents:
        parser.error("OUT_DIR must be outside this repository")
    if out_dir.exists() and any(p.name != ".git" for p in out_dir.iterdir()):
        if not args.force:
            parser.error(f"{out_dir} is not empty (use --force to replace it)")
        for child in out_dir.iterdir():
            if child.name != ".git":
                shutil.rmtree(child) if child.is_dir() else child.unlink()
    out_dir.mkdir(parents=True, exist_ok=True)
    result = export(out_dir)
    print(f"copied {len(result['copied'])} files")
    for name, removed in result["packs"]:
        print(f"public pack {name}: written ({removed} private entries removed)")
    for rel, why in result["dropped"]:
        print(f"left out {rel} (quotes the books: {'; '.join(why)}...)")
    for rel, why in result["failed"]:
        print(f"LEAK in {rel}: {'; '.join(why)}...")
    if result["failed"]:
        print("Export stopped: the files above would publish book text. Fix them and run again.")
        return 1
    print(f"Done: {out_dir}. Review it, then commit it to the public repository.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
