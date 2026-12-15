"""Hired specialists (OSE Advanced, *Hired Help*, pp120-121; CC1 p25; CC2 p27).

Pure derivations and mutators over ``CharacterSpec.specialists`` and the types
in ``data/<game>/specialists.yaml`` (``GameData.specialists``):

* :func:`available` lists the types in play for the hire picker: a type gated
  by a ``rule`` is in play exactly when that rule is on (as rule-gated items
  are), otherwise its source decides (``sources.content_available``); then any
  ``available_when`` ruleset choice must match (energy weapon technicians need
  energy weapons that can be manufactured, CC2 p26).
* :func:`hire`, :func:`update`, :func:`dismiss` manage hires. A helper works
  under a boss whose ``output.boosts`` name the helper's type, up to the counts
  of the largest boost (an armourer coordinates at most 4 assistants and 2
  blacksmiths).
* :func:`monthly_bill`, :func:`pay_month`, :func:`pay_service` pay wages in
  arrears from Stashed, then Carried. Project hires (engineers on a stronghold)
  are paid by construction, never by the payroll.
* :func:`output` works out a boss's production with its helpers. A row of N
  bosses produces N times as much and coordinates N times the helpers; each
  boost needs its full complement for every boss in the row.

Mutators raise :class:`SpecialistError` (HTTP 400).
"""
from __future__ import annotations

import uuid
from fractions import Fraction

from pydantic import BaseModel, ValidationError

from aose.data.loader import GameData
from aose.engine.shop import InsufficientFunds, spend_cp_across
from aose.engine.sources import content_available
from aose.models import CharacterSpec, RuleSet
from aose.models.specialist import HiredSpecialist, Specialist

PAY_FROM = ("stashed", "carried")


class SpecialistError(ValueError):
    """A refused specialist action (HTTP 400)."""


# ── Types in play ────────────────────────────────────────────────────────────

def in_play(t: Specialist, ruleset: RuleSet) -> bool:
    if t.rule is not None:
        if not getattr(ruleset, t.rule, False):
            return False
    elif not content_available(t, ruleset):
        return False
    for field_name, values in t.available_when.items():
        value = getattr(ruleset, field_name, None)
        value = str(value).lower() if isinstance(value, bool) else str(value)
        if value not in {str(v) for v in values}:
            return False
    return True


def available(spec: CharacterSpec, data: GameData) -> list[Specialist]:
    order = {sid: i for i, sid in enumerate(data.sources)}
    return sorted((t for t in data.specialists.values() if in_play(t, spec.ruleset)),
                  key=lambda t: (order.get(t.source, len(order)), t.name))


def type_of(hire: HiredSpecialist, data: GameData) -> Specialist | None:
    return data.specialists.get(hire.specialist_id)


def wage_of(hire: HiredSpecialist, data: GameData) -> int | None:
    """Per-unit wage: the negotiated one, else the book's (None for a
    referee-priced service)."""
    if hire.wage_gp is not None:
        return hire.wage_gp
    t = type_of(hire, data)
    return t.wage.gp if t else None


def engineer_type(data: GameData) -> Specialist | None:
    """The type that staffs construction (the one with a ``construction``
    block: the engineer)."""
    return next((t for t in data.specialists.values() if t.construction), None)


# ── Hiring ───────────────────────────────────────────────────────────────────

def get(spec: CharacterSpec, iid: str) -> HiredSpecialist:
    h = next((h for h in spec.specialists if h.instance_id == iid), None)
    if h is None:
        raise SpecialistError("No such hire.")
    return h


def _cap_under(boss_type: Specialist, helper_id: str) -> int:
    """How many of ``helper_id`` the boss can coordinate (its top boost)."""
    if boss_type.output is None:
        return 0
    return max((b.needs.get(helper_id, 0) for b in boss_type.output.boosts), default=0)


def bosses_for(spec: CharacterSpec, data: GameData, helper_id: str,
               exclude: str | None = None) -> list[HiredSpecialist]:
    """Hires that could take a ``helper_id`` under them."""
    out = []
    for h in spec.specialists:
        t = type_of(h, data)
        if h.instance_id != exclude and h.project is None and t and _cap_under(t, helper_id):
            out.append(h)
    return out


