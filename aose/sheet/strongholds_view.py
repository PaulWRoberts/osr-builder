"""Read model for the sheet's strongholds (PB p123-127).

``strongholds_block(spec, data)`` gives one :class:`StrongholdCard` per planned
or built stronghold (its lines, priced, and the estimate) plus the catalog the
planner's add-line forms offer and the class's stronghold grant. Pure view
assembly over ``aose/engine/strongholds.py``.
"""
from __future__ import annotations

from pydantic import BaseModel, Field

from aose.data.loader import GameData
from aose.engine import strongholds as engine
from aose.engine.strongholds import StrongholdError, StrongholdEstimate
from aose.models import CharacterSpec
from aose.models.stronghold import (
    Approval, ConstructionState,
    DelvingLine, InteriorLine, OtherLine, RunLine, Stronghold, StructureLine, TowerLine,
)


class LineRow(BaseModel):
    line_id: str
    kind: str
    label: str
    detail: str = ""
    material: str | None = None
    cost_gp: int | None = None          # None: the data no longer prices it
    discounted_gp: int | None = None    # after the town discount
    counts: bool = True                 # an interior line outside detailed mode doesn't
    # The raw fields, for the edit form.
    fields: dict = Field(default_factory=dict)


class StrongholdCard(BaseModel):
    instance_id: str
    name: str
    site: str
    site_note: str
    status: str
    interior: str
    in_favour: bool
    engineers_waived: bool
    notes: str
    lines: list[LineRow]
    estimate: StrongholdEstimate
    approval: Approval | None = None
    construction: ConstructionState | None = None
    progress: engine.Progress | None = None
    begin: "BeginView | None" = None


class BeginView(BaseModel):
    """What Begin (or Buy) would cost now: the approval's figures under
    Strict Mode, else the live estimate."""
    price_gp: int
    days: int
    months: int
    engineers_required: int
    engineers_hired: int
    engineers_short: int
    engineer_wage_gp: int
    monthly_gp: int                 # all engineers, a month
    wages_estimate_gp: int          # monthly × construction months
    delivery_months: int
    from_stashed_gp: float = 0
    from_carried_gp: float = 0
    affordable: bool = True


class GrantView(BaseModel):
    level: int
    class_name: str
    reached: bool
    price_factor: float = 1.0
    price_condition: str = ""


class StrongholdsBlock(BaseModel):
    cards: list[StrongholdCard] = Field(default_factory=list)
    catalog: dict = Field(default_factory=dict)
    grant: GrantView | None = None           # the earliest stronghold level
    discount: GrantView | None = None        # a price grant (in-favour toggle)
    below_level: str = ""


def _ft(n: int) -> str:
    return f"{n:,}'"


def _line_row(line, st: Stronghold, r) -> LineRow:
    s = r.structure(getattr(line, "structure_id", "")) if hasattr(line, "structure_id") else None
    if isinstance(line, StructureLine):
        name = s.name if s else line.structure_id
        label = f"{name} ×{line.count}" if line.count > 1 else name
        detail = s.dimensions if s else ""
    elif isinstance(line, RunLine):
        name = s.name if s else line.structure_id
        label = f"{name}, {_ft(line.length_ft)} long"
        detail = f"{_ft(line.height_ft)} high" if line.height_ft else (s.dimensions if s else "")
    elif isinstance(line, DelvingLine):
        label = f"Subterranean delving, {line.sections:,} section{'s' if line.sections != 1 else ''}"
        detail = f"{line.sections * 100:,} sq ft (10' × 10' × 10' each)"
    elif isinstance(line, TowerLine):
        what = "Bastion" if line.bastion else "Tower"
        label = f"{what} (designed), {_ft(line.diameter_ft)} base, {_ft(line.height_ft)} high"
        if line.count > 1:
            label += f" ×{line.count}"
        detail = "tower rule ÷ 2" if line.bastion else "tower rule"
    elif isinstance(line, InteriorLine):
        f = r.feature(line.feature_id)
        name = f.name if f else line.feature_id
        label = f"{'Secret ' + name.lower() if line.secret else name} ×{line.count}"
        detail = f.dimensions if f else ""
    elif isinstance(line, OtherLine):
        label, detail = line.label, "referee's price"
    else:  # pragma: no cover - the union is closed
        label, detail = line.kind, ""
    try:
        cost = engine.line_cost(line, r)
        after = engine.discounted_cost(line, st, r)
    except StrongholdError:
        cost = after = None
    fields = line.model_dump(exclude={"line_id", "kind"})
    return LineRow(line_id=line.line_id, kind=line.kind, label=label, detail=detail,
                   material=engine.line_material(line, r), cost_gp=cost, discounted_gp=after,
                   counts=not (isinstance(line, InteriorLine) and st.interior != "detailed"),
                   fields=fields)


