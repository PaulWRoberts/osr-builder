"""Bonded companions: who may keep them, how many, and their stat blocks.

A grant (``aose/models/companion.py``) comes from a reached feature, a chosen
option or tier (``iter_reached``), or the pack's ``companions.yaml`` (a spell
or a ritual: the druid's *Animal Friendship*, the demonic familiar). A bonded
companion is an ``AnimalInstance`` with ``bond`` (the grant's key) and
``stats`` (its own stat block, an ``Animal``), so it is a storage location, a
Company row and an animal card like any bought animal, and
``items.catalog_item`` reads its stats in place of a catalog entry.

Rules encoded (the limits are data on each grant):
- Beast master (CC3): one companion per level; their Hit Dice together no
  more than the beast master's level.
- Hunter (DPB p68): a single animal companion, of a Level no higher than the
  hunter's.
- Mossling Bird Friend, Bird companion (DPB p112): one bird of Level 1 or less.
- *Animal Friendship* (PB p154): up to 2 HD of animals per level of the caster.
- Paladin's warhorse (PB p62), chaos knight's infernal steed (DG p118): a
  warhorse with AC 5 [14], 5+5 HD and movement 180′ (60′).
- Demonic familiar (DG p142–143): one, of the demons its ritual lists; the
  caster must be Neutral or Chaotic; while it serves, the caster's maximum hit
  points rise by 1d4 and they save at +2 versus magic within 20′ of it; its
  death costs the caster a level, XP falling to the new level's lowest.

Hit Dice are counted whole for the limits ("3+1" is 3); under 1 HD counts ½.
A companion's hit points are rolled on its Hit Dice when it is bonded (d8s,
"N+x" adds x, ½ HD is 1d4: RB p28).

Pure apart from rolling: every die goes through ``aose.engine.dice`` (via
``encounters``), so a request's dice tray shows them.
"""
from __future__ import annotations

import random
import uuid
from dataclasses import dataclass

from aose.data.loader import GameData
from aose.engine import encounters, monster_stats
from aose.engine.features import character_level, iter_reached
from aose.engine.sources import content_available
from aose.engine.spells import accessible_levels, caster_type_of
from aose.models import Animal, AnimalAttack, AnimalInstance, CharacterSpec
from aose.models.bestiary import BestiaryMonster
from aose.models.companion import CompanionGrant
from aose.models.game import DEFAULT_CORE_SOURCE


class BondError(ValueError):
    """A companion the character can't bond, or a bond that isn't there."""


@dataclass(frozen=True)
class BondGrant:
    key: str               # the feature's id, or the companions.yaml grant's
    grant: CompanionGrant
    level: int             # the granting class's level (a race's: the character's Level)
    name: str              # the feature or grant's name ("Animal Companions")
    source: str            # who grants it ("Beast Master", "Animal Friendship")


# ── Who may keep companions ────────────────────────────────────────────────

def _source_in_play(source: str | None, spec: CharacterSpec, data: GameData) -> bool:
    """A book's content is in play: the pack's core books always are (OSE's
    Referee's Book, Dolmenwood's Monster Book), any other when switched on."""
    if source in (None, DEFAULT_CORE_SOURCE):
        return True
    book = data.sources.get(source)
    return bool(book and book.core) or source in spec.ruleset.content_sources


def _monster_in_play(entry: BestiaryMonster, spec: CharacterSpec, data: GameData) -> bool:
    return _source_in_play(entry.source, spec, data)


def _spell_level(spec: CharacterSpec, data: GameData, spell_id: str) -> int | None:
    """The highest level of a class that can cast ``spell_id`` now: it is on
    the class's lists and the class has slots of its level."""
    spell = data.spells.get(spell_id)
    if spell is None or not content_available(spell, spec.ruleset):
        return None
    levels = []
    for entry in spec.classes:
        cls = data.classes.get(entry.class_id)
        if (cls is not None and set(spell.spell_lists) & set(cls.spell_lists)
                and spell.level in accessible_levels(entry, cls)):
            levels.append(entry.level)
    return max(levels, default=None)


