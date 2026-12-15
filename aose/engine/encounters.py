"""An encounter's monsters: their combat numbers and the referee's rolls.

Pure apart from rolling (every die goes through ``aose.engine.dice``, so a
request's dice tray replays them). A monster is either a catalogue stat block
(``aose.models.bestiary``) or one the referee types by name and Hit Dice; the
second gets its THAC0 and saves from the monster tables at its Hit Dice, as a
block that prints none does (RB p30–31: monster attack matrix and saving
throws).

Rules used:
- Hit points: a monster's Hit Dice are d8s, "N+x" adds x, "N-x" takes x away,
  and ½ HD is 1d4 or a fixed number of hp (RB p28). Every monster keeps at
  least 1 hp.
- Attack: 1d20; a natural 20 always hits and a natural 1 always misses. The
  roll hits descending AC ``THAC0 - roll`` (ascending: roll + attack bonus,
  for a campaign that reads AC ascending) (PB p239, p244).
- Damage: at least 1 on a hit (PB p239).
- Saving throw: 1d20, saved on the save value or higher (PB p223).
- Morale: 2d6; higher than the morale score and the monster surrenders or
  flees. A score of 2 or 12 never checks: 2 never fights, 12 fights to the
  death (RB p262).
- Surprise (PB p234, DPB p164): each side rolls one die (``surprise_die``)
  and is surprised at or under its chance; a party member surprised only on
  a 1 still acts on any other surprising roll. Both surprised: neither side
  gains the advantage.
- Initiative (PB p234, DPB p164): each side rolls one die, higher first, a
  tie read as the game says. Under individual initiative the referee rolls a
  die for each group of monsters (instances sharing a name).
- Reaction (PB p234, DPB p164): the game's reaction dice plus the speaker's
  CHA modifier, read on the game's reaction table.
"""
from __future__ import annotations

import random
import re

from aose.data.loader import GameData
from aose.engine import checks, dice, monster_stats
from aose.engine import morale as morale_rules
from aose.models.bestiary import BestiaryMonster
from aose.models.game import EncounterRollRules

SAVE_KEYS = ("death", "wands", "paralysis", "breath", "spells")

# A Hit Dice rating: "4", "4+1", "1-1", "3*", "½", "<1", "2+" (stars ignored).
_RATING = re.compile(r"^\s*(½|1/2|<\s*1|\d+)\s*(?:([+-])\s*(\d*))?\s*\**\s*$")
# Damage or hit points: "1d6", "2d4+1", "1d6x10", "3".
_AMOUNT = re.compile(r"^\s*(?:(\d+)d(\d+)\s*([+-]\s*\d+)?\s*(?:[x×]\s*(\d+))?|(\d+))\s*$")
# Damage of two kinds at once: "3d10+1d10" (a bronze golem's fist and its heat).
_SUM = re.compile(r"^\s*\d+d\d+(?:\s*\+\s*\d+d\d+)+\s*([+-]\s*\d+)?\s*$")
_TERMS = re.compile(r"(\d+)d(\d+)")


class EncounterError(ValueError):
    """A Hit Dice rating or dice notation the encounter can't read."""


def parse_rating(hd: str) -> tuple[int, int]:
    """``(whole Hit Dice, adjustment)``: ``"4+1"`` → (4, 1), ``"1-1"`` →
    (1, -1), ``"½"`` / ``"<1"`` → (0, 0). Raises :class:`EncounterError`."""
    m = _RATING.match(str(hd or ""))
    if not m:
        raise EncounterError(f"Hit Dice “{hd}” are not in a form like 4, 4+1, 3* or ½.")
    base, sign, amount = m.groups()
    whole = 0 if base in ("½", "1/2") or base.startswith("<") else int(base)
    adjust = int(amount) if amount else 0
    if whole > 100:
        raise EncounterError("Hit Dice must be at most 100.")
    return whole, (-adjust if sign == "-" else adjust)


def hit_dice(hd: str) -> str:
    """Dice for hit points: ``Nd8`` with the adjustment, ``1d4`` under 1 HD."""
    whole, adjust = parse_rating(hd)
    if whole == 0:
        return "1d4"
    return f"{whole}d8" + (f"{adjust:+d}" if adjust else "")


