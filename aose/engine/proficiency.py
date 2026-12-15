"""Weapon Proficiency optional rule — per-weapon proficiencies (PB p25).

Two dependent rules hang off it: Non-proficient attacks (the penalty below)
and Weapon specialisation (a 2nd slot on a weapon for +1/+1, martial only).

The character's *combat category* (martial / semi_martial / non_martial) is
DERIVED from the rate at which its THAC0 improves, so class data stays the
single source of truth:

* martial      — THAC0 improves every 3 levels (first drop at L4) → 4 slots, -2
* semi_martial — every 4 levels (first drop at L5)               → 3 slots, -3
* non_martial  — every 5 levels (first drop at L6)               → 1 slot,  -5

One extra proficiency slot is gained each time THAC0 improves.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from aose.engine.high_level import level_row
from aose.models import Armor, CharClass, CharacterSpec, Weapon

Category = Literal["martial", "semi_martial", "non_martial"]

_BASE_SLOTS: dict[Category, int] = {"martial": 4, "semi_martial": 3, "non_martial": 1}
_PENALTY: dict[Category, int] = {"martial": -2, "semi_martial": -3, "non_martial": -5}
# Most-martial-first ordering for multi-class resolution.
_MARTIALNESS: dict[Category, int] = {"martial": 0, "semi_martial": 1, "non_martial": 2}


def combat_category(cls: CharClass) -> Category:
    """Derive the proficiency category from the THAC0 progression's improvement
    rate.  Falls back to ``non_martial`` (safest: fewest slots) if the table
    never improves."""
    levels = sorted(cls.progression)
    if not levels:
        return "non_martial"
    base = cls.progression[levels[0]].thac0
    for lvl in levels[1:]:
        if cls.progression[lvl].thac0 < base:
            period = lvl - 1
            if period <= 3:
                return "martial"
            if period == 4:
                return "semi_martial"
            return "non_martial"
    return "non_martial"


def base_slot_count(category: Category) -> int:
    return _BASE_SLOTS[category]


def nonproficiency_penalty(category: Category) -> int:
    return _PENALTY[category]


def improvements_through_level(cls: CharClass, level: int) -> int:
    """Count THAC0 improvements (drops) at levels <= ``level``, including the
    ones High-level play adds past 14th (a level only reachable with it on)."""
    levels = sorted(cls.progression)
    if not levels:
        return 0
    levels += range(levels[-1] + 1, level + 1)
    count = 0
    prev = cls.progression[levels[0]].thac0
    for lvl in levels[1:]:
        if lvl > level:
            break
        row = level_row(cls, lvl)
        if row is None:
            break
        if row.thac0 < prev:
            count += 1
        prev = row.thac0
    return count


def proficiency_slots(cls: CharClass, level: int) -> int:
    """Total proficiency slots for a single class at ``level`` = base + gained."""
    return base_slot_count(combat_category(cls)) + improvements_through_level(cls, level)


# ── Base weapon resolution (magic variants count as their mundane type) ──────

def base_weapon_id(weapon: Weapon) -> str:
    """The mundane weapon type a (possibly magical/variant) weapon counts as for
    proficiency.  Variant weapons declare ``base_weapon``; a plain weapon is its
    own base.  Proficiency is per weapon *type*, so a "Sword +1" is the same
    proficiency as a "Sword"."""
    return weapon.base_weapon or weapon.id


def base_armor_id(armor: Armor) -> str:
    """The mundane armour type a (possibly magical/variant) piece counts as for
    class allowances.  Variant armour declares ``base_armor``; plain armour is
    its own base, so "Chain Mail +1" is allowed wherever "Chain Mail" is."""
    return armor.base_armor or armor.id


# ── Per-character accounting ────────────────────────────────────────────────

def is_proficient(weapon_id: str, spec: CharacterSpec) -> bool:
    return weapon_id in spec.weapon_proficiencies


def is_specialised(weapon_id: str, spec: CharacterSpec) -> bool:
    return weapon_id in spec.weapon_specialisations


def slots_spent(spec: CharacterSpec) -> int:
    """Each proficiency costs 1 slot; each specialisation costs 1 extra."""
    return len(spec.weapon_proficiencies) + len(spec.weapon_specialisations)


# ── Multi-class resolution (book is silent; most-martial wins) ──────────────

def category_for_classes(classes: list[CharClass]) -> Category:
    """The most martial category among the classes (smallest penalty)."""
    return min((combat_category(c) for c in classes),
               key=lambda cat: _MARTIALNESS[cat], default="non_martial")


def penalty_for_classes(classes: list[CharClass]) -> int:
    return nonproficiency_penalty(category_for_classes(classes))


def penalty_in_force(ruleset) -> bool:
    """Non-proficient attacks (PB p25): the to-hit penalty with any weapon the
    character is not proficient with. Needs Weapon proficiency on."""
    return ruleset.weapon_proficiency and ruleset.non_proficient_attacks


def specialisation_in_force(ruleset) -> bool:
    """Weapon specialisation (PB p25). Needs Weapon proficiency on."""
    return ruleset.weapon_proficiency and ruleset.weapon_specialisation


# PB p25: martial characters specialise in "a single, specific type of weapon".
MAX_SPECIALISATIONS = 1


def specialisation_allowed(classes: list[CharClass], ruleset) -> bool:

    """Specialisation is offered when the rule is in force and any class is
    martial."""
    return specialisation_in_force(ruleset) and any(
        combat_category(c) == "martial" for c in classes)


def total_proficiency_slots(pairs: list[tuple[CharClass, int]]) -> int:
    """Total slots for a (possibly multi-class) character: the max over classes
    of that class's slot count at its level."""
    return max((proficiency_slots(c, lvl) for c, lvl in pairs), default=0)


