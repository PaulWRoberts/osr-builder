import re
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Mapping, TypeVar

import yaml
from pydantic import BaseModel, TypeAdapter, ValidationError

from aose.models import (
    CharClass,
    Enchantment,
    Item,
    LanguageData,
    Race,
    Ammunition,
    RuleSet,
    SecondarySkillEntry,
    Source,
    Spell,
    SpellList,
    WeaponQuality,
)
from aose.models.effect import Condition
from aose.models.portrait import Portrait
from aose.models.cult import Cult
from aose.models.choice import ChoiceTable
from aose.models.game import GameProfile, SlotRules
from aose.models.kit import KitData, KitSpec, is_dice
from aose.models.item import WEIGHT_CLASS, Animal
from aose.models.bestiary import BestiaryMonster
from aose.models.tables import RollTable, TreasureRules, WanderingChance, coverage_problem
from aose.models.companion import CompanionGrant
from aose.models.monster import Monster
from aose.models.hiring import HiringTables
from aose.models.skill import SkillRules
from aose.models.material import Material
from aose.models.optional_rules import (
    SUPPLEMENT_RULES, RuleCatalogue, supplement_bool_nodes_of, validate_catalogue,
)
from aose.models.research import CUSTOM_SPELL_PREFIX
from aose.models.specialist import Specialist
from aose.models.stronghold import StrongholdRules

T = TypeVar("T", bound=BaseModel)

# libyaml's C parser is ~9x faster than PyYAML's pure-Python one and yields the
# same objects; fall back when PyYAML was built without it.
_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def _safe_load(stream):
    return yaml.load(stream, Loader=_Loader)  # noqa: S506 - a SafeLoader


def _read_yaml_objects(directory: Path, exclude_names: set[str] | None = None) -> list[dict]:
    """Read every *.yaml in a directory, yielding each top-level object.
    A file may contain a single mapping or a list of mappings.
    Filenames in ``exclude_names`` are skipped."""
    objs: list[dict] = []
    if not directory.exists():
        return objs
    exclude = exclude_names or set()
    for path in sorted(directory.glob("*.yaml")):
        if path.name in exclude:
            continue
        with path.open("r", encoding="utf-8") as f:
            raw = _safe_load(f)
        if raw is None:
            continue
        if isinstance(raw, list):
            objs.extend(raw)
        else:
            objs.append(raw)
    return objs


def _load_models(directory: Path, model: type[T]) -> dict[str, T]:
    result: dict[str, T] = {}
    for obj in _read_yaml_objects(directory):
        parsed = model.model_validate(obj)
        result[parsed.id] = parsed
    return result


def _load_items(directory: Path) -> dict[str, Item]:
    adapter = TypeAdapter(Item)
    result: dict[str, Item] = {}
    for obj in _read_yaml_objects(directory, exclude_names={"weapon_qualities.yaml"}):
        parsed = adapter.validate_python(obj)
        result[parsed.id] = parsed
    return result


def _load_secondary_skills(data_dir: Path) -> list[SecondarySkillEntry]:
    """Read ``secondary_skills.yaml`` as a weighted table of skill entries.

    Each item is a mapping ``{name, weight, [roll_twice]}``.  Returns an empty
    list if the file is absent (keeps minimal test data dirs usable).  When
    present, weights must sum to 100 and exactly one entry must be ``roll_twice``.
    """
    path = data_dir / "secondary_skills.yaml"
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f) or []
    if not isinstance(raw, list):
        raise ValueError("secondary_skills.yaml must be a YAML list of mappings")
    entries: list[SecondarySkillEntry] = []
    seen: set[str] = set()
    for obj in raw:
        if not isinstance(obj, dict):
            raise ValueError(
                "secondary_skills.yaml entries must be mappings with name/weight"
            )
        entry = SecondarySkillEntry.model_validate(obj)
        if entry.name in seen:
            continue
        seen.add(entry.name)
        entries.append(entry)
    if not entries:
        return []
    total = sum(e.weight for e in entries)
    if total != 100:
        raise ValueError(
            f"secondary_skills.yaml weights must sum to 100 (got {total})"
        )
    roll_twice_count = sum(1 for e in entries if e.roll_twice)
    if roll_twice_count != 1:
        raise ValueError(
            "secondary_skills.yaml must have exactly one roll_twice entry "
            f"(got {roll_twice_count})"
        )
    return entries


def _load_spell_lists(data_dir: Path) -> dict[str, SpellList]:
    """Read ``spell_lists.yaml`` (a list of mappings) into an id-keyed dict.

    Returns an empty dict when the file is absent so minimal test fixtures
    (a bare data dir) still load.
    """
    path = data_dir / "spell_lists.yaml"
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f) or []
    if not isinstance(raw, list):
        raise ValueError("spell_lists.yaml must be a YAML list of mappings")
    result: dict[str, SpellList] = {}
    for obj in raw:
        parsed = SpellList.model_validate(obj)
        result[parsed.id] = parsed
    return result


def _load_languages(data_dir: Path) -> LanguageData:
    """Read ``languages.yaml`` (a mapping with ``alignment`` + ``additional``).

    Returns an empty ``LanguageData`` when the file is absent so minimal test
    fixtures (a bare data dir) still load.
    """
    path = data_dir / "languages.yaml"
    if not path.exists():
        return LanguageData()
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f) or {}
    if not isinstance(raw, dict):
        raise ValueError("languages.yaml must be a YAML mapping")
    return LanguageData.model_validate(raw)


def _load_profile(data_dir: Path) -> GameProfile:
    """Read ``game.yaml``; a bare fixture folder gets the OSE defaults. A file
    must name its ``core_source``."""
    path = data_dir / "game.yaml"
    if not path.exists():
        return GameProfile()
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: game.yaml must be a YAML mapping")
    if "core_source" not in raw:
        raise ValueError(f"{path}: game.yaml must name its core_source")
    try:
        return GameProfile.model_validate(raw)
    except ValidationError as exc:
        raise ValueError(f"{path}: {exc}") from exc


def _load_sources(data_dir: Path) -> dict[str, Source]:
    """Read ``sources.yaml`` (a list of mappings) into an id-keyed dict.

    Returns an empty dict when the file is absent so minimal test fixtures
    (a bare data dir) still load.
    """
    path = data_dir / "sources.yaml"
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f) or []
    if not isinstance(raw, list):
        raise ValueError("sources.yaml must be a YAML list of mappings")
    result: dict[str, Source] = {}
    for obj in raw:
        parsed = Source.model_validate(obj)
        result[parsed.id] = parsed
    return result


def _load_table(data_dir: Path, filename: str) -> dict:
    """Read a flat mapping table (band -> values). Empty dict if absent."""
    path = data_dir / filename
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{filename} must be a YAML mapping")
    return raw


def _load_kits(data_dir: Path) -> KitData:
    """Read ``quick_equipment.yaml`` into a ``KitData``. Absent file: no kits."""
    path = data_dir / "quick_equipment.yaml"
    if not path.exists():
        return KitData()
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f) or {}
    if not isinstance(raw, dict):
        raise ValueError("quick_equipment.yaml must be a YAML mapping")
    return KitData.model_validate(raw)


def _item_kind(item) -> str:
    from aose.models import Armor, Weapon
    if isinstance(item, Armor):
        return "shield" if item.is_shield else "armour"
    if isinstance(item, Ammunition):
        return "ammunition"
    return "weapon" if isinstance(item, Weapon) else "gear"


