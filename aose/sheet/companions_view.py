"""Assemble the read-model for the sheet's Companions & Holdings section.

Pure view assembly: derives display stats (AC from armour or natural, THAC0 and
saves via monster_stats) and resolves contents into inventory rows. Reuses
shop.InventoryRow / detail.item_card; imports only models + engine helpers.
"""
from __future__ import annotations

from typing import Any, ClassVar

from pydantic import BaseModel

from aose.engine.items import catalog_item
from aose.data.loader import GameData
from aose.engine import bonds, companions, monster_stats as ms
from aose.engine.storage import holdings_count
from aose.engine.detail import DetailCard, item_card
from aose.engine.shop import InventoryRow
from aose.models import Animal, AnimalArmor, CatapultCrewRow, CharacterSpec, ShipWeapon, Vehicle
from aose.models.omit import OmitWhen
from aose.models.storage import StorageLocation


class AnimalCard(BaseModel):
    instance_id: str
    catalog_id: str
    name: str            # label or species name
    species: str
    ac_descending: int
    ac_ascending: int
    thac0: int
    attack_bonus: int
    saves: dict[str, int]
    hp_current: int
    hp_max: int
    movement: str
    morale: int
    traits: list[str]
    miles_per_day: int | None = None
    armor_id: str | None
    armor_options: list[tuple[str, str]]    # (id, name) of owned fitting armour
    load_used: int
    load_capacity: int | None
    contents: list[InventoryRow]
    magic_note: str
    # Load band / hitch state (engine.companions.animal_status): movement and
    # miles per day for the band it is in, and whether it can move at all.
    status: companions.AnimalStatus = companions.AnimalStatus()
    can_pull: bool = False            # a draft animal (draft horse, mule)
    hitched_to_name: str = ""
    # Land vehicles it could be hitched to: {instance_id, name, blocked} where
    # ``blocked`` is why it cannot be right now ("" = it can).
    hitch_options: list[dict] = []
    hitch_blocked: str = ""           # why this animal cannot be hitched at all now
    detail: DetailCard
    custom_name: str = ""    # the player's own name for it ("" = species name)
    cost_gp: int = 0         # catalog price: sell returns half, refund all
    holds: int = 0           # things stored on it (selling is refused while > 0)
    # A bonded companion (engine/bonds.py): its grant's key and what one is
    # called ("animal companion", "familiar"), what the book says happens when
    # it dies or leaves, what it adds to its owner's hit points, and its
    # attacks as printed. A bonded companion is released, never sold.
    bond: str | None = None
    bond_noun: str = ""
    bond_note: str = ""
    owner_hp: int = 0
    level_lost_on_death: bool = False
    attacks: list[str] = []
    # Every animal's attacks to roll from its card (roll_routes.animal_roll):
    # {name, damage, text}, indexed by the route's ``key``.
    attack_rolls: list[dict] = []


class ShipWeaponRow(BaseModel):
    """A weapon on a vessel, with the rules to read off the card (PB p113)."""
    row_id: str | None             # "<vessel>_w<index>"; None = built in (not removable)
    catalog_id: str
    name: str
    weapon_kind: str
    built_in: bool
    thac0: int
    attack_bonus: int
    damage_vs_ships: str | None = None
    damage_vs_monsters: str | None = None
    range: str | None = None
    crew_table: list[CatapultCrewRow] = []
    notes: list[str] = []


class VehicleCard(BaseModel):
    instance_id: str
    catalog_id: str
    name: str
    kind: str            # species/type name
    ac_descending: int
    ac_ascending: int
    hull_current: int
    hull_max: int
    cargo_used: int
    cargo_capacity: int | None      # None while it cannot be pulled
    required_animals: str | None    # display text, e.g. "1 draft horse or 2 mules"
    movement: str | None = None     # the book's figures (status has the live ones)
    miles_per_day: str | None = None
    status: companions.VehicleStatus = companions.VehicleStatus()
    # Hitched animals: {instance_id, name, species, units, down}
    team: list[dict] = []
    # Owned draft animals not on this team: {instance_id, name, species, blocked}
    hitch_options: list[dict] = []
    contents: list[InventoryRow]
    detail: DetailCard
    custom_name: str = ""
    cost_gp: int = 0
    holds: int = 0
    required_crew: str | None = None
    # Ship weaponry: mounted (built-ins first), slots as (kind, used, max), and
    # fitting weapons in the pack or this hold that a free slot could take, as
    # (item instance id, name, "pack" | "hold").
    weapons: list[ShipWeaponRow] = []
    weapon_slots: list[tuple[str, int, int]] = []
    weapon_options: list[tuple[str, str, str]] = []
    # Rafts: 10' x 10' sections
    per_section: bool = False
    sections: int = 1
    max_sections: int | None = None
    section_cost_gp: int = 0


