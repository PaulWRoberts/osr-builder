"""Validate candidate import YAML against the real Pydantic models.

Run modes:
    python tools/validate_import.py                  # all incomplete manifest units
    python tools/validate_import.py --unit class/fighter
    python tools/validate_import.py --type spell
    python tools/validate_import.py --game dolmenwood

A unit belongs to one game (the row's ``game``, default ``ose``). OSE units are
``<type>/<id>``; any other game's are ``<game>/<type>/<id>``. Its yaml must live
under ``data/<game>/``.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml
from pydantic import TypeAdapter, ValidationError

from aose.paths import DATA_ROOT, game_dir
from aose.models import CharClass, Cult, Item, Race, Spell, SpellList
from aose.models.kit import KitData
from aose.models.choice import ChoiceTable
from aose.models.monster import Monster
from aose.models.research import CUSTOM_SPELL_PREFIX

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = game_dir("ose")
MANIFEST_PATH = ROOT / "import" / "manifest.yaml"

# Per-type Pydantic target. race-as-class and magic-item reuse class/item.
_MODEL = {"race": Race, "class": CharClass, "spell": Spell, "spell-list": SpellList, "cult": Cult, "kit": KitData}
# Shared option tables: one table a file, data/<game>/choice_tables/<id>.yaml.
_MODEL["choice-table"] = ChoiceTable
# Monster stat blocks: one a file, data/<game>/monsters/<id>.yaml.
_MODEL["monster"] = Monster
_ITEM_ADAPTER = TypeAdapter(Item)
_TYPE_ALIASES = {"race-as-class": "class", "magic-item": "item"}


def _canonical_type(type_: str) -> str:
    return _TYPE_ALIASES.get(type_, type_)


def unit_game(unit: dict) -> str:
    """The game a manifest row belongs to; rows without a ``game`` are OSE."""
    return unit.get("game") or "ose"


def _is_pack(path: Path) -> bool:
    """A data pack is a folder holding ``game.yaml`` (the test ``Games.load`` uses)."""
    return path.is_dir() and (path / "game.yaml").is_file()


def pack_dirs(root: Path = DATA_ROOT) -> list[Path]:
    """Data packs under ``root``: subfolders holding ``game.yaml``, sorted.

    The same test ``Games.load`` uses to tell a pack from a stray folder.
    """
    if not root.is_dir():
        return []
    return sorted(
        (p for p in root.iterdir() if _is_pack(p)),
        key=lambda p: p.name,
    )


def _read_objects(path: Path) -> list[dict]:
    """A YAML file may hold one mapping or a list of mappings."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if raw is None:
        return []
    return list(raw) if isinstance(raw, list) else [raw]


def validate_file(path: Path, type_: str) -> list[str]:
    """Return a list of human-readable validation errors ([] = valid)."""
    canon = _canonical_type(type_)
    errors: list[str] = []
    for i, obj in enumerate(_read_objects(path)):
        where = f"{path.name}[{i}]"
        # custom_ ids belong to players' own spells (CharacterSpec.custom_spells).
        if (canon == "spell" and isinstance(obj, dict)
                and str(obj.get("id", "")).startswith(CUSTOM_SPELL_PREFIX)):
            errors.append(f"{where}: id: spell ids may not start with {CUSTOM_SPELL_PREFIX}")
        try:
            if canon == "item":
                _ITEM_ADAPTER.validate_python(obj)
            else:
                _MODEL[canon].model_validate(obj)
        except ValidationError as exc:
            for err in exc.errors():
                loc = ".".join(str(p) for p in err["loc"])
                errors.append(f"{where}: {loc}: {err['msg']}")
    return errors


def duplicate_ids_in_dir(directory: Path) -> dict[str, list[Path]]:
    """Map any id that appears in more than one *.yaml to the files holding it.

    The loader keys everything by id; a collision silently overwrites, so this
    is the safeguard now that multiple books share data/<game>/equipment and data/<game>/spells.
    """
    seen: dict[str, list[Path]] = {}
    if not directory.exists():
        return {}
    for path in sorted(directory.glob("*.yaml")):
        for obj in _read_objects(path):
            obj_id = obj.get("id") if isinstance(obj, dict) else None
            if obj_id is None:
                continue
            seen.setdefault(obj_id, [])
            if path not in seen[obj_id]:
                seen[obj_id].append(path)
    return {k: v for k, v in seen.items() if len(v) > 1}


def load_game_data(data_dir: Path = DATA_DIR) -> list[str]:
    """Run the full GameData.load to catch cross-reference problems."""
    from aose.data.loader import GameData

    try:
        GameData.load(data_dir)
    except Exception as exc:  # ValidationError, KeyError, etc.
        return [f"GameData.load failed: {exc}"]
    return []


def all_duplicate_ids(data_dir: Path = DATA_DIR) -> list[str]:
    """Cross-file uniqueness across every loaded directory."""
    errors: list[str] = []
    for sub in ("races", "classes", "spells", "equipment", "choice_tables", "monsters"):
        for obj_id, paths in duplicate_ids_in_dir(data_dir / sub).items():
            names = ", ".join(p.name for p in paths)
            errors.append(f"duplicate id '{obj_id}' in {sub}/: {names}")
    return errors