def _check_kit_substitutions(sites, items, classes, races, errors: list[str]) -> None:
    """A race's ``kit_swaps`` name known items of one kind (armour for armour);
    no kit gives a kindred a weapon it can't use (DW p41, p49, p53: Small
    kindreds can't wield Large weapons): a grant whose weapon size the race
    bars needs a ``by_size`` substitute for the race's size, and no
    substitute may be a weapon the race bars; and no swap turns a class's
    armour or shield into one the class can't wear (Ruling A65: list an
    alternative it can)."""
    from types import SimpleNamespace

    from aose.engine.proficiency import can_use_kit_item
    from aose.models import Armor, Weapon
    from aose.models.kit import KitGrant

    for race_id, race in races.items():
        for source, targets in race.kit_swaps.items():
            a = items.get(source)
            where = f"race {race_id} kit_swaps {source!r}"
            if a is None:
                errors.append(f"{where}: item {source!r} not found")
            if not targets:
                errors.append(f"{where}: names no item")
            for target in targets:
                b = items.get(target)
                if b is None:
                    errors.append(f"{where}: item {target!r} not found")
                if a is not None and b is not None and _item_kind(a) != _item_kind(b):
                    errors.append(f"{where}: {target!r} is not {_item_kind(a)} like {source!r}")

    def resolved(grant: KitGrant, race) -> str:
        item_id = grant.by_size.get(race.size, grant.item_id) if race.size else grant.item_id
        return (race.kit_swaps.get(item_id) or [item_id])[0]

    view = SimpleNamespace(items=items)
    for race_id, race in races.items():
        if not race.kit_swaps:
            continue
        for where, grant, scope in sites:
            source = grant.by_size.get(race.size, grant.item_id) if race.size else grant.item_id
            if scope is None or scope[0] != "class" or source not in race.kit_swaps:
                continue
            cls = classes.get(scope[1])
            if cls is None or (race.allowed_classes and scope[1] not in race.allowed_classes):
                continue
            item = items.get(source)
            if not isinstance(item, Armor) or not can_use_kit_item([cls], item, view):
                continue
            targets = race.kit_swaps[source]
            if not any(can_use_kit_item([cls], items.get(t), view) for t in targets):
                errors.append(
                    f"{where}: a {race_id} {scope[1]} gets {targets[0]!r} for "
                    f"{source!r}, which the class can't wear (list an "
                    "alternative it can in kit_swaps)")

    for race_id, race in races.items():
        sizes: set[str] = set()
        ids: set[str] = set()
        for feat in race.features:
            mech = feat.mechanical or {}
            sizes |= set(mech.get("prohibited_weapon_sizes") or ())
            ids |= set(mech.get("prohibited_weapons") or ())
        if not (sizes or ids):
            continue
        for where, grant, scope in sites:
            if scope is not None and scope[0] == "heuristic":
                continue
            if scope is not None and scope[0] == "race" and scope[1] != race_id:
                continue
            if (scope is not None and scope[0] == "class" and race.allowed_classes
                    and scope[1] not in race.allowed_classes):
                continue
            item_id = resolved(grant, race)
            item = items.get(item_id)
            if not isinstance(item, Weapon):
                continue
            if getattr(item, "size", None) in sizes:
                errors.append(
                    f"{where}: gives a {race_id} the {item.size} weapon {item_id!r}, which it "
                    f"can't use (give the grant a by_size {race.size or 'substitute'})")
            elif item_id != grant.item_id and item_id in ids:
                errors.append(f"{where}: substitutes {item_id!r} for a {race_id}, which it can't use")


def _validate_kits(kit: KitData, items, classes, races) -> None:
    """Check a pack's starting kits against its items, classes and races."""
    from aose.models import Armor, Container, Weapon

    errors: list[str] = []
    # Every grant with where it sits and who can receive it: None (any
    # race), ("class", id) or ("race", id); the substitution checks use it.
    sites: list[tuple[str, Any, tuple[str, str] | None]] = []
    scope: tuple[str, str] | None = None
    heuristic_weapons = kit.heuristic.weapon_table if kit.heuristic is not None else None

    def check_grant(where: str, g, *, record: bool = True) -> None:
        if record:
            sites.append((where, g, scope))
            for size, target in g.by_size.items():
                check_grant(f"{where} by_size {size}", g.with_item(target), record=False)
        item = items.get(g.item_id)
        if item is None:
            errors.append(f"{where}: item {g.item_id!r} not found")
        elif g.armor is not None and not (isinstance(item, Armor) and not item.is_shield):
            errors.append(f"{where}: {g.armor!r} is not armour")
        elif g.shield is not None and not (isinstance(item, Armor) and item.is_shield):
            errors.append(f"{where}: {g.shield!r} is not a shield")
        elif g.ammo is not None and not isinstance(item, Ammunition):
            errors.append(f"{where}: {g.ammo!r} is not ammunition")

    def check_tables(where: str, tables) -> None:
        nonlocal scope
        outer = scope
        for name, table in tables.items():
            # The heuristic rerolls a weapon its kindred can't use, so its
            # weapon table is checked for items only, not for the bars.
            if scope is None and name == heuristic_weapons:
                scope = ("heuristic", "")
            for i, row in enumerate(table.rows, start=1):
                for g in row.grants:
                    check_grant(f"{where} table {name!r} row {i}", g)
            scope = outer

    def check_steps(where: str, spec: KitSpec, outer, *, pack: bool) -> None:
        check_tables(where, spec.tables)
        known = {**outer, **spec.tables}
        seen: set[str] = set()
        # Containers the list's items steps grant: where a step's ``into`` may land.
        granted = {g.item_id for s in spec.steps if s.step == "items" for g in s.items}
        for step in spec.steps:
            kind = step.step
            if kind in ("class", "race"):
                if not pack:
                    errors.append(f"{where}: a {{step: {kind}}} placeholder belongs in the pack's steps")
                continue
            here = f"{where} step {step.id!r}"
            if step.id in seen:
                errors.append(f"{here}: duplicate step id")
            seen.add(step.id)
            if kind == "items":
                for g in step.items:
                    check_grant(here, g)
            if kind in ("items", "gold") and step.into is not None:
                own = {g.item_id for g in step.items} if kind == "items" else granted
                into = items.get(step.into)
                if step.into not in own:
                    errors.append(f"{here}: into {step.into!r} is not a container "
                                  f"{'this step' if kind == 'items' else 'the kit'} grants")
                elif not isinstance(into, Container):
                    errors.append(f"{here}: into {step.into!r} is not a container")
                elif into.held:
                    errors.append(f"{here}: into {step.into!r} is held, not worn or carried")
            if (kind in ("roll", "choose", "note") and step.table is not None
                    and step.table not in known):
                errors.append(f"{here}: table {step.table!r} not found")
            # A roll's or note's own die overrides its table's: it must be dice
            # (KitTable and GoldStep check theirs in the model).
            if kind in ("roll", "note") and step.die is not None and not is_dice(step.die):
                errors.append(f"{here}: die {step.die!r} is not dice")

    check_steps("pack", kit, {}, pack=True)
    kinds = [s.step for s in kit.steps]
    for kind in ("class", "race"):
        if kinds.count(kind) > 1:
            errors.append(f"pack: more than one {{step: {kind}}}")
    if kit.heuristic is not None:
        h = kit.heuristic
        for label, name in (("armour_table", h.armour_table), ("weapon_table", h.weapon_table)):
            if name not in kit.tables:
                errors.append(f"heuristic: {label} {name!r} not found")
        if not isinstance(items.get(h.fallback_weapon), Weapon):
            errors.append(f"heuristic: fallback_weapon {h.fallback_weapon!r} is not a weapon")
        for weapon, ammo in h.launcher_ammo.items():
            if not isinstance(items.get(weapon), Weapon):
                errors.append(f"heuristic: launcher {weapon!r} is not a weapon")
            if not isinstance(items.get(ammo), Ammunition):
                errors.append(f"heuristic: launcher ammo {ammo!r} is not ammunition")
    for class_id, spec in kit.classes.items():
        if class_id not in classes:
            errors.append(f"classes: {class_id!r} is not a class")
        scope = ("class", class_id)
        check_steps(f"class {class_id}", spec, kit.tables, pack=False)
    for class_id, cls in classes.items():
        if cls.kit is not None:
            scope = ("class", class_id)
            check_steps(f"class {class_id}", cls.kit, kit.tables, pack=False)
    for race_id, race in races.items():
        if race.kit is not None:
            scope = ("race", race_id)
            check_steps(f"race {race_id}", race.kit, kit.tables, pack=False)
    scope = None
    _check_kit_substitutions(sites, items, classes, races, errors)
    if "class" not in kinds:
        for class_id in kit.classes:
            errors.append(f"class {class_id} has a kit but the pack's steps have no {{step: class}}")
        for class_id, cls in classes.items():
            if cls.kit is not None:
                errors.append(f"class {class_id} has a kit but the pack's steps have no {{step: class}}")
    if "race" not in kinds:
        for race_id, race in races.items():
            if race.kit is not None:
                errors.append(f"race {race_id} has a kit but the pack's steps have no {{step: race}}")
    if errors:
        raise ValueError("Starting kits (quick_equipment.yaml): " + "; ".join(errors))


def _validate_quick_equipment(catalogue: RuleCatalogue, pinned: Mapping[str, Any],
                              sources: set[str], kit: KitData) -> None:
    """A pack that offers the Quick equipment rule (its catalogue binds it, or a
    supplement tree of one of its sources holds it), or pins it on, needs kit steps."""
    trees = {s: tree for s, tree in SUPPLEMENT_RULES.items() if s in sources}
    offered = ("quick_equipment" in catalogue.bound_settings()
               or "quick_equipment" in {n["field"] for n in supplement_bool_nodes_of(trees)})
    if (offered or pinned.get("quick_equipment") is True) and not kit.steps:
        raise ValueError("quick_equipment: the pack offers Quick equipment but has no "
                         "starting kit (quick_equipment.yaml)")


def _validate_rule_blocks(catalogue: RuleCatalogue, profile: GameProfile) -> None:
    """A rule whose penalties live only in the profile needs its block when
    the catalogue offers it: disallowed gear (DPB p119)."""
    if "disallowed_gear" in catalogue.bound_settings() and profile.disallowed_gear is None:
        raise ValueError("disallowed_gear: the catalogue offers the rule but game.yaml "
                         "has no disallowed_gear block")


_MATERIAL_TIERS = ("bone", "stone", "bronze", "steel")


