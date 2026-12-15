"""Retainer pay (OSE Advanced, *Retainers*: *Wages and Upkeep*, *Standard
Rate*, *Shares of Treasure*).

A retainer wants "a guaranteed fee (per day or per adventure) and a share of
treasure recovered (at very least a half share)": ``Retainer.wage_cp`` is the
negotiated fee in copper a day (Dolmenwood's rates run from 2sp, DPB p135),
``Retainer.share`` the share of treasure (OSE ``half`` or ``full``;
Dolmenwood a ``quarter`` to ``full``; ``none`` for a retainer hired on a fee
alone). The pack's ``retainer_terms.shares`` lists the shares on offer, and
:func:`share_unit` the fraction party shares are counted in (OSE halves,
Dolmenwood twelfths). Payloads show gp (``detail.gp_value``).

* :func:`set_terms` changes the terms.
* :func:`daily_bill` and :func:`pay_days` pay the daily fee for a number of
  days, from the employer's Stashed then Carried coins (as the specialists'
  payroll does), into each retainer's own purse (their Carried coins).
* :func:`share_split` divides treasure by the total number of shares, as
  the book's example does: 5 PCs (full shares) and one half-share retainer
  divide 2,750gp by 5.5, so a share is 500gp and the retainer's is 250gp.
  :func:`pay_shares` pays those shares, out of the treasure itself (the
  coins land in the retainer's purse) or from the employer's coins.

In a campaign award the allocation page suggests each retainer's coins by the
same division (``frontend/src/lib/shares.js``); the referee may change them and
the server takes the posted figures (``campaign_routes._allocations``).

Mutators raise :class:`RetainerPayError` (HTTP 400).
"""
from __future__ import annotations

from collections.abc import Collection
from fractions import Fraction
from math import floor

from pydantic import BaseModel

from aose.engine.detail import format_gp, gp_value
from aose.engine.shop import InsufficientFunds, credit_cp, spend_cp_across
from aose.models import CharacterSpec
from aose.models.character import Retainer
from aose.models.game import SHARE_FRACTION, SHARE_LABEL, Offer, ShareId

PAY_FROM = ("stashed", "carried")
SHARES: tuple[ShareId, ...] = ("none", "quarter", "third", "half", "two_thirds", "full")
# The shares OSE offers (PB p116), the default when no pack says otherwise.
OSE_SHARES: tuple[ShareId, ...] = ("half", "full", "none")
MAX_DAYS = 365
MAX_GP = 100_000_000
MAX_WAGE_CP = 100_000_000      # 1,000,000gp a day


def offered_shares(data) -> list[str]:
    """The shares this game's retainers may take, in form order."""
    return list(data.game.retainer_terms.shares)


def share_unit(data) -> int:
    """The fraction party shares are counted in: the lcm of the offered
    shares' denominators (OSE 2: halves; Dolmenwood 12: twelfths)."""
    return data.game.retainer_terms.share_unit


# ── Wage offers (DPB p135) ───────────────────────────────────────────────────

def takes_daily_rate(npc: CharacterSpec) -> bool:
    """A classless retainer (a monster stat block: townsfolk) "expects a
    daily rate of pay"; a classed one asks for a share (DPB p135)."""
    return npc.monster is not None


def offer_terms(npc: CharacterSpec, offer: Offer) -> tuple[int, ShareId]:
    """``(wage_cp, share)`` an offer gives this NPC: the daily rate and no
    share, or no fee and the share."""
    return (offer.wage_cp, "none") if takes_daily_rate(npc) else (0, offer.share)


def default_terms(npc: CharacterSpec, data) -> tuple[int, ShareId]:
    """A new hire's terms: the game's default offer, or no fee and a half
    share where the game has no offers (OSE)."""
    terms = data.game.retainer_terms
    offer = terms.offer(terms.default_offer)
    return offer_terms(npc, offer) if offer is not None else (0, "half")


def offer_of(r: Retainer, data) -> str | None:
    """The id of the offer the retainer's terms match, for its kind (None:
    no offers, or terms set some other way)."""
    for offer in data.game.retainer_terms.offers:
        if offer_terms(r.spec, offer) == (r.wage_cp, r.share):
            return offer.id
    return None


def _with_article(share: str) -> str:
    label = SHARE_LABEL[share]
    return label if share == "none" else f"a {label}"