# ── Class allowance resolver ────────────────────────────────────────────────

def _normalize(text: str) -> str:
    """Lowercase and strip every non-alphanumeric character so that prose like
    ``war hammer`` / ``chainmail`` / ``plate mail`` all collapse onto the same
    key as the catalog id/name (``war_hammer`` / ``chain_mail`` / ``plate_mail``)."""
    return "".join(ch for ch in text.lower() if ch.isalnum())


def _resolve_entries(entries: list[str], candidates) -> "set[str] | str":
    """Resolve prose allowance entries to item ids by matching normalised ids
    and names, plus unique first-word-of-name aliases (so ``leather`` →
    ``leather_armor``).  Any entry that resolves to nothing → ``"all"``
    (fail-open)."""
    by_key: dict[str, str] = {}
    for item in candidates:
        by_key[_normalize(item.id)] = item.id
        by_key[_normalize(item.name)] = item.id
    # Unique first-word-of-name aliases (e.g. "Leather Armour" → "leather").
    first_word_counts: dict[str, int] = {}
    first_word_id: dict[str, str] = {}
    for item in candidates:
        words = item.name.split()
        if not words:
            continue
        fw = _normalize(words[0])
        if not fw:
            continue
        first_word_counts[fw] = first_word_counts.get(fw, 0) + 1
        first_word_id[fw] = item.id
    for fw, count in first_word_counts.items():
        if count == 1 and fw not in by_key:
            by_key[fw] = first_word_id[fw]
    resolved: set[str] = set()
    for entry in entries:
        match = by_key.get(_normalize(entry))
        if match is None:
            return "all"  # freeform / unrecognised → unrestricted
        resolved.add(match)
    return resolved


def equipment_profiles(spec, data) -> list:
    """What decides a character's weapons, armour and shields: its classes, or
    for a monster (a normal-human retainer) its stat block, which carries the
    same ``*_allowed`` fields."""
    if spec.monster is not None:
        monster = data.monsters.get(spec.monster.monster_id)
        return [monster] if monster else []
    from aose.engine.cults import active_cult, apply_weapon_doctrine
    classes = [data.classes[e.class_id] for e in spec.classes if e.class_id in data.classes]
    # A demon lord cult replaces the cleric's blunt-only doctrine (DG p15).
    return apply_weapon_doctrine(classes, active_cult(spec, data))