def _check_boss(spec: CharacterSpec, data: GameData, helper_id: str, count: int,
                boss_iid: str, self_iid: str | None = None) -> None:
    if boss_iid == self_iid:
        raise SpecialistError("A specialist cannot work under themselves.")
    boss = get(spec, boss_iid)
    boss_type = type_of(boss, data)
    helper = data.specialists[helper_id]
    per_boss = _cap_under(boss_type, helper_id) if boss_type else 0
    cap = per_boss * boss.count
    if not cap:
        raise SpecialistError(f"A {helper.name.lower()} cannot work under a "
                              f"{boss_type.name.lower() if boss_type else 'missing type'}.")
    already = sum(h.count for h in spec.specialists
                  if h.works_under == boss_iid and h.specialist_id == helper_id
                  and h.instance_id != self_iid)
    if already + count > cap:
        raise SpecialistError(f"A {boss_type.name.lower()} can coordinate at most {per_boss} "
                              f"{helper.name.lower()}{'s' if per_boss != 1 else ''}"
                              + (f" ({cap} for {boss.count})." if boss.count > 1 else "."))


def hire(spec: CharacterSpec, data: GameData, specialist_id: str, *, count: int = 1,
         name: str = "", wage_gp: int | None = None, speciality: str = "",
         works_under: str | None = None, project: str | None = None,
         check_in_play: bool = True) -> HiredSpecialist:
    """Hire ``count`` of a type. Costs nothing now: wages are paid in arrears."""
    t = data.specialists.get(specialist_id)
    if t is None:
        raise SpecialistError("No such specialist.")
    if check_in_play and not in_play(t, spec.ruleset):
        raise SpecialistError(f"{t.name}s are not in play in this campaign.")
    speciality = (speciality or "").strip()
    if t.speciality and t.speciality.required and not speciality:
        raise SpecialistError(f"{t.name}: {t.speciality.prompt}")
    if not t.speciality:
        speciality = ""
    if project is not None:
        if t.construction is None:
            raise SpecialistError(f"Only {', '.join(x.name.lower() + 's' for x in data.specialists.values() if x.construction) or 'engineers'} work on a construction project.")
        st = next((s for s in spec.strongholds if s.instance_id == project), None)
        if st is None or st.status == "complete":
            raise SpecialistError("Choose a stronghold still to be built.")
        if works_under:
            raise SpecialistError("A project hire works under no one.")
    try:
        h = HiredSpecialist(instance_id=uuid.uuid4().hex, specialist_id=specialist_id,
                            count=count, name=(name or "").strip(), wage_gp=wage_gp,
                            speciality=speciality, project=project)
    except ValidationError as e:
        raise SpecialistError(_first_error(e)) from None
    if works_under:
        _check_boss(spec, data, specialist_id, h.count, works_under)
        h.works_under = works_under
    spec.specialists.append(h)
    return h


_UPDATABLE = ("name", "wage_gp", "speciality", "notes", "works_under", "count")


def update(spec: CharacterSpec, data: GameData, iid: str, **fields) -> HiredSpecialist:
    h = get(spec, iid)
    unknown = set(fields) - set(_UPDATABLE)
    if unknown:
        raise SpecialistError(f"Unknown field {sorted(unknown)[0]!r}.")
    t = type_of(h, data)
    if "speciality" in fields:
        fields["speciality"] = (fields["speciality"] or "").strip()
        if t and t.speciality and t.speciality.required and not fields["speciality"]:
            raise SpecialistError(f"{t.name}: {t.speciality.prompt}")
    if "name" in fields:
        fields["name"] = (fields["name"] or "").strip()
    if fields.get("works_under") == "":
        fields["works_under"] = None
    if h.project is not None and fields.get("works_under"):
        raise SpecialistError("A project hire works under no one.")
    try:
        new = HiredSpecialist.model_validate({**h.model_dump(), **fields})
    except ValidationError as e:
        raise SpecialistError(_first_error(e)) from None
    if new.works_under and (new.works_under != h.works_under or new.count != h.count):
        _check_boss(spec, data, new.specialist_id, new.count, new.works_under, self_iid=iid)
    if new.count < h.count:
        _helpers_fit(spec, data, h, new.count)
    spec.specialists[spec.specialists.index(h)] = new
    return new