class RetainerCard(OmitWhen):
    # Left out at their defaults, which OSE never leaves (golden sheets).
    omit_when: ClassVar[dict[str, Any]] = {"offer": None, "earns_xp": True}

    id: str
    name: str
    descriptor: str          # "Human Fighter 1", or a monster's name ("Normal Human")
    monster: bool             # a monster NPC (0-level normal human): no class levels
    # Classes it may take on gaining XP (the normal human's Gaining XP): Promote.
    promote_options: list[dict] = []
    ac_descending: int
    ac_ascending: int
    hp_current: int
    hp_max: int
    thac0: int
    saves: dict[str, int]
    equipped: dict[str, str]     # slot -> item name (display)
    loyalty: int
    role: str
    inventory: list[InventoryRow]
    xp: int
    # Pay (retainer_pay): a fee in gp a day plus a share of treasure. Whole
    # gp stay ints (detail.gp_value); a 2sp fee is 0.2.
    wage_gp: int | float = 0
    share: str = "half"                 # none | quarter | third | half | two_thirds | full
    terms_text: str = ""                # "1gp a day · half share"
    days_paid: int = 0
    wages_paid_gp: int | float = 0
    shares_paid_gp: float = 0          # tallied in cp (shares_paid_cp)
    # The wage offer the terms match (DPB p135), in a game with offers.
    offer: str | None = None
    # False for a retainer whose stat block earns no XP (townsfolk, DPB p135):
    # the sheet hides its XP form.
    earns_xp: bool = True
    alive: bool = True
    # The retainer's own full CharacterSheet (build_sheet on retainer.spec), for
    # the retainer sheet view. Typed Any: CharacterSheet lives in sheet.view,
    # which imports this module.
    sheet: Any = None


class BondGrantView(BaseModel):
    """One companion grant on the sheet (engine/bonds.py): its limits, the
    companions serving under it and what may be bonded next."""
    key: str
    name: str                 # the feature or grant ("Animal Companions")
    source: str               # who grants it ("Beast Master", "Animal Friendship")
    noun: str                 # "animal companion"
    level: int
    count: int
    max_count: int | None = None
    total_hd: float = 0
    max_total_hd: float | None = None
    max_hd: int | None = None
    # Why another can't be bonded now; None = it can.
    refusal: str | None = None
    # The one catalogue animal it may be (a steed), by name.
    fixed_animal: str | None = None
    # The only catalogue monsters it may be (a familiar): (id, name, hd).
    monsters: list[tuple[str, str, str]] = []
    # Any catalogue monster or animal may be chosen (the referee judging
    # what is an animal), and one typed in when ``custom``.
    open_choice: bool = False
    custom: bool = False
    owner_hp: str | None = None
    level_lost_on_death: bool = False
    note: str = ""
    text: str = ""
    page: str = ""
    companions: list[str] = []   # instance ids serving under it
    # From a spell or a ritual (companions.yaml), not a feature: the Company
    # list shows it only once something serves under it.
    optional: bool = False


class BondsBlock(BaseModel):
    grants: list[BondGrantView] = []


class CompanionsBlock(BaseModel):
    animals: list[AnimalCard] = []
    vehicles: list[VehicleCard] = []
    retainers: list[RetainerCard] = []
    max_retainers: int = 0
    # The retainers' payroll: their fees a day, and the employer's coins that
    # pay them (Stashed first, then Carried; loose coins only).
    daily_gp: int | float = 0
    stashed_gp: float = 0
    carried_gp: float = 0


def _content_rows(spec, loc, data: GameData) -> list[InventoryRow]:
    from aose.engine.storage import items_at
    from aose.sheet.view import _instance_row  # local: view imports companions_view at module top
    rows = [_instance_row(inst, data, ruleset=spec.ruleset) for inst in items_at(spec, loc)]
    rows.sort(key=lambda r: r.name)
    return rows


