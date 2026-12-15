"""Attack profiles for equipped weapons.

Per OSE Advanced, melee attacks get STR modifier to both the attack roll and
damage; ranged attacks get DEX modifier to the attack roll and no STR
modifier to damage. A melee-and-missile (thrown) weapon's row is its melee use,
with its thrown use as the row's ``thrown`` figure.  When Non-proficient attacks is in effect (under ``weapon_proficiency``)
and the character lacks the relevant weapon proficiency, the class-derived
penalty applies to the attack roll (e.g. -2 for martial classes).  Weapon
specialisation adds +1 to hit and +1 to damage.

Damage uses ``damage.variable`` when the Variable Weapon Damage rule is on,
otherwise ``damage.default`` (1d6 for everything under the standard rule).

A synthetic **Unarmed** profile is always prepended (weapon_id "unarmed",
melee, 1d2 base damage, always proficient). It is always the first element
of the returned list.

Magic weapons: ``weapon.magic_bonus`` is added to both to-hit and damage.
Global ``attack``/``damage`` modifiers from active equipped magic items are
also included. A weapon with ``conditional_bonus`` carries an optional
``ConditionalAttack`` with the total enhanced bonus vs that creature type.
"""
from __future__ import annotations

from pydantic import BaseModel, model_serializer

from aose.data.loader import GameData
from aose.engine.ability_mods import ability_modifier
from aose.engine.attack_bonus import thac0, weapon_matrix_row
from aose.engine.ammo import (is_unloaded, loaded_attack_adjust, loaded_bonus,
                              loaded_stack, resolve_ammo)
from aose.engine.detail import format_damage, roll_span
from aose.engine.items import catalog_item, effective_item, item_weight_cn
from aose.engine.equip import equipped_instance, slot_item
from aose.engine.features import all_modifiers, feature_weapons, kindred_bar, on_person
from aose.engine.level_choices import talent_specialisation_in_force
from aose.engine.magic import effective_abilities
from aose.engine.proficiency import (
    base_weapon_id,
    disallowed_gear,
    is_proficient,
    is_specialised,
    penalty_for_classes,
    penalty_in_force,
    specialisation_in_force,
)
from aose.models import Ability, CharacterSpec, QualityRef, Weapon, WeaponDamage

UNARMED_DAMAGE = "1d2"

_ATTACK_CONDITION_NOTES = {
    "bright_light": "in bright light",
    "mounted": "while mounted",
    "drunk": "while drunk",
}
"""Display note for a conditional ``attack`` modifier. Unregistered conditions
fall back to ``condition.replace("_", " ")`` — mirrors ``_AC_CONDITION_NOTES``
and ``_VS_DISPLAY``."""

# Conditions the per-weapon to-hit math (`_atk_dmg`) evaluates itself: they are
# weapon-type-automatic and excluded from the character-level breakdown.
_HEADLINE_ATTACK_CONDITIONS = frozenset({"ranged", "melee"})


def _attack_condition_note(condition: str) -> str:
    return _ATTACK_CONDITION_NOTES.get(condition, condition.replace("_", " "))


class AttackModLine(BaseModel):
    source: str          # feature/item name, "—" fallback
    bonus: int           # +N bonus (better) / −N penalty (worse), signed
    conditional: bool    # True for situational modifiers
    note: str            # condition note ("" when unconditional)


class AttackBreakdown(BaseModel):
    thac0: int           # base class headline (unchanged by attack mods)
    attack_bonus: int    # 19 − thac0
    lines: list[AttackModLine]   # unconditional first, then conditional
    has_conditional: bool


class ConditionalAttack(BaseModel):
    """Bonus attack profile for a weapon with a conditional_bonus (e.g. vs undead)."""
    label: str            # e.g. "vs undead"
    to_hit_thac0: int
    to_hit_ascending: int
    damage: str


class ThrownAttack(BaseModel):
    """The thrown use of a melee-and-missile weapon (a dagger, spear, hand
    axe): DEX to the attack roll, no STR to damage, missile modifiers, and the
    range bands (OSE PB p23 / DPB p23)."""
    label: str = "thrown"
    to_hit_thac0: int
    to_hit_ascending: int
    damage: str
    range_ft: tuple[int, int, int] | None = None