def check_amount(notation: str) -> str:
    """The notation, tidied, or :class:`EncounterError` if it can't be rolled."""
    text = str(notation or "")
    if _SUM.match(text):
        terms = [(int(n), int(sides)) for n, sides in _TERMS.findall(text)]
        ok = sum(n for n, _ in terms) <= 100 and all(n >= 1 and 1 <= sides <= 1000 for n, sides in terms)
    else:
        m = _AMOUNT.match(text)
        ok = bool(m) and not (m.group(1) and not (1 <= int(m.group(1)) <= 100 and 1 <= int(m.group(2)) <= 1000))
    if not ok:
        raise EncounterError(f"“{notation}” is not dice like 1d6, 2d4+1 or 3.")
    return re.sub(r"\s+", "", text).replace("×", "x")


def throw(notation: str, rng: random.Random | None = None, *, outcome=None,
          minimum: int | None = None) -> dict:
    """Roll damage or hit points (``2d4+1``, ``1d6x10`` or a number) as one
    tray group: ``{notation, dice, total, outcome}``. ``outcome(total)``, when
    given, words the result; ``minimum`` raises a lower total to it ("at
    least 1", a hit's damage)."""
    tidy = check_amount(notation)
    faces: list[int] = []
    start = dice.mark()
    r = rng or random.Random()
    summed = _SUM.match(tidy)
    if summed:
        for n, sides in _TERMS.findall(tidy):
            faces += [dice.draw(int(sides), r) for _ in range(int(n))]
        total = sum(faces) + (int(summed.group(1)) if summed.group(1) else 0)
    else:
        n, sides, mod, times, fixed = _AMOUNT.match(tidy).groups()
        if fixed is not None:
            total = int(fixed)
        else:
            faces = [dice.draw(int(sides), r) for _ in range(int(n))]
            total = (sum(faces) + (int(mod.replace(" ", "")) if mod else 0)) * (int(times) if times else 1)
    notes = []
    if minimum is not None and total < minimum:
        total = minimum
        notes.append(f"at least {minimum}")
    if outcome:
        notes.append(outcome(total))
    words = "; ".join(w for w in notes if w)
    if faces:
        dice.group(start, tidy, total, outcome=words or None)
    return {"notation": tidy, "dice": faces, "total": total, "outcome": words}


def roll_amount(notation: str, rng: random.Random | None = None) -> int:
    return throw(notation, rng)["total"]


def roll_hp(notation: str, rng: random.Random | None = None) -> int:
    return max(1, roll_amount(notation, rng))


def _save_row(hd: str) -> str | int:
    """The saving throw row: under 1 HD (½, or 1-1 as the goblin) saves as a
    normal human, as Monster XP prices it below 1 HD too."""
    whole, adjust = parse_rating(hd)
    return "NH" if whole == 0 or (whole == 1 and adjust < 0) else whole


def table_stats(hd: str, data: GameData) -> dict:
    """THAC0, attack bonus and saves from the monster tables at ``hd``."""
    whole, adjust = parse_rating(hd)
    rating = "½" if whole == 0 else f"{whole}" + ("+" if adjust > 0 else "")
    if whole and adjust > 0:
        rating = f"{whole}+{adjust}"
    attack = monster_stats.attack_for_hd(rating, data)
    return {"thac0": attack.thac0, "attack_bonus": attack.attack_bonus,
            "saves": monster_stats.saves_for_hd(_save_row(hd), data)}


def catalogue_stats(entry: BestiaryMonster, variant: int | None, data: GameData) -> dict:
    """A catalogue monster's numbers, at one of its sizes when it has several."""
    v = entry.variants[variant] if entry.variants and variant is not None else None
    if entry.variants and v is None:
        v = entry.variants[0]
    hd = v.hd if v else entry.hd
    # The block's printed THAC0 and saves hold for every size that prints no
    # THAC0 of its own (a veteran of 1 to 3 HD is THAC0 19 throughout); a block
    # that prints none reads the monster tables at the size's Hit Dice. Only
    # then: a game whose blocks print both may have no monster tables at all.
    thac0 = v.thac0 if v and v.thac0 is not None else entry.thac0
    saves = dict(entry.saves) if entry.saves is not None else None
    if thac0 is None or saves is None:
        derived = table_stats(hd, data)
        thac0 = derived["thac0"] if thac0 is None else thac0
        saves = derived["saves"] if saves is None else saves
    ac = v.ac if v and v.ac is not None else entry.ac
    hp_roll = (v.hp_roll if v else None) or entry.hp_roll or hit_dice(hd)
    return {"hd": hd, "hp_average": v.hp if v else entry.hp, "hp_roll": hp_roll,
            "ac": ac, "thac0": thac0, "attack_bonus": 19 - thac0, "saves": saves,
            "xp": v.xp if v else entry.xp, "morale": entry.morale,
            # the size's own attacks when its damage differs, else the block's
            "routines": v.attacks if v and v.attacks else entry.attacks}