def _caster_level(spec: CharacterSpec, data: GameData) -> int | None:
    levels = [e.level for e in spec.classes
              if (cls := data.classes.get(e.class_id)) is not None
              and caster_type_of(cls, data) is not None]
    return max(levels, default=None)


def grants(spec: CharacterSpec, data: GameData) -> list[BondGrant]:
    """Every companion grant the character has now, first by features (in
    ``iter_reached`` order), then the pack's spell and ritual grants. A
    monster NPC has none."""
    if spec.monster is not None or not spec.classes:
        return []
    out: list[BondGrant] = []
    seen: set[str] = set()
    for feat, level, src in iter_reached(spec, data):
        grant = getattr(feat, "companions", None)
        if grant is None or level is None or feat.id in seen:
            continue
        seen.add(feat.id)
        out.append(BondGrant(feat.id, grant, level, feat.name, src))
    for grant in data.companion_grants.values():
        if grant.id in seen or not _source_in_play(grant.source, spec, data):
            continue
        if grant.alignments and spec.alignment not in grant.alignments:
            continue
        if grant.requires_spell:
            level = _spell_level(spec, data, grant.requires_spell)
        elif grant.requires_caster:
            level = _caster_level(spec, data)
        else:
            level = character_level(spec)
        if level is None:
            continue
        spell = data.spells.get(grant.requires_spell) if grant.requires_spell else None
        out.append(BondGrant(grant.id, grant, level, grant.name,
                             spell.name if spell else grant.name))
    return out


def grant_for(spec: CharacterSpec, data: GameData, key: str) -> BondGrant | None:
    return next((g for g in grants(spec, data) if g.key == key), None)


# ── Limits ─────────────────────────────────────────────────────────────────

def hd_value(hd: str) -> float:
    """Hit Dice for the limits: whole dice, adjustments ignored, ½ under 1."""
    whole, _ = encounters.parse_rating(hd)
    return whole or 0.5


@dataclass(frozen=True)
class Limits:
    max_count: int | None
    max_total_hd: float | None
    max_hd: int | None


def limits(bg: BondGrant) -> Limits:
    g = bg.grant
    per = lambda v: bg.level if v == "level" else v  # noqa: E731
    return Limits(
        max_count=per(g.max_count),
        max_total_hd=None if g.hd_per_level is None else g.hd_per_level * bg.level,
        max_hd=per(g.max_hd),
    )


def bonded(spec: CharacterSpec, key: str) -> list[AnimalInstance]:
    return [a for a in spec.animals if a.bond == key]


def _hd_of(animal: AnimalInstance) -> float:
    return hd_value(animal.stats.hd) if animal.stats is not None else 0


def total_hd(spec: CharacterSpec, key: str) -> float:
    return sum(_hd_of(a) for a in bonded(spec, key))


def refusal(spec: CharacterSpec, bg: BondGrant, hd: str | None = None) -> str | None:
    """Why another companion (of ``hd``, when given) can't be bonded under
    this grant; None when it can."""
    lim = limits(bg)
    have = bonded(spec, bg.key)
    noun = bg.grant.noun
    if lim.max_count is not None and len(have) >= lim.max_count:
        return (f"Already {len(have)} {noun}{'s' if len(have) != 1 else ''}: "
                f"the most {bg.source} allows at level {bg.level}."
                if lim.max_count != 1 else f"Already has {_a(noun)}.")
    if hd is None:
        if lim.max_total_hd is not None and total_hd(spec, bg.key) >= lim.max_total_hd:
            return f"No Hit Dice to spare: {_num(lim.max_total_hd)} HD at level {bg.level}."
        return None
    value = hd_value(hd)
    if lim.max_hd is not None and value > lim.max_hd:
        return f"Too powerful: {_a(noun)} may have at most {lim.max_hd} HD."
    if lim.max_total_hd is not None:
        left = lim.max_total_hd - total_hd(spec, bg.key)
        if value > left:
            return (f"Too many Hit Dice: {_num(left)} of {_num(lim.max_total_hd)} HD left "
                    f"at level {bg.level}.")
    return None


def _a(noun: str) -> str:
    return ("an " if noun[:1].lower() in "aeiou" else "a ") + noun