@dataclass(frozen=True)
class ProfileAllowance:
    """What one class (or a monster stat block) may wield: its weapon list,
    resolved as today (``"all"`` or ids), less its own ``weapons_barred``
    (base weapon ids, so a magic or material variant is barred like its
    base), plus what the combat-category exceptions need."""
    listed: "frozenset[str] | Literal['all']"
    category: "Category | None" = None     # None: a monster stat block
    missile_weapons: bool = True           # False: refuses missile weapons (knight)
    doctrine: bool = False                 # a religious weapon doctrine (cleric)
    barred: frozenset = frozenset()        # the class's own ``weapons_barred``

    def lists(self, weapon_id: str) -> bool:
        if weapon_id in self.barred:
            return False
        return self.listed == "all" or weapon_id in self.listed


def plural(name: str) -> str:
    """A kindred's name in the plural, for messages: Grimalkins, Dwarves."""
    if name.endswith("f"):
        return name[:-1] + "ves"
    return name if name.endswith("s") else name + "s"


@dataclass(frozen=True)
class KindredBar:
    """Weapons a character's kindred can't use, whatever its classes allow:
    sizes (a Small kindred's Large weapons, DW p41) and weapon types (OSE
    races' "cannot use longbows or two-handed swords", PB p32-39). Read from
    the race's reached features (:func:`aose.engine.features.kindred_bar`);
    a race-as-class character has none, its class being self-contained."""
    kindred: str = ""
    sizes: frozenset = frozenset()
    weapon_ids: frozenset = frozenset()

    def __bool__(self) -> bool:
        return bool(self.sizes or self.weapon_ids)

    def refuses(self, weapon: Weapon) -> bool:
        return (getattr(weapon, "size", None) in self.sizes
                or base_weapon_id(weapon) in self.weapon_ids or weapon.id in self.weapon_ids)

    def reason(self, weapon: Weapon) -> "str | None":
        """Why the kindred can't use ``weapon``, or None when it can."""
        who = plural(self.kindred) if self.kindred else "This kindred"
        size = getattr(weapon, "size", None)
        if size in self.sizes:
            return f"{who} can't use {size.capitalize()} weapons."
        if self.refuses(weapon):
            return f"{who} can't use the {weapon.name}."
        return None


NO_BAR = KindredBar()


@dataclass(frozen=True)
class WeaponAllowance:
    """A character's weapon allowance, asked one question: may it use this
    weapon? "Any weapon" stays any — never expanded into a list — so a weapon
    added to the catalogue later is allowed with no data change. The
    kindred's ``bar`` refuses on top of every class profile."""
    profiles: "tuple[ProfileAllowance, ...]" = ()
    # The RuleSet bools that are on: a weapon's ``doctrine_rule`` among them
    # lifts religious doctrine for it (clerics' energy guns, firearms).
    doctrine_rules: frozenset = frozenset()
    bar: KindredBar = NO_BAR

    @property
    def barred_sizes(self) -> frozenset:
        return self.bar.sizes

    def refusal(self, weapon: Weapon) -> "str | None":
        """Why this allowance refuses ``weapon`` (naming the kindred's bar when
        that is the reason), or None when it allows it."""
        if self.allows(weapon):
            return None
        return self.bar.reason(weapon) or f"This class cannot use {weapon.name!r}"

    def allows(self, weapon: Weapon) -> bool:
        if self.bar.refuses(weapon):
            return False
        base = base_weapon_id(weapon)
        minimum = getattr(weapon, "min_combat_category", None)
        if minimum is None:
            return any(p.lists(base) for p in self.profiles)
        # An energy weapon or firearm: an exception to the class list, gated by
        # combat category. A gun ignores the list; an energy blade also needs its
        # base weapon (a dagger, staff or sword) on the list. A religious
        # doctrine refuses guns unless the gun's own doctrine_rule is on.
        floor = _CATEGORY_RANK[minimum]
        return any(
            p.category is not None and _CATEGORY_RANK[p.category] >= floor
            and not (weapon.ranged and not p.missile_weapons)
            and not (p.doctrine and not weapon.class_list
                     and getattr(weapon, "doctrine_rule", None) not in self.doctrine_rules)
            and (not weapon.class_list or p.lists(base))
            for p in self.profiles)

    @property
    def listed(self) -> "frozenset[str] | Literal['all']":
        """The union of the profiles' weapon lists (quick equipment tables),
        less each class's and the kindred's barred weapons. ``"all"`` stays
        all: a caller drawing from it checks :meth:`allows` for the bars."""
        out: set[str] = set()
        for p in self.profiles:
            if p.listed == "all":
                return "all"
            out |= p.listed - p.barred
        return frozenset(out - self.bar.weapon_ids)