def _load_materials(data_dir: Path, items) -> tuple[dict[str, Material], dict[str, dict[str, Fraction]]]:
    """Read ``materials.yaml``: the dominant-material price table (exact
    fractions) and the material registry, validated against the RuleSet flags
    and the ammunition catalogue. Absent file: nothing (minimal fixtures)."""
    path = data_dir / "materials.yaml"
    if not path.exists():
        return {}, {}
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f) or {}
    if not isinstance(raw, dict):
        raise ValueError("materials.yaml must be a YAML mapping")
    table: dict[str, dict[str, Fraction]] = {}
    for row, cols in (raw.get("price_table") or {}).items():
        table[row] = {col: Fraction(str(v)) for col, v in cols.items()}
    # Only the weaker-materials rule reads the dominant-material table; a pack
    # whose materials are all steel multiples (Dolmenwood's cold iron and
    # silver, DW p119) needs none, and prices against steel alone.
    weaker = any((m.get("price") or {}).get("kind") == "dominant_table"
                 for m in raw.get("materials") or [])
    if not table and not weaker:
        table = {"steel": {"steel": Fraction(1)}}
    else:
        for row in _MATERIAL_TIERS:
            missing = [c for c in _MATERIAL_TIERS if c not in table.get(row, {})]
            if missing:
                raise ValueError(f"materials.yaml price_table[{row!r}] is missing {missing}")

    from aose.engine.item_match import admits
    ruleset_bools = {n for n, f in RuleSet.model_fields.items() if f.annotation is bool}
    ammo = {i.id: i for i in items.values() if isinstance(i, Ammunition)}
    materials: dict[str, Material] = {}
    for obj in raw.get("materials") or []:
        mat = Material.model_validate(obj)
        if mat.id in materials:
            raise ValueError(f"materials.yaml: duplicate material id {mat.id!r}")
        for rule in (mat.rule, mat.extended_by.rule if mat.extended_by else None):
            if rule is not None and rule not in ruleset_bools:
                raise ValueError(f"material {mat.id!r}: rule {rule!r} is not a RuleSet bool")
        ammo_effect = mat.effects.get("ammunition")
        # A loaded piece's damage_adjust adds to the launcher's damage (DW
        # cold iron arrows, Ruling A64); halving is a weapon's condition.
        if ammo_effect is not None and ammo_effect.halve_damage:
            raise ValueError(f"material {mat.id!r}: an ammunition effect cannot set "
                             f"halve_damage (a condition of the weapon, not its ammunition)")
        for ammo_id in mat.price.unit_prices:
            if ammo_id not in ammo:
                raise ValueError(f"material {mat.id!r}: unit_prices key {ammo_id!r} is not ammunition")
        if mat.price.kind == "steel_multiplier" and "ammunition" in mat.effects:
            tokens = [mat.applies_to]
            if mat.extended_by:
                tokens.append(mat.extended_by.applies_to)
            for ammo_id, a in ammo.items():
                fitted = any(admits(a, at) for at in tokens)
                if fitted and ammo_id not in mat.price.unit_prices:
                    raise ValueError(f"material {mat.id!r}: no unit_prices entry for {ammo_id!r}")
        materials[mat.id] = mat
    for mat in materials.values():
        ext = mat.extended_by
        if ext is not None and not any(m.rule == ext.rule and m.source == ext.source
                                       for m in materials.values()):
            raise ValueError(f"material {mat.id!r}: extension source {ext.source!r} does not "
                             f"define rule {ext.rule!r} (no material of that source has it)")
    return materials, table


def _load_hiring(data_dir: Path, races: dict, classes: dict) -> HiringTables | None:
    """Read the optional ``retainers.yaml`` hiring tables (DPB p134): each
    table's weights must sum to its die, and every id must name a race or
    class of the pack. None without the file."""
    path = data_dir / "retainers.yaml"
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f) or {}
    if not isinstance(raw, dict):
        raise ValueError("retainers.yaml must be a YAML mapping")
    try:
        tables = HiringTables.model_validate(raw)
    except ValidationError as exc:
        raise ValueError(f"retainers.yaml: {exc}") from exc
    if not 0 <= tables.dominant_chance <= tables.dominant_die:
        raise ValueError("retainers.yaml: dominant_chance must be between 0 and dominant_die")
    if sum(w.weight for w in tables.kindred) != tables.kindred_die:
        raise ValueError(f"retainers.yaml: the kindred weights must sum to {tables.kindred_die}")
    for w in tables.kindred:
        if w.race not in races:
            raise ValueError(f"retainers.yaml: kindred {w.race!r} names no race")
    for race_id, row in tables.classes_by_kindred.items():
        if race_id not in races:
            raise ValueError(f"retainers.yaml: classes_by_kindred {race_id!r} names no race")
        if sum(w.weight for w in row) != tables.class_die:
            raise ValueError(f"retainers.yaml: {race_id}'s class weights must sum to {tables.class_die}")
        for w in row:
            if w.class_id not in classes:
                raise ValueError(f"retainers.yaml: {race_id}'s class {w.class_id!r} names no class")
    return tables


def _validate_monster_stats(monsters, monster_saves: dict, monster_attack_matrix: dict) -> None:
    """A monster saves by its printed ``saves``, or by ``save_as_hd`` on the
    pack's monster table, and attacks by its printed ``attack_bonus`` or the
    pack's attack matrix (Dolmenwood prints each block's own, DPB p134)."""
    for m in monsters.values():
        if m.saves is None and (m.save_as_hd is None or not monster_saves):
            raise ValueError(f"monster {m.id!r}: no saves, and no save_as_hd with the pack's "
                             f"monster_saves.yaml to derive them from")
        if m.attack_bonus is None and not monster_attack_matrix:
            raise ValueError(f"monster {m.id!r}: no attack_bonus, and the pack has no "
                             f"monster_attack_matrix.yaml to derive it from")


def _load_bestiary(data_dir: Path, sources: dict, monster_saves: dict,
                   monster_attack_matrix: dict) -> dict[str, BestiaryMonster]:
    """The monster catalogue: each entry names a known source, and one with
    no printed THAC0 or saves (a variant's by Hit Dice) needs the pack's
    monster tables to derive them."""
    bestiary: dict[str, BestiaryMonster] = {}
    for obj in _read_yaml_objects(data_dir / "bestiary"):
        entry = BestiaryMonster.model_validate(obj)
        if entry.id in bestiary:
            raise ValueError(f"bestiary: duplicate monster id {entry.id!r}")
        if sources and entry.source not in sources:
            raise ValueError(f"bestiary {entry.id!r}: unknown source {entry.source!r}")
        if entry.saves is None and not monster_saves:
            raise ValueError(f"bestiary {entry.id!r}: no saves and no monster_saves.yaml")
        if entry.thac0 is None and not monster_attack_matrix:
            raise ValueError(f"bestiary {entry.id!r}: no THAC0 and no monster_attack_matrix.yaml")
        bestiary[entry.id] = entry
    return bestiary


def _load_roll_tables(data_dir: Path, sources: dict, bestiary: dict, items: dict
                      ) -> tuple[dict[str, RollTable], TreasureRules | None, list[WanderingChance]]:
    """The books' rollable tables (``tables/*.yaml``) and treasure types
    (``tables/treasure_types.yaml``). Every entry must cover the die exactly
    once, and every monster, item and linked table must exist."""
    folder = data_dir / "tables"
    tables: dict[str, RollTable] = {}
    special = {"treasure_types.yaml", "wandering_chances.yaml"}
    for obj in _read_yaml_objects(folder, exclude_names=special):
        table = RollTable.model_validate(obj)
        if table.id in tables:
            raise ValueError(f"tables: duplicate table id {table.id!r}")
        if sources and table.source not in sources:
            raise ValueError(f"table {table.id!r}: unknown source {table.source!r}")
        problem = coverage_problem(table.die, table.entries)
        if problem:
            raise ValueError(f"table {table.id!r}: {problem}")
        tables[table.id] = table
    treasure = None
    path = folder / "treasure_types.yaml"
    if path.is_file():
        with path.open("r", encoding="utf-8") as f:
            treasure = TreasureRules.model_validate(_safe_load(f) or {})
    for table in tables.values():
        for entry in table.entries:
            where = f"table {table.id!r} roll {entry.roll}"
            if entry.monster and entry.monster not in bestiary:
                raise ValueError(f"{where}: monster {entry.monster!r} is not in the bestiary")
            if entry.item and entry.item not in items:
                raise ValueError(f"{where}: item {entry.item!r} is not in the pack")
            if entry.table and entry.table not in tables:
                raise ValueError(f"{where}: table {entry.table!r} does not exist")
    if treasure is not None:
        for how in (treasure.gems, treasure.jewellery):
            if how and how not in tables and not any(c.isdigit() for c in how):
                raise ValueError(f"treasure_types: {how!r} is neither a table nor dice")
        for kind in treasure.types:
            for row in kind.rows:
                for pick in row.rolls:
                    if pick.table not in tables:
                        raise ValueError(f"treasure type {kind.letter}: table {pick.table!r} does not exist")
    chances: list[WanderingChance] = []
    path = folder / "wandering_chances.yaml"
    if path.is_file():
        with path.open("r", encoding="utf-8") as f:
            chances = [WanderingChance.model_validate(obj) for obj in (_safe_load(f) or [])]
    for chance in chances:
        if not 0 <= chance.chance <= chance.sides:
            raise ValueError(f"wandering_chances {chance.terrain!r}: chance out of range")
        if chance.table and chance.table not in tables:
            raise ValueError(f"wandering_chances {chance.terrain!r}: table {chance.table!r} does not exist")
    return tables, treasure, chances


