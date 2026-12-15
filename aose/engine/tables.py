"""Rolling on tables: the books' (``GameData.roll_tables``) and the referee's
own, wandering monster checks, number appearing and treasure types.

Pure apart from dice: every roll lands in the request's dice tray as one named
group (``encounters.throw``), so the app throws and toasts it. A table is found
through ``lookup(table_id)``, so a referee's table can link a book table and the
other way round is never needed here.
"""
from __future__ import annotations

import random
import re
from typing import Callable

from aose.data.loader import GameData
from aose.engine import dice
from aose.engine import encounters
from aose.engine.currency import RATES
from aose.models.tables import RollTable, TreasureRules, die_range, tens_and_units

MAX_DEPTH = 5
# Every roll a top-level roll may make through its linked tables (a chain of
# tables each rolling the next 20 times would otherwise grow 20^depth).
MAX_ROLLS = 200
MAX_COUNT = 500
_NA = re.compile(r"^\s*([^()]*?)\s*(?:\(([^()]*)\))?\s*$")
_GP = re.compile(r"(\d[\d,]*)\s*gp", re.IGNORECASE)

Lookup = Callable[[str], RollTable | None]


class TableError(ValueError):
    pass


def _dice_or_none(text: str | None) -> str | None:
    if not text:
        return None
    try:
        tidy = encounters.check_amount(text.strip())
    except encounters.EncounterError:
        return None
    return None if tidy == "0" else tidy


def number_appearing(printed: str, wilderness: bool = False) -> str | None:
    """The dice to roll from a block's "1d8 (1d20)": the first figure in a
    dungeon, the bracketed one in the wilderness or a lair (RB p120). A
    figure of 0 or none falls back to the other; neither rollable → None."""
    match = _NA.match(printed or "")
    if not match:
        return None
    dungeon, wild = _dice_or_none(match.group(1)), _dice_or_none(match.group(2))
    return (wild or dungeon) if wilderness else (dungeon or wild)


def throw_die(die: str, label: str, rng: random.Random | None = None, outcome=None) -> int:
    """Roll a table's die (``d%`` reads as 1d100) as one labelled tray group."""
    low, high = die_range(die)
    pair = tens_and_units(die)
    if pair:
        r = rng or random.Random()
        start = dice.mark()
        tens, units = dice.draw(pair[0], r), dice.draw(10, r) % 10
        total = (tens - 1) * 10 + units + 1
        dice.group(start, str(die), total, label=label,
                   outcome=f"{tens}/{units}" + (f" — {outcome(total)}" if outcome else ""))
        return total
    notation = str(die).strip().lower().replace(" ", "")
    if notation in ("d%", "1d%", "d100"):
        notation = "1d100"
    if notation.startswith("d"):
        notation = "1" + notation
    with dice.labelled(label):
        total = encounters.throw(notation, rng, outcome=outcome)["total"]
    return max(low, min(high, total))


def roll_count(notation: str, label: str, rng: random.Random | None = None) -> int:
    with dice.labelled(label):
        total = encounters.roll_amount(notation, rng)
    return max(0, min(MAX_COUNT, total))


def roll_table(table: RollTable, lookup: Lookup, data: GameData, *,
               rng: random.Random | None = None, depth: int = 0,
               budget: list[int] | None = None) -> dict:
    """One roll on ``table``: ``{table_id, table_name, roll, text, note,
    monster, count, count_dice, item, then}``. ``monster`` is
    ``{monster_id, name}`` for a catalogue monster or the typed fields of a
    slim one; ``then`` holds the rolls on a linked table. ``budget`` (shared
    down the links) caps the rolls one top-level roll makes at ``MAX_ROLLS``."""
    if budget is None:
        budget = [MAX_ROLLS]
    budget[0] -= 1
    total = throw_die(table.die, table.name, rng)
    entry = next((e for e in table.entries if e.span[0] <= total <= e.span[1]), None)
    if entry is None:
        raise TableError(f"{table.name} has no entry for {total}.")
    result = {"table_id": table.id, "table_name": table.name, "roll": total, "text": entry.text,
              "note": entry.note, "monster": None, "count": None, "count_dice": None,
              "item": None, "then": []}
    count_dice = _dice_or_none(entry.count)
    if entry.monster:
        block = data.bestiary.get(entry.monster)
        name = block.name if block else entry.text
        result["monster"] = {"monster_id": entry.monster if block else None, "name": name}
        if block is not None and entry.variant is not None and entry.variant < len(block.variants):
            result["monster"]["variant"] = entry.variant
        if count_dice is None and block is not None:
            count_dice = number_appearing(block.number_appearing, table.wilderness)
    elif entry.slim:
        result["monster"] = entry.slim.model_dump(exclude_none=True)
    if count_dice:
        name = (result["monster"] or {}).get("name") or entry.text
        result["count_dice"] = count_dice
        result["count"] = roll_count(count_dice, f"{name}: number appearing", rng)
    elif result["monster"] is not None:
        result["count"] = 1
    if entry.item and entry.item in data.items:
        result["item"] = {"id": entry.item, "name": data.items[entry.item].name}
    if entry.table and depth >= MAX_DEPTH:
        # A book's "roll twice again" can keep landing on itself: stop there.
        result["note"] = ((result["note"] + " ") if result["note"] else "") + "(Stopped: too many rolls deep.)"
    elif entry.table:
        linked = lookup(entry.table)
        if linked is None:
            raise TableError(f"{table.name} links a table that is gone ({entry.table}).")
        for _ in range(max(1, min(entry.rolls, 20))):
            if budget[0] <= 0:
                result["note"] = ((result["note"] + " ") if result["note"] else "") + "(Stopped: too many rolls.)"
                break
            result["then"].append(roll_table(linked, lookup, data, rng=rng, depth=depth + 1,
                                             budget=budget))
    return result