def _catalog(r) -> dict:
    c = r.constants
    return {
        "structures": [s.model_dump() for s in r.structures if s.per == "each"],
        "runs": [s.model_dump() for s in r.structures if s.per == "100ft"],
        "delving": next((s.model_dump() for s in r.structures if s.per == "section"), None),
        "interior_features": [f.model_dump() for f in r.interior_features],
        "wall_id": r.wall_id,
        "wall": c.wall.model_dump(),
        "tower": c.tower.model_dump(),
        "town_discount": dict(c.town_discount),
        "interior_simple_rate": c.interior_simple_rate,
    }


def _grant_view(info) -> GrantView | None:
    if info is None:
        return None
    return GrantView(level=info.level, class_name=info.class_name, reached=info.reached,
                     price_factor=info.grant.price_factor,
                     price_condition=info.grant.price_condition or "")


def _begin_view(st: Stronghold, est: StrongholdEstimate, spec: CharacterSpec, data: GameData) -> BeginView:
    from aose.engine import shop
    from aose.engine import specialists as sp
    a = st.approval
    price, days, required = (a.price_gp, a.days_total, a.engineers_required) if a else (
        est.price_gp, est.days, est.engineers)
    hired = sp.engineers_for(spec, data, st.instance_id)
    _, wage = engine.engineer_terms(data)
    monthly = sum((sp.wage_of(h, data) or 0) * h.count for h in spec.specialists
                  if h.project == st.instance_id) + max(0, required - hired) * wage
    months = engine.construction_months(days, data)
    try:
        split = shop.payment_preview(spec, price * 100) if price else {}
        ok = True
    except shop.InsufficientFunds:
        split, ok = {}, False
    return BeginView(price_gp=price, days=days, months=months, engineers_required=required,
                     engineers_hired=hired, engineers_short=max(0, required - hired),
                     engineer_wage_gp=wage, monthly_gp=monthly, wages_estimate_gp=monthly * months,
                     delivery_months=a.delivery_months if a else 0,
                     from_stashed_gp=split.get("stashed", 0) / 100,
                     from_carried_gp=split.get("carried", 0) / 100, affordable=ok)


def strongholds_block(spec: CharacterSpec, data: GameData) -> StrongholdsBlock | None:
    """The planner for a player character; None for a monster spec or when the
    stronghold data is not loaded."""
    if data.strongholds is None or spec.monster is not None:
        return None
    r = data.strongholds
    cards = []
    for st in spec.strongholds:
        est = engine.estimate(st, spec, data)
        cards.append(StrongholdCard(
            instance_id=st.instance_id, name=st.name, site=st.site, site_note=st.site_note,
            status=st.status, interior=st.interior, in_favour=st.in_favour,
            engineers_waived=st.engineers_waived, notes=st.notes,
            lines=[_line_row(l, st, r) for l in st.lines], estimate=est,
            approval=st.approval, construction=st.construction,
            progress=engine.progress(st, spec, data),
            begin=_begin_view(st, est, spec, data) if st.status in ("plan", "approved") else None,
        ))
    return StrongholdsBlock(
        cards=cards, catalog=_catalog(r),
        grant=_grant_view(engine.stronghold_level(spec, data)),
        discount=_grant_view(engine.discount_grant(spec, data)),
        below_level=engine.below_level_note(spec, data),
    )


StrongholdCard.model_rebuild()