class AttackProfile(BaseModel):
    weapon_id: str
    name: str
    count: int                # number of identical equipped copies (e.g. dual daggers → 2)
    melee: bool
    ranged: bool
    proficient: bool          # False only when the non-proficiency penalty applies
    specialised: bool = False # weapon-specialisation +1/+1 active
    to_hit_thac0: int         # final THAC0 after mods (lower = better)
    to_hit_ascending: int     # final attack-bonus (higher = better; +0 baseline)
    damage: str               # e.g. "1d8+1" or "1d6"
    range_ft: tuple[int, int, int] | None  # short / medium / long
    conditional: ConditionalAttack | None = None
    hand: str | None = None           # "main" / "off" when dual-wielding, else None
    unarmed: bool = False
    unloaded: bool = False           # launcher with no ammo loaded, or unable to fire
    unloaded_label: str = "unloaded"  # what the sheet says when ``unloaded``
    loaded_ammo_name: str | None = None
    # How many of the loaded ammo are left (None: nothing loaded, or it never
    # runs out). Omitted from the dump when None.
    loaded_ammo_count: int | None = None
    manageable_item_id: str | None = None   # plain catalog weapon id → click-to-manage; None for enchanted/unarmed
    # Descending AC with the attack matrix only: the natural roll needed against
    # AC 9 .. -3 (``weapon_matrix_row``); empty under the other AC systems.
    matrix: list[int] = []
    notes: list[str] = []            # material / condition notes (weapon + loaded ammo)
    card_notes: list[str] = []       # those of ``notes`` the item card already shows
    weight_cn: int = 0               # one weapon's effective weight (mithral halves it)
    # The weapon's quality ids as authored (melee, missile, two_handed, brace…):
    # the sheet's Notes column names the ones the row doesn't already say.
    qualities: list[str] = []
    # A melee-and-missile weapon's thrown figure; the row itself is the melee
    # use. Omitted from the dump when None, so a sheet without one is unchanged.
    thrown: ThrownAttack | None = None

    @model_serializer(mode="wrap")
    def _omit_unset(self, handler):
        out = handler(self)
        if isinstance(out, dict):
            for key in ("thrown", "loaded_ammo_count"):
                if out.get(key) is None:
                    out.pop(key, None)
        return out


_format_damage = format_damage   # one formatter for attack rows and item cards


def _atk_dmg(mods, *, melee: bool, ranged: bool) -> tuple[int, int]:
    """Sum global ``attack``/``damage`` add-modifiers that apply to a weapon of
    this kind.  Unconditional always; ``ranged``/``melee`` gated by the weapon;
    any other condition is situational and excluded from the number."""
    def applies(m) -> bool:
        if m.condition is None:
            return True
        if m.condition == "ranged":
            return ranged
        if m.condition == "melee":
            return melee
        return False
    atk = sum(m.value for m in mods if m.target == "attack" and m.op == "add" and applies(m))
    dmg = sum(m.value for m in mods if m.target == "damage" and m.op == "add" and applies(m))
    return atk, dmg