def _helpers_fit(spec: CharacterSpec, data: GameData, boss: HiredSpecialist, new_count: int) -> None:
    """Fewer bosses coordinate fewer helpers: refuse a cut that strands some."""
    t = type_of(boss, data)
    if t is None or t.output is None:
        return
    under: dict[str, int] = {}
    for o in spec.specialists:
        if o.works_under == boss.instance_id:
            under[o.specialist_id] = under.get(o.specialist_id, 0) + o.count
    for helper_id, n in under.items():
        if n > _cap_under(t, helper_id) * new_count:
            raise SpecialistError(f"Too many {data.specialists[helper_id].name.lower()}s work under "
                                  f"them for {new_count}: move or dismiss some first.")


def dismiss(spec: CharacterSpec, data: GameData, iid: str, count: int | None = None) -> None:
    """Dismiss some or all of a hire. A boss dismissed in full leaves its
    helpers hired, working under no one."""
    h = get(spec, iid)
    if count is not None and count < 1:
        raise SpecialistError("Dismiss at least one.")
    if count is None or count >= h.count:
        spec.specialists.remove(h)
        for other in spec.specialists:
            if other.works_under == iid:
                other.works_under = None
    else:
        _helpers_fit(spec, data, h, h.count - count)
        h.count -= count


def dismiss_project(spec: CharacterSpec, data: GameData, project_id: str) -> int:
    """Dismiss every hire tied to a project (its work is done). Returns how many."""
    gone = [h for h in spec.specialists if h.project == project_id]
    for h in gone:
        dismiss(spec, data, h.instance_id)
    return sum(h.count for h in gone)


# ── Paying ───────────────────────────────────────────────────────────────────

class BillRow(BaseModel):
    instance_id: str
    label: str
    count: int
    wage_gp: int
    total_gp: int


class Bill(BaseModel):
    rows: list[BillRow]
    total_gp: int


def label_of(h: HiredSpecialist, data: GameData) -> str:
    t = type_of(h, data)
    kind = t.name if t else h.specialist_id
    return f"{h.name} ({kind})" if h.name else kind


def monthly_bill(spec: CharacterSpec, data: GameData,
                 instance_ids: list[str] | None = None) -> Bill:
    """The month's wages for hires paid monthly and not tied to a project."""
    rows = []
    for h in spec.specialists:
        t = type_of(h, data)
        if t is None or t.wage.per != "month" or h.project is not None:
            continue
        if instance_ids is not None and h.instance_id not in instance_ids:
            continue
        wage = wage_of(h, data) or 0
        rows.append(BillRow(instance_id=h.instance_id, label=label_of(h, data), count=h.count,
                            wage_gp=wage, total_gp=wage * h.count))
    return Bill(rows=rows, total_gp=sum(r.total_gp for r in rows))


def _spend(spec: CharacterSpec, gp: int) -> dict[str, int]:
    try:
        return spend_cp_across(spec, gp * 100, PAY_FROM)
    except InsufficientFunds as e:
        raise SpecialistError(f"Not enough coin: {e}.") from None


def pay_month(spec: CharacterSpec, data: GameData,
              instance_ids: list[str] | None = None) -> Bill:
    """Pay a month's wages (all, or the listed hires) from Stashed then
    Carried. Short coins change nothing."""
    if instance_ids is not None:
        for iid in instance_ids:
            get(spec, iid)
    bill = monthly_bill(spec, data, instance_ids)
    if not bill.rows:
        raise SpecialistError("No monthly wages to pay.")
    _spend(spec, bill.total_gp)
    for row in bill.rows:
        h = get(spec, row.instance_id)
        h.months_paid += 1
        h.paid_gp += row.total_gp
    return bill