def choose_share_text(offered: Collection[str]) -> str:
    """"Choose a half share, a full share or no share." for the offered shares."""
    words = [_with_article(s) for s in offered]
    listed = words[0] if len(words) == 1 else ", ".join(words[:-1]) + " or " + words[-1]
    return f"Choose {listed}."


class RetainerPayError(ValueError):
    """A refused pay action (HTTP 400)."""


def get(spec: CharacterSpec, retainer_id: str) -> Retainer:
    for r in spec.retainers:
        if r.id == retainer_id:
            return r
    raise RetainerPayError("No such retainer.")


def name_of(r: Retainer) -> str:
    return r.spec.name or "Retainer"


def terms_for(wage_cp: int, share: str) -> str:
    """"1gp a day · half share", "0.2gp a day · no share", "no fee · full share"."""
    fee = f"{format_gp(wage_cp / 100)}gp a day" if wage_cp else "no fee"
    return f"{fee} · {SHARE_LABEL.get(share, share)}"


def with_terms(retainer: Retainer, terms: dict) -> Retainer:
    """``retainer`` on posted terms: ``{"offer": Offer}`` gives that offer's
    terms for the retainer's kind (DPB p135); otherwise the posted
    ``wage_cp`` and/or ``share``. The one terms path for every hire (the
    quick maker and a for-hire character alike)."""
    offer = terms.get("offer")
    if offer is not None:
        wage_cp, share = offer_terms(retainer.spec, offer)
        return retainer.model_copy(update={"wage_cp": wage_cp, "share": share})
    return retainer.model_copy(update=terms)


def terms_text(r: Retainer) -> str:
    """A retainer's terms (:func:`terms_for`)."""
    return terms_for(r.wage_cp, r.share)


def set_terms(spec: CharacterSpec, retainer_id: str, *, wage_cp: int | None = None,
              share: ShareId | None = None,
              offered: Collection[str] = OSE_SHARES) -> Retainer:
    """Change a retainer's fee (copper a day) and/or share of treasure, one
    of the ``offered`` shares (the pack's ``retainer_terms.shares``)."""
    r = get(spec, retainer_id)
    if wage_cp is not None:
        if not 0 <= wage_cp <= MAX_WAGE_CP:
            raise RetainerPayError("The fee must be between 0 and 1,000,000gp a day.")
    if share is not None and share not in offered:
        raise RetainerPayError(choose_share_text(offered))
    if wage_cp is not None:
        r.wage_cp = wage_cp
    if share is not None:
        r.share = share
    return r


def _pick(spec: CharacterSpec, retainer_ids: list[str] | None) -> list[Retainer]:
    if retainer_ids is None:
        return list(spec.retainers)
    if len(set(retainer_ids)) != len(retainer_ids):
        raise RetainerPayError("Choose each retainer once.")
    return [get(spec, rid) for rid in retainer_ids]


def _spend(spec: CharacterSpec, cp: int) -> dict[str, int]:
    try:
        return spend_cp_across(spec, cp, PAY_FROM)
    except InsufficientFunds as e:
        raise RetainerPayError(f"Not enough coin: {e}.") from None


def _give(r: Retainer, cp: int) -> None:
    """Into the retainer's purse as the fewest gp, sp and cp (a 6sp wage is
    6sp, not 0gp)."""
    if cp > 0:
        credit_cp(r.spec, cp)


# ── Daily fee ────────────────────────────────────────────────────────────────

class WageRow(BaseModel):
    retainer_id: str
    name: str
    wage_gp: int | float  # a day (0.2 for 2sp)
    total_gp: int | float  # wage × days
    total_cp: int = 0


class WageBill(BaseModel):
    days: int
    rows: list[WageRow]
    total_gp: int | float
    total_cp: int = 0


def daily_bill(spec: CharacterSpec, retainer_ids: list[str] | None = None,
               days: int = 1) -> WageBill:
    """The fee for ``days`` days, for every retainer on a fee (or the listed ones)."""
    if not 1 <= days <= MAX_DAYS:
        raise RetainerPayError(f"Pay between 1 and {MAX_DAYS} days.")
    rows = [WageRow(retainer_id=r.id, name=name_of(r), wage_gp=gp_value(r.wage_cp),
                    total_gp=gp_value(r.wage_cp * days), total_cp=r.wage_cp * days)
            for r in _pick(spec, retainer_ids) if r.wage_cp > 0]
    total_cp = sum(r.total_cp for r in rows)
    return WageBill(days=days, rows=rows, total_gp=gp_value(total_cp), total_cp=total_cp)


