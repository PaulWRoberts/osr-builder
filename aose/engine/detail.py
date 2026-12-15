"""Cycle-free builders for inline detail cards (spells & items).

Imports only ``aose.models`` so both ``aose/engine/shop.py`` and
``aose/sheet/view.py`` can use it without an import cycle.
"""
import re

from pydantic import BaseModel, ConfigDict

from aose.models import (
    AdventuringGear, Ammunition, Animal, AnimalArmor, Armor, Container,
    Grimoire, MagicItem, Poison, ShipWeapon, Spell, Vehicle, Weapon,
)


class StatLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str
    value: str


class DetailCard(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stats: list[StatLine] = []
    description: str | None = None
    # material notes of an owned (or material-composed) weapon, armour or ammo
    notes: list[str] = []


def spell_level_label(terms=None) -> str:
    """The stat label for a spell's level in the game's word ("Level",
    Dolmenwood "Rank"); ``terms`` is the game's ``Terms`` (None: "Level")."""
    word = terms.spell_level if terms is not None else "level"
    return word[:1].upper() + word[1:]


def spell_card(spell: Spell, *, reversed: bool = False, terms=None) -> DetailCard:
    stats = [
        StatLine(label=spell_level_label(terms), value=str(spell.level)),
        StatLine(label="Range", value=spell.range),
        StatLine(label="Duration", value=spell.duration),
    ]
    if spell.reversible:
        rn = spell.reverse_name or "—"
        stats.append(StatLine(label="Reversible", value=f"Yes — {rn}"))
    return DetailCard(stats=stats, description=spell.description)


def _language_name(lang_id: str) -> str:
    # Matches languages.display_name's fallback; registered names are the
    # capitalised id for every language a grimoire uses.
    return lang_id.replace("_", " ").capitalize()


def _spell_label(spell_id: str, spells: dict | None, reversed: bool = False) -> str:
    spell = (spells or {}).get(spell_id)
    if spell is None:
        return spell_id
    name = (spell.reverse_name or spell.name) if reversed else spell.name
    return f"{name} ({spell.level})"


def _format_qualities(weapon) -> str:
    """Human-readable quality list: bare ids title-cased, params inlined."""
    parts: list[str] = []
    for q in weapon.qualities:
        name = q.id.replace("_", " ").title()
        if q.id == "missile" and q.param:
            parts.append(f"{name} ({q.param[0]}/{q.param[1]}/{q.param[2]} ft)")
        elif q.id == "versatile" and q.param:
            parts.append(f"{name} ({q.param})")
        elif q.id == "clubbing" and q.param:
            parts.append(f"Club ({q.param})")
        elif q.id == "misfire" and q.param:
            parts.append(f"Misfire ({roll_span(q.param[0])}, damp {roll_span(q.param[1])})")
        else:
            parts.append(name)
    return ", ".join(parts)


def roll_span(top: int) -> str:
    """An unmodified-roll range from 1: "1", "1–3"."""
    return "1" if top == 1 else f"1–{top}"


def format_gp(gp: float) -> str:
    """A gp price as the app shows it: grouped, copper-exact decimals only
    when fractional (5,000 · 6.6 · 0.08)."""
    text = f"{round(gp, 2):,.2f}".rstrip("0").rstrip(".")
    return text or "0"


def gp_value(cp: int) -> int | float:
    """Copper as gp for a payload: an int while whole (so whole-gp figures
    dump as before), else to the cp (0.2)."""
    return cp // 100 if cp % 100 == 0 else round(cp / 100, 2)


def _signed(n: int) -> str:
    """+1 / −1 with a true minus, as the material notes write it."""
    return f"+{n}" if n >= 0 else f"−{-n}"


_DIE_PLUS = re.compile(r"(\d*d\d+)([+-]\d+)")


def format_damage(base: str, mod: int, halved: bool = False) -> str:
    """A damage roll with a flat modifier; ``halved`` (a broken weapon)
    wraps it: "1d8-1", "½·1d8", "½(1d8+2)". A base that already carries a
    constant folds the modifier into it ("1d4+1" and +1 is "1d4+2")."""
    if mod == 0:
        return f"½·{base}" if halved else base
    folded = _DIE_PLUS.fullmatch(base)
    if folded:
        base, mod = folded[1], int(folded[2]) + mod
        if mod == 0:
            return f"½·{base}" if halved else base
    sign = "+" if mod > 0 else "-"
    text = f"{base}{sign}{abs(mod)}"
    return f"½({text})" if halved else text


def _vessel_name(vessel_id: str) -> str:
    """"galley_large" -> "Galley, large", the vessel catalogue's naming."""
    head, *rest = vessel_id.split("_")
    return head.capitalize() + (", " + " ".join(rest) if rest else "")


def _cost_weight(item, price_cp: int | None = None,
                 weight_cn: int | None = None) -> list[StatLine]:
    """Cost and weight lines: the catalog's, or an owned instance's own
    (``price_cp`` its material/condition price, ``weight_cn`` its composed
    weight) when the caller passes them."""
    out: list[StatLine] = []
    if price_cp is not None:
        if item.cost_gp or price_cp:
            out.append(StatLine(label="Cost", value=f"{format_gp(price_cp / 100)} gp"))
    elif item.cost_gp:
        out.append(StatLine(label="Cost", value=f"{format_gp(item.cost_gp)} gp"))
    weight = item.weight_cn if weight_cn is None else weight_cn
    if weight:
        out.append(StatLine(label="Weight", value=f"{weight} cn"))
    return out


def item_card(item, spells: dict | None = None, *, price_cp: int | None = None,
              weight_cn: int | None = None,
              variable_damage: bool = False, ruleset=None,
              ac_system: str | None = None) -> DetailCard:
    """``spells`` (spell id -> Spell) names a grimoire's spells; without it
    the ids are shown.  ``item`` may be an instance's composed item
    (``items.effective_item``): its material/condition damage shows, and the
    caller passes the instance's ``price_cp`` and ``weight_cn``; shop cards
    leave both off and show the catalog's.  ``variable_damage`` is the
    Variable Weapon Damage rule: the variable die, and a versatile weapon's
    two-handed die (which exists only under that rule), as the attack row.
    ``ruleset`` adds the item's ``rule_text`` for each optional rule it has on
    (an energy gun's Set to stun).  ``ac_system`` (else the ruleset's) puts
    the character's own AC system first on armour and animal AC lines:
    "12 [7]" under ascending, "7 [12]" under descending."""
    stats: list[StatLine] = []
    if ac_system is None and ruleset is not None:
        ac_system = ruleset.ac_system

    def ac_pair(desc: int) -> str:
        if ac_system == "ascending":
            return f"{19 - desc} [{desc}]"
        return f"{desc} [{19 - desc}]"

    if isinstance(item, Weapon):
        def dmg(base: str) -> str:
            return format_damage(base, item.damage_adjust, item.halve_damage)
        die = item.damage.variable if variable_damage else item.damage.default
        stats.append(StatLine(label="Type", value="Weapon"))
        stats.append(StatLine(label="Damage",
                              value=dmg(die) if item.deals_damage else "—"))
        if variable_damage and item.two_handed_damage:
            stats.append(StatLine(label="Damage (2H)", value=dmg(item.two_handed_damage)))
        if item.attack_adjust:
            stats.append(StatLine(label="Attack", value=_signed(item.attack_adjust)))
        if item.ranged and item.range_short:
            stats.append(StatLine(
                label="Range",
                value=f"{item.range_short}/{item.range_medium}/{item.range_long} ft"))
        stats.append(StatLine(label="Hands", value=str(item.hands)))
        if item.qualities:
            stats.append(StatLine(label="Qualities", value=_format_qualities(item)))
        if item.breakage is not None and item.breakage.tip:
            stats.append(StatLine(label="Breakage", value=item.breakage.tip))
        if item.magic_bonus:
            stats.append(StatLine(label="Magic", value=f"+{item.magic_bonus}"))
        if item.built_in_bonus:
            stats.append(StatLine(label=item.built_in_bonus.label,
                                  value=_signed(item.built_in_bonus.value)))
        if item.conditional_bonus:
            cb = item.conditional_bonus
            stats.append(StatLine(label="Bonus", value=f"+{cb.bonus} vs {cb.vs}"))
        stats += _cost_weight(item, price_cp, weight_cn)

    elif isinstance(item, Armor):
        if item.is_shield:
            stats.append(StatLine(label="Type", value="Shield"))
            stats.append(StatLine(label="AC Bonus", value=f"+{item.ac_bonus}"))
        else:
            stats.append(StatLine(label="Type", value="Armour"))
            stats.append(StatLine(
                label="AC",
                value=ac_pair(item.ac_descending)))
        if item.magic_bonus:
            stats.append(StatLine(label="Magic", value=f"+{item.magic_bonus}"))
        stats += _cost_weight(item, price_cp, weight_cn)

    elif isinstance(item, Container):
        stats.append(StatLine(label="Type", value="Container"))
        cap = item.capacity_cn
        stats.append(StatLine(
            label="Capacity", value=f"{cap} cn" if cap else "Unlimited"))
        stats += _cost_weight(item, price_cp, weight_cn)

    elif isinstance(item, MagicItem):
        stats.append(StatLine(label="Type", value="Magic Item"))
        if item.max_charges is not None:
            stats.append(StatLine(label="Charges", value=str(item.max_charges)))
        stats += _cost_weight(item, price_cp, weight_cn)

    elif isinstance(item, Grimoire):
        stats.append(StatLine(label="Type", value="Grimoire (arcane spell book)"))
        stats.append(StatLine(label="Author", value=item.author))
        stats.append(StatLine(label="Language", value=_language_name(item.language)))
        stats.append(StatLine(label="Spells", value=", ".join(
            _spell_label(sid, spells, sid in item.reversed_spell_ids)
            for sid in item.spell_ids)))

    elif isinstance(item, Ammunition):
        stats.append(StatLine(label="Type", value="Ammunition"))
        if item.groups:
            stats.append(StatLine(label="Groups", value=", ".join(item.groups)))
        if item.bundle_count > 1:
            stats.append(StatLine(label="Bundle", value=str(item.bundle_count)))
        if item.attack_adjust:
            stats.append(StatLine(label="Attack", value=_signed(item.attack_adjust)))
        stats += _cost_weight(item, price_cp, weight_cn)

    elif isinstance(item, Poison):
        kind = f"{item.delivery.capitalize()} poison"
        if item.core_type:
            kind += f" (type {item.core_type})"
        stats.append(StatLine(label="Type", value=kind))
        stats.append(StatLine(
            label="Save modifier",
            value="—" if item.save_modifier is None else f"{item.save_modifier:+d}"))
        stats.append(StatLine(label="Detection", value=f"{item.detection_chance}%"))
        stats.append(StatLine(label="Onset", value=item.onset))
        stats.append(StatLine(label="Save fails", value=item.effect_on_fail))
        stats.append(StatLine(label="Save succeeds", value=item.effect_on_save))
        stats += _cost_weight(item, price_cp, weight_cn)

    elif isinstance(item, Animal):
        stats.append(StatLine(label="Type", value="Animal"))
        stats.append(StatLine(label="AC", value=ac_pair(item.ac)))
        stats.append(StatLine(label="HD", value=item.hd))
        if item.attacks:
            stats.append(StatLine(
                label="Attacks",
                value=", ".join(
                    (f"{a.note} " if a.note else "")
                    + (f"{a.count}× " if a.count > 1 else "")
                    + f"{a.name} ({a.damage})"
                    for a in item.attacks)))
        stats.append(StatLine(label="Move", value=item.movement))
        if item.max_load_unencumbered_cn:
            stats.append(StatLine(
                label="Max Load",
                value=f"{item.max_load_unencumbered_cn} / "
                      f"{item.max_load_encumbered_cn} cn"))
        stats.append(StatLine(label="Morale", value=str(item.morale)))
        stats += _cost_weight(item, price_cp, weight_cn)

    elif isinstance(item, Vehicle):
        stats.append(StatLine(label="Type", value="Vehicle"))
        stats.append(StatLine(label="AC", value=ac_pair(item.ac)))
        per = " per 10′ × 10′ section" if item.per_section else ""
        stats.append(StatLine(label="Hull Points", value=item.hull_points + per))
        cargo = f"{item.cargo_capacity_cn} cn{per}"
        if item.team is not None:
            cargo += f" ({item.team.double_capacity_cn} cn with double the team)"
        stats.append(StatLine(label="Cargo", value=cargo))
        if item.per_section and item.max_sections:
            stats.append(StatLine(label="Sections", value=f"1–{item.max_sections}"))
        slots = [f"{n} {k}" + ("" if n == 1 else "s")
                 for k, n in item.weapon_slots.items()]
        if slots:
            stats.append(StatLine(label="Weaponry", value=", ".join(slots) + (
                " (ram built in)" if item.built_in_weapons else "")))
        if item.required_animals:
            stats.append(StatLine(label="Animals", value=item.required_animals))
        if item.required_crew:
            stats.append(StatLine(label="Crew", value=item.required_crew))
        if item.max_mercenaries:
            stats.append(StatLine(label="Mercenaries", value=str(item.max_mercenaries)))
        stats += _cost_weight(item, price_cp, weight_cn)

    elif isinstance(item, AnimalArmor):
        stats.append(StatLine(label="Type", value="Animal Armour"))
        if item.sets_ac is not None:
            stats.append(StatLine(label="AC", value=ac_pair(item.sets_ac)))
        else:
            stats.append(StatLine(label="AC", value=f"+{item.ac_bonus}"))
        if item.fits:
            stats.append(StatLine(label="Fits", value=", ".join(item.fits)))
        stats += _cost_weight(item, price_cp, weight_cn)

    elif isinstance(item, ShipWeapon):
        stats.append(StatLine(label="Type", value=f"Ship Weapon ({item.weapon_kind})"))
        for r in item.crew_table:
            stats.append(StatLine(label=f"{r.crew} crew", value=(
                f"THAC0 {r.thac0} [{_signed(r.attack_bonus)}], "
                f"fires every {r.fires_every_rounds} rounds")))
        if not item.crew_table:
            stats.append(StatLine(label="THAC0",
                                  value=f"{item.thac0} [{_signed(item.attack_bonus)}]"))
        if item.range:
            stats.append(StatLine(label="Range", value=item.range))
        if item.damage_vs_monsters:
            stats.append(StatLine(label="Damage", value=(
                f"{item.damage_vs_ships} hull vs ships; "
                f"{item.damage_vs_monsters} hp vs monsters")))
        if item.fits:
            stats.append(StatLine(label="Fits", value=", ".join(
                _vessel_name(v) for v in item.fits)))
        stats += _cost_weight(item, price_cp, weight_cn)

    else:  # AdventuringGear and anything else
        stats.append(StatLine(label="Type", value="Gear"))
        if isinstance(item, AdventuringGear) and item.bundle_count > 1:
            stats.append(StatLine(label="Bundle", value=str(item.bundle_count)))
        weapon = item.as_weapon() if isinstance(item, AdventuringGear) else None
        if weapon is not None:
            use = ", ".join(u for u, on in (("melee", weapon.melee), ("thrown", weapon.ranged)) if on)
            rng = (f", {weapon.range_short}/{weapon.range_medium}/{weapon.range_long} ft"
                   if weapon.ranged and weapon.range_short else "")
            stats.append(StatLine(label="As a weapon",
                                  value=f"{weapon.name}: {weapon.damage.variable}, {use}{rng}"))
        stats += _cost_weight(item, price_cp, weight_cn)

    description = (item.text_under(lambda r: bool(getattr(ruleset, r, False)))
                   if ruleset is not None else item.description or None)
    return DetailCard(stats=stats, description=description,
                      notes=list(getattr(item, "notes", None) or []))