def _validate_animal_stats(items, monster_saves: dict, monster_attack_matrix: dict) -> None:
    """An animal with no saves or attack bonus of its own reads the pack's
    monster tables; a pack without those tables (Dolmenwood prints each stat
    block's own, DW p120-123) must give every animal both."""
    for item in items.values():
        if not isinstance(item, Animal):
            continue
        if item.saves is None and not monster_saves:
            raise ValueError(f"animal {item.id!r}: no saves, and the pack has no "
                             f"monster_saves.yaml to derive them from")
        if item.attack_bonus is None and not monster_attack_matrix:
            raise ValueError(f"animal {item.id!r}: no attack_bonus, and the pack has no "
                             f"monster_attack_matrix.yaml to derive it from")
def _load_companion_grants(data_dir: Path) -> dict[str, CompanionGrant]:
    """``companions.yaml``: bonded companions that come from a spell or a
    ritual rather than a feature (models/companion), keyed by id; {} without
    the file."""
    path = data_dir / "companions.yaml"
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f) or []
    if not isinstance(raw, list):
        raise ValueError("companions.yaml must be a YAML list")
    grants: dict[str, CompanionGrant] = {}
    for obj in raw:
        grant = CompanionGrant.model_validate(obj)
        if not grant.id or not grant.name:
            raise ValueError("companions.yaml: every grant needs an id and a name")
        if grant.id in grants:
            raise ValueError(f"companions.yaml: duplicate id {grant.id!r}")
        grants[grant.id] = grant
    return grants


def _load_conditions(data_dir: Path, sources) -> dict[str, Condition]:
    """``conditions.yaml``: the pack's catalogued conditions (stunned,
    dazzled), keyed by id; {} without the file."""
    path = data_dir / "conditions.yaml"
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f) or []
    if not isinstance(raw, list):
        raise ValueError("conditions.yaml must be a YAML list")
    out: dict[str, Condition] = {}
    for obj in raw:
        cond = Condition.model_validate(obj)
        if cond.id in out:
            raise ValueError(f"conditions.yaml: duplicate id {cond.id!r}")
        if cond.source is not None and sources and cond.source not in sources:
            raise ValueError(f"conditions.yaml {cond.id!r}: unknown source {cond.source!r}")
        out[cond.id] = cond
    return out


def _feature_companion_grants(classes, races, tables):
    """Every ``companions:`` grant on a class or race feature, option or tier,
    as ``(where, grant)``."""
    def of(owner_name, features, choices):
        for feat in features:
            if feat.companions:
                yield f"{owner_name} {feat.id}", feat.companions
        for group in choices:
            for opt in group.options:
                for f in (opt, *opt.tiers):
                    if f.companions:
                        yield f"{owner_name} {f.id}", f.companions
    for cls in classes.values():
        yield from of(cls.id, cls.features, cls.feature_choices)
    for race in races.values():
        yield from of(race.id, race.features, race.feature_choices)
    for table in tables.values():
        for opt in table.options:
            for f in (opt, *opt.tiers):
                if f.companions:
                    yield f"{table.id} {f.id}", f.companions


def _validate_companion_grants(grants: dict[str, CompanionGrant], classes, races, tables,
                               items, bestiary, spells, sources) -> None:
    """A grant's animal must be a catalogue animal, its monsters catalogue
    monsters, its spell a spell and its source a source of the pack."""
    every = [*_feature_companion_grants(classes, races, tables),
             *((f"companions.yaml {g.id}", g) for g in grants.values())]
    for where, grant in every:
        if grant.animal and not isinstance(items.get(grant.animal), Animal):
            raise ValueError(f"{where}: companion animal {grant.animal!r} is not a catalogue animal")
        for mid in grant.monsters:
            if mid not in bestiary:
                raise ValueError(f"{where}: companion monster {mid!r} is not in the bestiary")
        if grant.requires_spell and grant.requires_spell not in spells:
            raise ValueError(f"{where}: unknown spell {grant.requires_spell!r}")
        if grant.source and grant.source not in sources:
            raise ValueError(f"{where}: unknown source {grant.source!r}")


def _load_strongholds(data_dir: Path) -> StrongholdRules | None:
    """Read ``strongholds.yaml`` (PB p123-127): structure prices, interior
    features and the formula constants. None when the file is absent."""
    path = data_dir / "strongholds.yaml"
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f)
    return StrongholdRules.model_validate(raw or {})


PORTRAITS_DIR = "portraits"
PORTRAITS_MANIFEST = "portraits.yaml"


def _load_portraits(data_dir: Path, races: dict) -> tuple[dict[str, Portrait], Path | None]:
    """``portraits/portraits.yaml``: the pack's portrait library, in manifest
    order, and the folder its files are in; ``({}, None)`` without one. Every
    portrait's two files must exist and every race it names must be a race of
    the pack. Each gets a ``version``: a fingerprint of its sheet image."""
    import hashlib

    folder = data_dir / PORTRAITS_DIR
    path = folder / PORTRAITS_MANIFEST
    if not path.is_file():
        return {}, None
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f) or []
    if not isinstance(raw, list):
        raise ValueError(f"{PORTRAITS_DIR}/{PORTRAITS_MANIFEST} must be a YAML list")
    out: dict[str, Portrait] = {}
    for obj in raw:
        portrait = Portrait.model_validate(obj)
        where = f"portrait {portrait.id!r}"
        if portrait.id in out:
            raise ValueError(f"{where}: listed twice")
        unknown = [r for r in portrait.races if r not in races]
        if unknown:
            raise ValueError(f"{where}: unknown race(s) {', '.join(map(repr, unknown))}")
        for name in (portrait.sheet_file, portrait.thumb_file):
            if not (folder / name).is_file():
                raise ValueError(f"{where}: missing file {PORTRAITS_DIR}/{name}")
        digest = hashlib.sha256()
        for name in (portrait.sheet_file, portrait.thumb_file):
            digest.update((folder / name).read_bytes())
        portrait.version = digest.hexdigest()[:12]
        out[portrait.id] = portrait
    return out, folder


def _load_names(data_dir: Path) -> dict:
    """``names.yaml``: each entry has ``start``/``end`` (and optionally
    ``family_start``/``family_end``) syllable lists, or ``like: <other entry>``.
    Per pack; {} without the file (the quick maker then names a hire by its
    race and class)."""
    raw = _load_table(data_dir, "names.yaml") or {}
    for key, entry in raw.items():
        if not isinstance(entry, dict):
            raise ValueError(f"names.yaml: {key!r} must be a mapping")
        if "like" in entry:
            if entry["like"] not in raw or "like" in raw[entry["like"]]:
                raise ValueError(f"names.yaml: {key!r} borrows an unknown table")
            continue
        if not entry.get("start") or not entry.get("end"):
            raise ValueError(f"names.yaml: {key!r} needs start and end syllables")
        if bool(entry.get("family_start")) != bool(entry.get("family_end")):
            raise ValueError(f"names.yaml: {key!r} needs both family parts or neither")
    return raw


def _load_specialists(data_dir: Path, core_source: str) -> dict[str, Specialist]:
    """Read ``specialists.yaml`` (PB p120-121 and supplements) into an
    id-keyed dict; {} when the file is absent. Types from the pack's core
    source (``core_source``) count as B/X."""
    path = data_dir / "specialists.yaml"
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f) or []
    if not isinstance(raw, list):
        raise ValueError("specialists.yaml must be a list of specialist types")
    out: dict[str, Specialist] = {}
    for entry in raw:
        sp = Specialist.model_validate(entry)
        if sp.id in out:
            raise ValueError(f"specialists.yaml: duplicate id {sp.id!r}")
        out[sp.id] = sp
    _stamp_core(core_source, out)
    for sp in out.values():
        sp.bx = sp.is_core
    return out


def _ruleset_choices(field_name: str) -> set[str] | None:
    """The allowed string values of a ``RuleSet`` field: a ``Literal``'s
    options, or "true"/"false" for a flag. None when it is neither."""
    import typing
    info = RuleSet.model_fields.get(field_name)
    if info is None:
        return None
    ann = info.annotation
    if ann is bool:
        return {"true", "false"}
    if typing.get_origin(ann) is typing.Literal:
        return {str(a) for a in typing.get_args(ann)}
    return None