_CATEGORY_RANK = {"non_martial": 0, "semi_martial": 1, "martial": 2}

def allows_weapon(allowance: "WeaponAllowance | None", weapon: Weapon) -> bool:
    """``allowance.allows(weapon)``; ``None`` means no class restriction."""
    return allowance is None or allowance.allows(weapon)


def weapon_refusal(allowance: "WeaponAllowance | None", weapon: Weapon) -> "str | None":
    """``allowance.refusal(weapon)``; ``None`` (no restriction) refuses nothing."""
    return None if allowance is None else allowance.refusal(weapon)


def _profile_allowance(cls, resolved) -> ProfileAllowance:
    return ProfileAllowance(
        listed="all" if resolved == "all" else frozenset(resolved),
        category=combat_category(cls) if isinstance(cls, CharClass) else None,
        missile_weapons=getattr(cls, "missile_weapons", True),
        doctrine=bool(getattr(cls, "weapon_qualities_allowed", None))
        or bool(getattr(cls, "cult_weapon_restrictions", False)),
        barred=frozenset(getattr(cls, "weapons_barred", None) or ()))


def allowed_weapon_ids(classes: list[CharClass], data, ruleset=None, *,
                       bar: KindredBar = NO_BAR) -> WeaponAllowance:
    """The weapon allowance of ``classes`` (or a monster stat block) under
    ``ruleset``, with the character's kindred ``bar``: every caller with a
    character passes :func:`aose.engine.features.kindred_bar`; campaign
    content checks have no character and pass none. Name kept from when it
    returned ids or ``"all"``."""
    return WeaponAllowance(
        tuple(_profile_allowance(cls, r)
              for cls, r in zip(classes, _listed_per_class(classes, data, ruleset))),
        doctrine_rules=_rules_on(ruleset), bar=bar)


def _rules_on(ruleset) -> frozenset:
    """The names of ``ruleset``'s bool rules that are on."""
    if ruleset is None:
        return frozenset()
    return frozenset(name for name, f in type(ruleset).model_fields.items()
                     if f.annotation is bool and getattr(ruleset, name))


# Class-text categories a weapon list may name (knight, acrobat, bard).
_WEAPON_TOKENS = {
    "meleeweapons": lambda w: w.melee,
    "missileweapons": lambda w: w.ranged,
    "onehandedmeleeweapons": lambda w: w.melee and w.hands == 1,
    # Weapon size (DW p116): "Small weapons", "Medium weapons", "Large weapons".
    "smallweapons": lambda w: w.size == "small",
    "mediumweapons": lambda w: w.size == "medium",
    "largeweapons": lambda w: w.size == "large",
}

# Armour bulk (DW p117) on ``Armor.weight_class``: "Light armour", "Medium
# armour", "Heavy armour" (the ``armor`` spelling too).
_ARMOR_TOKENS = {f"{bulk}{spelling}": bulk
                 for bulk in ("light", "medium", "heavy") for spelling in ("armour", "armor")}


def unresolved_allowance_entries(entries, candidates, *, armor: bool) -> list[str]:
    """The entries of a class's weapon or armour list that name no token and
    no catalogue item (each reads as "any", the fail-open path)."""
    if entries == "all":
        return []
    tokens = _ARMOR_TOKENS if armor else _WEAPON_TOKENS
    return [e for e in entries if _normalize(e) not in tokens
            and _resolve_entries([e], candidates) == "all"]


def misspelt_tokens(entries, candidates, *, armor: bool) -> list[str]:
    """Unresolved entries shaped like a category token ("Ligth armour",
    "Large weapon"): the loader refuses them, so a token typo never falls
    open to "any". Free prose ("any appropriate to size", OSE) still does."""
    tail = ("armour", "armor") if armor else ("weapons", "weapon")
    return [e for e in unresolved_allowance_entries(entries, candidates, armor=armor)
            if _normalize(e).endswith(tail)]


