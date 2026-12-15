"""Starting kits (Carcass Crawler 2 Quick Equipment, Gavin Norman; Dolmenwood).

A pack's kit is an ordered list of steps (``data.quick_equipment``); ``kit_parts``
expands it for a class (and race) into parts, ``roll_part`` rolls one, and
``assemble`` turns the results into a QuickKit, which apply_kit() writes onto a
CharacterSpec. Pure + injectable RNG; no item, table or class ids live here.
A class with no kit of its own uses the pack's proficiency heuristic. Cycle-free:
models, loader, dice, proficiency, equip, materials, shop, sources and storage
(place_kit).
"""
from __future__ import annotations

import random
from dataclasses import dataclass, replace
from typing import Iterable, Mapping, Optional

from pydantic import BaseModel, Field, field_validator

from aose.data.loader import GameData
from aose.engine import materials
from aose.engine.dice import roll
from aose.engine.equip import equip as equip_inst, hand_cost
from aose.engine.proficiency import (NO_BAR, KindredBar, allowed_armor_ids, allowed_weapon_ids,
                                     can_use_kit_item)
from aose.models import Armor, CharacterSpec, Race, Weapon
from aose.models.kit import (ChooseStep, GoldStep, HeuristicStep, ItemsStep, KitGrant,
                             KitSpec, KitTable, NoteStep, PartStep, PlaceholderStep, RollStep)


class KitEntry(BaseModel):
    """One granted item: a catalog id and an optional explicit material
    (``{id: dagger, material: silver}``). Equal to a bare id string when it
    carries no material, so id-only callers keep working."""
    id: str
    material: Optional[str] = None
    # The container (a catalog id the kit grants) this item lands in, when its
    # items step names one (``ItemsStep.into``).
    into: Optional[str] = None

    def __eq__(self, other):
        if isinstance(other, str):
            return self.material is None and self.id == other
        if isinstance(other, KitEntry):
            return (self.id, self.material) == (other.id, other.material)
        return NotImplemented

    def __hash__(self):
        return hash(self.id)


class QuickKit(BaseModel):
    @field_validator("inventory", mode="before")
    @classmethod
    def _coerce_entries(cls, v):
        """Plain id strings are shorthand for ``{id: <id>}``."""
        return [{"id": e} if isinstance(e, str) else e for e in v]

    inventory: list[KitEntry] = Field(default_factory=list)   # non-ammo, non-container
    equips: dict[str, str] = Field(default_factory=dict)  # slot -> catalog_id intentions
    ammo: list[dict] = Field(default_factory=list)        # [{"base_id": str, "count": int}]
    gold: int = 0                                         # carried gp
    # gp that lands inside a container the kit grants (``GoldStep.into``),
    # keyed by its catalog id.
    stowed_gold: dict[str, int] = Field(default_factory=dict)
    possessions: list[str] = Field(default_factory=list)


class KitError(ValueError):
    """A kit part that cannot be rolled or assembled."""


class KitPick(BaseModel):
    row: int                 # 1-based table row
    rolled: bool = True


class PartResult(BaseModel):
    picks: list[KitPick] = Field(default_factory=list)
    grants: list[KitGrant] = Field(default_factory=list)   # counts resolved to ints
    gold: int = 0
    number: int | None = None
    text: str = ""
    possessions: list[str] = Field(default_factory=list)
    equip: bool = True   # False: nothing here is equipped (a subject that is no class or monster)
    # The step's ``into``: the container its gear (items) or coins (gold) land in.
    into: str | None = None


@dataclass(frozen=True)
class KitPart:
    key: str
    step: PartStep
    tables: Mapping[str, KitTable]
    subject: str | None = None
    # The character's race: its size and kit swaps substitute the part's
    # grants as they are rolled, chosen or shown (resolve_grant).
    race: Race | None = None