def _validate_specialists(specialists: dict[str, Specialist], items, sources) -> None:
    for sp in specialists.values():
        for src in (sp.source, *sp.additional_sources):
            if src not in sources:
                raise ValueError(f"specialist {sp.id!r}: unknown source {src!r}")
        rule_field = RuleSet.model_fields.get(sp.rule) if sp.rule is not None else None
        if sp.rule is not None and (rule_field is None or rule_field.annotation is not bool):
            raise ValueError(f"specialist {sp.id!r}: rule {sp.rule!r} is not a RuleSet flag")
        for field_name, values in sp.available_when.items():
            choices = _ruleset_choices(field_name)
            if choices is None:
                raise ValueError(f"specialist {sp.id!r}: available_when names {field_name!r}, "
                                 "not a RuleSet choice")
            bad = [v for v in values if str(v) not in choices]
            if bad or not values:
                raise ValueError(f"specialist {sp.id!r}: available_when {field_name} "
                                 f"has unknown values {bad}")
        if sp.output is not None:
            for boost in sp.output.boosts:
                for need in boost.needs:
                    if need not in specialists:
                        raise ValueError(f"specialist {sp.id!r}: boost needs unknown "
                                         f"specialist {need!r}")
    if not specialists:
        return
    if not any(sp.construction for sp in specialists.values()):
        raise ValueError("specialists.yaml: no type has a construction block (the engineer)")
    for item in items.values():
        breakage = getattr(item, "breakage", None)
        by = getattr(breakage, "repair_by", None)
        if by is not None and by not in specialists:
            raise ValueError(f"item {item.id!r}: repair_by names unknown specialist {by!r}")


def _load_enchantments(data_dir: Path) -> dict[str, Enchantment]:
    """Read ``enchantments.yaml`` (a list of mappings) into an id-keyed dict.

    Returns an empty dict when the file is absent so minimal test fixtures
    (a bare data dir) still load.
    """
    path = data_dir / "enchantments.yaml"
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f) or []
    if not isinstance(raw, list):
        raise ValueError("enchantments.yaml must be a YAML list of mappings")
    result: dict[str, Enchantment] = {}
    for obj in raw:
        parsed = Enchantment.model_validate(obj)
        result[parsed.id] = parsed
    return result


def _load_weapon_qualities(data_dir: Path) -> dict[str, WeaponQuality]:
    """Read ``equipment/weapon_qualities.yaml`` (a list of mappings) into an
    id-keyed dict.  Returns an empty dict when absent (minimal fixtures)."""
    path = data_dir / "equipment" / "weapon_qualities.yaml"
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f) or []
    if not isinstance(raw, list):
        raise ValueError("weapon_qualities.yaml must be a YAML list of mappings")
    result: dict[str, WeaponQuality] = {}
    for obj in raw:
        parsed = WeaponQuality.model_validate(obj)
        result[parsed.id] = parsed
    return result


def _validate_weapon_qualities(
    items: dict, qualities: dict
) -> None:
    """Every weapon's quality refs must name a known quality and carry the
    param shape that quality's registry entry declares (``ranges`` = three
    ints; ``damage`` = a non-empty string; ``misfire`` = [normal, damp] with
    1 <= normal <= damp <= 20; ``none`` = no param)."""
    from aose.models import AdventuringGear, Weapon

    gear_weapons = [i.as_weapon() for i in items.values()
                    if isinstance(i, AdventuringGear) and i.weapon_profile is not None]
    for item in [*items.values(), *gear_weapons]:
        if not isinstance(item, Weapon):
            continue
        for ref in item.qualities:
            q = qualities.get(ref.id)
            if q is None:
                raise ValueError(
                    f"weapon {item.id!r} references unknown quality {ref.id!r}")
            if q.param == "ranges":
                ok = (isinstance(ref.param, (list, tuple))
                      and len(ref.param) == 3
                      and all(isinstance(n, int) for n in ref.param))
                if not ok:
                    raise ValueError(
                        f"weapon {item.id!r} quality {ref.id!r} needs three "
                        f"integer ranges, got {ref.param!r}")
            elif q.param == "damage":
                if not (isinstance(ref.param, str) and ref.param):
                    raise ValueError(
                        f"weapon {item.id!r} quality {ref.id!r} needs a damage "
                        f"string, got {ref.param!r}")
            elif q.param == "misfire":
                p = ref.param
                ok = (isinstance(p, (list, tuple)) and len(p) == 2
                      and all(isinstance(n, int) for n in p) and 1 <= p[0] <= p[1] <= 20)
                if not ok:
                    raise ValueError(
                        f"weapon {item.id!r} quality {ref.id!r} needs a misfire "
                        f"[normal, damp] with 1 <= normal <= damp <= 20, got {p!r}")
            else:  # "none"
                if ref.param is not None:
                    raise ValueError(
                        f"weapon {item.id!r} quality {ref.id!r} takes no "
                        f"parameter, got {ref.param!r}")


def _validate_weapon_identity(items: dict) -> None:
    """A catalog weapon's ``base_weapon`` names a catalog weapon, and a weapon
    that declares its own ``breakage`` takes no material (``no_variants``), so
    its fragility never has two sources (items.breakage_for)."""
    from aose.models import Weapon

    for item in items.values():
        if not isinstance(item, Weapon):
            continue
        if item.base_weapon is not None and not isinstance(items.get(item.base_weapon), Weapon):
            raise ValueError(
                f"weapon {item.id!r} base_weapon {item.base_weapon!r} is not a catalog weapon")
        if item.base_weapon is not None and item.size is None:
            item.size = items[item.base_weapon].size   # a variant is its base's size
        if item.breakage is not None and not item.no_variants:
            raise ValueError(
                f"weapon {item.id!r} declares breakage, so it needs no_variants: true")


def _load_optional_rules(data_dir: Path,
                         pinned: Mapping[str, Any] | None = None) -> RuleCatalogue:
    """Read ``optional_rules.yaml`` into a validated :class:`RuleCatalogue`.

    Returns an empty catalogue when the file is absent so minimal test
    fixtures (a bare data dir) still load."""
    path = data_dir / "optional_rules.yaml"
    if not path.exists():
        return RuleCatalogue()
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f) or {}
    if not isinstance(raw, dict):
        raise ValueError("optional_rules.yaml must be a YAML mapping")
    catalogue = RuleCatalogue.model_validate(raw)
    validate_catalogue(catalogue, pinned=pinned, sources=set(_load_sources(data_dir)))
    return catalogue


def _stamp_core(core_source: str, *registries, extras=()) -> None:
    """Give each content object that names no ``source`` the pack's core book,
    and record that book on every object (``core_source``, which ``is_core``
    reads). ``extras`` are objects outside a registry (a material's extension)."""
    objs = [o for reg in registries for o in reg.values()]
    objs.extend(extras)
    for obj in objs:
        if "source" not in obj.model_fields_set:
            obj.source = core_source
        if "core_source" in type(obj).model_fields:   # a monster is never gated by its book
            obj.core_source = core_source


def _apply_bx_content(data_dir: Path, core_source: str, *, classes, races, spell_lists, items, enchantments) -> None:
    """Flag the core content that was in the 1981 Basic/Expert game
    (``bx_content.yaml``): ``bx = True`` on each listed class, race, spell
    list, magic item and enchantment, and on every core non-magic item not in
    ``equipment_excluded``. Every id must exist and be core-sourced. An absent
    file flags nothing (minimal test fixtures)."""
    path = data_dir / "bx_content.yaml"
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as f:
        raw = _safe_load(f) or {}
    if not isinstance(raw, dict):
        raise ValueError("bx_content.yaml must be a YAML mapping")
    known = {"classes", "races", "spell_lists", "equipment_excluded", "magic_items", "enchantments"}
    unknown = set(raw) - known
    if unknown:
        raise ValueError(f"bx_content.yaml: unknown keys {sorted(unknown)}")

    def listed(key, registry, *, magic=None):
        ids = raw.get(key) or []
        for obj_id in ids:
            obj = registry.get(obj_id)
            if obj is None:
                raise ValueError(f"bx_content.yaml {key}: unknown id {obj_id!r}")
            if obj.source != core_source:
                raise ValueError(f"bx_content.yaml {key}: {obj_id!r} is not core content")
            if magic is not None and _is_magic(obj) != magic:
                kind = "a magic item" if magic else "equipment"
                raise ValueError(f"bx_content.yaml {key}: {obj_id!r} is not {kind}")
        return set(ids)

    for key, registry in (("classes", classes), ("races", races),
                          ("spell_lists", spell_lists), ("enchantments", enchantments)):
        for obj_id in listed(key, registry):
            registry[obj_id].bx = True
    for obj_id in listed("magic_items", items, magic=True):
        items[obj_id].bx = True
    excluded = listed("equipment_excluded", items, magic=False)
    for item in items.values():
        if item.source == core_source and not _is_magic(item) and item.id not in excluded:
            item.bx = True


def _is_magic(item) -> bool:
    return getattr(item, "item_type", None) == "magic" or getattr(item, "magic", False)


def _validate_grimoires(items: dict, spells: dict[str, Spell], languages,
                        capacity: int | None = None) -> None:
    """Raise ``ValueError`` unless every grimoire lists known arcane spells
    (no repeats: it is a spell book, holding at most ``capacity`` spells) and,
    when a language registry is loaded, names a known language."""
    from aose.models import Grimoire
    for item in items.values():
        if not isinstance(item, Grimoire):
            continue
        if len(set(item.spell_ids)) != len(item.spell_ids):
            raise ValueError(f"grimoire {item.id!r} lists a spell twice")
        if capacity is not None and len(item.spell_ids) > capacity:
            raise ValueError(f"grimoire {item.id!r}: a spell book holds at most "
                             f"{capacity} spells")
        for sid in item.spell_ids:
            if sid not in spells:
                raise ValueError(f"grimoire {item.id!r}: unknown spell {sid!r}")
        for sid in item.reversed_spell_ids:
            if sid not in item.spell_ids:
                raise ValueError(f"grimoire {item.id!r}: reversed {sid!r} is not one of its spells")
            if not spells[sid].reversible:
                raise ValueError(f"grimoire {item.id!r}: {sid!r} has no reversed form")
        if languages.names and item.language not in languages.names:
            raise ValueError(f"grimoire {item.id!r}: unknown language {item.language!r}")


