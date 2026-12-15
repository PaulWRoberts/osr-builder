"""The roll a sheet figure stands for (``aose/engine/checks.py`` on the
figures ``build_sheet`` shows): the sheet's on-sheet dice and the referee's
encounter tracker both roll through :func:`sheet_roll`, so their figures
can't disagree with the sheet."""
from __future__ import annotations

import re

from aose.engine import checks
from aose.models import Ability

KINDS = ("ability", "save", "skill", "table", "column", "turn", "attack", "damage", "dice",
         "spell", "initiative", "surprise", "reaction")
# An ability column that reads as a chance in six (STR's "Open Doors 2-in-6").
IN_SIX = re.compile(r"^(\d)-in-6$")


def attack_row(sheet, index: str, weapon: str):
    """The attack row ``index`` names, checked against the ``weapon`` the
    pressed figure was for: when the sheet has changed since it was shown
    (another tab), the weapon's own row, if it has exactly one."""
    try:
        atk = sheet.attacks[int(index)]
    except (ValueError, IndexError):
        atk = None
    if weapon and (atk is None or atk.weapon_id != weapon):
        rows = [a for a in sheet.attacks if a.weapon_id == weapon]
        atk = rows[0] if len(rows) == 1 else None
    if atk is None:
        raise checks.CheckError("That weapon is no longer in hand.")
    return atk


def encounter_roll(kind: str, sheet, data, modifier: int) -> checks.CheckResult:
    """Initiative (the side's die, or plus the character's modifier under
    individual initiative) or a reaction roll (the game's dice plus the
    character's CHA reaction modifier)."""
    rules = data.game.encounter_rolls
    if rules is None:
        raise checks.CheckError("This game has no encounter rolls.")
    if kind == "initiative":
        if not sheet.individual_initiative:
            # a situational modifier (if any) on the side's die
            return checks.initiative_roll("Party initiative", rules.initiative_die,
                                          modifier or None, side=True,
                                          notes=sheet.initiative_notes)
        return checks.initiative_roll("Initiative", rules.initiative_die,
                                      sheet.initiative_modifier + modifier,
                                      notes=sheet.initiative_notes)
    if kind == "surprise":
        return checks.surprise_roll("Party surprise", rules.surprise_die, rules.surprised_on)
    return checks.reaction_roll("Reaction", rules.reaction_dice,
                                reaction_modifier(sheet, data) + modifier, rules.reaction_table)


def reaction_modifier(sheet, data) -> int:
    """The character's CHA reaction modifier at the sheet's effective CHA."""
    rules = data.game.encounter_rolls
    row = next((a for a in sheet.abilities if a.ability == "CHA"), None)
    if row is None or rules is None:
        return 0
    return checks.reaction_modifier(row.score, data.game.ability_columns.get(Ability.CHA, []),
                                    rules.reaction_column)


def sheet_roll(kind: str, key: str, sheet, data, modifier: int, expr: str,
               weapon: str = "", ammo: str | None = None) -> checks.CheckResult:
    """Make the roll the sheet's figure ``key`` of ``kind`` stands for.
    ``ammo`` (an attack) says what the shot left, in the roll's label."""
    rules = data.game.rolls
    if kind == "dice":
        return checks.free_roll(expr)
    if kind == "spell":
        # key "<spell row modal id>:<index>": one of the spell's dice at the
        # caster level the sheet shows (aose/engine/effects.py)
        hit = next(((row, d) for block in sheet.spell_lists for lvl in block.levels
                    for row in lvl.rows for d in row.dice if d.key == key), None)
        if hit is None:
            raise checks.CheckError("That spell roll is no longer on the sheet.")
        row, d = hit
        return checks.spell_roll(f"{row.display_name}: {d.label}", d.expr, d.note)
    if kind in ("initiative", "surprise", "reaction"):
        return encounter_roll(kind, sheet, data, modifier)
    if kind == "ability":
        row = next((a for a in sheet.abilities if a.ability == key), None)
        if row is None:
            raise checks.CheckError("Unknown ability.")
        return checks.ability_check(f"{row.ability} check", row.score, rules,
                                    data.game.ability_check, modifier)
    if kind == "save":
        row = next((s for s in sheet.saves if s.name == key), None)
        if row is None:
            raise checks.CheckError("Unknown saving throw.")
        return checks.saving_throw(f"Save vs {row.label}", row.modified, rules, modifier)
    if kind == "skill":
        row = next((s for s in sheet.skills or [] if s.id == key), None)
        if row is None:
            raise checks.CheckError("Unknown skill.")
        return checks.skill_check(row.name, row.target, rules, modifier)
    if kind == "table":
        class_id, _, skill_id = key.partition(":")
        view = next((t for t in sheet.skill_tables if t.class_id == class_id), None)
        cell = next((c for c in view.cells if c.id == skill_id), None) if view else None
        if cell is None:
            raise checks.CheckError("Unknown skill.")
        return checks.table_skill_check(cell.name, cell.chance, cell.roll)
    if kind == "turn":
        # key "cleric:2s": a class's turning table, the undead's HD column
        class_id, _, column = key.partition(":")
        view = next((t for t in sheet.turning if t.class_id == class_id), None)
        cell = next((c for c in view.cells if c.id == column), None) if view else None
        if cell is None:
            raise checks.CheckError("Unknown turning.")
        if cell.blocked:
            raise checks.CheckError(cell.blocked)
        return checks.turning_roll(f"Turn undead ({cell.label} HD)", cell.label,
                                  cell.result, view.affected, limited=view.limited)
    if kind == "column":
        # key "STR:Open Doors": an ability-table cell that reads "N-in-6"
        ability, _, label = key.partition(":")
        row = next((a for a in sheet.abilities if a.ability == ability), None)
        cell = next((c for c in row.table if c.label == label), None) if row else None
        match = IN_SIX.match(cell.value) if cell else None
        if match is None:
            raise checks.CheckError("That column isn't rolled.")
        return checks.table_skill_check(cell.label, int(match.group(1)), "in_six")
    # attack / damage: key is the attack row's index, ":thrown" for its thrown use
    index, _, use = key.partition(":")
    atk = attack_row(sheet, index, weapon)
    figure = atk.thrown if use == "thrown" and atk.thrown is not None else atk
    name = atk.name + (f" ({atk.thrown.label})" if figure is not atk else "")
    if kind == "damage":
        return checks.damage_roll(f"{name} damage", figure.damage, modifier)
    label = f"{name} attack" + (f" ({ammo})" if ammo else "")
    return checks.attack_roll(label, sheet.ac_system, sheet.thac0,
                              figure.to_hit_thac0, figure.to_hit_ascending, rules, modifier)
