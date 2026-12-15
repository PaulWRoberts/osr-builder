"""The referee's XP award arithmetic (OSE Advanced Referee's Tome, Awarding XP, pp10–11).

Pure: no persistence, no accounts.  Two sources of XP:

* **Defeated monsters** — each monster is worth the *XP for Defeated Monsters*
  row for its Hit Dice: the base XP plus the bonus XP once per special ability
  (asterisk).  Extraordinary peril treats a monster as one HD category higher;
  a partial award (monsters learnt from, not defeated) is a percentage.
* **Treasure** — 1 XP per 1 gp value of non-magical treasure brought back.
  Under the optional *XP for magic items* rule (a campaign setting), magic
  items gained grant the table's XP too.

Either total is divided evenly between the characters who share it, retainers
included (a retainer's own -50% is applied where its share lands; see
``engine.retainers.grant_retainer_xp``).  Back in town, the whole adventure's
XP is divided once between the survivors (``divide_party_xp``, Referee's Book
p10: "All characters who survive an adventure and return to safety").
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction

# XP for Defeated Monsters (p11): (label, base XP, bonus XP per ability).
_TABLE: tuple[tuple[str, int, int], ...] = (
    ("Less than 1", 5, 1),
    ("1", 10, 3), ("1+", 15, 4),
    ("2", 20, 5), ("2+", 25, 10),
    ("3", 35, 15), ("3+", 50, 25),
    ("4", 75, 50), ("4+", 125, 75),
    ("5", 175, 125), ("5+", 225, 175),
    ("6", 275, 225), ("6+", 350, 300),
    ("7–7+", 450, 400),
    ("8–8+", 650, 550),
    ("9–10+", 900, 700),
    ("11–12+", 1100, 800),
    ("13–16+", 1350, 950),
    ("17–20+", 2000, 1150),
    ("21–21+", 2500, 2000),
)
_LAST = len(_TABLE) - 1          # the 21–21+ row
HIGHER_HD_STEP = 250             # "for each HD above 21, add 250 to the Base and Bonus"
MAX_HD = 1000
MAX_ASTERISKS = 20
MAX_TYPED_XP = 10_000_000     # one foe's typed XP


class XpError(ValueError):
    """A monster or treasure entry the table cannot price."""


@dataclass(frozen=True)
class HitDice:
    hd: int          # whole dice; 0 = less than 1 HD
    plus: bool       # a hit point bonus (the table's "+" rows)
    asterisks: int   # special abilities

    @property
    def notation(self) -> str:
        base = "<1" if self.hd == 0 else str(self.hd)
        return base + ("+" if self.plus and self.hd else "") + "*" * self.asterisks


_HD = re.compile(r"^\s*(?:hd\s*)?(½|1/2|<\s*1|\d+)\s*(?:([+-])\s*(\d*))?\s*(\**)\s*$", re.I)


def parse_hd(text: str) -> HitDice:
    """Read a stat block's Hit Dice: ``4``, ``4+1``, ``2+``, ``3*``, ``5+2**``,
    ``½`` / ``1/2`` / ``<1`` / ``0`` (less than 1 HD), ``1-1`` (less than 1 HD;
    ``N-x`` for larger N counts as N)."""
    match = _HD.match(str(text or ""))
    if not match:
        raise XpError(f"Hit Dice “{text}” are not in a form like 4, 4+1, 3* or ½.")
    dice, sign, amount, stars = match.groups()
    if dice in ("½", "1/2") or dice.startswith("<"):
        hd = 0
    else:
        hd = int(dice)
    if hd > MAX_HD:
        raise XpError(f"Hit Dice must be at most {MAX_HD}.")
    plus = False
    if sign == "+" and (amount == "" or int(amount) > 0):
        plus = hd > 0
    elif sign == "-" and amount and int(amount) > 0 and hd == 1:
        hd = 0      # 1-1: below one full die
    if len(stars) > MAX_ASTERISKS:
        raise XpError(f"At most {MAX_ASTERISKS} special abilities.")
    return HitDice(hd, plus, len(stars))


def hd_row(hd: int, plus: bool) -> int:
    """The table row for ``hd``; above 21 HD the row index keeps counting one per HD."""
    if hd < 1:
        return 0
    if hd <= 6:
        return 2 * hd - 1 + (1 if plus else 0)
    if hd == 7:
        return 13
    if hd == 8:
        return 14
    if hd <= 10:
        return 15
    if hd <= 12:
        return 16
    if hd <= 16:
        return 17
    if hd <= 20:
        return 18
    return _LAST + (hd - 21)


def row_values(row: int) -> tuple[str, int, int]:
    """(label, base XP, bonus XP per ability) of a row, extended past 21 HD."""
    if row <= _LAST:
        return _TABLE[row]
    extra = row - _LAST
    label, base, bonus = _TABLE[_LAST]
    return str(21 + extra), base + HIGHER_HD_STEP * extra, bonus + HIGHER_HD_STEP * extra


def table_rows() -> list[dict]:
    """The book table, for a page that prices monsters as the referee types."""
    return [{"label": label, "base": base, "bonus": bonus} for label, base, bonus in _TABLE]


@dataclass(frozen=True)
class MonsterXp:
    hd: HitDice
    row_label: str
    each: int        # one monster's XP (base + bonus × abilities, peril applied)


def monster_xp(hd: HitDice, peril: bool = False) -> MonsterXp:
    """One monster's XP; extraordinary peril prices it one row higher."""
    row = hd_row(hd.hd, hd.plus) + (1 if peril else 0)
    label, base, bonus = row_values(row)
    return MonsterXp(hd, label, base + bonus * hd.asterisks)