def _validate_starting_spell_books(classes: dict[str, CharClass], spells: dict[str, Spell],
                                   languages, profile: GameProfile) -> None:
    """Raise ``ValueError`` (naming the class) unless every premade starting
    book holds known level-1 spells from the class's own lists, none twice, at
    most the profile's ``spell_books.capacity``, in a pack language."""
    capacity = profile.spell_books.capacity
    for cls in classes.values():
        books = cls.starting_spell_books
        if books is None:
            continue
        where = f"class {cls.id!r} starting spell books"
        if books.language not in languages.names:
            raise ValueError(f"{where}: unknown language {books.language!r}")
        for book in books.books:
            if len(set(book.spell_ids)) != len(book.spell_ids):
                raise ValueError(f"{where}: {book.name!r} lists a spell twice")
            if capacity is not None and len(book.spell_ids) > capacity:
                raise ValueError(f"{where}: {book.name!r} holds more than {capacity} spells")
            for sid in book.spell_ids:
                spell = spells.get(sid)
                if spell is None:
                    raise ValueError(f"{where}: {book.name!r} names unknown spell {sid!r}")
                if not set(spell.spell_lists) & set(cls.spell_lists):
                    raise ValueError(f"{where}: {book.name!r}: {sid!r} is not on the "
                                     f"class's spell lists")
                if spell.level != 1:
                    raise ValueError(f"{where}: {book.name!r}: {sid!r} is level "
                                     f"{spell.level}, not 1")


def _validate_research(data: "GameData") -> None:
    """Raise ``ValueError`` unless the pack's magical-research data holds
    together: no pack spell takes the player-written spell prefix, the rewrite's
    blank book is an item, every researching class casts from a spell list,
    study's ``requires_rule`` is a bool ``RuleSet`` flag, and an ability-check
    study has an ``ability_check`` to roll."""
    for sid in data.spells:
        if sid.startswith(CUSTOM_SPELL_PREFIX):
            raise ValueError(f"spell {sid!r}: ids starting {CUSTOM_SPELL_PREFIX!r} "
                             f"are for player-written spells")
    profile = data.game
    blank = profile.research.rewrite.blank_book_item
    if blank is not None and blank not in data.items:
        raise ValueError(f"research.rewrite.blank_book_item {blank!r} is not an item")
    for cls in data.classes.values():
        if cls.research is not None and not cls.spell_lists:
            raise ValueError(f"class {cls.id!r}: research needs spell_lists")
    study = profile.spell_books.study
    rule = study.requires_rule
    if rule is not None:
        info = RuleSet.model_fields.get(rule)
        if info is None or info.annotation is not bool:
            raise ValueError(f"spell_books.study.requires_rule {rule!r} is not a "
                             f"RuleSet bool")
    if study.check == "ability_check" and profile.ability_check is None:
        raise ValueError("spell_books.study.check is ability_check but the profile "
                         "has no ability_check")
    if profile.rolls.ability_check == "modifier" and profile.ability_check is None:
        raise ValueError("rolls.ability_check is modifier but the profile "
                         "has no ability_check")


def _validate_skills(classes: dict[str, CharClass], rules: SkillRules,
                     races: Mapping[str, Any] | None = None,
                     items: Mapping[str, Any] | None = None) -> None:
    """A class's skill targets must sit inside the profile's range; one skill
    id carries one name across the general list and every class block; and
    every ``skill:<id>`` modifier target (on class and race features and their
    choices, and on items) names a skill the pack has. Other modifier targets
    stay unchecked here (the grammar ignores unknown ones), but skill ids are
    the pack's own, so a typo is an error."""
    known = {s.id: ("the general skill", s.name) for s in rules.general}
    lo, hi = rules.floor, rules.base_target
    for cid, cls in classes.items():
        block = cls.skills
        if block is None:
            continue
        for level, row in block.targets.items():
            for sid, target in row.items():
                if not lo <= target <= hi:
                    raise ValueError(
                        f"class {cid!r}: skill {sid!r} target {target} at level {level} "
                        f"is outside {lo}-{hi}")
        if block.expertise and not lo <= block.expertise.floor <= hi:
            raise ValueError(f"class {cid!r}: expertise floor {block.expertise.floor} "
                             f"is outside {lo}-{hi}")
        for skill in block.skills:
            where, name = known.setdefault(skill.id, (f"class {cid!r}", skill.name))
            if name != skill.name:
                raise ValueError(
                    f"class {cid!r}: skill {skill.id!r} is named {skill.name!r} but "
                    f"{where} names it {name!r}")

    def grants(owner) -> list:
        options = [option for choice in owner.feature_choices for option in choice.options]
        features = [*owner.features, *options,
                    *(tier for option in options for tier in option.tiers)]
        return [m for f in features for m in getattr(f, "granted_modifiers", [])]

    sources = [(f"class {cid!r}", grants(cls)) for cid, cls in classes.items()]
    sources += [(f"race {rid!r}", grants(race)) for rid, race in (races or {}).items()]
    sources += [(f"item {iid!r}", list(getattr(item, "modifiers", None) or []))
                for iid, item in (items or {}).items()]
    for where, modifiers in sources:
        for m in modifiers:
            kind, _, sid = m.target.partition(":")
            if kind == "skill" and sid not in known:
                raise ValueError(f"{where}: modifier target {m.target!r} names no skill of this pack")


_BANDED_DICE = re.compile(r"^\d+d\d+(\+\d+)?$")


def _validate_race_weapons(races: Mapping[str, Any]) -> None:
    """A race feature's ``mechanical.weapon.damage_by_level`` (breggle horns,
    DW p33) is a banded ``{level: dice}`` table: its first band is Level 1 and
    every value is NdS or NdS+N dice."""
    for rid, race in races.items():
        features = [*race.features,
                    *(option for choice in race.feature_choices for option in choice.options)]
        for feat in features:
            weapon = (getattr(feat, "mechanical", None) or {}).get("weapon") or {}
            bands = weapon.get("damage_by_level")
            if bands is None:
                continue
            if (not isinstance(bands, dict) or not bands
                    or not all(isinstance(k, int) for k in bands) or min(bands) != 1
                    or not all(isinstance(v, str) and _BANDED_DICE.match(v.replace(" ", ""))
                               for v in bands.values())):
                raise ValueError(
                    f"race {rid}: damage_by_level must start at 1 and hold NdS(+N) dice")


_WEAPON_SIZES = ("small", "medium", "large")


def _validate_kindred_bars(races: Mapping[str, Any], items: dict) -> None:
    """A race feature's weapon bar (``KindredBar``): ``mechanical.
    prohibited_weapons`` names catalogue weapons and ``mechanical.
    prohibited_weapon_sizes`` names weapon sizes, so a typo never lifts a bar."""
    from aose.models import Weapon

    for rid, race in races.items():
        features = [*race.features,
                    *(option for choice in race.feature_choices for option in choice.options)]
        for feat in features:
            mech = getattr(feat, "mechanical", None) or {}
            for wid in mech.get("prohibited_weapons") or []:
                if not isinstance(items.get(wid), Weapon):
                    raise ValueError(f"race {rid}: prohibited weapon {wid!r} is not a "
                                     f"catalogue weapon")
            for size in mech.get("prohibited_weapon_sizes") or []:
                if size not in _WEAPON_SIZES:
                    raise ValueError(f"race {rid}: prohibited weapon size {size!r} is not "
                                     f"one of {', '.join(_WEAPON_SIZES)}")
            # A feature weapon shown only while an item is carried names
            # catalogue items (a woodgrue's musical instrument).
            for iid in (mech.get("weapon") or {}).get("requires_items") or []:
                if iid not in items:
                    raise ValueError(f"race {rid}: feature weapon requires_items {iid!r} "
                                     f"is not a catalogue item")