def resolve_grant(grant: KitGrant, race: Race | None) -> KitGrant:
    """``grant`` as a kindred receives it: the grant's ``by_size`` item for the
    race's size first (DW p69, p71), then the race's ``kit_swaps`` (DW p49),
    the first alternative (:func:`race_for_class` puts the one the class can
    use first). The result never carries ``by_size``, so a stored grant is plain."""
    item_id = grant.item_id
    if race is not None:
        if race.size is not None:
            item_id = grant.by_size.get(race.size, item_id)
        item_id = (race.kit_swaps.get(item_id) or [item_id])[0]
    if item_id == grant.item_id and not grant.by_size:
        return grant
    return grant.with_item(item_id)


def race_for_class(race: Race | None, class_id: str | None, data: GameData) -> Race | None:
    """``race`` with each ``kit_swaps`` entry's alternatives reordered for the
    class: the first the class can wear or wield (:func:`proficiency.can_use_kit_item`)
    first (Ruling A65), else as listed."""
    if race is None or not race.kit_swaps:
        return race
    cls = data.classes.get(class_id) if class_id is not None else None
    if cls is None:
        return race
    swaps = {}
    for source, alternatives in race.kit_swaps.items():
        usable = [a for a in alternatives if can_use_kit_item([cls], data.items.get(a), data)]
        swaps[source] = usable[:1] + [a for a in alternatives if a not in usable[:1]]
    if swaps == race.kit_swaps:
        return race
    return race.model_copy(update={"kit_swaps": swaps})


def class_kit(data: GameData, class_id: str | None) -> KitSpec | None:
    """The class's own kit, else the pack's row for it; None when only the
    heuristic (or nothing) would equip it."""
    if class_id is None:
        return None
    cls = data.classes.get(class_id)
    if cls is not None and cls.kit is not None:
        return cls.kit
    return data.quick_equipment.classes.get(class_id)


def kit_parts(data: GameData, class_id: str | None, race_id: str | None = None) -> list[KitPart]:
    """The pack's steps in order, with ``{step: class}`` and ``{step: race}``
    expanded for the class and race given. Every part carries the race, so
    its grants are substituted for it (:func:`resolve_grant`)."""
    kit = data.quick_equipment
    pack_tables = kit.tables
    race = race_for_class(data.races.get(race_id) if race_id is not None else None,
                          class_id, data)
    parts: list[KitPart] = []

    def expand(prefix: str, spec) -> None:
        tables = {**pack_tables, **spec.tables}
        for step in spec.steps:
            if not isinstance(step, PlaceholderStep):
                parts.append(KitPart(f"{prefix}.{step.id}", step, tables, race=race))

    for step in kit.steps:
        if isinstance(step, PlaceholderStep):
            if step.step == "class" and class_id is not None:
                own = class_kit(data, class_id)
                if own is not None:
                    expand(f"class.{class_id}", own)
                elif kit.heuristic is not None:
                    h = kit.heuristic
                    parts.append(KitPart(
                        f"class.{class_id}.heuristic",
                        HeuristicStep(id="heuristic", name=h.name, page=h.page),
                        pack_tables, subject=class_id, race=race))
            elif step.step == "race" and race is not None:
                if race.kit is not None:
                    expand(f"race.{race_id}", race.kit)
        else:
            parts.append(KitPart(f"pack.{step.id}", step, pack_tables, race=race))
    return parts


def part_name(part: KitPart) -> str:
    step = part.step
    if step.name:
        return step.name
    table = getattr(step, "table", None)
    if table is not None and part.tables[table].name:
        return part.tables[table].name
    text = step.id.replace("_", " ")
    return text[:1].upper() + text[1:]


def needs_roll(part: KitPart) -> bool:
    step = part.step
    return not (isinstance(step, ItemsStep) and all(isinstance(g.n, int) for g in step.items))


