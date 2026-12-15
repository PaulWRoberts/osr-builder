"""Stronghold planner (OSE Advanced, *Strongholds*, pp123–127).

Pure derivations over ``CharacterSpec.strongholds`` and the book data in
``data/<game>/strongholds.yaml`` (``GameData.strongholds``):

* :func:`line_cost` prices one plan line: a table structure, a length of wall
  or moat, delving sections, a designed tower or bastion, an interior feature
  or a referee-priced item.
* :func:`estimate` adds a plan up the way the book's worked example does (p123):
  structures (less the town discount), interior (+25% or itemised), the
  *value*; the *price* paid (the class's discount, e.g. a cleric in favour at
  half); days (one per 500gp of value, rounded down); engineers (one per
  100,000gp of value, rounded up, unless the referee waives them); months and
  engineers' wages.
* Mutators edit a stronghold in place and raise :class:`StrongholdError`.

A table tower keeps its list price; a designed tower is always priced by the
formula (a designed 20' × 30' tower is 16,000gp, the listed small tower
15,000gp). Strongholds are records, not storage locations.
"""
from __future__ import annotations

import math
import uuid
from fractions import Fraction
from dataclasses import dataclass

from pydantic import BaseModel, TypeAdapter, ValidationError

from aose.data.loader import GameData
from aose.models import CharacterSpec
from aose.models.stronghold import (
    InteriorLine, OtherLine, PlanLine, RunLine, Stronghold, StrongholdGrant,
    StrongholdRules, StructureLine, TowerLine, DelvingLine,
)


class StrongholdError(ValueError):
    """A refused stronghold edit (HTTP 400)."""


_LINE = TypeAdapter(PlanLine)
_SETTINGS = ("name", "site", "site_note", "interior", "in_favour", "engineers_waived", "notes")
# What may still change once a stronghold is built.
_SETTINGS_WHEN_BUILT = ("name", "site_note", "notes")
# Settings that change the job itself, and so clear a referee's waiver.
_SETTINGS_RESIZE = ("site", "interior")


def rules(data: GameData) -> StrongholdRules:
    if data.strongholds is None:
        raise StrongholdError("Stronghold data is not loaded.")
    return data.strongholds


# ── Pricing one line ─────────────────────────────────────────────────────────

def _tenths(value: int, what: str) -> None:
    if value % 10:
        raise StrongholdError(f"{what} must be a multiple of 10'.")


def wall_cost_per_100ft(height_ft: int, r: StrongholdRules) -> int:
    w = r.constants.wall
    _tenths(height_ft, "A wall's height")
    if not w.base_height_ft <= height_ft <= w.max_height_ft:
        raise StrongholdError(
            f"A castle wall is {w.base_height_ft}' to {w.max_height_ft}' high.")
    if height_ft == w.base_height_ft:
        return w.base_gp
    return w.step_gp + w.extra_per_10ft_gp * (height_ft - w.step_height_ft) // 10


def tower_cost(diameter_ft: int, height_ft: int, bastion: bool, r: StrongholdRules) -> int:
    """One designed tower (p126): each 10' up to the base diameter costs
    200gp × the diameter, each 10' above it 400gp × the diameter; a bastion
    is half (rounded up)."""
    t = r.constants.tower
    _tenths(diameter_ft, "A tower's base diameter")
    _tenths(height_ft, "A tower's height")
    if height_ft > t.max_height_factor * diameter_ft:
        raise StrongholdError(
            f"A tower can be at most {t.max_height_factor} × its base diameter high "
            f"({t.max_height_factor * diameter_ft}').")
    low = min(height_ft, diameter_ft) // 10
    high = max(0, height_ft - diameter_ft) // 10
    cost = low * t.low_gp * diameter_ft + high * t.high_gp * diameter_ft
    return math.ceil(cost * Fraction(str(t.bastion_factor))) if bastion else cost