def _profile_for(weapon: Weapon, spec: CharacterSpec, data: GameData,
                 count: int, eff: dict, base_thac0: int,
                 g_atk: int, g_dmg: int,
                 ammo_bonus: int = 0, ammo_conditional=None,
                 ammo_name: str | None = None, ammo_count: int | None = None,
                 unloaded: bool = False,
                 manageable_item_id: str | None = None,
                 dual_penalty: int = 0,
                 ammo_attack_adjust: int = 0,
                 ammo_damage_adjust: int = 0,
                 ammo_notes: list[str] | None = None,
                 thrown: bool = False) -> AttackProfile:
    """``thrown``: the missile use of a melee-and-missile weapon (DEX to hit,
    no STR to damage); otherwise such a weapon's row is its melee use."""
    str_mod = ability_modifier(eff[Ability.STR])
    dex_mod = ability_modifier(eff[Ability.DEX])
    base_attack = 19 - base_thac0

    # Choose the relevant ability mod: melee weapons use STR; pure-ranged and
    # thrown use DEX to hit and nothing to damage.
    if weapon.melee and not thrown:
        atk_mod = str_mod
        dmg_mod = str_mod
    else:
        atk_mod = dex_mod
        dmg_mod = 0

    # The proficiency penalty applies only under Non-proficient attacks.
    # Specialisation (+1/+1) applies under Weapon specialisation OR
    # combat_talents (Weapon specialist is hidden under proficiency, so the two
    # never overlap) OR a class whose talents are in force with no rule and
    # offer a weapon specialist (DW p64).
    proficient = True
    prof_pen = 0
    specialised = False
    base_id = base_weapon_id(weapon)   # magic variants count as their base type
    if (specialisation_in_force(spec.ruleset) or spec.ruleset.combat_talents
            or talent_specialisation_in_force(spec, data)):
        specialised = is_specialised(base_id, spec)
    if penalty_in_force(spec.ruleset):
        classes = [data.classes[e.class_id] for e in spec.classes if e.class_id in data.classes]
        proficient = is_proficient(base_id, spec)
        if not proficient:
            prof_pen = penalty_for_classes(classes)
    spec_hit = 1 if specialised else 0
    spec_dmg = 1 if specialised else 0

    use_variable = spec.ruleset.variable_weapon_damage
    base_damage = weapon.damage.variable if use_variable else weapon.damage.default
    no_damage = not base_damage

    rng = None
    # A melee-and-missile weapon's row is melee: its range goes with its
    # thrown figure.
    if weapon.ranged and weapon.range_short is not None and (thrown or not weapon.melee):
        rng = (weapon.range_short, weapon.range_medium or 0, weapon.range_long or 0)

    # Material/condition to-hit (weapon + loaded ammo): to-hit only, not magic.
    mat_atk = weapon.attack_adjust + ammo_attack_adjust

    def hit_thac0(extra: int) -> int:
        return base_thac0 - atk_mod - prof_pen - spec_hit - extra - mat_atk - g_atk - dual_penalty

    def hit_asc(extra: int) -> int:
        return base_attack + atk_mod + prof_pen + spec_hit + extra + mat_atk + g_atk + dual_penalty

    def dmg(extra: int) -> str:
        if no_damage:
            return "—"
        return _format_damage(base_damage, dmg_mod + g_dmg + spec_dmg + weapon.damage_adjust
                              + ammo_damage_adjust + extra,
                              weapon.halve_damage)

    built_in = weapon.built_in_bonus.value if weapon.built_in_bonus else 0
    flat = weapon.magic_bonus + ammo_bonus + built_in

    conditional = None
    if weapon.conditional_bonus is not None:
        extra = flat + weapon.conditional_bonus.bonus
        conditional = ConditionalAttack(
            label=f"vs {weapon.conditional_bonus.vs}",
            to_hit_thac0=hit_thac0(extra),
            to_hit_ascending=hit_asc(extra),
            damage=dmg(extra),
        )
    elif ammo_conditional is not None:
        extra = flat + ammo_conditional.bonus
        conditional = ConditionalAttack(
            label=f"vs {ammo_conditional.vs}",
            to_hit_thac0=hit_thac0(extra),
            to_hit_ascending=hit_asc(extra),
            damage=dmg(extra),
        )

    return AttackProfile(
        weapon_id=weapon.id,
        name=weapon.name,
        count=count,
        melee=weapon.melee,
        ranged=weapon.ranged,
        proficient=proficient,
        specialised=specialised,
        to_hit_thac0=hit_thac0(flat),
        to_hit_ascending=hit_asc(flat),
        damage=dmg(flat),
        range_ft=rng,
        conditional=conditional,
        unarmed=False,
        unloaded=unloaded,
        loaded_ammo_name=ammo_name,
        loaded_ammo_count=ammo_count,
        manageable_item_id=manageable_item_id,
        notes=[*weapon.notes, *(ammo_notes or [])],
        weight_cn=item_weight_cn(weapon),
        qualities=[q.id for q in weapon.qualities],
    )


