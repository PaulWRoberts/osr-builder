import random
import re
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Generator, Optional

_DICE_RE = re.compile(r"^\s*(\d+)d(\d+)\s*([+-]\s*\d+)?\s*$")
_NDS_RE = re.compile(r"^\s*(\d+)d(\d+)")

# -- the dice tray -----------------------------------------------------------
# While a tray is open (one per app request, see ``SpaRedirectMiddleware``),
# every real die the engine rolls is recorded as ``{"sides", "value"}`` so the
# front end can replay it as 3D dice landing on the same faces. Table picks with
# an odd number of rows (``1d7``) are not physical dice and are not recorded.
#
# Each roll call (``roll("2d6")``, a hit die, a 3d6 score) is also kept as a
# group ``{"label", "notation", "dice", "total"}`` in ``tray.rolls``, so the app
# can say in words what was rolled ("Hit points: 1d8 → 6"). Routes name a roll
# with ``labelled("…")``; an unnamed roll just shows its notation.
PHYSICAL_SIDES = frozenset({2, 3, 4, 6, 8, 10, 12, 20, 100})


class Tray(list):
    """The dice rolled in one request (``[{sides, value}, …]``) plus ``rolls``,
    one readable group per roll call."""

    def __init__(self):
        super().__init__()
        self.rolls: list[dict] = []
        # A line for the player that is not a roll's readout ("Rolled for the
        # referee"): sent beside the redirect as ``notice``.
        self.notice: Optional[str] = None


_TRAY: ContextVar[Optional[Tray]] = ContextVar("dice_tray", default=None)
_LABEL: ContextVar[Optional[str]] = ContextVar("dice_label", default=None)


@contextmanager
def tray() -> Generator[Tray, None, None]:
    """Record every physical die rolled inside the block into the yielded list."""
    rolled = Tray()
    token = _TRAY.set(rolled)
    try:
        yield rolled
    finally:
        _TRAY.reset(token)


@contextmanager
def labelled(label: str) -> Generator[None, None, None]:
    """Name the rolls made inside the block for the player's readout."""
    token = _LABEL.set(label)
    try:
        yield
    finally:
        _LABEL.reset(token)


def _mark() -> int:
    rolled = _TRAY.get()
    return len(rolled) if rolled is not None else 0


def _group(start: int, notation: str, total: int) -> None:
    """Keep the dice recorded since ``start`` as one readable roll."""
    rolled = _TRAY.get()
    if rolled is None or len(rolled) <= start:   # no tray, or not physical dice
        return
    rolled.rolls.append({"label": _LABEL.get(), "notation": notation,
                         "dice": [d["value"] for d in rolled[start:]], "total": total})


def describe(rolls: list[dict]) -> str:
    """One line for a request's rolls: ``Hit points: 1d8 → 6``,
    ``3d6 → 12 (4 · 2 · 6)``; several rolls are joined with ``; ``. A roll
    with an ``outcome`` (an on-sheet check, ``aose/engine/checks.py``) ends
    with it: ``Save vs Death: 1d20 → 14 — saved (needs 12)``."""
    parts = []
    for r in rolls:
        text = f"{r['notation']} → {r['total']}"
        if len(r["dice"]) > 1:
            text += " (" + " · ".join(str(v) for v in r["dice"]) + ")"
        if r.get("outcome"):
            text += f" — {r['outcome']}"
        parts.append(f"{r['label']}: {text}" if r.get("label") else text)
    return "; ".join(parts)


def mark() -> int:
    """Where the open tray stands now: pass it to :func:`group` after drawing
    dice with :func:`draw` to keep them as one readable roll."""
    return _mark()


def group(start: int, notation: str, total: int, *, label: Optional[str] = None,
          outcome: Optional[str] = None) -> None:
    """Keep the dice drawn since ``start`` as one roll named ``label`` (else
    the ``labelled`` block's name), with what it came to in words."""
    rolled = _TRAY.get()
    if rolled is None or len(rolled) <= start:
        return
    rolled.rolls.append({"label": label or _LABEL.get(), "notation": notation,
                         "dice": [d["value"] for d in rolled[start:]], "total": total,
                         "outcome": outcome})


def draw(sides: int, rng: Optional[random.Random] = None) -> int:
    """One die, recorded in the open tray but kept in no group (see :func:`group`)."""
    return _die(rng or random.Random(), sides)


def notice(text: str) -> None:
    """Tell the player something beside the redirect (no-op without a tray)."""
    rolled = _TRAY.get()
    if rolled is not None:
        rolled.notice = text