def line_cost(line, r: StrongholdRules) -> int:
    """The gp of one line before any town discount. Raises StrongholdError for
    sizes or ids the book does not allow."""
    if isinstance(line, StructureLine):
        s = r.structure(line.structure_id)
        if s is None or s.per != "each":
            raise StrongholdError(f"Unknown structure {line.structure_id!r}.")
        return s.cost_gp * line.count
    if isinstance(line, RunLine):
        s = r.structure(line.structure_id)
        if s is None or s.per != "100ft":
            raise StrongholdError("Choose a castle wall or a moat.")
        _tenths(line.length_ft, "A length")
        if line.structure_id == r.wall_id:
            if line.height_ft is None:
                raise StrongholdError("Give the wall's height.")
            per_100 = wall_cost_per_100ft(line.height_ft, r)
        else:
            if line.height_ft is not None:
                raise StrongholdError(f"A {s.name.lower()} has no height.")
            per_100 = s.cost_gp
        return math.ceil(Fraction(per_100 * line.length_ft, 100))
    if isinstance(line, DelvingLine):
        s = next((x for x in r.structures if x.per == "section"), None)
        if s is None:
            raise StrongholdError("No delving price is loaded.")
        return s.cost_gp * line.sections
    if isinstance(line, TowerLine):
        return tower_cost(line.diameter_ft, line.height_ft, line.bastion, r) * line.count
    if isinstance(line, InteriorLine):
        f = r.feature(line.feature_id)
        if f is None:
            raise StrongholdError(f"Unknown interior feature {line.feature_id!r}.")
        if line.secret and not f.can_be_secret:
            raise StrongholdError(f"A {f.name.lower()} cannot be made secret.")
        return f.cost_gp * line.count * (5 if line.secret else 1)
    if isinstance(line, OtherLine):
        return line.cost_gp
    raise StrongholdError("Unknown plan line.")


def line_material(line, r: StrongholdRules) -> str | None:
    """stone / wood for the town discount; None for interior and other lines."""
    if isinstance(line, (StructureLine, RunLine)):
        s = r.structure(line.structure_id)
        return s.material if s else None
    if isinstance(line, DelvingLine):
        s = next((x for x in r.structures if x.per == "section"), None)
        return s.material if s else "stone"
    if isinstance(line, TowerLine):
        return "stone"
    return None


def is_structure_line(line) -> bool:
    return isinstance(line, (StructureLine, RunLine, DelvingLine, TowerLine))


def discounted_cost(line, st: Stronghold, r: StrongholdRules) -> int:
    """The line's gp after the town discount (only structure lines in a town)."""
    cost = line_cost(line, r)
    if st.site == "town" and is_structure_line(line):
        material = line_material(line, r)
        rate = Fraction(str(r.constants.town_discount.get(material, 0))) if material else 0
        return math.ceil(cost * (1 - rate))
    return cost


# ── Class grants ─────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class GrantInfo:
    grant: StrongholdGrant
    class_id: str
    class_name: str
    level: int
    reached: bool


def stronghold_grants(spec: CharacterSpec, data: GameData) -> list[GrantInfo]:
    """Every stronghold grant among the character's classes, with whether the
    class has reached its level."""
    out: list[GrantInfo] = []
    for entry in spec.classes:
        cls = data.classes.get(entry.class_id)
        if cls is None:
            continue
        for f in cls.features:
            if f.stronghold is not None:
                out.append(GrantInfo(f.stronghold, cls.id, cls.name, f.gained_at_level,
                                     entry.level >= f.gained_at_level))
    return out


def stronghold_level(spec: CharacterSpec, data: GameData) -> GrantInfo | None:
    """The earliest grant (lowest level) among the character's classes."""
    grants = stronghold_grants(spec, data)
    return min(grants, key=lambda g: g.level) if grants else None


def best_price_grant(spec: CharacterSpec, data: GameData) -> GrantInfo | None:
    """The reached grant with the lowest price factor, if any is below 1."""
    reached = [g for g in stronghold_grants(spec, data)
               if g.reached and g.grant.price_factor < 1]
    return min(reached, key=lambda g: g.grant.price_factor) if reached else None


def discount_grant(spec: CharacterSpec, data: GameData) -> GrantInfo | None:
    """A grant with a price factor below 1, reached or not (the planner shows
    the in-favour toggle for it)."""
    grants = [g for g in stronghold_grants(spec, data) if g.grant.price_factor < 1]
    if not grants:
        return None
    return min(grants, key=lambda g: (not g.reached, g.grant.price_factor))


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def below_level_note(spec: CharacterSpec, data: GameData) -> str:
    """The p123 note when no class has reached its stronghold level yet."""
    grants = stronghold_grants(spec, data)
    if not grants or any(g.reached for g in grants):
        return ""
    first = min(grants, key=lambda g: g.level)
    return (f"{first.class_name}s build a stronghold at {_ordinal(first.level)} level. "
            "Until then the referee may refuse, or allow it without followers or "
            "apprentices (p123).")