def _two_handed_variant(base: AttackProfile, weapon: "Weapon",
                        spec: CharacterSpec, damage_with) -> "AttackProfile | None":
    """For a versatile weapon under the variable-damage rule, return a second
    profile using the two-handed die. Returns None otherwise. ``damage_with``
    formats a die with the row's own damage modifiers."""
    if not (weapon.versatile and weapon.two_handed_damage
            and spec.ruleset.variable_weapon_damage):
        return None
    new_damage = damage_with(weapon.two_handed_damage)
    return base.model_copy(update={
        "name": f"{weapon.name} (Two-handed)",
        "damage": new_damage,
        "manageable_item_id": None,
    })


def _club_variant(weapon: "Weapon", spec: CharacterSpec, data: GameData,
                  eff: dict, base_thac0: int, mods, *, hand: str | None,
                  dual_penalty: int) -> "AttackProfile | None":
    """A weapon with the ``clubbing`` quality (an energy gun) may be swung in
    melee: a second, melee row with STR, the club die and none of the
    weapon's own bonuses (clubbing doesn't use its energy). Always usable,
    loaded or not, broken or not."""
    die = weapon.club_damage
    if die is None:
        return None
    # Named from the catalog: a broken gun still clubs as well as ever.
    catalog = data.items.get(weapon.id)
    club = weapon.model_copy(update={
        "name": f"{(catalog or weapon).name} (club)", "condition": "intact", "qualities": [QualityRef(id="melee")],
        "damage": WeaponDamage(variable=die), "magic_bonus": 0,
        "built_in_bonus": None, "conditional_bonus": None, "attack_adjust": 0,
        "damage_adjust": 0, "halve_damage": False, "notes": [], "cannot_fire": False,
        "accepts_ammo": []})
    g_atk, g_dmg = _atk_dmg(mods, melee=True, ranged=False)
    profile = _profile_for(club, spec, data, 1, eff, base_thac0, g_atk, g_dmg,
                           dual_penalty=dual_penalty)
    return profile.model_copy(update={"hand": hand})


def _unarmed_profile(spec: CharacterSpec, eff: dict,
                     base_thac0: int, g_atk: int, g_dmg: int) -> AttackProfile:
    """Synthetic unarmed strike — always prepended, always proficient."""
    str_mod = ability_modifier(eff[Ability.STR])
    base_attack = 19 - base_thac0
    return AttackProfile(
        weapon_id="unarmed",
        name="Unarmed",
        count=1,
        melee=True,
        ranged=False,
        proficient=True,
        to_hit_thac0=base_thac0 - str_mod - g_atk,
        to_hit_ascending=base_attack + str_mod + g_atk,
        damage=_format_damage(UNARMED_DAMAGE, str_mod + g_dmg),
        range_ft=None,
        conditional=None,
        unarmed=True,
    )


def _feature_weapon_profile(descriptor: dict, weapon_id: str, eff: dict,
                            base_thac0: int, g_atk: int, g_dmg: int) -> AttackProfile:
    """Synthetic always-available weapon from a feature's ``mechanical['weapon']``
    descriptor (e.g. the gargantua's thrown rock). Always proficient — no
    weapon-proficiency penalty, like Unarmed. Ranged ⇒ DEX to hit, flat damage;
    melee ⇒ STR to hit and damage. Not a catalog item, so no manage link."""
    melee = bool(descriptor.get("melee", False))
    ranged = bool(descriptor.get("ranged", not melee))
    str_mod = ability_modifier(eff[Ability.STR])
    dex_mod = ability_modifier(eff[Ability.DEX])
    atk_mod = str_mod if melee else dex_mod
    dmg_mod = str_mod if melee else 0
    base_attack = 19 - base_thac0
    rng = None
    r = descriptor.get("range")
    if ranged and r:
        rng = (r[0], r[1], r[2])
    return AttackProfile(
        weapon_id=weapon_id,
        name=descriptor.get("name", "Weapon"),
        count=1,
        melee=melee,
        ranged=ranged,
        proficient=True,
        to_hit_thac0=base_thac0 - atk_mod - g_atk,
        to_hit_ascending=base_attack + atk_mod + g_atk,
        damage=_format_damage(descriptor["damage"], dmg_mod + g_dmg),
        range_ft=rng,
        conditional=None,
        unarmed=False,
        manageable_item_id=None,
    )