def _armor_options(catalog: Animal, spec, animal_id: str, data: GameData) -> list[tuple[str, str]]:
    """The barding the PC can put on this animal (see ``companions.barding_sources``)."""
    near_ids = {i.catalog_id for i in companions.barding_sources(spec.items, spec.containers,
                                                                  animal_id)}
    out = []
    for aid in catalog.armor_fits:
        if aid in near_ids and aid in data.items:
            out.append((aid, data.items[aid].name))
    return out


def _weapon_rows(inst, data: GameData) -> list[ShipWeaponRow]:
    catalog = catalog_item(inst, data)
    mounted = ([(None, w) for w in catalog.built_in_weapons]
               + [(companions.weapon_row_id(inst.instance_id, i, w), w)
                  for i, w in enumerate(inst.weapons)])
    rows = []
    for row_id, wid in mounted:
        weapon = data.items.get(wid)
        if not isinstance(weapon, ShipWeapon):
            continue
        built_in = row_id is None
        rows.append(ShipWeaponRow(
            row_id=row_id, catalog_id=weapon.id, name=weapon.name,
            weapon_kind=weapon.weapon_kind, built_in=built_in, thac0=weapon.thac0,
            attack_bonus=weapon.attack_bonus, damage_vs_ships=weapon.damage_vs_ships,
            damage_vs_monsters=weapon.damage_vs_monsters, range=weapon.range,
            crew_table=weapon.crew_table, notes=weapon.notes))
    return rows


def _weapon_options(inst, spec, data: GameData) -> list[tuple[str, str, str]]:
    places = {StorageLocation(kind="carried"): "pack",
              StorageLocation(kind="vehicle", id=inst.instance_id): "hold"}
    out = []
    for item in spec.items:
        weapon = catalog_item(item, data)
        where = next((w for loc, w in places.items() if item.location == loc), None)
        if (where and isinstance(weapon, ShipWeapon)
                and companions.can_mount(inst, weapon, data)):
            out.append((item.instance_id, weapon.name, where))
    return out


def _hitch_blocked(spec, inst) -> str:
    """Why a draft animal cannot be hitched as it stands ("" = it can)."""
    if inst.armor_id:
        return "remove its barding first"
    if holdings_count(spec, StorageLocation(kind="animal", id=inst.instance_id)):
        return "unload its pack first"
    return ""


def _vehicle_name(v, data) -> str:
    cat = catalog_item(v, data)
    return v.name or (cat.name if cat else v.catalog_id)


def _animal_name(a, data) -> str:
    cat = catalog_item(a, data)
    return a.name or (cat.name if cat else a.catalog_id)


def _room_for(spec, vehicle, animal, data) -> bool:
    cat = catalog_item(vehicle, data)
    units = companions.draft_units(animal, data) or 0
    return (companions.team_units(spec, vehicle, data, fit_only=False) + units
            <= cat.team.max_units)


