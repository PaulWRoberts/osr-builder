"""d6 skills: each skill's target number, from pack data alone.

A skill succeeds on a d6 roll at or above its *target*, so lower is better.
The game profile (``data.game.skills``) sets the unimproved target
(``base_target``), the best a target may reach (``floor``), how a target reads
(``display``) and the skills every character has (``general``). A class may
carry a ``skills`` block: its own skills, a printed table of targets by level,
and expertise points that lower a target by one each (``base_target − points``,
replacing the table while expertise is in force).

Where a skill comes from more than one place (a class block and the general
list, or two classes) the best (lowest) target wins. ``skill:<id>`` modifiers
then shape the headline in the saves order: the last ``set``, then ``add``
(negated: a +1 lowers the target), then ``set_min``/``set_max`` in list order,
and finally the profile floor. Every relevant modifier, of any op, is also a
breakdown line (``SkillLine.effect`` reads it in the pack's display: "Target 4
or better", "+1-in-6"); a conditional one is a breakdown line only, as
Dolmenwood's "Survival 5 when foraging".

Pure and cycle-free: imports models, the loader, ``features`` and ``sources``
only. ``level_choices`` imports this module, never the reverse.
"""
from __future__ import annotations

from pydantic import BaseModel

from aose.data.loader import GameData
from aose.models import CharacterSpec, CharClass, ClassEntry, ClassSkills, Modifier
from aose.models.omit import OmitWhen
from aose.models.skill import SkillDisplay

from .features import all_modifiers
from .sources import rule_applies


class SkillLine(BaseModel):
    source: str          # feature or item name
    effect: str          # what it does, in the pack's display (``line_effect``)
    conditional: bool    # True when the modifier carries a condition
    note: str            # the condition, "_" read as a space ("" when unconditional)


class SkillRow(OmitWhen):
    omit_when = {"next_note": None, "when": None}

    id: str
    name: str
    base: int                  # the merged target before modifiers
    target: int                # the headline
    display: str
    base_display: str
    # The unimproved target ("1-in-6") for a row whose class spends expertise
    # points on it; base_display then already counts those points. None otherwise.
    start_display: str | None
    class_id: str | None       # the class whose expertise points raise this skill
    points: int                # that class's points in it (0 when none)
    next_display: str | None   # the headline with one more point; None when none can go in
    # A63: why a point would leave the headline where it is (a kindred's
    # set_max is better): "no change until above Elf Target 5". None otherwise.
    next_note: str | None = None
    # The condition the headline holds under, when only a conditional grant
    # gives the skill at all ("underground"); None otherwise.
    when: str | None = None
    lines: list[SkillLine]


def format_target(target: int, display: SkillDisplay) -> str:
    """``"chance"``: the d6 chance (target 4 is "3-in-6"); ``"target"``: "Target 4"."""
    if display == "chance":
        return f"{max(0, 7 - target)}-in-6"
    return f"Target {target}"


def line_effect(op: str, value: int, display: SkillDisplay) -> str:
    """What one ``skill:<id>`` modifier does, read in the pack's display.
    ``add`` +N lowers the target by N ("+1-in-6" or "Target −1"); ``set`` puts
    it at a value; ``set_max`` is a best-of ("Target 4 or better") and
    ``set_min`` a cap ("Target 3 at best")."""
    if op == "add":
        if display == "chance":
            return f"{'+' if value >= 0 else '−'}{abs(value)}-in-6"
        return f"Target {'−' if value >= 0 else '+'}{abs(value)}"
    shown = format_target(value, display)
    return {"set_max": f"{shown} or better", "set_min": f"{shown} at best"}.get(op, shown)


def _in_play(spec: CharacterSpec, rule: str | None) -> bool:
    return rule is None or rule_applies(spec, rule)


def blocks_in_force(spec: CharacterSpec, data: GameData) -> list[tuple[ClassEntry, CharClass]]:
    """Each of the character's classes (in order) whose ``skills`` block is in
    play: it has one, and its ``requires_rule`` is None or applies."""
    out: list[tuple[ClassEntry, CharClass]] = []
    for entry in spec.classes:
        cls = data.classes.get(entry.class_id)
        if cls is not None and cls.skills is not None and _in_play(spec, cls.skills.requires_rule):
            out.append((entry, cls))
    return out


def expertise_in_force(block: ClassSkills, spec: CharacterSpec) -> bool:
    """The block has expertise, and its ``requires_rule`` is None or applies."""
    return block.expertise is not None and _in_play(spec, block.expertise.requires_rule)


def expertise_earned(block: ClassSkills, level: int, base_target: int) -> int:
    """Points earned by ``level``: ``start`` plus ``per_level`` for each level
    after the first, capped at what would take every skill to the floor (so a
    character with nothing left to raise is owed nothing)."""
    exp = block.expertise
    if exp is None:
        return 0
    return min(exp.start + exp.per_level * (level - 1),
               len(block.skills) * (base_target - exp.floor))