def _resolve_weapon_entries(entries: list[str], weapons) -> "set[str] | str":
    """``_resolve_entries`` plus the category tokens above. A token expands
    only over weapons without a combat-category minimum: energy weapons are
    never on a list, only exceptions to it."""
    plain = [w for w in weapons if getattr(w, "min_combat_category", None) is None]
    out: set[str] = set()
    rest: list[str] = []
    for entry in entries:
        test = _WEAPON_TOKENS.get(_normalize(entry))
        if test is None:
            rest.append(entry)
        else:
            out |= {w.id for w in plain if test(w)}
    if rest:
        resolved = _resolve_entries(rest, weapons)
        if resolved == "all":
            return "all"
        out |= resolved
    return out


def _listed_per_class(classes, data, ruleset) -> "list[set[str] | str]":
    weapons = [i for i in data.items.values() if isinstance(i, Weapon)]
    optional_on = bool(ruleset is not None and getattr(ruleset, "optional_staves", False))
    per_class: list["set[str] | str"] = []
    for cls in classes:
        if cls.weapons_allowed == "all":
            per_class.append("all")
            continue
        resolved = _resolve_weapon_entries(list(cls.weapons_allowed), weapons)
        if optional_on and cls.optional_weapons_allowed and resolved != "all":
            extra = _resolve_weapon_entries(list(cls.optional_weapons_allowed), weapons)
            if extra == "all":
                resolved = "all"
            else:
                resolved = resolved | extra
        if cls.weapon_qualities_allowed and resolved != "all":
            wanted = set(cls.weapon_qualities_allowed)
            by_quality = {w.id for w in weapons if w.quality_ids & wanted}
            resolved = resolved | by_quality
        per_class.append(resolved)
    return per_class


def _union(values: list["set[str] | str"]) -> "set[str] | str":
    out: set[str] = set()
    for v in values:
        if v == "all":
            return "all"
        out |= v
    return out


def allowed_armor_ids(classes: list[CharClass], data) -> "set[str] | str":
    armors = [i for i in data.items.values() if isinstance(i, Armor) and not i.is_shield]
    per_class: list["set[str] | str"] = []
    for cls in classes:
        if cls.armor_allowed == "all":
            per_class.append("all")
        elif not cls.armor_allowed:           # empty list → nothing allowed
            per_class.append(set())
        else:
            per_class.append(_resolve_armor_entries(list(cls.armor_allowed), armors))
    return _union(per_class)


def _resolve_armor_entries(entries: list[str], armors) -> "set[str] | str":
    """``_resolve_entries`` after the bulk tokens: a token expands to the
    armour of that ``weight_class`` and never reaches the fail-open path."""
    out: set[str] = set()
    rest: list[str] = []
    for entry in entries:
        bulk = _ARMOR_TOKENS.get(_normalize(entry))
        if bulk is None:
            rest.append(entry)
        else:
            out |= {a.id for a in armors if a.weight_class == bulk}
    if rest:
        resolved = _resolve_entries(rest, armors)
        if resolved == "all":
            return "all"
        out |= resolved
    return out


def shields_allowed(classes: list[CharClass]) -> bool:
    return any(cls.shields_allowed for cls in classes)


def can_use_kit_item(classes: list[CharClass], item, data) -> bool:
    """Whether ``classes`` may wear ``item`` from a kit: armour they allow, a
    shield when they take one. Anything else (and an unknown item) passes;
    weapons are left to the equip gates."""
    if not isinstance(item, Armor):
        return True
    if item.is_shield:
        return shields_allowed(classes)
    allowed = allowed_armor_ids(classes, data)
    return allowed == "all" or base_armor_id(item) in allowed


def two_weapon_eligible(classes) -> bool:
    """A character may fight with two weapons when ANY of their classes lists
    STR or DEX as a prime requisite (Attacking with Two Weapons, optional)."""
    from aose.models import Ability
    wanted = {Ability.STR, Ability.DEX}
    return any(wanted & set(getattr(cls, "prime_requisites", ())) for cls in classes)