def pay_days(spec: CharacterSpec, retainer_ids: list[str] | None = None,
             days: int = 1) -> WageBill:
    """Pay ``days`` days' fees from Stashed then Carried into each retainer's
    purse. Short coins change nothing."""
    bill = daily_bill(spec, retainer_ids, days)
    if not bill.rows:
        raise RetainerPayError("No daily fees to pay: set a retainer's fee first.")
    _spend(spec, bill.total_cp)
    for row in bill.rows:
        r = get(spec, row.retainer_id)
        _give(r, row.total_cp)
        r.days_paid += days
        r.wages_paid_cp += row.total_cp
    return bill


# ── Shares of treasure ───────────────────────────────────────────────────────

class ShareRow(BaseModel):
    retainer_id: str
    name: str
    share: str            # quarter … full
    gp: int               # their cut, rounded down to the gp


class ShareSplit(BaseModel):
    treasure_gp: int
    total_shares: float   # 5.5
    per_share_gp: float   # 500.0 (to the cp)
    rows: list[ShareRow]
    total_gp: int         # what the retainers take


def _shares(value, unit: int = 2) -> Fraction:
    """Party shares as a Fraction in multiples of ``1/unit``: OSE halves
    exactly (5, 5.5); with a finer unit, a typed decimal within 0.01 of a
    multiple is that multiple (Dolmenwood: 4.33 is 4⅓)."""
    try:
        f = Fraction(str(value))
    except (ValueError, ZeroDivisionError):
        raise RetainerPayError("Shares must be a number.") from None
    if unit == 2:
        if f < 0 or (f * 2).denominator != 1:
            raise RetainerPayError("Shares come in halves: 1, 1.5, 2…")
        return f
    nearest = Fraction(round(f * unit), unit)
    if f < 0 or abs(f - nearest) > Fraction(1, 100):
        raise RetainerPayError("Shares must be whole, or in halves, thirds or quarters.")
    return nearest


def share_split(spec: CharacterSpec, treasure_gp: int, party_shares,
                retainer_ids: list[str] | None = None, *, unit: int = 2) -> ShareSplit:
    """Divide ``treasure_gp`` by the total number of shares: ``party_shares``
    (everyone else: the player characters' full shares and any other
    employer's retainers) plus each listed retainer's own share."""
    if not 1 <= treasure_gp <= MAX_GP:
        raise RetainerPayError("Say how much treasure there is, in gp.")
    party = _shares(party_shares, unit)
    sharing = [r for r in _pick(spec, retainer_ids) if SHARE_FRACTION[r.share] > 0]
    total = party + sum((SHARE_FRACTION[r.share] for r in sharing), Fraction(0))
    if total <= 0:
        raise RetainerPayError("No one takes a share.")
    per_share = Fraction(treasure_gp) / total
    rows = [ShareRow(retainer_id=r.id, name=name_of(r), share=r.share,
                     gp=floor(per_share * SHARE_FRACTION[r.share])) for r in sharing]
    return ShareSplit(treasure_gp=treasure_gp, total_shares=float(total),
                      per_share_gp=floor(per_share * 100) / 100, rows=rows,
                      total_gp=sum(r.gp for r in rows))


def pay_shares(spec: CharacterSpec, treasure_gp: int, party_shares,
               retainer_ids: list[str] | None = None, *, from_purse: bool = False,
               unit: int = 2) -> ShareSplit:
    """Pay each listed retainer their share of ``treasure_gp`` into their
    purse: out of the treasure itself, or (``from_purse``) from the
    employer's Stashed then Carried coins. Short coins change nothing."""
    split = share_split(spec, treasure_gp, party_shares, retainer_ids, unit=unit)
    if not split.total_gp:
        raise RetainerPayError("No retainer here takes a share of this treasure.")
    if from_purse:
        _spend(spec, split.total_gp * 100)
    for row in split.rows:
        r = get(spec, row.retainer_id)
        _give(r, row.gp * 100)
        r.shares_paid_cp += row.gp * 100
    return split