def points_spent(spec: CharacterSpec, class_id: str) -> int:
    return sum(spec.expertise_points.get(class_id, {}).values())


def spend_point(spec: CharacterSpec, data: GameData, class_id: str, skill_id: str) -> None:
    """Put one of ``class_id``'s expertise points into ``skill_id``, mutating
    ``spec``. Raises ``ValueError`` (changing nothing) when the class has no
    points to spend, the skill isn't in its block, or the skill can't go lower
    than its expertise floor. Points are never taken back."""
    found = next(((entry, cls) for entry, cls in blocks_in_force(spec, data)
                  if cls.id == class_id), None)
    base_target = data.game.skills.base_target
    if (found is None or not expertise_in_force(found[1].skills, spec)
            or expertise_earned(found[1].skills, found[0].level, base_target)
            - points_spent(spec, class_id) <= 0):
        raise ValueError("No skill points to spend for that class.")
    block = found[1].skills
    if skill_id not in {s.id for s in block.skills}:
        raise ValueError("Unknown skill.")
    held = spec.expertise_points.get(class_id, {})
    points = held.get(skill_id, 0)
    if base_target - points - 1 < block.expertise.floor:
        raise ValueError("That skill is already at its best.")
    spec.expertise_points[class_id] = {**held, skill_id: points + 1}


def spread_unspent(spec: CharacterSpec, data: GameData) -> None:
    """Spend every remaining expertise point, for a retainer that has no player
    to choose. Each point goes to the raisable skill (one ``spend_point`` would
    accept) with the fewest points in that class, ties in block order. Draws no
    rng. Does nothing when the rule is off or nothing can be raised."""
    base_target = data.game.skills.base_target
    for entry, cls in blocks_in_force(spec, data):
        block = cls.skills
        if not expertise_in_force(block, spec):
            continue
        remaining = (expertise_earned(block, entry.level, base_target)
                     - points_spent(spec, cls.id))
        for _ in range(max(0, remaining)):
            held = spec.expertise_points.get(cls.id, {})
            raisable = [s.id for s in block.skills
                        if base_target - held.get(s.id, 0) - 1 >= block.expertise.floor]
            if not raisable:
                break
            spend_point(spec, data, cls.id, min(raisable, key=lambda i: held.get(i, 0)))


def _table_row(block: ClassSkills, level: int) -> dict[str, int] | None:
    """The printed row for the greatest level at or below ``level``."""
    reached = [lv for lv in block.targets if lv <= level]
    return block.targets[max(reached)] if reached else None


def _headline(start: int, mods: list[Modifier], floor: int) -> int:
    uncond = [m for m in mods if m.condition is None]
    target = start
    sets = [m.value for m in uncond if m.op == "set"]
    if sets:
        target = sets[-1]
    target -= sum(m.value for m in uncond if m.op == "add")
    for m in uncond:
        if m.op == "set_min":
            target = max(target, m.value)
        elif m.op == "set_max":
            target = min(target, m.value)
    return max(floor, target)


def _kindred_name(spec: CharacterSpec, data: GameData, m: Modifier) -> str:
    """The kindred's name when its own feature grants ``m``, else ``m``'s source."""
    race = data.races.get(spec.race_id) if spec.race_id else None
    if race is not None and m.source in {f.name for f in race.features}:
        return race.name
    return m.source or "another source"