def companions_block(spec: CharacterSpec, data: GameData) -> CompanionsBlock | None:
    if not spec.animals and not spec.vehicles:
        return None

    team_vehicles = [v for v in spec.vehicles
                     if isinstance(catalog_item(v, data), Vehicle)
                     and catalog_item(v, data).team is not None]
    animal_cards: list[AnimalCard] = []
    for inst in spec.animals:
        catalog = catalog_item(inst, data)
        if not isinstance(catalog, Animal):
            continue
        ac = catalog.ac
        if inst.armor_id and isinstance(data.items.get(inst.armor_id), AnimalArmor):
            ac = data.items[inst.armor_id].ac_for(catalog.ac)
        # A stat block's own attack bonus and saves (DW p120-123) win over the
        # pack's monster tables.
        atk = (ms.AttackStats(thac0=19 - catalog.attack_bonus,
                              attack_bonus=catalog.attack_bonus)
               if catalog.attack_bonus is not None else ms.attack_for_hd(catalog.hd, data))
        animal_cards.append(AnimalCard(
            instance_id=inst.instance_id, catalog_id=inst.catalog_id,
            name=inst.name or catalog.name, species=catalog.name,
            ac_descending=ac, ac_ascending=ms.ascending_ac(ac),
            thac0=atk.thac0, attack_bonus=atk.attack_bonus,
            saves=(dict(catalog.saves) if catalog.saves is not None
                   else ms.saves_for_hd(catalog.save_as_hd, data)),
            hp_current=max(0, catalog.hp - inst.hp_damage), hp_max=catalog.hp,
            movement=catalog.movement, morale=catalog.morale,
            miles_per_day=catalog.miles_per_day,
            traits=catalog.traits, armor_id=inst.armor_id,
            # a hitched animal wears no barding: nothing to offer it
            armor_options=([] if inst.hitched_to
                           else _armor_options(catalog, spec, inst.instance_id, data)),
            load_used=companions.animal_load_cn(spec, inst, data),
            load_capacity=companions.animal_capacity(inst, data),
            contents=_content_rows(spec,
                                   StorageLocation(kind="animal", id=inst.instance_id),
                                   data),
            magic_note=inst.magic_note, detail=item_card(catalog, ac_system=spec.ruleset.ac_system),
            custom_name=inst.name or "", cost_gp=int(catalog.cost_gp),
            holds=holdings_count(spec, StorageLocation(kind="animal", id=inst.instance_id)),
            **_animal_team_fields(spec, inst, catalog, team_vehicles, data),
            attack_rolls=[{"name": a.name, "damage": a.damage, "text": _attack_text(a)}
                          for a in catalog.attacks],
            **_bond_fields(spec, inst, catalog, data),
        ))

    vehicle_cards: list[VehicleCard] = []
    for inst in spec.vehicles:
        catalog = catalog_item(inst, data)
        if not isinstance(catalog, Vehicle):
            continue
        vehicle_cards.append(VehicleCard(
            instance_id=inst.instance_id, catalog_id=inst.catalog_id,
            name=inst.name or catalog.name, kind=catalog.name,
            ac_descending=catalog.ac, ac_ascending=ms.ascending_ac(catalog.ac),
            hull_current=max(0, inst.hull_max - inst.hull_damage),
            hull_max=inst.hull_max,
            cargo_used=companions.vehicle_load_cn(spec, inst, data),
            cargo_capacity=companions.vehicle_capacity(spec, inst, data),
            required_animals=catalog.required_animals,
            movement=catalog.movement, miles_per_day=catalog.miles_per_day,
            status=companions.vehicle_status(spec, inst, data),
            **_vehicle_team_fields(spec, inst, catalog, data),
            contents=_content_rows(spec,
                                   StorageLocation(kind="vehicle", id=inst.instance_id),
                                   data),
            detail=item_card(catalog, ac_system=spec.ruleset.ac_system),
            custom_name=inst.name or "", cost_gp=companions.vehicle_cost_gp(inst, data),
            holds=holdings_count(spec, StorageLocation(kind="vehicle", id=inst.instance_id)),
            required_crew=catalog.required_crew,
            weapons=_weapon_rows(inst, data),
            weapon_slots=[(kind, companions.weapon_slots_used(inst, data).get(kind, 0), cap)
                          for kind, cap in catalog.weapon_slots.items()],
            weapon_options=_weapon_options(inst, spec, data),
            per_section=catalog.per_section, sections=inst.sections,
            max_sections=catalog.max_sections,
            section_cost_gp=int(catalog.cost_gp) if catalog.per_section else 0,
        ))

    return CompanionsBlock(animals=animal_cards, vehicles=vehicle_cards)


def _animal_team_fields(spec, inst, catalog, team_vehicles, data) -> dict:
    can_pull = catalog.draft_units is not None
    hitched = companions.hitched_vehicle(spec, inst)
    blocked = _hitch_blocked(spec, inst) if can_pull else ""
    options = []
    if can_pull:
        for v in team_vehicles:
            if hitched is not None and v.instance_id == hitched.instance_id:
                continue
            why = blocked or ("" if _room_for(spec, v, inst, data) else "its team is full")
            options.append({"instance_id": v.instance_id,
                            "name": _vehicle_name(v, data), "blocked": why})
    return {
        "status": companions.animal_status(spec, inst, data),
        "can_pull": can_pull,
        "hitched_to_name": _vehicle_name(hitched, data) if hitched else "",
        "hitch_options": options,
        "hitch_blocked": blocked,
    }