def disallowed_gear_in_play(ruleset, data) -> bool:
    """Using disallowed weapons and armour (DPB p119) applies: the rule is on
    and the game gives its penalties (``GameProfile.disallowed_gear``)."""
    return bool(getattr(ruleset, "disallowed_gear", False)) and \
        getattr(data.game, "disallowed_gear", None) is not None


# Under the rule any weapon is allowed, whatever the class lists or the
# kindred bars: a martial profile so guns and energy blades pass too.
_ANY_WEAPON = ProfileAllowance(listed="all", category="martial")


def gear_gates(classes, data, ruleset=None, bar: KindredBar = NO_BAR) -> dict:
    """The weapon, armour and shield gates for ``classes`` (and the kindred's
    ``bar``): every place that asks "may this character use it" (equipping,
    the sheet's Equip button, the shops, treasure warnings) reads these.
    Under Using disallowed weapons and armour (DPB p119) nothing is refused:
    the penalties come instead (:func:`disallowed_gear`)."""
    if disallowed_gear_in_play(ruleset, data):
        return dict(allowed_weapons=WeaponAllowance((_ANY_WEAPON,),
                                                    doctrine_rules=_rules_on(ruleset)),
                    allowed_armor="all", allow_shields=True)
    return dict(allowed_weapons=allowed_weapon_ids(classes, data, ruleset, bar=bar),
                allowed_armor=allowed_armor_ids(classes, data),
                allow_shields=shields_allowed(classes))


@dataclass(frozen=True)
class DisallowedGear:
    """What a character uses that its class or kindred bars, under Using
    disallowed weapons and armour (DPB p119): the equipped weapons (base
    ids), and whether its worn armour and its shield are barred."""
    weapons: frozenset = frozenset()
    armour: bool = False
    shield: bool = False

    def __bool__(self) -> bool:
        return bool(self.weapons or self.armour or self.shield)


NO_DISALLOWED = DisallowedGear()


def disallowed_gear(spec, data) -> DisallowedGear:
    """The barred gear ``spec`` has equipped, judged by its real allowance
    (classes and kindred bar). Empty unless the rule is in play."""
    if not disallowed_gear_in_play(spec.ruleset, data):
        return NO_DISALLOWED
    classes = equipment_profiles(spec, data)
    if not classes:
        return NO_DISALLOWED            # nothing decides its gear: nothing barred
    from aose.engine.equip import slot_item
    from aose.engine.features import kindred_bar
    real = allowed_weapon_ids(classes, data, spec.ruleset, bar=kindred_bar(spec, data))
    weapons = frozenset(
        base_weapon_id(item) for item in (slot_item(spec, s, data) for s in ("main_hand", "off_hand"))
        if isinstance(item, Weapon) and not real.allows(item))
    worn = slot_item(spec, "armor", data)
    armor_ok = allowed_armor_ids(classes, data)
    armour = (isinstance(worn, Armor) and not worn.is_shield and armor_ok != "all"
              and base_armor_id(worn) not in armor_ok)
    off = slot_item(spec, "off_hand", data)
    shield = isinstance(off, Armor) and off.is_shield and not shields_allowed(classes)
    return DisallowedGear(weapons=weapons, armour=armour, shield=shield)


def barred_instance_ids(spec, data) -> list[str]:
    """The instance ids of the barred gear ``spec`` has equipped under its own
    rules (:func:`disallowed_gear`): the weapons in hand, the armour and the
    shield."""
    gear = disallowed_gear(spec, data)
    if not gear:
        return []
    from aose.engine.equip import slot_item
    ids = []
    for item in spec.items:
        if item.equip in ("main_hand", "off_hand"):
            held = slot_item(spec, item.equip, data)
            if (isinstance(held, Weapon) and base_weapon_id(held) in gear.weapons) or \
                    (item.equip == "off_hand" and gear.shield
                     and isinstance(held, Armor) and held.is_shield):
                ids.append(item.instance_id)
        elif item.equip == "armor" and gear.armour:
            ids.append(item.instance_id)
    return sorted(ids)