def _count(grant: KitGrant, rng, race: Race | None = None) -> KitGrant:
    """The grant substituted for ``race`` (:func:`resolve_grant`), its count rolled."""
    grant = resolve_grant(grant, race)
    if isinstance(grant.n, int):
        return grant
    return grant.model_copy(update={"n": max(1, roll(grant.n, rng))})


def _row_grants(table: KitTable, row: int, rng, race: Race | None = None) -> list[KitGrant]:
    return [_count(g, rng, race) for g in table.rows[row - 1].grants]


def _heuristic_armour_row(cls, data: GameData, table: KitTable) -> list[KitGrant]:
    """The armour rows the class can wear (shield rows only when it allows
    shields); the caller rolls among the survivors."""
    allowed = allowed_armor_ids([cls], data)
    rows = []
    for row in table.rows:
        armor_id = next((g.armor for g in row.grants if g.armor is not None), None)
        has_shield = any(g.shield is not None for g in row.grants)
        if allowed != "all" and armor_id not in allowed:
            continue
        if has_shield and not cls.shields_allowed:
            continue
        rows.append(row)
    return rows


def _roll_heuristic(part: KitPart, data: GameData, rng, ruleset,
                    bar: KindredBar = NO_BAR) -> PartResult:
    """A class the pack lists no kit for (or a hireable monster): armour and
    weapons it may use, never one its kindred's ``bar`` or its own
    ``weapons_barred`` refuses. A subject
    that is neither gets the fallback weapon."""
    h = data.quick_equipment.heuristic
    if h is None:
        raise KitError("the pack has no heuristic kit")
    cls = data.classes.get(part.subject) or data.monsters.get(part.subject)
    grants: list[KitGrant] = []
    if cls is not None:
        survivors = _heuristic_armour_row(cls, data, part.tables[h.armour_table])
        if survivors:
            grants.extend(_count(g, rng, part.race) for g in
                          survivors[roll(f"1d{len(survivors)}", rng) - 1].grants)
        allowance = allowed_weapon_ids([cls], data, bar=bar)
        allowed = allowance.listed
        restricted = bool(bar) or any(p.barred for p in allowance.profiles)

        def barred(grants) -> bool:
            return any(isinstance(data.items.get(g.id), Weapon)
                       and not allowance.allows(data.items[g.id])
                       for g in grants if g.id)

        def launcher(wid: str) -> list[KitGrant]:
            out = [resolve_grant(KitGrant(id=wid), part.race)]
            ammo = h.launcher_ammo.get(wid)
            if ammo:
                out.append(resolve_grant(KitGrant(ammo=ammo, n=h.ammo_count), part.race))
            return out

        if allowed == "all":
            table = part.tables[h.weapon_table]
            for _ in range(h.weapon_rolls):
                row = _row_grants(table, table.row_at(roll(table.dice(), rng)), rng, part.race)
                for _retry in range(20 if restricted else 0):    # reroll a barred weapon
                    if not barred(row):
                        break
                    row = _row_grants(table, table.row_at(roll(table.dice(), rng)), rng, part.race)
                if not barred(row):
                    grants.extend(row)
        else:
            ids = [i for i in sorted(allowed) if not bar.refuses(data.items[i])]
            if ruleset is not None:   # only weapons whose content is in play for the hirer
                from aose.engine.sources import content_available
                ids = [i for i in ids if content_available(data.items[i], ruleset)]
            if len(ids) <= 2:
                for wid in ids:
                    grants.extend(launcher(wid))
            else:
                for _ in range(h.weapon_rolls):
                    grants.extend(launcher(ids[roll(f"1d{len(ids)}", rng) - 1]))
    if not any(isinstance(data.items.get(g.id), Weapon) for g in grants if g.id):
        grants.append(KitGrant(id=h.fallback_weapon))   # guarantee at least one weapon
    return PartResult(grants=grants, equip=cls is not None)


def _check_room(part: KitPart, result: PartResult) -> None:
    if len(result.picks) >= part.step.picks:
        raise KitError(f"{part_name(part)} already has {part.step.picks} picks.")