def pay_hires(spec: CharacterSpec, data: GameData, hires: list[HiredSpecialist]) -> int:
    """Pay one month for the given hires (construction pays its engineers
    this way). Returns the gp paid; short coins change nothing."""
    total = sum((wage_of(h, data) or 0) * h.count for h in hires)
    if total:
        _spend(spec, total)
    for h in hires:
        h.months_paid += 1
        h.paid_gp += (wage_of(h, data) or 0) * h.count
    return total


def pay_service(spec: CharacterSpec, data: GameData, iid: str, gp: int, label: str = "") -> None:
    """A one-off payment for a mission or a service, noted on the hire."""
    h = get(spec, iid)
    if gp < 1:
        raise SpecialistError("Pay at least 1gp.")
    _spend(spec, gp)
    h.paid_gp += gp
    line = f"Paid {gp:,}gp" + (f": {label.strip()}" if label and label.strip() else "") + "."
    notes = f"{h.notes}\n{line}" if h.notes else line
    h.notes = notes[-4000:]


# ── Output ───────────────────────────────────────────────────────────────────

class OutputView(BaseModel):
    factor: int
    products: list[str]          # "10 weapons a month", "½ a laser gun a month"
    text: str                    # the products joined: "10 weapons, 6 shields, or 2 suits of armour a month"
    troops: int | None
    next_tier: str | None        # "Add 1 blacksmith for ×2"


_FRACTIONS = {Fraction(1, 2): "½", Fraction(1, 3): "⅓", Fraction(1, 4): "¼",
              Fraction(2, 3): "⅔", Fraction(3, 4): "¾"}


def _product(line, factor: int) -> str:
    """``count × factor`` per ``months``, in its simplest form: "10 weapons",
    "½ a laser gun", "1½ laser guns"."""
    rate = Fraction(line.count * factor, line.months)
    whole, part = divmod(rate, 1)
    if not part:
        return f"{whole} {line.name(whole)}"
    frac = _FRACTIONS.get(part, f"{part.numerator}/{part.denominator}")
    if not whole:
        return f"{frac} a {line.label}" if part in _FRACTIONS else f"{frac} of a {line.label}"
    return f"{whole}{frac if part in _FRACTIONS else ' ' + frac} {line.name(2)}"


def _join_or(parts: list[str]) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + ", or " + parts[-1]


def output(spec: CharacterSpec, data: GameData, iid: str) -> OutputView | None:
    """A boss's production with the helpers working under it (the highest
    boost whose needs are all met)."""
    h = get(spec, iid)
    t = type_of(h, data)
    if t is None or t.output is None:
        return None
    under: dict[str, int] = {}
    for other in spec.specialists:
        if other.works_under == iid:
            under[other.specialist_id] = under.get(other.specialist_id, 0) + other.count
    factor, nxt, bosses = 1, None, h.count
    for boost in t.output.boosts:
        need = {k: n * bosses for k, n in boost.needs.items()}
        if all(under.get(k, 0) >= n for k, n in need.items()):
            factor = boost.factor
        elif nxt is None:
            missing = [f"{n - under.get(k, 0)} {data.specialists[k].name.lower()}"
                       f"{'s' if n - under.get(k, 0) != 1 else ''}"
                       for k, n in need.items() if under.get(k, 0) < n]
            nxt = f"Add {' and '.join(missing)} for ×{boost.factor}"
    products = [_product(line, factor * bosses) for line in t.output.one_of]
    troops = t.output.troops_maintained * factor * bosses if t.output.troops_maintained else None
    return OutputView(factor=factor, products=products, text=_join_or(products) + " a month",
                      troops=troops, next_tier=nxt)


def engineers_for(spec: CharacterSpec, data: GameData, project_id: str) -> int:
    """Engineers hired for a construction project."""
    return sum(h.count for h in spec.specialists
               if h.project == project_id and (t := type_of(h, data)) and t.construction)


def _first_error(e: ValidationError) -> str:
    err = e.errors()[0]
    where = ".".join(str(x) for x in err.get("loc", ()) if not isinstance(x, int))
    return f"{where}: {err.get('msg')}" if where else str(err.get("msg"))