def _num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:g}"


# ── Stat blocks ────────────────────────────────────────────────────────────

_ALIGNMENTS = {"lawful": "law", "neutral": "neutral", "chaotic": "chaos"}


def _alignment(text: str) -> str:
    return _ALIGNMENTS.get(str(text).strip().lower(), "any")


def _tables_stats(hd: str, data: GameData) -> dict:
    if not data.monster_attack_matrix or not data.monster_saves:
        raise BondError(f"This game has no monster tables to rate {hd} Hit Dice by.")
    return encounters.table_stats(hd, data)


def from_bestiary(entry: BestiaryMonster, variant: int | None, data: GameData) -> tuple[Animal, str]:
    """A catalogue monster as a companion's stat block, and the dice its hit
    points are rolled on."""
    if entry.ac is None:
        raise BondError(f"{entry.name} has no Armour Class to fight with.")
    v = None
    if entry.variants:
        if variant is None or not 0 <= variant < len(entry.variants):
            variant = 0
        v = entry.variants[variant]
    if (entry.thac0 is None and not (v and v.thac0 is not None) or entry.saves is None) and not (
            data.monster_attack_matrix and data.monster_saves):
        raise BondError(f"This game has no monster tables to rate {entry.name} by.")
    numbers = encounters.catalogue_stats(entry, variant, data)
    hd, thac0, saves = numbers["hd"], numbers["thac0"], numbers["saves"]
    attacks = []
    for i, routine in enumerate(entry.attacks):
        for a in routine:
            attacks.append(AnimalAttack(
                name=a.name, count=a.count, damage=a.damage or "—",
                note=", ".join(x for x in ("or" if i else None, a.effect) if x) or None))
    name = entry.name + (f" ({hd} HD)" if v else "")
    stats = Animal(
        id=f"bestiary:{entry.id}", name=name, category="companion", cost_gp=0,
        item_type="animal", source=entry.source, page=entry.page,
        description=entry.description or None,
        hd=hd, save_as_hd=encounters.parse_rating(hd)[0] or "NH",
        hp=v.hp if v else entry.hp, ac=numbers["ac"],
        attacks=attacks, morale=entry.morale if entry.morale is not None else 7,
        alignment=_alignment(entry.alignment), xp=v.xp if v else entry.xp,
        movement=entry.movement, traits=[a.name for a in entry.abilities],
        saves=saves, attack_bonus=19 - thac0)
    return stats, numbers["hp_roll"]


def from_animal(item: Animal, grant: CompanionGrant, data: GameData) -> tuple[Animal, str]:
    """A catalogue animal as a companion's stat block (a steed with its
    ``overrides``), and its hit-point dice."""
    o = grant.overrides
    update: dict = {"cost_gp": 0}
    if o is not None:
        if o.ac is not None:
            update["ac"] = o.ac
        if o.movement is not None:
            update["movement"] = o.movement
        if o.hd is not None:
            update["hd"] = o.hd
            update["save_as_hd"] = encounters.parse_rating(o.hd)[0] or "NH"
            if o.by_hd and data.monster_attack_matrix and data.monster_saves:
                update["saves"] = None
                update["attack_bonus"] = None
    if grant.noun and grant.animal:
        update["name"] = grant.noun[:1].upper() + grant.noun[1:]
    stats = item.model_copy(update=update)
    return stats, encounters.hit_dice(stats.hd)


def custom(name: str, hd: str, ac: int, movement: str, morale: int, data: GameData,
           attack: str = "", damage: str = "") -> tuple[Animal, str]:
    """A companion the referee describes (an animal with no catalogue entry):
    its THAC0 and saves from the monster tables at its Hit Dice."""
    name = name.strip()
    if not name:
        raise BondError("Name the creature.")
    encounters.parse_rating(hd)
    if not -10 <= ac <= 12:
        raise BondError("Armour Class must be between -10 and 12.")
    if not 2 <= morale <= 12:
        raise BondError("Morale must be between 2 and 12.")
    _tables_stats(hd, data)
    attacks = []
    if attack.strip():
        attacks.append(AnimalAttack(name=attack.strip(), damage=encounters.check_amount(damage or "1d4")))
    stats = Animal(
        id="custom", name=name, category="companion", cost_gp=0, item_type="animal",
        hd=hd.strip(), save_as_hd=encounters.parse_rating(hd)[0] or "NH",
        hp=max(1, round(encounters.parse_rating(hd)[0] * 4.5) or 2), ac=ac,
        attacks=attacks, morale=morale, movement=movement.strip() or "120′ (40′)")
    return stats, encounters.hit_dice(hd)