def _validate_class_allowances(classes: dict[str, CharClass], items: dict) -> None:
    """An entry of a class's weapon or armour list shaped like a category
    token ("Ligth armour", "Large weapon") must be one, so a token typo is
    refused here rather than read as "any" (``proficiency``). Free prose
    (OSE's "any appropriate to size") keeps its fail-open reading. Each
    ``weapons_barred`` id must be a catalogue weapon, so a typo never lifts a bar."""
    from aose.engine.proficiency import misspelt_tokens
    from aose.models import Armor, Weapon

    weapons = [i for i in items.values() if isinstance(i, Weapon)]
    armours = [i for i in items.values() if isinstance(i, Armor) and not i.is_shield]
    for cid, cls in classes.items():
        bad = misspelt_tokens(cls.armor_allowed, armours, armor=True)
        if bad:
            raise ValueError(f"class {cid!r}: armor_allowed {bad} names no armour or "
                             f"bulk (Light, Medium or Heavy armour)")
        bad = misspelt_tokens(cls.weapons_allowed, weapons, armor=False)
        if bad:
            raise ValueError(f"class {cid!r}: weapons_allowed {bad} names no weapon or "
                             f"category (Small, Medium or Large weapons; Melee or "
                             f"Missile weapons)")
        bad = [wid for wid in cls.weapons_barred if not isinstance(items.get(wid), Weapon)]
        if bad:
            raise ValueError(f"class {cid!r}: weapons_barred {bad} names no catalogue weapon")
        # Only a race feature's weapon bar is read: a class bars weapons
        # through its own ``weapons_barred``, so a copy in a class feature
        # would be dead data that drifts.
        for feat in cls.features:
            mech = getattr(feat, "mechanical", None) or {}
            for key in ("prohibited_weapons", "prohibited_weapon_sizes"):
                if key in mech:
                    raise ValueError(f"class {cid!r} feature {feat.id!r}: {key} is read only "
                                     f"on a race; bar the class's weapons with weapons_barred")


def _validate_class_saves(classes: dict[str, CharClass], profile: GameProfile) -> None:
    """Every progression row names exactly the profile's save keys
    (``ClassLevelData.saves`` is a free mapping, so a wrong key would load)."""
    want = {s.key for s in profile.saves}
    for cid, cls in classes.items():
        for lvl, row in cls.progression.items():
            if set(row.saves) != want:
                raise ValueError(
                    f"class {cid!r} level {lvl}: saves {sorted(row.saves)} must be {sorted(want)}")


def _validate_slot_rules(items: dict, materials: dict, rules: SlotRules) -> None:
    """The slot table must cost every armour weight class the pack has, and
    name only item categories the pack has."""
    for item in items.values():
        wc = getattr(item, "weight_class", None)
        if wc is not None and wc not in rules.armour:
            raise ValueError(f"{item.id}: armour weight class {wc!r} has no slot cost "
                             f"in game.yaml slot_encumbrance.armour")
    for mat in materials.values():
        for effect in mat.effects.values():
            wc = WEIGHT_CLASS.get(effect.movement_impact) if effect.movement_impact else None
            if wc is not None and wc not in rules.armour:
                raise ValueError(f"material {mat.id}: armour weight class {wc!r} has no slot "
                                 f"cost in game.yaml slot_encumbrance.armour")
    if rules.bulky is None:
        bulky = sorted(i.id for i in items.values() if i.bulky)
        if bulky:
            raise ValueError(f"{bulky[0]}: a bulky item needs slot_encumbrance.bulky "
                             f"(its slot cost) in game.yaml")
    categories = {item.category for item in items.values()}
    for key in rules.category_slots:
        if key not in categories:
            raise ValueError(f"slot_encumbrance.category_slots: unknown item category {key!r}")


def _validate_cults(cults: dict[str, Cult], spells: dict[str, Spell], items: dict) -> None:
    """Raise ``ValueError`` unless every cult's alternative spells are its own
    unlisted spells replacing a cleric spell of the same level, every cult
    spell names a real cult, and every cleric weapon is a known weapon."""
    from aose.models import Weapon
    weapon_ids = {i.id for i in items.values() if isinstance(i, Weapon)}
    for cult in cults.values():
        for alt in cult.alternative_spells:
            spell, old = spells.get(alt.spell), spells.get(alt.replaces)
            if spell is None:
                raise ValueError(f"cult {cult.id!r}: unknown spell {alt.spell!r}")
            if spell.cult != cult.id:
                raise ValueError(f"cult {cult.id!r}: spell {spell.id!r} must carry cult: {cult.id}")
            if spell.spell_lists:
                raise ValueError(f"cult spell {spell.id!r} must be on no spell list")
            if old is None or "cleric" not in old.spell_lists:
                raise ValueError(f"cult {cult.id!r}: {alt.replaces!r} is not a cleric spell")
            if old.level != spell.level:
                raise ValueError(f"cult {cult.id!r}: {spell.id!r} is level {spell.level}, "
                                 f"{old.id!r} is level {old.level}")
        for weapon in cult.cleric_weapons:
            if weapon not in weapon_ids:
                raise ValueError(f"cult {cult.id!r}: unknown cleric weapon {weapon!r}")
    for spell in spells.values():
        if spell.cult is not None and spell.cult not in cults:
            raise ValueError(f"spell {spell.id!r} names unknown cult {spell.cult!r}")


def _load_choice_tables(data_dir: Path) -> dict[str, ChoiceTable]:
    """Read ``choice_tables/*.yaml`` (one table a file; the folder is optional).

    Raises ``ValueError`` on a table id used twice or an option id repeated
    within a table.
    """
    tables: dict[str, ChoiceTable] = {}
    for obj in _read_yaml_objects(data_dir / "choice_tables"):
        table = ChoiceTable.model_validate(obj)
        if table.id in tables:
            raise ValueError(f"choice table {table.id!r} is defined twice")
        ids = [o.id for o in table.options]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"choice table {table.id!r}: duplicate option id(s) {dupes}")
        tables[table.id] = table
    return tables


def _fill_choice_tables(tables: dict[str, ChoiceTable], races: Mapping[str, Any],
                        classes: Mapping[str, Any]) -> None:
    """Copy each shared table's options into every group naming it with
    ``options_from``, an option without ``daily_uses`` taking the table's
    ``option_uses``. Runs before any validator that reads ``options``.

    Raises ``ValueError`` for an unknown table, a raw group holding both
    ``options`` and ``options_from``, or a table option id equal to a race or
    class feature id in the pack.
    """
    owners = [*races.values(), *classes.values()]
    feature_ids = {f.id for owner in owners for f in owner.features}
    for table in tables.values():
        clash = sorted(feature_ids & {o.id for o in table.options})
        if clash:
            raise ValueError(f"choice table {table.id!r}: option id(s) {clash} "
                             f"equal a race or class feature id")
    for owner in owners:
        for i, group in enumerate(owner.feature_choices):
            if group.options_from is None:
                continue
            if group.options:
                raise ValueError(f"group {group.id!r}: options and options_from")
            table = tables.get(group.options_from)
            if table is None:
                raise ValueError(f"group {group.id!r}: unknown choice table "
                                 f"{group.options_from!r}")
            options = [o if o.daily_uses is not None or table.option_uses is None
                       else o.model_copy(update={"daily_uses": table.option_uses})
                       for o in table.options]
            if table.magical:
                options = [o.model_copy(update={
                    "magical": True,
                    "tiers": [t.model_copy(update={"magical": True}) for t in o.tiers]})
                    for o in options]
            owner.feature_choices[i] = group.model_copy(update={"options": options})


def _validate_choice_ids(tables: dict[str, ChoiceTable], races: Mapping[str, Any],
                         classes: Mapping[str, Any]) -> None:
    """Ids a character's selections and innate uses key on must not clash.

    Raises ``ValueError`` for a tier id used twice in the pack's tables and
    inline groups, a tier id equal to a race or class feature id, or a kindred
    group id equal to a class group id (unless that class is race-locked to
    the kindred: a race-as-class takes only the class's groups).
    """
    feature_ids = {f.id for owner in (*races.values(), *classes.values()) for f in owner.features}
    inline = [o for owner in (*races.values(), *classes.values())
              for g in owner.feature_choices if g.options_from is None for o in g.options]
    listed = [o for table in tables.values() for o in table.options]
    tier_ids = [tier.id for o in (*listed, *inline) for tier in o.tiers]
    dupes = sorted({i for i in tier_ids if tier_ids.count(i) > 1})
    if dupes:
        raise ValueError(f"tier id(s) {dupes} used more than once")
    clash = sorted(feature_ids & set(tier_ids))
    if clash:
        raise ValueError(f"tier id(s) {clash} equal a race or class feature id")
    for cls in classes.values():
        for race in races.values():
            if cls.race_locked == race.id:
                continue
            same = sorted({g.id for g in race.feature_choices}
                          & {g.id for g in cls.feature_choices})
            if same:
                raise ValueError(f"race {race.id!r} and class {cls.id!r} both have "
                                 f"choice group(s) {same}")


def _validate_grant_rolls(classes: Mapping[str, Any]) -> None:
    """A class's grant rolls must read cleanly: every result group is one of
    the class's own choice groups, gained by Level (``pick_by_level``) or only
    by these rolls (``pick: 0``); the ``max`` values ascend; only the last row
    is open (no ``max``). Raises ``ValueError``."""
    for cls in classes.values():
        groups = {g.id: g for g in cls.feature_choices}
        for gr in cls.grant_rolls:
            where = f"class {cls.id!r} grant roll {gr.id!r}"
            for row in gr.results:
                g = groups.get(row.group) if row.group else None
                if row.group and g is None:
                    raise ValueError(f"{where}: unknown choice group {row.group!r}")
                if g is not None and g.pick_by_level is None and g.pick != 0:
                    raise ValueError(f"{where}: group {row.group!r} needs pick_by_level or pick: 0")
            maxes = [row.max for row in gr.results[:-1]]
            if None in maxes:
                raise ValueError(f"{where}: only the last result may have no max")
            closed = maxes + ([gr.results[-1].max] if gr.results[-1].max is not None else [])
            if any(b <= a for a, b in zip(closed, closed[1:])):
                raise ValueError(f"{where}: result max values must ascend")