def manual_stats(hd: str, data: GameData) -> dict:
    """A monster the referee typed by Hit Dice: everything from the tables."""
    derived = table_stats(hd, data)
    return {"hd": hd, "hp_roll": hit_dice(hd), **derived}


def ascending(ac: int | None) -> int | None:
    return None if ac is None else monster_stats.ascending_ac(ac)


def _d20(rng, outcome) -> dict:
    start = dice.mark()
    natural = dice.draw(20, rng or random.Random())
    result = outcome(natural)
    dice.group(start, "1d20", natural, outcome=result["outcome"])
    return {"notation": "1d20", "dice": [natural], "total": natural, "natural": natural, **result}


def attack_roll(thac0: int, rng: random.Random | None = None, *, target_ac: int | None = None,
                ascending: bool = False) -> dict:
    """One attack roll. ``hits_ac`` is the best (lowest) descending AC it
    hits and ``hits_aac`` the best ascending one; against ``target_ac`` it
    also says whether it hit. ``ascending``: the campaign reads AC ascending
    (Dolmenwood, OSE's ascending AC option), so ``target_ac`` is ascending and
    the words name the ascending AC alone."""
    def outcome(natural):
        hits_ac = thac0 - natural
        hits_aac = 19 - hits_ac
        result = {"hits_ac": hits_ac, "hits_aac": hits_aac}
        if natural == 20:
            result["auto"], words = "hit", "natural 20, hits"
        elif natural == 1:
            result["auto"], words = "miss", "natural 1, misses"
        else:
            words = f"hits AC {hits_aac}" if ascending else f"hits AC {hits_ac} [{hits_aac}]"
        if target_ac is not None:
            beats = hits_aac >= target_ac if ascending else hits_ac <= target_ac
            result["hit"] = natural == 20 or (natural != 1 and beats)
            words += f"; {'hit' if result['hit'] else 'miss'} vs AC {target_ac}"
        return {**result, "outcome": words}
    return _d20(rng, outcome)


def save_roll(target: int, rng: random.Random | None = None) -> dict:
    def outcome(natural):
        saved = natural >= target
        return {"target": target, "saved": saved,
                "outcome": f"{'saved' if saved else 'failed'} (needs {target})"}
    return _d20(rng, outcome)


def morale_roll(morale: int, rng: random.Random | None = None, *, modifier: int = 0,
                passes: int = 0) -> dict:
    """``holds`` false: it surrenders or flees. No dice (``total`` None,
    ``never`` why) at 2 or 12, or after two passed checks (``morale.py``)."""
    result = morale_rules.morale_check(morale, modifier, passes=passes, rng=rng)
    if not result.dice:
        return {"total": None, "morale": morale, "holds": result.success,
                "never": result.extra["never"]}
    return {"notation": result.notation, "dice": result.dice, "total": result.total,
            "outcome": f"{'holds' if result.success else 'flees or surrenders'} (ML {morale})",
            "morale": morale, "holds": result.success}


# ── turn order (the encounter combat tracker) ──────────────────────────────

def turn_order(combatants: list[dict], initiative: dict[str, int]) -> list[dict]:
    """The combatants (``id``, ``side`` "party" or "monsters", ``down``) in
    the order they act: initiative high to low; those without a value last,
    in list order. A combatant whose value equals one on the other side is
    marked ``tied``: the sides act at once, or the referee rolls again (PB p238,
    DPB p165). Each comes back with
    its ``initiative`` (None when unset)."""
    rows = [{**c, "initiative": initiative.get(c["id"])} for c in combatants]
    ordered = sorted(enumerate(rows), key=lambda pair: (
        pair[1]["initiative"] is None, -(pair[1]["initiative"] or 0), pair[0]))
    sides: dict[int, set] = {}
    for row in rows:
        if row["initiative"] is not None:
            sides.setdefault(row["initiative"], set()).add(row["side"])
    return [{**row, "tied": row["initiative"] is not None and len(sides[row["initiative"]]) > 1}
            for _, row in ordered]