def _regrant(part: KitPart, result: PartResult, rng=None) -> PartResult:
    table = part.tables[part.step.table]
    result.grants = [g for k in result.picks for g in _row_grants(table, k.row, rng, part.race)]
    return result


def _note_line(part: KitPart, number: int, text: str) -> str:
    step = part.step
    table = part.tables.get(step.table) if step.table is not None else None
    page = step.page or (table.page if table is not None else None)
    line = f"{part_name(part)} {number}" + (f" ({page})" if page else "")
    return f"{line}: {text}" if text else line


def choose_row(part: KitPart, prior: PartResult | None, row: int) -> PartResult:
    """The player's own pick of a row on a choose part's table."""
    step = part.step
    if not isinstance(step, ChooseStep):
        raise KitError(f"{part_name(part)} is not a choice.")
    table = part.tables[step.table]
    if not 1 <= row <= len(table.rows):
        raise KitError(f"No row {row} on that table.")
    result = prior.model_copy(deep=True) if prior is not None else PartResult()
    _check_room(part, result)
    result.picks.append(KitPick(row=row, rolled=False))
    return _regrant(part, result)


def drop_pick(part: KitPart, prior: PartResult | None, index: int) -> PartResult:
    if prior is None or not 0 <= index < len(prior.picks):
        raise KitError("No such pick.")
    result = prior.model_copy(deep=True)
    del result.picks[index]
    return _regrant(part, result)


def set_note(part: KitPart, prior: PartResult | None, text: str) -> PartResult:
    if prior is None or prior.number is None:
        raise KitError(f"Roll the {part_name(part)} first.")
    text = text.strip()
    if len(text) > 200:
        raise KitError("The note is over 200 characters.")
    result = prior.model_copy(deep=True)
    result.text = text
    result.possessions = [_note_line(part, result.number, text)]
    return result


def part_complete(part: KitPart, result: PartResult | None) -> bool:
    if not needs_roll(part):
        return True
    step = part.step
    if isinstance(step, ChooseStep):
        return step.up_to or (result is not None and len(result.picks) == step.picks)
    return result is not None


def roll_part(part: KitPart, data: GameData, rng: Optional[random.Random] = None,
              ruleset=None, prior: PartResult | None = None,
              bar: KindredBar = NO_BAR) -> PartResult:
    """Roll one part of a kit, its grants substituted for the part's race
    (:func:`resolve_grant`); the heuristic draws no weapon the kindred's
    ``bar`` refuses."""
    rng = rng or random.Random()
    step = part.step
    if isinstance(step, ItemsStep):
        return PartResult(grants=[_count(g, rng, part.race) for g in step.items],
                          into=step.into)
    if isinstance(step, GoldStep):
        return PartResult(gold=roll(step.dice, rng), into=step.into)
    if isinstance(step, RollStep):
        table = part.tables[step.table]
        result = PartResult()
        for _ in range(step.rolls):
            face = roll(step.die or table.dice(), rng) + step.modifier
            row = table.row_at(face)
            result.picks.append(KitPick(row=row))
            result.grants.extend(g for g in _row_grants(table, row, rng, part.race)
                                 if not (step.ignore_shields and g.shield is not None))
        return result
    if isinstance(step, HeuristicStep):
        return _roll_heuristic(part, data, rng, ruleset, bar)
    if isinstance(step, ChooseStep):
        table = part.tables[step.table]
        result = prior.model_copy(deep=True) if prior is not None else PartResult()
        _check_room(part, result)
        result.picks.append(KitPick(row=table.row_at(roll(table.dice(), rng)), rolled=True))
        return _regrant(part, result, rng)
    if isinstance(step, NoteStep):
        table = part.tables[step.table] if step.table is not None else None
        number = roll(step.die or table.dice(), rng)
        text = ""
        if table is not None:
            text = table.rows[table.row_at(number) - 1].text
        return PartResult(number=number, text=text,
                          possessions=[_note_line(part, number, text)])
    raise KitError(f"cannot roll a {step!r} part")


