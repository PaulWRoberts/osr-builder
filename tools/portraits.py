"""Build a game pack's portrait library from source PNGs.

    python tools/portraits.py --game ose

Reads ``import/portraits/<game>/*.png`` (gitignored; any size, ideally 2:3)
and writes into ``data/<game>/portraits/``:

- ``<id>.webp`` (600×900, for the sheet) and ``<id>.thumb.webp`` (200×300,
  for the picker), centre-cropped to 2:3, the white paper made transparent
  (``white_to_alpha``) so the picture sits on the sheet's parchment;
- ``portraits.yaml``: entries already there keep their order and fields; a
  new id is appended with the races its filename names.

A filename is ``<race>[-male|-female][-<more>]``: ``half-elf-female`` is for
``half_elf``; ``dwarf-female-bearded`` gets the label "Female, bearded"; a
race stem also covers race ids that extend it (``tiefling`` covers
``tiefling`` and ``tiefling_demonic_grimoire``). A portrait whose races all
come from one non-core source gets that ``source:``, so the public view drops
it. Reorder or relabel entries by editing ``portraits.yaml``; the default
portrait for a race is its first entry. Needs Pillow (a dev dependency).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SHEET_SIZE = (600, 900)
THUMB_SIZE = (200, 300)
GENDERS = ("male", "female")
# Paper this close to white is no ink at all (an off-white wash would box the picture).
ALPHA_FLOOR = 10


def split_name(name: str) -> tuple[str, str | None]:
    """``(race stem, label)`` from a file stem: the stem runs up to a gender
    word; the label is the rest, humanised (``None`` when nothing is left)."""
    parts = name.lower().split("-")
    for i, part in enumerate(parts):
        if part in GENDERS:
            rest = parts[i:]
            label = rest[0].capitalize() + (", " + " ".join(rest[1:]) if rest[1:] else "")
            return "-".join(parts[:i]), label
    return name.lower(), None


def _order(png: Path) -> tuple:
    """New entries go race by race: male, then female, then variants."""
    stem, label = split_name(png.stem)
    words = (label or "").lower().replace(",", "").split()
    rank = GENDERS.index(words[0]) if words and words[0] in GENDERS else -1
    return stem, rank, len(words), label or ""


def races_for_stem(stem: str, race_ids) -> list[str]:
    """The race ids a filename stem names: the stem itself (``-`` read as
    ``_``) and any race id extending it with ``_``."""
    key = stem.replace("-", "_")
    return sorted(r for r in race_ids if r == key or r.startswith(key + "_"))


def _race_sources(pack: Path) -> dict[str, str]:
    sources: dict[str, str] = {}
    for path in sorted((pack / "races").glob("*.yaml")):
        for doc in yaml.safe_load_all(path.read_text(encoding="utf-8")):
            for entry in doc if isinstance(doc, list) else [doc]:
                if isinstance(entry, dict) and "id" in entry:
                    sources[entry["id"]] = entry.get("source", "")
    return sources


def _core_source(pack: Path) -> str:
    profile = yaml.safe_load((pack / "game.yaml").read_text(encoding="utf-8")) or {}
    return profile.get("core_source", "")


def white_to_alpha(img):
    """The paper taken out of a picture drawn on white: each pixel becomes the
    ink that, laid over white, gives it back (colour-to-alpha). Over the
    sheet's parchment it then reads as ink on that parchment, as a multiply
    blend would, without one (the sheet's CSS uses no blend modes)."""
    from PIL import Image, ImageChops, ImageMath

    rgb = img.convert("RGB")
    inverted = [ImageChops.invert(band) for band in rgb.split()]
    alpha = ImageChops.lighter(inverted[0], ImageChops.lighter(inverted[1], inverted[2]))
    alpha = alpha.point(lambda v: 0 if v < ALPHA_FLOOR else v)
    bands = [ImageMath.lambda_eval(lambda a: 255 - a["ink"] * 255 / a["alpha"],
                                   ink=band, alpha=alpha).convert("L") for band in inverted]
    return Image.merge("RGBA", (*bands, alpha))


def _write_images(source: Path, out_dir: Path, portrait_id: str) -> None:
    from PIL import Image, ImageOps

    with Image.open(source) as img:
        sheet = ImageOps.fit(img.convert("RGB"), SHEET_SIZE, method=Image.Resampling.LANCZOS,
                             centering=(0.5, 0.5))
    thumb = sheet.resize(THUMB_SIZE, Image.Resampling.LANCZOS)
    # method 4: an alpha plane makes method 6 a hundred times slower for ~3% less
    white_to_alpha(sheet).save(out_dir / f"{portrait_id}.webp", "WEBP",
                               quality=80, alpha_quality=60, method=4)
    white_to_alpha(thumb).save(out_dir / f"{portrait_id}.thumb.webp", "WEBP",
                               quality=78, alpha_quality=60, method=4)


def build(game: str, source_dir: Path | None = None, pack: Path | None = None) -> list[str]:
    """Build the library; returns the ids appended to the manifest."""
    pack = pack or ROOT / "data" / game
    source_dir = source_dir or ROOT / "import" / "portraits" / game
    if not (pack / "game.yaml").is_file():
        raise SystemExit(f"no game pack at {pack}")
    pngs = sorted(source_dir.glob("*.png"), key=_order)
    if not pngs:
        raise SystemExit(f"no PNGs in {source_dir}")
    race_sources = _race_sources(pack)
    core = _core_source(pack)
    out_dir = pack / "portraits"
    out_dir.mkdir(exist_ok=True)
    manifest_path = out_dir / "portraits.yaml"
    manifest = (yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or []
                if manifest_path.is_file() else [])
    known = {entry["id"] for entry in manifest}
    added: list[str] = []
    for png in pngs:
        portrait_id = re.sub(r"[^a-z0-9]+", "-", png.stem.lower()).strip("-")
        stem, label = split_name(portrait_id)
        races = races_for_stem(stem, race_sources)
        if not races:
            raise SystemExit(f"{png.name}: no race of {game} is called {stem!r}")
        _write_images(png, out_dir, portrait_id)
        if portrait_id in known:
            continue
        entry: dict = {"id": portrait_id, "races": races}
        if label:
            entry["label"] = label
        sources = {race_sources[r] for r in races}
        if len(sources) == 1 and (only := sources.pop()) and only != core:
            entry["source"] = only
        manifest.append(entry)
        known.add(portrait_id)
        added.append(portrait_id)
    header = ("# The portrait library: built by tools/portraits.py from import/portraits/.\n"
              "# Order matters: a race's default portrait is its first entry here.\n")
    manifest_path.write_text(header + yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True),
                             encoding="utf-8")
    return added


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--game", required=True, help="game pack id, e.g. ose")
    args = parser.parse_args(argv)
    added = build(args.game)
    print(f"{args.game}: {len(added)} new portrait(s)" + (": " + ", ".join(added) if added else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