def next_turn(order: list[dict], turn: str | None) -> tuple[str | None, bool]:
    """Whose turn follows ``turn`` in ``order`` (from :func:`turn_order`),
    skipping anyone down: ``(id, wrapped)``, ``wrapped`` when the order ran
    out and a new round begins. ``(None, False)`` when nobody can act."""
    standing = [c["id"] for c in order if not c["down"]]
    if not standing:
        return None, False
    ids = [c["id"] for c in order]
    if turn not in ids:
        return standing[0], False
    for c in order[ids.index(turn) + 1:]:
        if not c["down"]:
            return c["id"], False
    return standing[0], True


# ── opening an encounter: surprise, initiative, reaction ───────────────────

def _side_die(label: str, sides: int, rng, modifier: int = 0, outcome=None) -> dict:
    """One side's die as its own tray group: ``{label, notation, dice, total, outcome}``."""
    start = dice.mark()
    rolled = dice.draw(sides, rng or random.Random())
    total = rolled + modifier
    notation = f"1d{sides}" + (f"{modifier:+d}" if modifier else "")
    words = outcome(rolled) if outcome else ""
    dice.group(start, notation, total, label=label, outcome=words or None)
    return {"label": label, "notation": notation, "dice": [rolled], "total": total,
            "outcome": words}


def surprise_both(rules: EncounterRollRules, party_on: int, monsters_on: int,
                  rng: random.Random | None = None) -> dict:
    """Both sides' surprise rolls. ``party``/``monsters``: the roll; ``*_surprised``;
    ``summary`` in words. ``late``: the party is surprised by a roll above 1,
    so anyone surprised only on a 1 still acts."""
    sides = rules.surprise_die
    def words(chance):
        return lambda n: "surprised" if n <= chance else "not surprised"
    party = _side_die("Party surprise", sides, rng, outcome=words(party_on))
    monsters = _side_die("Monsters surprise", sides, rng, outcome=words(monsters_on))
    p, m = party["total"] <= party_on, monsters["total"] <= monsters_on
    if p and m:
        summary = "both sides surprised: neither gains the advantage"
    elif p:
        summary = "the party is surprised: the monsters get a free round"
    elif m:
        summary = "the monsters are surprised: the party gets a free round"
    else:
        summary = "neither side is surprised"
    late = p and party["total"] > 1
    if late:
        summary += " (anyone surprised only on a 1 still acts)"
    return {"party": party, "monsters": monsters, "party_surprised": p,
            "monsters_surprised": m, "late": late, "summary": summary}


def initiative_both(rules: EncounterRollRules, monster_modifier: int = 0,
                    rng: random.Random | None = None) -> dict:
    """Each side's initiative die; ``first`` is ``party``, ``monsters`` or ``tie``."""
    party = _side_die("Party initiative", rules.initiative_die, rng)
    monsters = _side_die("Monsters initiative", rules.initiative_die, rng, monster_modifier)
    if party["total"] > monsters["total"]:
        first, summary = "party", "the party acts first"
    elif monsters["total"] > party["total"]:
        first, summary = "monsters", "the monsters act first"
    else:
        first, summary = "tie", f"tied: {rules.initiative_tie}"
    return {"party": party, "monsters": monsters, "first": first, "summary": summary}


def initiative_groups(rules: EncounterRollRules, groups: list[str], monster_modifier: int = 0,
                      rng: random.Random | None = None) -> dict:
    """Individual initiative: a die for each group of monsters, in the order
    given. ``order``: the groups highest first (ties keep their order)."""
    rolls = [_side_die(f"{name} initiative", rules.initiative_die, rng, monster_modifier)
             for name in groups]
    order = sorted(rolls, key=lambda r: -r["total"])
    summary = ", ".join(f"{r['label'].removesuffix(' initiative')} {r['total']}" for r in order)
    return {"groups": rolls, "order": [r["label"].removesuffix(" initiative") for r in order],
            "summary": summary}


def reaction(rules: EncounterRollRules, modifier: int = 0,
             rng: random.Random | None = None) -> dict:
    """The monsters' reaction: the game's dice plus ``modifier``, read on its table."""
    result = checks.reaction_roll("Reaction", rules.reaction_dice, modifier, rules.reaction_table, rng)
    return {"label": result.label, "notation": result.notation, "dice": result.dice,
            "total": result.total, "outcome": result.outcome}