def assemble(results: Iterable[PartResult], data: GameData) -> QuickKit:
    """Turn the parts' results into one QuickKit, with equip intentions
    (apply_kit() does the actual per-instance equipping later)."""
    kit = QuickKit()
    results = list(results)
    equip = all(r.equip for r in results)
    armours: list[str] = []
    shields: list[str] = []
    for result in results:
        if result.gold and result.into is not None:
            kit.stowed_gold[result.into] = kit.stowed_gold.get(result.into, 0) + result.gold
        else:
            kit.gold += result.gold
        kit.possessions.extend(result.possessions)
        for g in result.grants:
            n = int(g.n)
            if g.ammo is not None:
                kit.ammo.append({"base_id": g.ammo, "count": n})
                continue
            kit.inventory.extend(KitEntry(id=g.item_id, material=g.material, into=result.into)
                                 for _ in range(n))
            if g.armor is not None:
                armours.append(g.armor)
            elif g.shield is not None:
                shields.append(g.shield)

    if not equip:
        return kit

    for armor_id in armours:
        item = data.items.get(armor_id)
        if isinstance(item, Armor) and not item.is_shield:
            kit.equips["armor"] = armor_id
            break

    # main hand: first melee weapon, else first weapon present in inventory.
    weapons = [e.id for e in kit.inventory if isinstance(data.items.get(e.id), Weapon)]
    melee = [i for i in weapons if data.items[i].melee]
    main = (melee or weapons or [None])[0]
    if main is not None:
        kit.equips["main_hand"] = main

    # shield only if a hand remains free (main not two-handed).
    if shields:
        main_item = data.items.get(kit.equips.get("main_hand"))
        used = hand_cost(main_item, gargantua_1h_2h=False) if main_item else 0
        if used < 2:
            kit.equips["off_hand"] = shields[0]
    return kit


def roll_kit(class_id: str, data: GameData,
             rng: Optional[random.Random] = None, ruleset=None,
             bar: KindredBar = NO_BAR, race: Race | None = None) -> QuickKit:
    """A rolled starting kit. Given the hirer's ``ruleset``, a class without a
    kit draws only weapons whose content is in play; given the character's
    kindred ``bar``, none it can't use; given its ``race``, the grants are
    substituted for its size and kit swaps (the race's own kit steps are not
    added)."""
    rng = rng or random.Random()
    results = []
    race = race_for_class(race, class_id, data)
    for part in kit_parts(data, class_id):
        part = replace(part, race=race)
        times = part.step.picks if isinstance(part.step, ChooseStep) else 1
        for _ in range(times):
            results.append(roll_part(part, data, rng, ruleset, bar=bar))
    return assemble(results, data)


def _apply_equips(spec: CharacterSpec, kit: QuickKit, data: GameData) -> None:
    """Equip intentions: for each slot, the first unequipped carried instance
    of the catalog id, through the same class and kindred gates as the sheet's
    equip route (``retainer_equip_gates``: a retainer's, which are a player's
    when the class is known). An item they refuse stays carried."""
    from aose.models.storage import StorageLocation
    from aose.engine.equip import WieldError
    from aose.engine.features import kindred_bar
    from aose.engine.proficiency import retainer_equip_gates

    CARRIED = StorageLocation(kind="carried")
    bar = kindred_bar(spec, data)
    gates = retainer_equip_gates(spec, data)
    allowance = {k: gates[k] for k in ("allowed_weapons", "allowed_armor", "allow_shields")}
    for slot, catalog_id in kit.equips.items():
        item = data.items.get(catalog_id)
        if bar and isinstance(item, Weapon) and bar.refuses(item):
            continue            # carried, never wielded: its kindred can't use it
        target_inst = next(
            (i for i in spec.items
             if i.catalog_id == catalog_id and i.location == CARRIED and i.equip is None),
            None,
        )
        if target_inst is None:
            continue
        try:
            equip_inst(spec, target_inst.instance_id, data=data,
                       slot=slot if slot in ("main_hand", "off_hand") else None, **allowance)
        except (ValueError, WieldError):
            pass