def _known_spell_list_ids(data_dir: Path) -> set[str]:
    path = data_dir / "spell_lists.yaml"
    if not path.exists():
        return set()
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    ids: set[str] = set()
    for obj in raw if isinstance(raw, list) else []:
        try:
            ids.add(SpellList.model_validate(obj).id)
        except ValidationError:
            continue
    return ids


def unresolved_spell_list_refs(data_dir: Path = DATA_DIR) -> list[str]:
    """Every spell_lists id used by a class or spell must resolve to a defined
    SpellList in spell_lists.yaml."""
    known = _known_spell_list_ids(data_dir)
    errors: list[str] = []
    for sub in ("classes", "spells"):
        directory = data_dir / sub
        if not directory.exists():
            continue
        for path in sorted(directory.glob("*.yaml")):
            for obj in _read_objects(path):
                if not isinstance(obj, dict):
                    continue
                for ref in obj.get("spell_lists", []) or []:
                    if ref not in known:
                        errors.append(
                            f"{sub}/{path.name}: unknown spell list {ref!r}"
                        )
    return errors


def load_manifest(path: Path = MANIFEST_PATH) -> list[dict]:
    if not path.exists():
        return []
    return yaml.safe_load(path.read_text(encoding="utf-8")) or []


def _save_manifest(manifest: list[dict], path: Path = MANIFEST_PATH) -> None:
    path.write_text(
        yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def iter_units(
    manifest: list[dict],
    *,
    unit: str | None = None,
    type_: str | None = None,
    only_incomplete: bool = False,
    game: str | None = None,
):
    for u in manifest:
        if game is not None and unit_game(u) != game:
            continue
        if unit is not None and u.get("unit") != unit:
            continue
        if type_ is not None and u.get("type") != type_:
            continue
        if only_incomplete and u.get("validated") is True:
            continue
        yield u


def mark_validated(path: Path, unit: str, value: bool = True) -> None:
    manifest = load_manifest(path)
    changed = False
    for u in manifest:
        if u.get("unit") == unit and u.get("validated") is not value:
            u["validated"] = value
            changed = True
    # A no-op must not re-dump: safe_dump re-wraps every hand-wrapped note.
    if changed:
        _save_manifest(manifest, path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate import YAML.")
    parser.add_argument("--unit", help="validate a single manifest unit by name")
    parser.add_argument("--type", dest="type_", help="validate all units of a type")
    parser.add_argument("--game", help="only units of this game (and its pack's repo checks)")
    args = parser.parse_args(argv)

    manifest = load_manifest(MANIFEST_PATH)
    only_incomplete = args.unit is None and args.type_ is None
    units = list(iter_units(
        manifest, unit=args.unit, type_=args.type_, only_incomplete=only_incomplete,
        game=args.game,
    ))

    failed = False
    for u in units:
        name = str(u.get("unit") or "<unnamed>")
        game = unit_game(u)
        segments = name.split("/")
        if len(segments) not in (2, 3) or not all(segments):
            print(f"FAIL {name}: unit must be <type>/<id> or <game>/<type>/<id>")
            failed = True
            continue
        if game != "ose" and len(segments) != 3:
            print(f"FAIL {name}: unit must start with '{game}/'")
            failed = True
            continue
        if len(segments) == 3 and (game == "ose" or segments[0] != game):
            print(f"FAIL {name}: unit prefix '{segments[0]}' does not match game '{game}'")
            failed = True
            continue
        yaml_rel = u.get("yaml")
        if not yaml_rel:
            print(f"SKIP {name}: no yaml path yet")
            continue
        path = ROOT / yaml_rel if not Path(yaml_rel).is_absolute() else Path(yaml_rel)
        if not path.resolve().is_relative_to((DATA_ROOT / game).resolve()):
            print(f"FAIL {name}: yaml must live under data/{game}/")
            failed = True
            continue
        if not _is_pack(DATA_ROOT / game):
            print(f"FAIL {name}: no data pack for game '{game}'")
            failed = True
            continue
        if not path.exists():
            print(f"FAIL {name}: missing file {yaml_rel}")
            failed = True
            continue
        errors = validate_file(path, u.get("type", ""))
        if errors:
            failed = True
            print(f"FAIL {name}:")
            for e in errors:
                print(f"    {e}")
        else:
            mark_validated(MANIFEST_PATH, name)
            print(f"OK   {name}")

    # Repo-wide checks run once per pack (just the named one with --game).
    if args.game is not None:
        packs = [p for p in pack_dirs(DATA_ROOT) if p.name == args.game]
        if not packs:
            print(f"FAIL repo[{args.game}]: no data pack for game '{args.game}'")
            failed = True
    else:
        packs = pack_dirs(DATA_ROOT)
    for pack in packs:
        checks = (load_game_data(pack) + all_duplicate_ids(pack)
                  + unresolved_spell_list_refs(pack))
        for e in checks:
            failed = True
            print(f"FAIL repo[{pack.name}]: {e}")

    print("FAILED" if failed else "ALL OK")
    return 1 if failed else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