def weapon_notes(weapon: Weapon, ruleset) -> list[str]:
    """Attack-row notes a weapon declares as data: its misfire range and the
    notes of optional rules that are on (a firearm's armour penetration)."""
    out = []
    if weapon.misfire:
        normal, damp = weapon.misfire
        out.append(f"Misfire {roll_span(normal)} (damp {roll_span(damp)})")
    out += [note for rule, note in weapon.rule_notes.items() if getattr(ruleset, rule, False)]
    return out


def _signed(n: int) -> str:
    """+1 / −1 with a true minus."""
    return f"+{n}" if n >= 0 else f"−{-n}"


def attack_profiles(spec: CharacterSpec, data: GameData) -> list[AttackProfile]:
    """One profile per *unique* equipped weapon, with the ``count`` field
    reflecting how many identical copies are ready.  Profiles are sorted by
    weapon name for stable rendering.

    The **Unarmed** synthetic profile is always prepended as the first element,
    even when no weapons are equipped.  Abilities are read via
    ``effective_abilities`` so ability-boosting magic items flow into STR/DEX.
    """
    eff = effective_abilities(spec, data)
    base_thac0 = thac0(spec, data)
    mods = all_modifiers(spec, data)

    def _ammo_args(weapon, weapon_inst):
        if not weapon.accepts_ammo:
            return {}
        a_bonus, a_cond = loaded_bonus(weapon_inst, spec, data)
        stack = loaded_stack(weapon_inst, spec, data)
        name = resolve_ammo(stack, data)["name"] if stack else None
        eff_ammo = effective_item(stack, data) if stack else None
        return {"ammo_bonus": a_bonus, "ammo_conditional": a_cond,
                "ammo_name": name,
                "ammo_count": (stack.count if stack is not None
                               and not getattr(eff_ammo, "unlimited", False) else None),
                "ammo_attack_adjust": loaded_attack_adjust(weapon_inst, spec, data),
                "ammo_damage_adjust": getattr(eff_ammo, "damage_adjust", 0) if eff_ammo else 0,
                "ammo_notes": list(eff_ammo.notes) if eff_ammo else [],
                "unloaded": is_unloaded(weapon_inst, weapon, spec, data)}

    main_w = slot_item(spec, "main_hand", data)
    off_w = slot_item(spec, "off_hand", data)
    dual = isinstance(main_w, Weapon) and isinstance(off_w, Weapon)
    off_hand_free = off_w is None
    # Using disallowed weapons (DPB p119): a barred weapon attacks at a penalty.
    barred = disallowed_gear(spec, data).weapons

    weapon_profiles: list[AttackProfile] = []
    for slot in ("main_hand", "off_hand"):
        inst = equipped_instance(spec, slot)
        item = slot_item(spec, slot, data)
        if not isinstance(item, Weapon) or item.condition == "destroyed":
            continue
        # A melee-and-missile weapon's row is its melee use (STR, melee mods);
        # its thrown use is a figure of its own (DEX, missile mods).
        both = item.melee and item.ranged
        g_atk, g_dmg = _atk_dmg(mods, melee=item.melee, ranged=item.ranged and not both)
        dual_penalty = 0
        hand = None
        if dual:
            if slot == "main_hand":
                dual_penalty, hand = -2, "main"
            else:
                dual_penalty, hand = -4, "off"
        gear_notes: list[str] = []
        if base_weapon_id(item) in barred:
            gear_pen = data.game.disallowed_gear.attack
            dual_penalty += gear_pen
            gear_notes = [f"Disallowed weapon {_signed(gear_pen)}"]
        base = _profile_for(item, spec, data, 1, eff, base_thac0, g_atk, g_dmg,
                            manageable_item_id=(inst.instance_id if inst else None),
                            dual_penalty=dual_penalty,
                            **_ammo_args(item, inst))
        declared = weapon_notes(item, spec.ruleset)
        base = base.model_copy(update={
            "hand": hand, "notes": [*base.notes, *declared, *gear_notes], "card_notes": declared})
        if both:
            t_atk, t_dmg = _atk_dmg(mods, melee=False, ranged=True)
            t = _profile_for(item, spec, data, 1, eff, base_thac0, t_atk, t_dmg,
                             dual_penalty=dual_penalty, thrown=True)
            base = base.model_copy(update={"thrown": ThrownAttack(
                to_hit_thac0=t.to_hit_thac0, to_hit_ascending=t.to_hit_ascending,
                damage=t.damage, range_ft=t.range_ft)})
        if item.cannot_fire:
            base = base.model_copy(update={"unloaded": True,
                                           "unloaded_label": "broken — cannot fire"})
        weapon_profiles.append(base)
        if off_hand_free:
            def damage_with(die, item=item, inst=inst):
                two = item.model_copy(update={
                    "damage": item.damage.model_copy(update={"variable": die})})
                return _profile_for(two, spec, data, 1, eff, base_thac0, g_atk, g_dmg,
                                    **_ammo_args(item, inst)).damage
            variant = _two_handed_variant(base, item, spec, damage_with)
            if variant is not None:
                weapon_profiles.append(variant)
        club = _club_variant(item, spec, data, eff, base_thac0, mods,
                             hand=hand, dual_penalty=dual_penalty)
        if club is not None:
            weapon_profiles.append(club)
    # Gear that is also a weapon (a flaming torch, thrown holy water or oil,
    # DPB p118): a row while the character carries it, as a feature weapon
    # is; one per kind, and none for a size its kindred can't use.
    bar = kindred_bar(spec, data)
    seen_gear: set[str] = set()
    for inst in on_person(spec):
        gear = catalog_item(inst, data)
        as_weapon = gear.as_weapon() if hasattr(gear, "as_weapon") else None
        if as_weapon is None or gear.id in seen_gear or bar.refuses(as_weapon):
            continue
        seen_gear.add(gear.id)
        g_atk, g_dmg = _atk_dmg(mods, melee=as_weapon.melee, ranged=as_weapon.ranged)
        weapon_profiles.append(_profile_for(as_weapon, spec, data, 1, eff, base_thac0,
                                            g_atk, g_dmg))
    for weapon_id, descriptor in feature_weapons(spec, data):
        melee = bool(descriptor.get("melee", False))
        ranged = bool(descriptor.get("ranged", not melee))
        g_atk, g_dmg = _atk_dmg(mods, melee=melee, ranged=ranged)
        weapon_profiles.append(
            _feature_weapon_profile(descriptor, weapon_id, eff, base_thac0, g_atk, g_dmg)
        )
    weapon_profiles.sort(key=lambda p: p.name)
    u_atk, u_dmg = _atk_dmg(mods, melee=True, ranged=False)
    profiles = [_unarmed_profile(spec, eff, base_thac0, u_atk, u_dmg), *weapon_profiles]
    if spec.ruleset.ac_system == "descending_matrix":
        profiles = [p.model_copy(update={"matrix": [
            roll for _ac, roll in weapon_matrix_row(base_thac0, p.to_hit_thac0)]})
            for p in profiles]
    return profiles