@dataclass
class GameData:
    races: dict[str, Race] = field(default_factory=dict)
    classes: dict[str, CharClass] = field(default_factory=dict)
    spells: dict[str, Spell] = field(default_factory=dict)
    # Deities and cults (data/<game>/cults/), keyed by id.
    cults: dict[str, Cult] = field(default_factory=dict)
    spell_lists: dict[str, SpellList] = field(default_factory=dict)
    items: dict[str, Item] = field(default_factory=dict)
    qualities: dict[str, WeaponQuality] = field(default_factory=dict)
    secondary_skills: list[SecondarySkillEntry] = field(default_factory=list)
    languages: LanguageData = field(default_factory=LanguageData)
    enchantments: dict[str, Enchantment] = field(default_factory=dict)
    # Item materials (data/<game>/materials.yaml) and the dominant-material price table.
    materials: dict[str, Material] = field(default_factory=dict)
    material_price_table: dict[str, dict[str, Fraction]] = field(default_factory=dict)
    sources: dict[str, Source] = field(default_factory=dict)
    monster_attack_matrix: dict = field(default_factory=dict)
    monster_saves: dict = field(default_factory=dict)
    # Monster stat blocks (data/<game>/monsters/): today the hireable normal human.
    monsters: dict[str, Monster] = field(default_factory=dict)
    # The referee's monster catalogue (data/<game>/bestiary/), for encounters.
    bestiary: dict[str, BestiaryMonster] = field(default_factory=dict)
    # The books' rollable tables (data/<game>/tables/), keyed by id, and the
    # treasure types; {} and None without the folder.
    roll_tables: dict[str, RollTable] = field(default_factory=dict)
    treasure: TreasureRules | None = None
    wandering_chances: list[WanderingChance] = field(default_factory=list)
    # Bonded companions from a spell or a ritual (data/<game>/companions.yaml),
    # keyed by id; {} without the file. Features carry their own.
    companion_grants: dict[str, CompanionGrant] = field(default_factory=dict)
    # Starting kits (data/<game>/quick_equipment.yaml): steps, tables, per-class lists.
    quick_equipment: KitData = field(default_factory=KitData)
    optional_rules: RuleCatalogue = field(default_factory=RuleCatalogue)
    game: GameProfile = field(default_factory=GameProfile)
    # Whether the pack marks its Basic/Expert content (``bx_content.yaml``),
    # so a "B/X only" content choice means something for it.
    has_bx_content: bool = False
    # Hired specialist types (data/<game>/specialists.yaml), keyed by id; {} without the file.
    specialists: dict[str, Specialist] = field(default_factory=dict)
    # Stronghold prices and formulas (data/<game>/strongholds.yaml); None without the file.
    strongholds: StrongholdRules | None = None
    # Shared option tables (data/<game>/choice_tables/), keyed by id; {} without the folder.
    choice_tables: dict[str, ChoiceTable] = field(default_factory=dict)
    # Retainer hiring tables (data/<game>/retainers.yaml, DPB p134); None without the file.
    hiring: HiringTables | None = None
    # Random name tables (data/<game>/names.yaml): race id -> syllables; {} without the file.
    names: dict = field(default_factory=dict)
    # Catalogued conditions (data/<game>/conditions.yaml), keyed by id; {} without the file.
    conditions: dict[str, Condition] = field(default_factory=dict)
    # The portrait library (data/<game>/portraits/), in manifest order, and
    # the folder its files are served from; {} and None without one.
    portraits: dict[str, Portrait] = field(default_factory=dict)
    portrait_dir: Path | None = None

    @property
    def default_race_id(self) -> str:
        """Id of the race flagged ``default: true`` (see ``Race.default``)."""
        for rid, race in self.races.items():
            if race.default:
                return rid
        raise LookupError(f"No race is flagged default: true in data/{self.game.id}/races/.")

    @classmethod
    def load(cls, data_dir: Path) -> "GameData":
        items = _load_items(data_dir / "equipment")
        qualities = _load_weapon_qualities(data_dir)
        _validate_weapon_qualities(items, qualities)
        _validate_weapon_identity(items)
        races = _load_models(data_dir / "races", Race)
        defaults = [rid for rid, race in races.items() if race.default]
        if len(defaults) > 1:
            raise ValueError(f"More than one race is flagged default: {defaults}")
        classes = _load_models(data_dir / "classes", CharClass)
        choice_tables = _load_choice_tables(data_dir)
        _fill_choice_tables(choice_tables, races, classes)
        _validate_choice_ids(choice_tables, races, classes)
        _validate_grant_rolls(classes)
        monsters = _load_models(data_dir / "monsters", Monster)
        for m in monsters.values():
            if m.race_id is not None and m.race_id not in races:
                raise ValueError(f"Monster {m.id}: unknown race_id {m.race_id!r}")
        spell_lists = _load_spell_lists(data_dir)
        enchantments = _load_enchantments(data_dir)
        profile = _load_profile(data_dir)
        sources = _load_sources(data_dir)
        core = profile.core_source
        if sources and not (core in sources and sources[core].core):
            raise ValueError(f"game {profile.id!r}: core_source {core!r} is not a "
                             f"core: true entry in sources.yaml")
        _stamp_core(core, classes, races, spell_lists, items, enchantments, monsters)
        _apply_bx_content(data_dir, core, classes=classes, races=races, spell_lists=spell_lists,
                          items=items, enchantments=enchantments)
        spells = _load_models(data_dir / "spells", Spell)
        for spell in spells.values():
            if spell.rule is not None and spell.rule not in RuleSet.model_fields:
                raise ValueError(f"spell {spell.id!r}: rule {spell.rule!r} is not a RuleSet flag")
        cults = _load_models(data_dir / "cults", Cult)
        _validate_cults(cults, spells, items)
        materials, material_price_table = _load_materials(data_dir, items)
        _stamp_core(core, spells, materials,
                    extras=[m.extended_by for m in materials.values() if m.extended_by])
        languages = _load_languages(data_dir)
        _validate_grimoires(items, spells, languages, profile.spell_books.capacity)
        _validate_starting_spell_books(classes, spells, languages, profile)
        _validate_class_saves(classes, profile)
        _validate_skills(classes, profile.skills, races, items)
        _validate_race_weapons(races)
        _validate_kindred_bars(races, items)
        _validate_class_allowances(classes, items)
        if "slot_encumbrance" in profile.model_fields_set:
            _validate_slot_rules(items, materials, profile.slot_encumbrance)
        monster_attack_matrix = _load_table(data_dir, "monster_attack_matrix.yaml")
        monster_saves = _load_table(data_dir, "monster_saves.yaml")
        _validate_animal_stats(items, monster_saves, monster_attack_matrix)
        _validate_monster_stats(monsters, monster_saves, monster_attack_matrix)
        kits = _load_kits(data_dir)
        _validate_kits(kits, items, classes, races)
        catalogue = _load_optional_rules(data_dir, profile.pinned_rules)
        _validate_quick_equipment(catalogue, profile.pinned_rules, set(sources), kits)
        _validate_rule_blocks(catalogue, profile)
        specialists = _load_specialists(data_dir, core)
        _validate_specialists(specialists, items, sources)
        bestiary = _load_bestiary(data_dir, sources, monster_saves, monster_attack_matrix)
        roll_tables, treasure, wandering_chances = _load_roll_tables(data_dir, sources, bestiary, items)
        companion_grants = _load_companion_grants(data_dir)
        _validate_companion_grants(companion_grants, classes, races, choice_tables, items,
                                   bestiary, spells, sources)
        portraits, portrait_dir = _load_portraits(data_dir, races)
        data = cls(
            races=races,
            cults=cults,
            monsters=monsters,
            bestiary=bestiary,
            roll_tables=roll_tables,
            treasure=treasure,
            wandering_chances=wandering_chances,
            companion_grants=companion_grants,
            classes=classes,
            spells=spells,
            spell_lists=spell_lists,
            items=items,
            qualities=qualities,
            secondary_skills=_load_secondary_skills(data_dir),
            languages=languages,
            enchantments=enchantments,
            materials=materials,
            material_price_table=material_price_table,
            sources=sources,
            monster_attack_matrix=monster_attack_matrix,
            monster_saves=monster_saves,
            quick_equipment=kits,
            optional_rules=catalogue,
            game=profile,
            has_bx_content=(data_dir / "bx_content.yaml").is_file(),
            specialists=specialists,
            strongholds=_load_strongholds(data_dir),
            choice_tables=choice_tables,
            hiring=_load_hiring(data_dir, races, classes),
            names=_load_names(data_dir),
            conditions=_load_conditions(data_dir, sources),
            portraits=portraits,
            portrait_dir=portrait_dir,
        )
        _validate_research(data)
        return data