def encounter_xp(monsters: list[dict], partial_pct: int = 100, *, table: bool = True) -> dict:
    """Price an encounter.  ``monsters`` are ``{name, hd, count, peril}``
    (``hd`` as a stat block writes it).  Returns the priced lines and the
    total after the partial award (rounded down).

    With ``table=False`` (a game whose foe XP table isn't to hand) each line
    is ``{name, xp, count}``, ``xp`` the referee's figure for one foe; the
    priced line keeps the table path's shape (``each`` the typed figure, no
    Hit Dice or row)."""
    if type(partial_pct) is not int or not 1 <= partial_pct <= 100:
        raise XpError("The partial award must be a percentage from 1 to 100.")
    lines, subtotal = [], 0
    for number, monster in enumerate(monsters, 1):
        count = monster.get("count", 1)
        if type(count) is not int or not 1 <= count <= 10000:
            raise XpError(f"Monster {number}: the number defeated must be from 1 to 10000.")
        if not table:
            each = monster.get("xp")
            if type(each) is not int or not 0 <= each <= MAX_TYPED_XP:
                raise XpError(f"Give each foe's XP, a whole number from 0 to "
                              f"{MAX_TYPED_XP:,} (foe {number}).")
            name = str(monster.get("name") or "").strip()[:120]
            lines.append({"name": name, "count": count, "each": each, "xp": each * count,
                          "hd": "", "peril": False, "row": ""})
            subtotal += each * count
            continue
        try:
            priced = monster_xp(parse_hd(monster.get("hd", "")), bool(monster.get("peril")))
        except XpError as error:
            raise XpError(f"Monster {number}: {error}") from None
        name = str(monster.get("name") or "").strip()[:120]
        lines.append({"name": name, "hd": str(monster.get("hd")).strip(), "count": count,
                      "peril": bool(monster.get("peril")), "row": priced.row_label,
                      "each": priced.each, "xp": priced.each * count})
        subtotal += priced.each * count
    return {"monsters": lines, "subtotal": subtotal, "partial_pct": partial_pct,
            "total": subtotal * partial_pct // 100}


# XP for Magic Items (optional rule, p11): kind → (label, XP, per).
# ``per`` says what the XP multiplies: "item", "plus" (pluses × count),
# "plus_piece" (ammunition: per plus per piece) or "spell_level".
MAGIC_ITEM_XP: dict[str, tuple[str, int, str]] = {
    "ammunition": ("Ammunition", 25, "plus"),
    "chain_mail": ("Chain mail", 600, "plus"),
    "leather_armour": ("Leather armour", 300, "plus"),
    "misc": ("Miscellaneous item", 2000, "item"),
    "plate_mail": ("Plate mail", 900, "plus"),
    "potion": ("Potion", 250, "item"),
    "protection_scroll": ("Protection scroll", 1000, "item"),
    "ring": ("Ring", 2000, "item"),
    "rod": ("Rod", 4000, "item"),
    "shield": ("Shield", 250, "plus"),
    "spell_scroll": ("Spell scroll", 100, "spell_level"),
    "staff": ("Staff", 5000, "item"),
    "sword": ("Sword", 500, "plus"),
    "wand": ("Wand", 3000, "item"),
    "weapon": ("Weapon", 500, "plus"),
}


def magic_item_xp(kind: str, *, plus: int = 0, count: int = 1, spell_levels: int = 0) -> int:
    """XP for ``count`` magic items of ``kind``.  Armour and weapons count their
    pluses (a shield +2 is 500 XP); ammunition is per plus per piece; a spell
    scroll is per spell level it holds (``spell_levels`` is the scroll's total)."""
    if kind not in MAGIC_ITEM_XP:
        raise XpError("Choose a magic item type.")
    _, xp, per = MAGIC_ITEM_XP[kind]
    if per == "plus":
        if plus < 1:
            raise XpError(f"{MAGIC_ITEM_XP[kind][0]}: give its plus (+1 or more).")
        return xp * plus * count
    if per == "spell_level":
        if spell_levels < 1:
            raise XpError("Spell scroll: give the total level of the spells it holds.")
        return xp * spell_levels * count
    return xp * count


def coins_gp(coins: dict[str, int]) -> int:
    """Whole gp value of a coin purse (rounded down): 1 pp = 5 gp, 1 ep = ½ gp,
    1 sp = 1/10 gp, 1 cp = 1/100 gp, in exact integer arithmetic."""
    cp = (coins.get("pp", 0) * 500 + coins.get("gp", 0) * 100 + coins.get("ep", 0) * 50
          + coins.get("sp", 0) * 10 + coins.get("cp", 0))
    return cp // 100


def split_evenly(total: int, shares: int) -> tuple[int, int]:
    """(each share, XP left over): awarded XP is always divided evenly."""
    if shares < 1:
        raise XpError("Choose at least one character to share the XP.")
    return total // shares, total % shares


DIVISIONS = ("book", "per_fight")


def divide_party_xp(hauls: list[dict], survivors: list[str], division: str = "book") -> dict:
    """Divide an adventure's XP once between the ``survivors`` (Referee's Book
    p10: party XP is divided evenly between the surviving characters,
    retainers included).

    ``hauls`` are ``{"total": int, "participants": [keys]}``.  ``division``:

    * ``book``: the party total ``// len(survivors)`` each; the rest is left over.
    * ``per_fight``: each haul is divided among its participants who survived;
      each person's portions are summed as exact fractions and floored once.
      A haul with no surviving participant is lost.

    Returns ``{"shares": {key: int}, "total", "leftover", "lost"}``: ``shares``
    holds every survivor (some may get 0), ``leftover`` is ``total`` less the
    shares (lost XP included) and ``lost`` the per-fight XP no survivor shared.
    """
    keys = list(dict.fromkeys(survivors))
    if not keys:
        raise XpError("Choose at least one character to share the XP.")
    if division not in DIVISIONS:
        raise XpError("Choose how the XP is divided: by the book or per fight.")
    totals = []
    for number, haul in enumerate(hauls, 1):
        total = haul.get("total")
        if type(total) is not int or total < 0:
            raise XpError(f"XP {number}: the total must be a whole number of 0 or more.")
        totals.append(total)
    party_total = sum(totals)
    lost = 0
    if division == "book":
        each = party_total // len(keys)
        shares = {key: each for key in keys}
    else:
        alive = set(keys)
        portions = {key: Fraction(0) for key in keys}
        for haul, total in zip(hauls, totals):
            takers = [k for k in dict.fromkeys(haul.get("participants") or ()) if k in alive]
            if not takers:
                lost += total
                continue
            portion = Fraction(total, len(takers))
            for key in takers:
                portions[key] += portion
        shares = {key: int(portion) for key, portion in portions.items()}  # floor: never negative
    return {"shares": shares, "total": party_total,
            "leftover": party_total - sum(shares.values()), "lost": lost}