def wandering_check(chance: int, sides: int = 6, rng: random.Random | None = None) -> dict:
    """A wandering monster check: an encounter on 1 to ``chance`` of 1d``sides``."""
    if not 1 <= sides <= 100 or not 0 <= chance <= sides:
        raise TableError(f"The chance must be 0 to {sides} in {sides}.")

    def words(total):
        return "encounter!" if total <= chance else "no encounter"

    with dice.labelled(f"Wandering monsters ({chance}-in-{sides})"):
        total = encounters.throw(f"1d{sides}", rng, outcome=words)["total"]
    return {"total": total, "chance": chance, "sides": sides, "encounter": total <= chance}


def _value(lookup: Lookup, data: GameData, how: str | None, rng) -> tuple[int, str]:
    """One gem's or jewel's value: a table roll ("100 gp") or dice in gp."""
    table = lookup(how) if how else None
    if table is not None:
        result = roll_table(table, lookup, data, rng=rng)
        match = next(_GP.finditer(result["text"]), None)   # (not .search: a skill id)
        return (int(match.group(1).replace(",", "")) if match else 0), result["text"]
    if how:
        gp = encounters.roll_amount(how, rng)
        return gp, f"{gp} gp"
    return 0, "value unknown"


def flatten(result: dict) -> list[str]:
    """A table result in words, one line per roll followed."""
    line = result["text"]
    if result.get("count") is not None and result.get("monster"):
        line = f"{result['count']} × {result['monster']['name']}"
    subs = [flatten(sub) for sub in result.get("then", [])]
    if len(subs) == 1 and not result.get("monster"):
        # "Potion" then "Healing" reads as one line: "Potion: Healing".
        return [f"{line}: {subs[0][0]}", *subs[0][1:]]
    return [line] + [text for sub in subs for text in sub]


def roll_treasure(rules: TreasureRules, letter: str, lookup: Lookup, data: GameData, *,
                  individuals: int = 1, rng: random.Random | None = None) -> dict:
    """Roll a treasure type: each row's chance on d%, then its amount. Gems and
    jewellery are valued one by one out of the dice tray (a hoard holds dozens)
    and reported grouped; magic rows roll their linked tables."""
    kind = next((t for t in rules.types if t.letter.upper() == letter.strip().upper()), None)
    if kind is None:
        raise TableError(f"There is no treasure type {letter}.")
    individuals = max(1, min(individuals, 1000)) if kind.individual else 1
    coins: dict[str, int] = {}
    gems: list[int] = []
    jewellery: list[int] = []
    magic: list[dict] = []
    lines: list[str] = []
    for row in kind.rows:
        if row.chance < 100:
            hit = throw_die("1d100", f"Type {kind.letter}: {row.what} ({row.chance}%)", rng,
                            outcome=lambda t, c=row.chance: "found" if t <= c else "none")
            if hit > row.chance:
                continue
        amount = 0
        if row.amount:
            with dice.labelled(f"Type {kind.letter}: {row.what}"):
                amount = encounters.roll_amount(row.amount, rng)
                if individuals > 1:
                    with dice.unrecorded():
                        amount += sum(encounters.roll_amount(row.amount, rng)
                                      for _ in range(individuals - 1))
        if row.what in ("cp", "sp", "ep", "gp", "pp"):
            coins[row.what] = coins.get(row.what, 0) + amount
        elif row.what in ("gems", "jewellery"):
            how = rules.gems if row.what == "gems" else rules.jewellery
            bucket = gems if row.what == "gems" else jewellery
            with dice.unrecorded():
                for _ in range(min(amount, MAX_COUNT)):
                    bucket.append(_value(lookup, data, how, rng)[0])
        else:
            if row.text:
                lines.append(f"Magic: {row.text}")
            for pick in row.rolls:
                table = lookup(pick.table)
                if table is None:
                    raise TableError(f"Treasure type {kind.letter} links a table that is gone.")
                times = pick.count if isinstance(pick.count, int) else roll_count(
                    pick.count, f"Type {kind.letter}: {table.name} rolls", rng)
                for _ in range(max(0, min(times, 20))):
                    magic.append(roll_table(table, lookup, data, rng=rng))
    coin_gp = sum(n * RATES[k] for k, n in coins.items()) / RATES["gp"]
    lines[:0] = [f"{coins[k]:,} {k}" for k in ("pp", "gp", "ep", "sp", "cp") if k in coins]
    if gems:
        lines.append(f"{len(gems)} gems: " + _grouped(gems))
    if jewellery:
        lines.append(f"{len(jewellery)} jewellery: " + _grouped(jewellery))
    for item in magic:
        lines += flatten(item)
    return {"letter": kind.letter, "individuals": individuals, "coins": coins, "gems": gems,
            "jewellery": jewellery, "magic": magic, "lines": lines or ["Nothing."],
            "gp_value": int(coin_gp + sum(gems) + sum(jewellery))}


def _grouped(values: list[int]) -> str:
    counts: dict[int, int] = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    return ", ".join(f"{n} × {v:,} gp" if n > 1 else f"{v:,} gp"
                     for v, n in sorted(counts.items(), reverse=True)) + f" (total {sum(values):,} gp)"
