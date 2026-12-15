"""Read model for the sheet's hired specialists (PB p120-121; CC1 p25; CC2 p27).

``specialists_block(spec, data)`` gives one :class:`SpecialistRow` per hire
(its type's book text and mechanics, wage, boss or helpers, output), the
month's bill, and the hire picker's types in play. Pure view assembly over
``aose/engine/specialists.py``.
"""
from __future__ import annotations

from pydantic import BaseModel

from aose.data.loader import GameData
from aose.engine import specialists as engine
from aose.engine.shop import coins_at_cp
from aose.engine.specialists import Bill, OutputView
from aose.models import CharacterSpec
from aose.models.specialist import Capacity, ServicePrice, Specialist, TextBlock


def wage_text(t: Specialist, gp: int | None = None) -> str:
    gp = t.wage.gp if gp is None else gp
    if gp is None:
        return "by service (the referee's price)"
    per = {"month": "a month", "mission": "a mission", "service": "a service"}[t.wage.per]
    return f"{gp:,}gp{'+' if t.wage.minimum and gp == t.wage.gp else ''} {per}"


class Option(BaseModel):
    id: str
    name: str


class SpecialistType(BaseModel):
    id: str
    name: str
    source: str
    source_name: str
    page: int | None
    wage_text: str
    wage_gp: int | None
    per: str
    summary: str
    speciality_kind: str | None = None
    speciality_prompt: str | None = None
    speciality_required: bool = False
    bosses: list[Option] = []          # current hires this type can work under
    projects: list[Option] = []        # strongholds still to be built (engineers)


class SpecialistRow(BaseModel):
    instance_id: str
    specialist_id: str
    type_name: str
    label: str                          # "Hulda (Sage)" or "Sage"
    name: str
    count: int
    per: str
    wage_gp: int | None                 # per unit, negotiated or book
    book_wage_gp: int | None
    negotiated: bool
    wage_text: str
    monthly_gp: int | None              # count × wage for monthly hires
    speciality: str
    speciality_kind: str | None = None
    speciality_prompt: str | None = None
    works_under: str | None
    boss_label: str | None = None
    helpers: list[str] = []
    bosses: list[Option] = []           # who this hire could work under
    project: str | None
    project_name: str | None = None
    output: OutputView | None = None
    capacity: Capacity | None = None
    service_prices: list[ServicePrice] = []
    text: list[TextBlock] = []
    page: int | None = None
    source_name: str = ""
    months_paid: int
    paid_gp: int
    notes: str
    known: bool = True                  # False: the data no longer has this type


class SpecialistsBlock(BaseModel):
    rows: list[SpecialistRow]
    bill: Bill
    types: list[SpecialistType]
    animal_names: list[str]
    race_names: list[str]
    stashed_gp: float
    carried_gp: float


def _options(hires) -> list[Option]:
    return [Option(id=h.instance_id, name=h.name or "") for h in hires]


def specialists_block(spec: CharacterSpec, data: GameData) -> SpecialistsBlock | None:
    if not data.specialists or spec.monster is not None:
        return None
    by_id = {h.instance_id: h for h in spec.specialists}
    holds = {s.instance_id: s.name for s in spec.strongholds}
    rows = []
    for h in spec.specialists:
        t = engine.type_of(h, data)
        label = engine.label_of(h, data)
        if t is None:
            rows.append(SpecialistRow(
                instance_id=h.instance_id, specialist_id=h.specialist_id, type_name=h.specialist_id,
                label=label, name=h.name, count=h.count, per="month", wage_gp=h.wage_gp,
                book_wage_gp=None, negotiated=h.wage_gp is not None, wage_text="",
                monthly_gp=None, speciality=h.speciality, works_under=h.works_under,
                project=h.project, months_paid=h.months_paid, paid_gp=h.paid_gp,
                notes=h.notes, known=False))
            continue
        wage = engine.wage_of(h, data)
        boss = by_id.get(h.works_under) if h.works_under else None
        bosses = [Option(id=b.instance_id, name=engine.label_of(b, data))
                  for b in engine.bosses_for(spec, data, h.specialist_id, exclude=h.instance_id)]
        rows.append(SpecialistRow(
            instance_id=h.instance_id, specialist_id=h.specialist_id, type_name=t.name,
            label=label, name=h.name, count=h.count, per=t.wage.per, wage_gp=wage,
            book_wage_gp=t.wage.gp, negotiated=h.wage_gp is not None,
            wage_text=wage_text(t, wage),
            monthly_gp=(wage or 0) * h.count if t.wage.per == "month" else None,
            speciality=h.speciality,
            speciality_kind=t.speciality.kind if t.speciality else None,
            speciality_prompt=t.speciality.prompt if t.speciality else None,
            works_under=h.works_under,
            boss_label=engine.label_of(boss, data) if boss else None,
            helpers=[f"{engine.label_of(o, data)} ×{o.count}" for o in spec.specialists
                     if o.works_under == h.instance_id],
            bosses=bosses if not h.project else [],
            project=h.project, project_name=holds.get(h.project) if h.project else None,
            output=engine.output(spec, data, h.instance_id),
            capacity=t.capacity, service_prices=list(t.service_prices), text=list(t.text),
            page=t.page, source_name=data.sources[t.source].name if t.source in data.sources else t.source,
            months_paid=h.months_paid, paid_gp=h.paid_gp, notes=h.notes))
    types = []
    for t in engine.available(spec, data):
        types.append(SpecialistType(
            id=t.id, name=t.name, source=t.source,
            source_name=data.sources[t.source].name if t.source in data.sources else t.source,
            page=t.page, wage_text=wage_text(t), wage_gp=t.wage.gp, per=t.wage.per,
            summary=t.summary,
            speciality_kind=t.speciality.kind if t.speciality else None,
            speciality_prompt=t.speciality.prompt if t.speciality else None,
            speciality_required=bool(t.speciality and t.speciality.required),
            bosses=[Option(id=b.instance_id, name=engine.label_of(b, data))
                    for b in engine.bosses_for(spec, data, t.id)],
            projects=[Option(id=st.instance_id, name=st.name) for st in spec.strongholds
                      if st.status != "complete"] if t.construction else []))
    animals = sorted({i.name for i in data.items.values() if getattr(i, "item_type", None) == "animal"})
    races = sorted(r.name for r in data.races.values())
    return SpecialistsBlock(
        rows=rows, bill=engine.monthly_bill(spec, data), types=types,
        animal_names=animals, race_names=races,
        stashed_gp=coins_at_cp(spec, "stashed") / 100, carried_gp=coins_at_cp(spec, "carried") / 100)