@contextmanager
def unrecorded() -> Generator[None, None, None]:
    """Roll inside the block without putting dice in the open tray: background
    generation (a hired retainer's hit dice, kit and spells) the player gets no
    readout for, so 3D dice landing would only puzzle them."""
    token = _TRAY.set(None)
    try:
        yield
    finally:
        _TRAY.reset(token)


def record(sides: int, value: int) -> None:
    """Put one rolled die in the open tray (no-op without one)."""
    rolled = _TRAY.get()
    if rolled is not None and sides in PHYSICAL_SIDES:
        rolled.append({"sides": sides, "value": value})


def _die(r: random.Random, sides: int) -> int:
    value = r.randint(1, sides)
    record(sides, value)
    return value


def dice_range(dice: str) -> tuple[int, int]:
    """The least and greatest totals of NdS or NdS+M notation."""
    m = _DICE_RE.match(dice)
    if not m:
        raise ValueError(f"Invalid dice notation: {dice!r}")
    n, s = int(m.group(1)), int(m.group(2))
    mod = int(m.group(3).replace(" ", "")) if m.group(3) else 0
    return n + mod, n * s + mod


def roll(dice: str, rng: Optional[random.Random] = None) -> int:
    """Roll standard NdS or NdS+M notation."""
    m = _DICE_RE.match(dice)
    if not m:
        raise ValueError(f"Invalid dice notation: {dice!r}")
    n, s = int(m.group(1)), int(m.group(2))
    mod = int(m.group(3).replace(" ", "")) if m.group(3) else 0
    r = rng or random.Random()
    start = _mark()
    total = sum(_die(r, s) for _ in range(n)) + mod
    _group(start, dice.strip().replace(" ", ""), total)
    return total


def _three_d6(r: random.Random) -> list[int]:
    start = _mark()
    faces = [_die(r, 6) for _ in range(3)]
    _group(start, "3d6", sum(faces))
    return faces


def roll_3d6_in_order(rng: Optional[random.Random] = None) -> list[int]:
    r = rng or random.Random()
    return [sum(_three_d6(r)) for _ in range(6)]


def roll_3d6_in_order_detailed(
    rng: Optional[random.Random] = None,
) -> list[list[int]]:
    """Like :func:`roll_3d6_in_order` but keeps the individual dice.

    Returns six lists of three d6 results (the score is their sum). Used by the
    wizard to show what each die rolled; this detail is draft-only and never
    persisted to the character."""
    r = rng or random.Random()
    return [_three_d6(r) for _ in range(6)]


def roll_3d6_detailed(rng: Optional[random.Random] = None) -> list[int]:
    """One ability score's three d6, kept individually (the score is the sum).
    The wizard rolls the six scores one at a time with this."""
    return _three_d6(rng or random.Random())


def hit_die_sides(hit_die: str) -> int:
    """The die size of a ``1dS`` hit die (``"1d8"`` → 8)."""
    m = _NDS_RE.match(hit_die)
    if not m:
        raise ValueError(f"Invalid dice notation: {hit_die!r}")
    return int(m.group(2))


def hp_reroll_floor(sides: int, min_die: int) -> int:
    """Lowest result a hit die may keep: ``min_die`` (3 under "re-roll 1s & 2s"),
    or 1 when the die can't reach it."""
    return min_die if min_die <= sides else 1


def roll_die(sides: int, rng: Optional[random.Random] = None) -> int:
    """One die, recorded in the open tray. The wizard rolls hit dice one press
    at a time with this, so a 1 or 2 is shown and re-rolled by the player."""
    start = _mark()
    value = _die(rng or random.Random(), sides)
    _group(start, f"1d{sides}", value)
    return value


def roll_hp(
    hit_die: str,
    rng: Optional[random.Random] = None,
    *,
    min_die: int = 1,
) -> int:
    """Roll HP from a hit die in one go, with an optional re-roll house rule.
    Used where the player doesn't roll (level-up, retainers); the creation
    wizard rolls a die per press with :func:`roll_die` instead.

    min_die > 1 -> any single-die result below ``min_die`` is re-rolled until it
                   lands at or above it ("re-roll 1s & 2s" uses 3). Silently
                   treated as 1 if the die can't reach ``min_die``.
    """
    m = _NDS_RE.match(hit_die)
    if not m:
        raise ValueError(f"Invalid dice notation: {hit_die!r}")
    n, s = int(m.group(1)), int(m.group(2))

    effective_min = min_die if min_die <= s else 1
    r = rng or random.Random()
    start = _mark()
    total = 0
    for _ in range(n):
        v = r.randint(1, s)
        while v < effective_min:
            v = r.randint(1, s)
        record(s, v)          # only the kept die is shown
        total += v
    _group(start, f"{n}d{s}", total)
    return total