# ── The estimate ─────────────────────────────────────────────────────────────

class StrongholdEstimate(BaseModel):
    structures_gp: int = 0              # structure lines before the town discount
    town_discount_gp: int = 0
    structures_net_gp: int = 0          # after the town discount
    interior_gp: int = 0
    other_gp: int = 0
    value_gp: int = 0                   # what the stronghold is worth (time, engineers)
    price_factor: float = 1.0
    price_gp: int = 0                   # what the character pays
    days: int = 0
    months: int = 0
    engineers: int = 0
    engineer_wage_gp: int = 0           # one engineer, one month
    engineer_wages_gp: int = 0          # all engineers, every month of building
    outlay_gp: int = 0                  # price + wages
    engineers_waived: bool = False
    in_favour_applies: bool = False     # the discount is in the price
    price_condition: str = ""


def engineer_terms(data: GameData) -> tuple[int, int]:
    """(gp of project one engineer covers, engineer's monthly wage): from the
    specialist type with a ``construction`` block (``data/<game>/specialists.yaml``),
    else the ``strongholds.yaml`` constants."""
    from aose.engine.specialists import engineer_type
    t = engineer_type(data)
    if t is not None and t.wage.gp is not None:
        return t.construction.gp_per_specialist, t.wage.gp
    c = rules(data).constants
    return c.gp_per_engineer, c.engineer_wage_gp