def place_kit(spec: CharacterSpec, kit: QuickKit, data: GameData, *,
              carry_gold: bool = False) -> None:
    """Place a kit on a new character: gear lands where acquired gear lands
    (a kit backpack takes the loose gear in slot mode), except gear whose
    items step names a container (``into``), which lands inside the kit's
    container in every encumbrance mode (DW p19); then equips, then any held
    container (packed away unused when no hand is free), then gold (into its
    container when the gold step names one, unless ``carry_gold``) and notes."""
    from aose.models import CoinStack, Container
    from aose.models.storage import StorageLocation
    from aose.engine.shop import new_container_instance
    from aose.engine.storage import (add_item, auto_stows, held_container_lands_loose,
                                     landing_location, loose_container_location)

    CARRIED = StorageLocation(kind="carried")

    loose: list[tuple[str, str | None, str | None]] = []
    held: list[str] = []
    placed: dict[str, str] = {}      # catalog id -> instance id, the kit's own containers
    for entry in kit.inventory:
        item = data.items.get(entry.id)
        if isinstance(item, Container):
            if item.held:
                held.append(entry.id)
            else:
                inst = new_container_instance(entry.id, data)
                spec.containers.append(inst)
                placed.setdefault(entry.id, inst.instance_id)
            continue
        material = entry.material
        if material is None and isinstance(item, (Weapon, Armor)):
            material = materials.default_material(item, spec.ruleset, data)
        into = entry.into if item is not None and auto_stows(item) else None
        loose.append((entry.id, material, into))

    def inside(catalog_id: str | None) -> StorageLocation | None:
        inst = placed.get(catalog_id) if catalog_id is not None else None
        return StorageLocation(kind="container", id=inst) if inst is not None else None

    merged: dict[tuple[str, str | None, str | None], int] = {}
    for key in loose:
        merged[key] = merged.get(key, 0) + 1
    for (item_id, material, into), count in merged.items():
        loc = inside(into) or landing_location(spec, item_id, count, data)
        add_item(spec, item_id, count, loc, data, material_id=material)
    for grant in kit.ammo:
        count = int(grant["count"])
        add_item(spec, grant["base_id"], count,
                 landing_location(spec, grant["base_id"], count, data), data)

    _apply_equips(spec, kit, data)

    for item_id in held:
        if held_container_lands_loose(spec, item_id, data):
            add_item(spec, item_id, 1, loose_container_location(spec, item_id, data), data)
        else:
            spec.containers.append(new_container_instance(item_id, data))

    gold: dict[StorageLocation, int] = {}
    if kit.gold > 0:
        gold[CARRIED] = kit.gold
    for catalog_id, count in kit.stowed_gold.items():
        if count > 0:
            loc = (None if carry_gold else inside(catalog_id)) or CARRIED
            gold[loc] = gold.get(loc, 0) + count
    for loc, count in gold.items():
        stack = next((c for c in spec.coins if c.denom == "gp" and c.location == loc), None)
        if stack is None:
            spec.coins.append(CoinStack(denom="gp", count=count, location=loc))
        else:
            stack.count += count
    spec.other_possessions.extend(kit.possessions)


def apply_kit(spec: CharacterSpec, kit: QuickKit, data: GameData) -> None:
    """Write a rolled kit onto a retainer's CharacterSpec: its gear is placed as
    a player's kit is (:func:`place_kit`, under the retainer's own encumbrance:
    stowed in its pack in slot mode, Ruling A66), but it carries all its kit
    gold (a belt pouch's too)."""
    place_kit(spec, kit, data, carry_gold=True)