def _vehicle_team_fields(spec, inst, catalog, data) -> dict:
    if catalog.team is None:
        return {}
    team = []
    for a in companions.team_of(spec, inst):
        a_cat = catalog_item(a, data)
        team.append({"instance_id": a.instance_id, "name": _animal_name(a, data),
                     "species": a_cat.name if a_cat else a.catalog_id,
                     "units": companions.draft_units(a, data) or 0,
                     "down": companions.animal_down(a, data)})
    options = []
    for a in spec.animals:
        if a.hitched_to == inst.instance_id or companions.draft_units(a, data) is None:
            continue
        why = _hitch_blocked(spec, a) or (
            "" if _room_for(spec, inst, a, data) else "the team is full")
        a_cat = catalog_item(a, data)
        elsewhere = companions.hitched_vehicle(spec, a)
        options.append({"instance_id": a.instance_id, "name": _animal_name(a, data),
                        "species": a_cat.name, "blocked": why,
                        "hitched_to_name": _vehicle_name(elsewhere, data) if elsewhere else ""})
    return {"team": team, "hitch_options": options}


def _attack_text(a) -> str:
    count = f"{a.count} × " if a.count > 1 else ""
    damage = f" ({a.damage})" if a.damage and a.damage != "—" else ""
    note = a.note or ""
    lead = "or " if note.startswith("or") else ""
    effect = note[2:].lstrip(", ") if lead else note
    return f"{lead}{count}{a.name}{damage}" + (f" + {effect}" if effect else "")


def _bond_fields(spec, inst, catalog, data) -> dict:
    if inst.bond is None:
        return {}
    grant = bonds.grant_of(spec, data, inst)
    return {
        "bond": inst.bond,
        "bond_noun": grant.noun if grant else "companion",
        "bond_note": grant.note if grant else "",
        "owner_hp": inst.owner_hp,
        "level_lost_on_death": bool(grant and grant.level_lost_on_death),
        "attacks": [_attack_text(a) for a in catalog.attacks],
    }


def bonds_block(spec: CharacterSpec, data: GameData) -> BondsBlock | None:
    """The character's companion grants (engine/bonds.py); None with none."""
    out = []
    has_tables = bool(data.monster_attack_matrix and data.monster_saves)
    for bg in bonds.grants(spec, data):
        g = bg.grant
        lim = bonds.limits(bg)
        fixed = data.items.get(g.animal) if g.animal else None
        out.append(BondGrantView(
            key=bg.key, name=bg.name, source=bg.source, noun=g.noun, level=bg.level,
            count=len(bonds.bonded(spec, bg.key)), max_count=lim.max_count,
            total_hd=bonds.total_hd(spec, bg.key), max_total_hd=lim.max_total_hd,
            max_hd=lim.max_hd, refusal=bonds.refusal(spec, bg),
            fixed_animal=fixed.name if fixed else None,
            monsters=[(m, data.bestiary[m].name, data.bestiary[m].hd_text or data.bestiary[m].hd)
                      for m in g.monsters if m in data.bestiary],
            open_choice=not g.animal and not g.monsters,
            custom=g.custom and not g.animal and not g.monsters and has_tables,
            owner_hp=g.owner_hp, level_lost_on_death=g.level_lost_on_death,
            note=g.note, text=g.text, page=g.page,
            companions=[a.instance_id for a in bonds.bonded(spec, bg.key)],
            optional=bg.key in data.companion_grants,
        ))
    return BondsBlock(grants=out) if out else None


def bond_catalogue(spec: CharacterSpec, data: GameData) -> dict | None:
    """What a companion may be chosen from, for the sheet's Bond picker: the
    referee's monster catalogue in play and the catalogue animals. None unless
    a grant with an open choice has room."""
    if not any(bg.grant.animal is None and not bg.grant.monsters
               and bonds.refusal(spec, bg) is None for bg in bonds.grants(spec, data)):
        return None
    from aose.engine.sources import content_available
    monsters = []
    for m in data.bestiary.values():
        if not bonds._monster_in_play(m, spec, data) or m.ac is None:
            continue
        monsters.append({
            "id": m.id, "name": m.name, "family": m.family or "", "hd": m.hd_text or m.hd,
            "source": data.sources[m.source].name if m.source in data.sources else m.source,
            "page": m.page,
            "variants": [v.hd for v in m.variants],
        })
    monsters.sort(key=lambda m: m["name"])
    animals = sorted(({"id": i.id, "name": i.name, "hd": i.hd} for i in data.items.values()
                      if isinstance(i, Animal) and content_available(i, spec.ruleset)),
                     key=lambda a: a["name"])
    return {"monsters": monsters, "animals": animals}