def estimate(st: Stronghold, spec: CharacterSpec, data: GameData) -> StrongholdEstimate:
    """Add a plan up (p123-127). Lines the data no longer prices (an unknown
    id) count as 0 rather than breaking the sheet."""
    r = rules(data)
    c = r.constants
    gross = net = interior = other = 0
    for line in st.lines:
        try:
            cost = line_cost(line, r)
            after = discounted_cost(line, st, r)
        except StrongholdError:
            continue
        if is_structure_line(line):
            gross += cost
            net += after
        elif isinstance(line, InteriorLine):
            if st.interior == "detailed":
                interior += cost
        else:
            other += cost
    if st.interior == "simple":
        interior = math.ceil(net * Fraction(str(c.interior_simple_rate)))
    value = net + interior + other
    grant = best_price_grant(spec, data)
    applies = bool(st.in_favour and grant is not None)
    factor = grant.grant.price_factor if applies else 1.0
    price = math.ceil(value * Fraction(str(factor)))
    days = max(1, value // c.gp_per_day) if value > 0 else 0
    months = math.ceil(days / c.days_per_month) if days else 0
    per_engineer, wage = engineer_terms(data)
    engineers = 0 if (st.engineers_waived or value <= 0) else math.ceil(Fraction(value, per_engineer))
    wages = engineers * wage * months
    return StrongholdEstimate(
        structures_gp=gross, town_discount_gp=gross - net, structures_net_gp=net,
        interior_gp=interior, other_gp=other, value_gp=value,
        price_factor=factor, price_gp=price, days=days, months=months,
        engineers=engineers, engineer_wage_gp=wage,
        engineer_wages_gp=wages, outlay_gp=price + wages,
        engineers_waived=st.engineers_waived, in_favour_applies=applies,
        price_condition=(grant.grant.price_condition or "") if grant else "",
    )


# ── Mutators ─────────────────────────────────────────────────────────────────

def get(spec: CharacterSpec, sid: str) -> Stronghold:
    st = next((s for s in spec.strongholds if s.instance_id == sid), None)
    if st is None:
        raise StrongholdError("No such stronghold.")
    return st


def new_plan(spec: CharacterSpec, name: str, site: str = "wilderness") -> Stronghold:
    name = (name or "").strip() or "New stronghold"
    try:
        st = Stronghold(instance_id=uuid.uuid4().hex, name=name, site=site)
    except ValidationError as e:
        raise StrongholdError(_first_error(e)) from None
    spec.strongholds.append(st)
    return st


def _first_error(e: ValidationError) -> str:
    err = e.errors()[0]
    where = ".".join(str(x) for x in err.get("loc", ()) if not isinstance(x, int))
    return f"{where}: {err.get('msg')}" if where else str(err.get("msg"))


def _build_line(fields: dict, data: GameData):
    try:
        line = _LINE.validate_python(fields)
    except ValidationError as e:
        raise StrongholdError(_first_error(e)) from None
    line_cost(line, rules(data))           # refuses sizes and ids the book doesn't allow
    return line


def _editable_plan(spec: CharacterSpec, sid: str) -> Stronghold:
    """A plan whose lines may change (refused once approved or later)."""
    st = get(spec, sid)
    if st.status != "plan":
        raise StrongholdError("The plan is fixed once approved, building or built.")
    return st


def _job_changed(st: Stronghold) -> None:
    """The job changed (a line, the site or the interior): a waiver of the
    engineers lapses, since the referee waived them for the job as it was."""
    st.engineers_waived = False


def add_line(spec: CharacterSpec, sid: str, fields: dict, data: GameData):
    st = _editable_plan(spec, sid)
    line = _build_line({**fields, "line_id": uuid.uuid4().hex}, data)
    st.lines.append(line)
    _job_changed(st)
    return line


def update_line(spec: CharacterSpec, sid: str, line_id: str, fields: dict, data: GameData):
    st = _editable_plan(spec, sid)
    for i, old in enumerate(st.lines):
        if old.line_id == line_id:
            merged = {**old.model_dump(), **fields, "line_id": line_id, "kind": old.kind}
            st.lines[i] = _build_line(merged, data)
            if st.lines[i] != old:
                _job_changed(st)
            return st.lines[i]
    raise StrongholdError("No such line in this plan.")


def remove_line(spec: CharacterSpec, sid: str, line_id: str) -> None:
    st = _editable_plan(spec, sid)
    before = len(st.lines)
    st.lines = [l for l in st.lines if l.line_id != line_id]
    if len(st.lines) == before:
        raise StrongholdError("No such line in this plan.")
    _job_changed(st)


def update_settings(spec: CharacterSpec, sid: str, **fields) -> Stronghold:
    """Change a stronghold's settings. Unknown keys are refused; once built,
    only the name, site note and notes may change. Changing the site or
    interior changes the job, so it clears a waiver of the engineers, unless
    this same call newly waives them (a box ticked now, not one left ticked;
    the route refuses that under Strict Mode)."""
    st = get(spec, sid)
    unknown = set(fields) - set(_SETTINGS)
    if unknown:
        raise StrongholdError(f"Unknown setting {sorted(unknown)[0]!r}.")
    if st.status != "plan":
        frozen = {k for k, v in fields.items()
                  if k not in _SETTINGS_WHEN_BUILT and getattr(st, k) != v}
        if frozen:
            raise StrongholdError("Once approved, building or built, a stronghold keeps its site, interior and price settings.")
    if "name" in fields:
        fields["name"] = (fields["name"] or "").strip()
    newly_waived = bool(fields.get("engineers_waived")) and not st.engineers_waived
    if any(k in fields and fields[k] != getattr(st, k) for k in _SETTINGS_RESIZE) and not newly_waived:
        fields["engineers_waived"] = False
    try:
        updated = Stronghold.model_validate({**st.model_dump(), **fields})
    except ValidationError as e:
        raise StrongholdError(_first_error(e)) from None
    i = spec.strongholds.index(st)
    spec.strongholds[i] = updated
    return updated


def record_built(spec: CharacterSpec, sid: str) -> Stronghold:
    """Mark a plan as built, with no payment: a stronghold built at the table
    before this record, or one the referee grants."""
    st = get(spec, sid)
    if st.status == "complete":
        raise StrongholdError(f"{st.name} is already built.")
    if st.status == "building":
        raise StrongholdError(f"{st.name} is being built: advance it, or abandon it first.")
    if not st.lines:
        raise StrongholdError("Add what was built to the plan first.")
    st.status = "complete"
    st.approval = None
    _release(spec, sid)
    return st


def _release(spec: CharacterSpec, sid: str) -> None:
    """Dismiss the hires tied to a stronghold (project hires are never
    bosses, so nobody is left working under them)."""
    spec.specialists = [h for h in spec.specialists if h.project != sid]


def _book_engineers(value_gp: int, data: GameData) -> int:
    per_engineer, _ = engineer_terms(data)
    return math.ceil(Fraction(value_gp, per_engineer)) if value_gp > 0 else 0


def set_waiver(spec: CharacterSpec, sid: str, waived: bool, data: GameData) -> Stronghold:
    """Waive (or restore) the engineers: on a plan, or mid-build (p124: a
    referee may waive them for a small job). An approved plan keeps its
    approval's terms: withdraw it first."""
    st = get(spec, sid)
    if st.status == "complete":
        raise StrongholdError("A built stronghold keeps its engineers as they were.")
    if st.status == "approved":
        raise StrongholdError("The approval fixes the engineers: withdraw it to change them.")
    if st.engineers_waived == bool(waived):
        raise StrongholdError("The engineers are already " + ("waived." if waived else "required."))
    st.engineers_waived = bool(waived)
    if st.construction is not None:
        c = st.construction
        c.engineers_required = 0 if waived else (c.engineers_book or _book_engineers(c.value_gp, data))
    if waived:
        _release(spec, sid)                 # waived engineers go home: no more wages
    return st


def remove_stronghold(spec: CharacterSpec, sid: str) -> Stronghold:
    st = get(spec, sid)
    if st.status == "building":
        raise StrongholdError(f"{st.name} is being built: abandon it first.")
    spec.strongholds = [s for s in spec.strongholds if s.instance_id != sid]
    _release(spec, sid)                    # engineers hired ahead for it go too
    return st


# ── Construction (spec 2026-12-10-stronghold-construction) ──────────────────
#
# plan → approved (Strict Mode only) → building → complete. The price is paid
# in full at Begin; delivery months are free; each construction month pays the
# project's engineers and adds 30 days (p123: 2 + 14 months, 31,500gp wages).

PAY_FROM = ("stashed", "carried")


def construction_months(days: int, data: GameData) -> int:
    return math.ceil(days / rules(data).constants.days_per_month) if days else 0


def approve(spec: CharacterSpec, sid: str, data: GameData, *, by: str,
            engineers_waived: bool, delivery_months: int, buy: bool = False) -> Stronghold:
    """The referee approves a plan (p124 step 4), fixing its figures:
    approved to build (Begin), or with ``buy`` to buy outright (Buy)."""
    st = get(spec, sid)
    if st.status != "plan":
        raise StrongholdError("Only a plan can be approved.")
    if not st.lines:
        raise StrongholdError("The plan is empty.")
    if not 0 <= delivery_months <= 60:
        raise StrongholdError("Delivery takes 0 to 60 months.")
    st.engineers_waived = bool(engineers_waived)
    est = estimate(st, spec, data)
    if est.value_gp <= 0:
        raise StrongholdError("The plan has no value to build.")
    from aose.models.stronghold import Approval
    st.approval = Approval(by=(by or "")[:80], value_gp=est.value_gp, price_gp=est.price_gp,
                           price_factor=est.price_factor, days_total=est.days,
                           engineers_required=est.engineers,
                           engineers_book=_book_engineers(est.value_gp, data),
                           engineers_waived=st.engineers_waived,
                           delivery_months=0 if buy else delivery_months, buy=bool(buy))
    st.status = "approved"
    return st


def withdraw_approval(spec: CharacterSpec, sid: str) -> Stronghold:
    st = get(spec, sid)
    if st.status != "approved":
        raise StrongholdError("Only an approved plan can have its approval withdrawn.")
    st.status = "plan"                      # engineers hired ahead stay: a plan may have them
    st.approval = None
    return st


def _terms(st: Stronghold, spec: CharacterSpec, data: GameData, strict: bool, delivery_months: int,
           buying: bool = False):
    """(value, price, days, engineers required, delivery months) for Begin or
    Buy: the approval's, or (outside Strict Mode) a fresh estimate's. An
    approval allows only what the referee approved: building, or buying."""
    if strict and st.status != "approved":
        raise StrongholdError("Strict Mode: the referee approves the plan first.")
    if st.status not in ("plan", "approved"):
        raise StrongholdError(f"{st.name} is already {'built' if st.status == 'complete' else 'being built'}.")
    if not st.lines:
        raise StrongholdError("The plan is empty.")
    a = st.approval
    if a is not None and a.buy != buying:
        raise StrongholdError("The referee approved buying it outright, not building it." if a.buy else
                              "The referee approved building it, not buying it outright.")
    if a is not None:
        return (a.value_gp, a.price_gp, a.days_total, a.engineers_required,
                a.engineers_book or _book_engineers(a.value_gp, data), a.delivery_months)
    if not 0 <= delivery_months <= 60:
        raise StrongholdError("Delivery takes 0 to 60 months.")
    est = estimate(st, spec, data)
    if est.value_gp <= 0:
        raise StrongholdError("The plan has no value to build.")
    return (est.value_gp, est.price_gp, est.days, est.engineers,
            _book_engineers(est.value_gp, data), delivery_months)


def _pay(spec: CharacterSpec, gp: int) -> None:
    from aose.engine.shop import InsufficientFunds, spend_cp_across
    if gp <= 0:
        return
    try:
        spend_cp_across(spec, gp * 100, PAY_FROM)
    except InsufficientFunds as e:
        raise StrongholdError(f"Not enough coin in Stashed and Carried: {e}.") from None


def begin(spec: CharacterSpec, sid: str, data: GameData, *, strict: bool,
          hire_engineers: bool, delivery_months: int = 0) -> Stronghold:
    """Pay the price and start building (p124 steps 5-6). With
    ``hire_engineers`` the shortfall is hired as one row at the book wage, tied
    to this stronghold. Everything is checked before any coin moves."""
    from aose.engine import specialists as sp
    st = get(spec, sid)
    value, price, days, required, book, delivery = _terms(st, spec, data, strict, delivery_months)
    hired = sp.engineers_for(spec, data, sid)
    short = max(0, required - hired)
    engineer = sp.engineer_type(data)
    if short and (not hire_engineers or engineer is None):
        raise StrongholdError(f"Hire {short} more engineer{'s' if short != 1 else ''} first "
                              "(or have the referee waive them).")
    new_hire = None
    if short:                               # hire first: undone if the price can't be paid
        try:
            new_hire = sp.hire(spec, data, engineer.id, count=short, project=sid, check_in_play=False)
        except sp.SpecialistError as e:
            raise StrongholdError(str(e)) from None
    try:
        _pay(spec, price)
    except StrongholdError:
        if new_hire is not None:
            spec.specialists.remove(new_hire)
        raise
    from aose.models.stronghold import ConstructionState
    st.construction = ConstructionState(
        value_gp=value, price_gp=price, price_paid_gp=price, days_total=days,
        engineers_required=required, engineers_book=book, delivery_months=delivery)
    st.status = "building"
    return st


def buy(spec: CharacterSpec, sid: str, data: GameData, *, strict: bool) -> Stronghold:
    """Buy an existing building outright ("may be bought or built"): pay the
    price, no build time, no engineers."""
    st = get(spec, sid)
    value, price, _, _, _, _ = _terms(st, spec, data, strict, 0, buying=True)
    _pay(spec, price)
    _release(spec, sid)                     # a bought building needs no engineers
    from aose.models.stronghold import ConstructionState
    st.construction = ConstructionState(value_gp=value, price_gp=price, price_paid_gp=price,
                                        days_total=0, bought=True)
    st.status = "complete"
    return st


class MonthResult(BaseModel):
    phase: str                  # "delivery" or "construction"
    wages_gp: int = 0
    delivery_done: int = 0
    delivery_months: int = 0
    days_done: int = 0
    days_total: int = 0
    month: int = 0              # construction month just paid
    months: int = 0
    complete: bool = False
    dismissed: int = 0          # engineers released on completion


def position(st: Stronghold) -> str:
    """Where the build stands, posted back by Advance so a double click
    can't pay twice, or pay for a month re-timed or re-staffed since."""
    c = st.construction
    return (f"{c.delivery_done}:{c.days_done}:{c.delivery_months}:{c.engineers_required}"
            if c else "")


def advance_month(spec: CharacterSpec, sid: str, data: GameData, expect: str | None = None) -> MonthResult:
    """One month: a free delivery month, or a construction month that pays
    every project hire (count x wage) and adds 30 days. Completion dismisses
    the project's hires. Short coins or engineers change nothing."""
    from aose.engine import specialists as sp
    st = get(spec, sid)
    c = st.construction
    if st.status != "building" or c is None:
        raise StrongholdError(f"{st.name} is not being built.")
    if expect is not None and expect != position(st):
        raise StrongholdError("That month has already been advanced.")
    months = construction_months(c.days_total, data)
    if c.delivery_done < c.delivery_months:
        c.delivery_done += 1
        return MonthResult(phase="delivery", delivery_done=c.delivery_done, delivery_months=c.delivery_months,
                           days_total=c.days_total, months=months)
    hires = [h for h in spec.specialists if h.project == sid]
    hired = sp.engineers_for(spec, data, sid)
    if hired < c.engineers_required:
        short = c.engineers_required - hired
        raise StrongholdError(f"Hire {short} more engineer{'s' if short != 1 else ''} to go on building.")
    try:
        wages = sp.pay_hires(spec, data, hires)
    except sp.SpecialistError as e:
        raise StrongholdError(str(e)) from None
    c.wages_paid_gp += wages
    c.days_done = min(c.days_total, c.days_done + rules(data).constants.days_per_month)
    month = construction_months(c.days_done, data)
    result = MonthResult(phase="construction", wages_gp=wages, delivery_done=c.delivery_done,
                         delivery_months=c.delivery_months, days_done=c.days_done,
                         days_total=c.days_total, month=month, months=months)
    if c.days_done >= c.days_total:
        st.status = "complete"
        result.complete = True
        result.dismissed = sp.dismiss_project(spec, data, sid)
    return result


def set_delivery(spec: CharacterSpec, sid: str, months: int) -> Stronghold:
    """Re-time the delivery of materials and labour (the referee's call)."""
    st = get(spec, sid)
    c = st.construction
    if st.status != "building" or c is None:
        raise StrongholdError(f"{st.name} is not being built.")
    if not 0 <= months <= 60:
        raise StrongholdError("Delivery takes 0 to 60 months.")
    if months < c.delivery_done:
        raise StrongholdError(f"{c.delivery_done} month{'s' if c.delivery_done != 1 else ''} "
                              "of delivery have already passed.")
    if c.days_done and months != c.delivery_months:
        raise StrongholdError("Building has started: delivery is over.")
    if months == c.delivery_months:
        raise StrongholdError(f"Delivery already takes {months} month{'s' if months != 1 else ''}.")
    c.delivery_months = months
    return st


def abandon(spec: CharacterSpec, sid: str, data: GameData) -> Stronghold:
    """Stop building: back to a plan, nothing refunded, the engineers
    dismissed, and a note of what was paid."""
    from aose.engine import specialists as sp
    st = get(spec, sid)
    c = st.construction
    if st.status != "building" or c is None:
        raise StrongholdError(f"{st.name} is not being built.")
    done = construction_months(c.days_done, data) + c.delivery_done
    paid = c.price_paid_gp + c.wages_paid_gp
    line = f"Abandoned after {done} month{'s' if done != 1 else ''}; {paid:,}gp paid."
    st.notes = (f"{st.notes}\n{line}" if st.notes else line)[-4000:]
    sp.dismiss_project(spec, data, sid)
    st.construction = None
    st.approval = None
    st.status = "plan"
    return st


class Progress(BaseModel):
    """The building panel's figures."""
    phase: str                      # delivery | construction
    delivery_done: int
    delivery_months: int
    days_done: int
    days_total: int
    month: int                      # construction months done
    months: int
    engineers_hired: int
    engineers_required: int
    monthly_wages_gp: int           # what the next construction month costs
    next_cost_gp: int               # 0 during delivery
    wages_paid_gp: int
    price_paid_gp: int
    position: str                   # posted back by Advance (see ``position``)


def progress(st: Stronghold, spec: CharacterSpec, data: GameData) -> Progress | None:
    from aose.engine import specialists as sp
    c = st.construction
    if c is None or st.status != "building":
        return None
    monthly = sum((sp.wage_of(h, data) or 0) * h.count for h in spec.specialists if h.project == st.instance_id)
    delivering = c.delivery_done < c.delivery_months
    return Progress(
        phase="delivery" if delivering else "construction",
        delivery_done=c.delivery_done, delivery_months=c.delivery_months,
        days_done=c.days_done, days_total=c.days_total,
        month=construction_months(c.days_done, data), months=construction_months(c.days_total, data),
        engineers_hired=sp.engineers_for(spec, data, st.instance_id),
        engineers_required=c.engineers_required, monthly_wages_gp=monthly,
        next_cost_gp=0 if delivering else monthly, wages_paid_gp=c.wages_paid_gp,
        price_paid_gp=c.price_paid_gp, position=position(st))


def project_hires_may_fall_to(spec: CharacterSpec, data: GameData, sid: str, remaining: int) -> None:
    """Refuse cutting a project's engineers below what the build needs (only
    while building; before that they may go freely)."""
    st = next((s for s in spec.strongholds if s.instance_id == sid), None)
    if st is None or st.status != "building" or st.construction is None:
        return
    if remaining < st.construction.engineers_required:
        raise StrongholdError(f"{st.name} needs {st.construction.engineers_required} engineer"
                              f"{'s' if st.construction.engineers_required != 1 else ''} while it is built.")