def skills_detail(spec: CharacterSpec, data: GameData) -> list[SkillRow] | None:
    """One row per skill the character has, in first-seen order: the class
    blocks in force (class order, then block order), then the profile's
    general skills. ``None`` when there are none."""
    rules = data.game.skills
    names: dict[str, str] = {}
    base: dict[str, int] = {}
    # skill id -> (class id, its points, its class target, its expertise floor)
    owner: dict[str, tuple[str, int, int, int]] = {}

    def source(skill_id: str, name: str, target: int) -> None:
        names.setdefault(skill_id, name)
        base[skill_id] = min(base.get(skill_id, target), target)

    for entry, cls in blocks_in_force(spec, data):
        block = cls.skills
        expert = expertise_in_force(block, spec)
        row = None if expert else _table_row(block, entry.level)
        held = spec.expertise_points.get(cls.id, {})
        for skill in block.skills:
            if expert:
                points = held.get(skill.id, 0)
                target = rules.base_target - points
                owner.setdefault(skill.id, (cls.id, points, target, block.expertise.floor))
            elif row is not None:
                target = row[skill.id]
            else:
                target = rules.base_target
            source(skill.id, skill.name, target)
    # A class's printed table (percentile thieves) carries its own column for
    # a general skill (Hear noise "1–2"), so the general row gives way to it.
    tabled = {cell.id for view in skill_tables(spec, data) for cell in view.cells}
    granted = [s for s in rules.general if s.granted and s.id not in names]
    for skill in rules.general:
        if skill.id not in names and not skill.granted and skill.id not in tabled:
            source(skill.id, skill.name, rules.base_target)
    if not names and not granted:
        return None

    mods = all_modifiers(spec, data)
    # A granted skill starts at no chance at all (one past the unimproved
    # target) and has a row only when some modifier names it.
    for skill in granted:
        if skill.id not in tabled and any(m.target == f"skill:{skill.id}" for m in mods):
            source(skill.id, skill.name, rules.base_target + 1)
    if not names:
        return None
    rows: list[SkillRow] = []
    for skill_id, name in names.items():
        relevant = [m for m in mods if m.target == f"skill:{skill_id}"]
        target = _headline(base[skill_id], relevant, rules.floor)
        when = None
        if target > rules.base_target:
            # Only conditional grants: the headline is the best of them, read
            # with its condition ("3-in-6 underground").
            best = min((m for m in relevant if m.condition is not None
                        and m.op in ("set", "set_max")), key=lambda m: m.value, default=None)
            if best is not None:
                target = max(rules.floor, best.value)
                when = best.note or best.condition.replace("_", " ")
        class_id, points, class_target, floor = owner.get(skill_id, (None, 0, 0, 0))
        next_display = next_note = None
        if class_id is not None and class_target - 1 >= floor:
            raised = _headline(min(base[skill_id], class_target - 1), relevant, rules.floor)
            next_display = format_target(raised, rules.display)
            cap = next((m for m in relevant if m.op == "set_max" and m.condition is None
                        and m.value == raised), None)
            if raised == target and cap is not None:
                next_note = (f"no change until above {_kindred_name(spec, data, cap)} "
                             f"{format_target(cap.value, rules.display)}")
        rows.append(SkillRow(
            id=skill_id, name=name, base=base[skill_id], target=target,
            display=format_target(target, rules.display),
            base_display=format_target(base[skill_id], rules.display),
            start_display=(format_target(rules.base_target, rules.display)
                           if class_id is not None else None),
            class_id=class_id, points=points, next_display=next_display,
            next_note=next_note, when=when,
            lines=[SkillLine(source=m.source or "—",
                             effect=line_effect(m.op, m.value, rules.display),
                             conditional=m.condition is not None,
                             note=(m.note or m.condition.replace("_", " "))
                             if m.condition else "")
                   for m in relevant],
        ))
    return rows


# ── printed skills tables (percentile thief skills and the like) ───────────
#
# A class's ``skill_table`` is the book's "… Skills Chance of Success" table
# (PB p66) as data. The sheet shows the row for the class's Level the way the
# book prints it (CS 87, HN 1–2) and each value rolls: a percentage on d% at
# or under it, an in-six value on 1d6 within 1..N, and a "none" column (the
# assassin's AS) is read, not rolled. No ``skill:<id>`` modifier touches a
# table value: those shape the d6 skills above.

class TableSkillCell(BaseModel):
    id: str
    name: str
    short: str
    roll: str              # "percent" | "in_six" | "none"
    value: int             # the printed value at this Level
    chance: int            # what a roll is judged against (``cap`` applied)
    display: str           # as the book prints it: "87", "1–2", "−1"


class SkillTableView(BaseModel):
    class_id: str
    name: str              # "Thief Skills"
    level: int             # the class's Level the row is for
    feature: str | None    # the explaining class feature's name, for its card
    cells: list[TableSkillCell]


def table_display(roll: str, value: int) -> str:
    """A table value as the book prints it: ``87``, ``1–2`` (``1`` alone for
    1-in-6, ``—`` for none), ``−1`` or ``0`` for a column read as a modifier."""
    if roll == "in_six":
        return "—" if value <= 0 else ("1" if value == 1 else f"1–{value}")
    if roll == "none":
        return f"−{abs(value)}" if value < 0 else str(value)
    return str(value)


def skill_tables(spec: CharacterSpec, data: GameData) -> list[SkillTableView]:
    """One view per class of the character whose printed skills table is in
    play (none while its ``excluded_when_rule`` applies), at the class's Level."""
    out: list[SkillTableView] = []
    for entry in spec.classes:
        cls = data.classes.get(entry.class_id)
        table = cls.skill_table if cls is not None else None
        if table is None or entry.level < 1:
            continue
        if table.excluded_when_rule and rule_applies(spec, table.excluded_when_rule):
            continue
        row = table.levels[max(lv for lv in table.levels if lv <= entry.level)]
        feature = next((f.name for f in cls.features if f.id == table.feature), None)
        cells = []
        for skill in table.skills:
            value = row[skill.id]
            chance = min(value, skill.cap) if skill.cap is not None else value
            cells.append(TableSkillCell(id=skill.id, name=skill.name, short=skill.short,
                                        roll=skill.roll, value=value, chance=chance,
                                        display=table_display(skill.roll, value)))
        out.append(SkillTableView(class_id=cls.id, name=table.name, level=entry.level,
                                  feature=feature, cells=cells))
    return out