# ── Bond and release ───────────────────────────────────────────────────────

def bond(spec: CharacterSpec, data: GameData, key: str, *, monster_id: str | None = None,
         variant: int | None = None, animal_id: str | None = None,
         custom_stats: tuple[Animal, str] | None = None, name: str = "",
         rng: random.Random | None = None) -> AnimalInstance:
    """Add a companion under grant ``key`` (mutates ``spec``): a catalogue
    monster, a catalogue animal or a typed one, as the grant allows, within
    its limits. Its hit points (and any owner hit points) are rolled."""
    bg = grant_for(spec, data, key)
    if bg is None:
        raise BondError("This character can't keep that kind of companion.")
    g = bg.grant
    if g.animal:
        animal_id, monster_id, custom_stats = g.animal, None, None
    if monster_id:
        entry = data.bestiary.get(monster_id)
        if entry is None or not _monster_in_play(entry, spec, data):
            raise BondError("No such monster in the catalogue.")
        if g.monsters and monster_id not in g.monsters:
            raise BondError(f"A {g.noun} must be one of: "
                            + ", ".join(data.bestiary[m].name for m in g.monsters) + ".")
        stats, hp_roll = from_bestiary(entry, variant, data)
    elif animal_id:
        item = data.items.get(animal_id)
        if not isinstance(item, Animal) or not content_available(item, spec.ruleset):
            raise BondError("No such animal in the catalogue.")
        if g.monsters:
            raise BondError(f"A {g.noun} must come from the monster catalogue.")
        stats, hp_roll = from_animal(item, g, data)
    elif custom_stats is not None:
        if g.monsters or not g.custom:
            raise BondError(f"A {g.noun} can't be typed in.")
        stats, hp_roll = custom_stats
    else:
        raise BondError("Choose a creature.")
    why = refusal(spec, bg, stats.hd)
    if why:
        raise BondError(why)
    stats = stats.model_copy(update={"hp": encounters.roll_hp(hp_roll, rng)})
    inst = AnimalInstance(
        instance_id=uuid.uuid4().hex, catalog_id=stats.id, name=name.strip(), bond=key,
        stats=stats,
        owner_hp=max(0, encounters.roll_amount(g.owner_hp, rng)) if g.owner_hp else 0)
    spec.animals = [*spec.animals, inst]
    return inst


def grant_of(spec: CharacterSpec, data: GameData, animal: AnimalInstance) -> CompanionGrant | None:
    """The grant a companion serves under: the character's (the limits at
    its level), else the data's (a feature since lost)."""
    if animal.bond is None:
        return None
    bg = grant_for(spec, data, animal.bond)
    if bg is not None:
        return bg.grant
    if animal.bond in data.companion_grants:
        return data.companion_grants[animal.bond]
    for cls in data.classes.values():
        for feat in cls.features:
            if feat.id == animal.bond and feat.companions:
                return feat.companions
    return None


def release(spec: CharacterSpec, data: GameData, instance_id: str, *, died: bool = False) -> AnimalInstance:
    """Part with a bonded companion (mutates ``spec``): dismissed, or dead
    (``died``), which costs the owner a level when its grant says so. The
    caller first unloads it and takes off its barding."""
    from aose.engine.energy_drain import energy_drain  # local: energy_drain imports hp
    animal = next((a for a in spec.animals if a.instance_id == instance_id), None)
    if animal is None or animal.bond is None:
        raise BondError("No such companion.")
    grant = grant_of(spec, data, animal)
    spec.animals = [a for a in spec.animals if a.instance_id != instance_id]
    if died and grant is not None and grant.level_lost_on_death:
        energy_drain(spec, data, 1, "new_min")
    return animal