def attack_modifiers_detail(spec: CharacterSpec, data: GameData) -> AttackBreakdown:
    """Character-wide ``attack`` add-modifier breakdown for the Attack modal.

    The headline ``thac0``/``attack_bonus`` are the base class numbers (they
    apply only ``thac0``-target mods, never ``attack`` mods), so a global
    ``attack +1`` shows here as a line that explains a weapon's higher to-hit.
    Unconditional mods are listed first; situational mods (condition outside
    ``ranged``/``melee``) follow, flagged. ``ranged``/``melee`` mods are excluded
    — they are applied per-weapon by ``_atk_dmg`` and already shown on each row.
    """
    base_thac0 = thac0(spec, data)
    atk_adds = [m for m in all_modifiers(spec, data)
                if m.target == "attack" and m.op == "add"]
    lines: list[AttackModLine] = [
        AttackModLine(source=m.source or "—", bonus=m.value,
                      conditional=False, note="")
        for m in atk_adds if m.condition is None
    ]
    lines += [
        AttackModLine(source=m.source or "—", bonus=m.value, conditional=True,
                      note=m.note or _attack_condition_note(m.condition))
        for m in atk_adds
        if m.condition is not None and m.condition not in _HEADLINE_ATTACK_CONDITIONS
    ]
    return AttackBreakdown(
        thac0=base_thac0,
        attack_bonus=19 - base_thac0,
        lines=lines,
        has_conditional=any(ln.conditional for ln in lines),
    )