def keeps_disallowed_gear(spec, old_rules, new_rules, data) -> bool:
    """Whether Using disallowed weapons and armour stays in force for ``spec``
    as its rules change from ``old_rules`` to ``new_rules`` (Phase 4b review
    I2): the rule was on, is now off, and ``spec`` wears gear it barred. Like
    two weapons, the penalties and the magic block keep applying until the
    gear is put down."""
    if not old_rules.disallowed_gear or new_rules.disallowed_gear:
        return False
    return bool(disallowed_gear(spec.model_copy(update={"ruleset": old_rules}), data))


def gear_blocks_magic(spec, data) -> bool:
    """Disallowed armour or a disallowed shield worn: no spell casting and no
    capability of a magical nature (DPB p119)."""
    gear = disallowed_gear(spec, data)
    return gear.armour or gear.shield


def gear_magic_refusal(data) -> str:
    """The refusal a cast or a magical use answers in barred armour."""
    return (f"Disallowed armour or shield: no spell casting or glamours "
            f"({data.game.disallowed_gear.page}).")


def equip_gates(spec, data) -> dict:
    """The keyword gates ``equip.equip`` takes for a character equipping its
    own gear: the weapons, armour and shields its classes allow (or, under
    disallowed gear, everything; :func:`gear_gates`), the two-weapon flags
    and the gargantua one-handed two-handed exception. Shared by the sheet's
    equip route and weapon loadouts."""
    from aose.engine.features import kindred_bar, one_handed_two_handed_weapons
    classes = equipment_profiles(spec, data)
    return dict(
        two_weapon=spec.ruleset.two_weapon_fighting,
        eligible=two_weapon_eligible(classes),
        gargantua_1h_2h=one_handed_two_handed_weapons(spec, data),
        **gear_gates(classes, data, spec.ruleset, bar=kindred_bar(spec, data)),
    )


def resolve_weapon_choice(raw: str, data) -> "str | None":
    """A player's weapon choice (an id, or a name or type name in any case) as
    the base weapon id it names; None when it names no weapon. Specialisation
    is per weapon type, so "Longsword" and "longsword" are one choice."""
    text = (raw or "").strip()
    item = data.items.get(text)
    if isinstance(item, Weapon):
        return base_weapon_id(item)
    wanted = text.casefold()
    for weapon in data.items.values():
        if isinstance(weapon, Weapon) and wanted in (
                weapon.id.casefold(), weapon.name.casefold(),
                (weapon.type_name or "").casefold()):
            return base_weapon_id(weapon)
    return None


def specialisable_weapons(spec, data) -> list[dict]:
    """The base weapons a weapon-specialist pick may name: those the
    character's classes allow less its kindred bar, and not yet specialised,
    by name."""
    from aose.engine.features import kindred_bar
    allowance = allowed_weapon_ids(equipment_profiles(spec, data), data, spec.ruleset,
                                   bar=kindred_bar(spec, data))
    taken = set(spec.weapon_specialisations)
    weapons = (w for w in data.items.values()
               if isinstance(w, Weapon) and base_weapon_id(w) == w.id)
    return [{"id": w.id, "name": w.type_name or w.name}
            for w in sorted(weapons, key=lambda w: (w.type_name or w.name))
            if allowance.allows(w) and w.id not in taken]


def retainer_equip_gates(spec, data) -> dict:
    """:func:`equip_gates` for a retainer equipping its own gear: the same
    class, kindred, armour and shield gates as a player character. A
    retainer with nothing to decide its gear (a stat block missing from the
    pack) fails open, as an unresolved allowance does: any weapon its
    kindred bar allows, any armour, shields."""
    if equipment_profiles(spec, data):
        return equip_gates(spec, data)
    from aose.engine.features import kindred_bar
    if disallowed_gear_in_play(spec.ruleset, data):
        return dict(two_weapon=spec.ruleset.two_weapon_fighting,
                    **gear_gates([], data, spec.ruleset))
    return dict(
        two_weapon=spec.ruleset.two_weapon_fighting,
        allowed_weapons=WeaponAllowance((ProfileAllowance(listed="all"),),
                                        bar=kindred_bar(spec, data)),
        allowed_armor="all",
        allow_shields=True,
    )