def owner_hp(spec: CharacterSpec) -> int:
    """What serving companions add to their owner's maximum hit points."""
    return sum(a.owner_hp for a in spec.animals if a.bond is not None)


def attack_of(stats: Animal, data: GameData) -> monster_stats.AttackStats:
    if stats.attack_bonus is not None:
        return monster_stats.AttackStats(thac0=19 - stats.attack_bonus,
                                         attack_bonus=stats.attack_bonus)
    return monster_stats.attack_for_hd(stats.hd, data)


# ── Checking a stored companion (campaign content rules) ───────────────────

def _most(notation: str) -> int:
    """The greatest total of hit-point dice ("5d8+5", "1d6x10", "3")."""
    m = encounters._AMOUNT.match(encounters.check_amount(notation))
    if m is None:
        return 0
    n, sides, mod, times, fixed = m.groups()
    if fixed is not None:
        return int(fixed)
    return (int(n) * int(sides) + (int(mod.replace(" ", "")) if mod else 0)) * (int(times) if times else 1)


_COMPARED_OUT = {"hp", "name"}


def check_bonded(spec: CharacterSpec, data: GameData, animal: AnimalInstance) -> str | None:
    """Why a stored companion isn't one the rules allow (its grant, the
    grant's limits, a stat block as its source prints it, hit points within
    its dice); None when it is. The campaign content check runs it on every
    newly bonded or changed companion, so an edited save can't forge one."""
    bg = grant_for(spec, data, animal.bond)
    if bg is None:
        return "This character can't keep that kind of companion."
    g = bg.grant
    if animal.stats is None:
        return "A companion needs its stat block."
    lim = limits(bg)
    have = bonded(spec, bg.key)
    if lim.max_count is not None and len(have) > lim.max_count:
        return f"Too many {g.noun}s."
    if lim.max_total_hd is not None and total_hd(spec, bg.key) > lim.max_total_hd:
        return f"Too many Hit Dice of {g.noun}s."
    try:
        if lim.max_hd is not None and hd_value(animal.stats.hd) > lim.max_hd:
            return f"{_a(g.noun).capitalize()} may have at most {lim.max_hd} HD."
        cid = animal.catalog_id
        if g.animal and cid != g.animal:
            return f"A {g.noun} is a {data.items[g.animal].name}."
        if cid.startswith("bestiary:"):
            entry = data.bestiary.get(cid.split(":", 1)[1])
            if entry is None or not _monster_in_play(entry, spec, data):
                return "No such monster in the catalogue."
            if g.monsters and entry.id not in g.monsters:
                return f"That isn't a {g.noun}."
            idx = next((i for i, v in enumerate(entry.variants) if v.hd == animal.stats.hd), None)
            expected, hp_roll = from_bestiary(entry, idx, data)
        elif cid == "custom":
            if g.monsters or g.animal or not g.custom:
                return f"A {g.noun} can't be typed in."
            s = animal.stats
            expected, hp_roll = custom(s.name, s.hd, s.ac, s.movement, s.morale, data,
                                       *((s.attacks[0].name, s.attacks[0].damage) if s.attacks else ()))
            if len(s.attacks) > 1:
                return "A described companion has one attack."
        else:
            item = data.items.get(cid)
            if not isinstance(item, Animal) or not content_available(item, spec.ruleset) or g.monsters:
                return "No such animal in the catalogue."
            expected, hp_roll = from_animal(item, g, data)
    except (BondError, encounters.EncounterError) as e:
        return str(e)
    if (expected.model_dump(exclude=_COMPARED_OUT) != animal.stats.model_dump(exclude=_COMPARED_OUT)):
        return "A companion's numbers are its stat block's."
    if not 1 <= animal.stats.hp <= max(1, _most(hp_roll)):
        return "A companion's hit points are rolled on its Hit Dice."
    if animal.owner_hp and (not g.owner_hp or animal.owner_hp > _most(g.owner_hp)):
        return "Those hit points aren't the companion's to give."
    return None
