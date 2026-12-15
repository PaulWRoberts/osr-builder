"""Deterministic character specs for the golden OSE sheet snapshot.

One real example plus, for every class, a level 1 and level 5 character under
two built-in presets. Nothing here is random: instance ids are fixed.
"""
from __future__ import annotations

import json

from aose.data.loader import GameData
from aose.engine.presets import builtin_presets
from aose.engine.proficiency import allowed_armor_ids, allowed_weapon_ids
from aose.models import Armor, CharacterSpec, Weapon
from aose.models.character import ClassEntry, ItemInstance
from aose.models.storage import CoinStack
from aose.paths import PROJECT_ROOT
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
LEVELS = (1, 5)
PRESET_IDS = ("beginner", "adnd_hybrid")


def _first_weapon(cls, data, ruleset):
    allowance = allowed_weapon_ids([cls], data, ruleset)
    for item_id in sorted(data.items):
        item = data.items[item_id]
        if isinstance(item, Weapon) and allowance.allows(item):
            return item_id
    return None


def _heaviest_armor(cls, data):
    allowed = allowed_armor_ids([cls], data)
    armors = [i for i in data.items.values()
              if isinstance(i, Armor) and not i.is_shield
              and (allowed == "all" or i.id in allowed)]
    if not armors:
        return None
    return max(armors, key=lambda a: (a.weight_cn, a.id)).id


def _spec_for(key, cls, level, ruleset, data) -> CharacterSpec:
    race_id = cls.race_locked or data.default_race_id
    abilities = {a: 13 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")}
    for ability, minimum in cls.ability_requirements.items():
        name = getattr(ability, "value", ability)
        abilities[name] = max(abilities[name], minimum)
    items = []
    weapon = _first_weapon(cls, data, ruleset)
    if weapon:
        items.append(ItemInstance(instance_id=f"{key}-w", catalog_id=weapon, equip="main_hand"))
    armor = _heaviest_armor(cls, data)
    if armor:
        items.append(ItemInstance(instance_id=f"{key}-a", catalog_id=armor, equip="armor"))
    return CharacterSpec(
        name=key,
        abilities=abilities,
        race_id=race_id,
        race_method="demihuman_class" if cls.race_locked else "race_and_class",
        classes=[ClassEntry(class_id=cls.id, level=level,
                            xp=cls.progression[level].xp_required,
                            hp_rolls=[1] * level)],
        alignment="neutral",
        ruleset=ruleset,
        items=items,
        coins=[CoinStack(instance_id=f"{key}-gp", denom="gp", count=50)],
    )


def golden_specs(data: GameData) -> dict[str, CharacterSpec]:
    specs: dict[str, CharacterSpec] = {}
    thorin = PROJECT_ROOT / "examples" / "thorin.json"
    specs["thorin"] = CharacterSpec.model_validate(json.loads(thorin.read_text(encoding="utf-8")))
    sources = sorted(s.id for s in data.sources.values() if not s.core)
    presets = {p.id: p for p in builtin_presets(data)}
    for class_id in sorted(data.classes):
        cls = data.classes[class_id]
        for level in LEVELS:
            for preset_id in PRESET_IDS:
                ruleset = presets[preset_id].ruleset.model_copy(
                    update={"content_sources": list(sources)})
                key = f"{class_id}-L{level}-{preset_id}"
                specs[key] = _spec_for(key, cls, level, ruleset, data)
    return specs


# --- magic items -----------------------------------------------------------
# Built to validate on the pre-refactor code (3817625) as well as today's, so
# the baseline in ``golden/ose_sheets_magic.json`` can be generated there.
MAGIC_CLASS_IDS = ("fighter", "magic_user", "cleric", "thief", "dwarf")
MAGIC_CATEGORIES = ("magic_rings", "magic_rods_staves_wands", "magic_potions",
                    "scrolls", "miscellaneous_magic_items")
_SPELL_LIST = {"magic_user": ("magic_user", "arcane", "spellbook"),
               "cleric": ("cleric", "divine", "scroll")}


def _first_enchantment(base, data, kind):
    from aose.engine.enchant import is_compatible
    for ench_id in ("generic_plus_1", "sword_plus_1", "armour_plus_1"):
        ench = data.enchantments[ench_id]
        if ench.kind == kind and is_compatible(base, ench):
            return ench_id
    return None


def _magic_spec(class_id, data) -> CharacterSpec:
    from aose.models import MagicItem
    from aose.models.character import MagicItemInstance, SpellSource, SpellSourceEntry
    from aose.models.ruleset import RuleSet
    cls = data.classes[class_id]
    key = f"magic-{class_id}"
    sources = sorted(s.id for s in data.sources.values() if not s.core)
    ruleset = RuleSet().model_copy(update={"content_sources": list(sources)})
    spec = _spec_for(key, cls, 5, ruleset, data)
    items = [i for i in spec.items if i.equip is None]
    for inst in spec.items:
        base = data.items[inst.catalog_id]
        ench = _first_enchantment(base, data, "armor" if isinstance(base, Armor) else "weapon")
        if ench:
            inst = inst.model_copy(update={"enchantment_id": ench})
        items.append(inst)
    spec.items = items
    magic = []
    for category in MAGIC_CATEGORIES:
        item_id = min(i.id for i in data.items.values()
                      if isinstance(i, MagicItem) and i.category == category)
        item = data.items[item_id]
        magic.append(MagicItemInstance(
            instance_id=f"{key}-{category}", catalog_id=item_id,
            equipped=bool(item.equippable),
            charges_max=item.max_charges, charges_remaining=item.max_charges))
    mystery = min(i.id for i in data.items.values()
                  if isinstance(i, MagicItem) and i.category == "magic_rings"
                  and i.id != magic[0].catalog_id)
    magic.append(MagicItemInstance(
        instance_id=f"{key}-unidentified", catalog_id=mystery,
        identified=False, appearance="A tarnished band"))
    spec.magic_items = magic
    if class_id in _SPELL_LIST:
        list_id, caster, kind = _SPELL_LIST[class_id]
        spell = min(s.id for s in data.spells.values()
                    if list_id in s.spell_lists and s.level == 1)
        spec.spell_sources = [SpellSource(
            instance_id=f"{key}-source", kind=kind, caster_type=caster,
            name=f"{class_id} source", entries=[SpellSourceEntry(spell_id=spell)])]
    return spec


def golden_magic_specs(data: GameData) -> dict[str, CharacterSpec]:
    return {f"magic-{c}": _magic_spec(c, data) for c in MAGIC_CLASS_IDS}


# --- Dolmenwood -------------------------------------------------------------
# Plan 2a Task 13 (Call 24): each kindred x class at Levels 1 and 5, a Level 15
# fighter, and a human thief under ``skill_expertise`` with points spent. Every
# die is fixed: HP rolls the die's top at Level 1 and 2 after; age and lifespan
# take every age die at 1. The ruleset is the pack's first preset, pinned. Gear
# is the first weapon the class and kindred allow and the lightest armour the
# class allows, so most sheets stay at full Speed.
DW_DATA_DIR = game_dir("dolmenwood")
DW_LEVELS = (1, 5)


def _dice_count(dice: str) -> int:
    return int(dice.split("d", 1)[0] or 1)


def _min_years(row) -> int:
    return row.base + _dice_count(row.dice) * row.times


def _lightest_armor(cls, data):
    allowed = allowed_armor_ids([cls], data)
    armors = [i for i in data.items.values()
              if isinstance(i, Armor) and not i.is_shield
              and (allowed == "all" or i.id in allowed)]
    return min(armors, key=lambda a: (a.weight_cn, a.id)).id if armors else None


def dw_race_method(cls) -> str:
    """How a golden sheet plays its class: a race-locked (kindred) class as a
    race-as-class (the wizard refuses one with race and class chosen
    separately), any other with race and class chosen separately."""
    return "demihuman_class" if cls.race_locked else "race_and_class"


def dw_pair_allowed(data: GameData, race_id: str, class_id: str, ruleset) -> bool:
    """Whether the wizard lets ``race_id`` take ``class_id``, by the class
    step's own gates (:func:`~aose.engine.sources.class_available` and
    :func:`~aose.engine.sources.class_open_to_race`)."""
    from aose.engine.sources import class_available, class_open_to_race
    cls = data.classes[class_id]
    method = dw_race_method(cls)
    return (class_available(cls, ruleset, method)
            and class_open_to_race(cls, data.races[race_id], ruleset, method,
                                   data.default_race_id))


def _dw_spec(key, race_id, cls, level, data, *, rules=None) -> CharacterSpec:
    from aose.data.games import pinned_spec
    from aose.engine.features import kindred_bar
    from aose.engine.presets import builtin_presets
    preset = next(p for p in builtin_presets(data) if p.id == data.game.first_preset)
    ruleset = preset.ruleset.model_copy(update=rules or {})
    die = int(cls.hit_die.split("d", 1)[1])
    rolls = min(level, cls.name_level)
    race = data.races[race_id]
    table = race.age_lifespan
    spec = pinned_spec(CharacterSpec(
        name=key,
        abilities={a: 13 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
        race_id=race_id,
        race_method=dw_race_method(cls),
        classes=[ClassEntry(class_id=cls.id, level=level,
                            xp=cls.progression[level].xp_required,
                            hp_rolls=[die] + [2] * (rolls - 1))],
        alignment="neutral",
        ruleset=ruleset,
        age=_min_years(table.starting) if table else None,
        lifespan=_min_years(table.lifespan) if table and table.lifespan else None,
        coins=[CoinStack(instance_id=f"{key}-gp", denom="gp", count=50)],
    ), data)
    allowance = allowed_weapon_ids([cls], data, spec.ruleset, bar=kindred_bar(spec, data))
    weapon = next((i for i in sorted(data.items)
                   if isinstance(data.items[i], Weapon) and allowance.allows(data.items[i])), None)
    if weapon:
        spec.items.append(ItemInstance(instance_id=f"{key}-w", catalog_id=weapon, equip="main_hand"))
    armor = _lightest_armor(cls, data)
    if armor:
        spec.items.append(ItemInstance(instance_id=f"{key}-a", catalog_id=armor, equip="armor"))
    return spec


# Plan 2b Task 6: two characters equipped by the rolled kit (DPB p19), each
# with a fixed seed. Seed 35 gives the human fighter plate mail + shield, a
# longsword and a dagger (DPB p64); seed 0 gives the grimalkin hunter the
# longbow row, which a Small kindred receives as a shortbow (DPB p68).
DW_KITS = {
    "human-fighter-L1-kit-slots": ("human", "fighter", 35, {"encumbrance": "slots"}),
    "grimalkin-hunter-L1-kit": ("grimalkin", "hunter", 0, None),
}


def _renumber(spec: CharacterSpec, key: str) -> CharacterSpec:
    """The kit's instance ids are uuid4 hex: give them fixed names, in order."""
    import re
    text = spec.model_dump_json()
    names: dict[str, str] = {}
    for uid in re.findall(r'"([0-9a-f]{32})"', text):
        names.setdefault(uid, f"{key}-{len(names) + 1}")
    for uid, name in names.items():
        text = text.replace(f'"{uid}"', f'"{name}"')
    return CharacterSpec.model_validate_json(text)


def _dw_kit_spec(key, race_id, class_id, seed, data, rules) -> CharacterSpec:
    """A Level 1 character whose gear is only its rolled kit, placed as the
    wizard places it (``place_kit``). The trinket keeps its number, no text."""
    import random

    from aose.engine import quick_equipment as qe
    from aose.models.kit import ChooseStep
    spec = _dw_spec(key, race_id, data.classes[class_id], 1, data, rules=rules)
    spec.items, spec.coins = [], []
    rng = random.Random(seed)
    results = []
    for part in qe.kit_parts(data, class_id, race_id):
        times = part.step.picks if isinstance(part.step, ChooseStep) else 1
        results.extend(qe.roll_part(part, data, rng, spec.ruleset) for _ in range(times))
    qe.place_kit(spec, qe.assemble(results, data), data)
    return _renumber(spec, key)


def _dw_rolled(spec: CharacterSpec, data: GameData, group_id: str, rng, pick: int | None = None) -> None:
    """Fill a choice group by its table roll (the wizard's ``roll_choice``),
    with the options other groups took off a shared table kept off."""
    from aose.engine.feature_choices import roll_choice, taken_options
    from aose.engine.level_choices import choice_group, choice_owners
    group = choice_group(spec, data, group_id)
    taken = taken_options(group, choice_owners(spec, data),
                          {k: v for k, v in spec.feature_choices.items() if k != group_id})
    have = spec.feature_choices.get(group_id, [])
    spec.feature_choices[group_id] = have + roll_choice(group, rng, pick=pick, taken=taken)


def _dw_fairy_magic_specs(data: GameData) -> dict[str, CharacterSpec]:
    """Phase 3b: an elf enchanter's glamours and runes (DPB p92-99), and a
    mossling fighter's knack and Symbiotic Flesh (p49, p112), each rolled with
    a fixed ``random.Random(key)``."""
    import random

    from aose.engine.feature_choices import effective_pick
    from aose.engine.grant_rolls import granted_picks
    from aose.engine.level_choices import choice_group
    out: dict[str, CharacterSpec] = {}
    key = "elf-enchanter-L5-runes"
    spec = _dw_spec(key, "elf", data.classes["enchanter"], 5, data)
    rng = random.Random(key)
    _dw_rolled(spec, data, "kindred_glamour", rng)
    _dw_rolled(spec, data, "glamours", rng, pick=effective_pick(choice_group(spec, data, "glamours"), 5))
    # Rune Granted at Levels 2-5 (totals): greater, lesser, nothing, lesser.
    spec.grant_rolls = {"rune_granted": {2: 9, 3: 5, 4: 2, 5: 6}}
    spec.feature_choices["lesser_runes"] = ["fog_cloud", "fog_cloud"]   # a duplicate adds uses
    lesser = effective_pick(choice_group(spec, data, "lesser_runes"), 5) + granted_picks(spec, data, "lesser_runes")
    _dw_rolled(spec, data, "lesser_runes", rng, pick=lesser - 2)
    _dw_rolled(spec, data, "greater_runes", rng, pick=granted_picks(spec, data, "greater_runes"))
    out[key] = spec
    key = "mossling-fighter-L5-knack"
    spec = _dw_spec(key, "mossling", data.classes["fighter"], 5, data)
    spec.feature_choices["knack"] = ["bird_friend"]
    _dw_rolled(spec, data, "symbiotic_flesh", random.Random(key), pick=5)
    out[key] = spec
    return out


def golden_dolmenwood_specs(data: GameData) -> dict[str, CharacterSpec]:
    from aose.engine.skills import spend_point
    from aose.models import RuleSet
    specs: dict[str, CharacterSpec] = {}
    ruleset = RuleSet(game=data.game.id)
    for race_id in sorted(data.races):
        for class_id in sorted(data.classes):
            # Only the pairs the wizard's class step accepts get a sheet: a
            # race that bars a class (allowed_classes) gets none, and a
            # kindred-class (race-locked) is played as its own kindred only
            # (DPB p180).
            if not dw_pair_allowed(data, race_id, class_id, ruleset):
                continue
            for level in DW_LEVELS:
                key = f"{race_id}-{class_id}-L{level}"
                specs[key] = _dw_spec(key, race_id, data.classes[class_id], level, data)
    specs["human-fighter-L15"] = _dw_spec("human-fighter-L15", "human",
                                          data.classes["fighter"], 15, data)
    key = "human-thief-L5-expertise"
    spec = _dw_spec(key, "human", data.classes["thief"], 5, data, rules={"skill_expertise": True})
    for skill_id in ("climb_wall", "climb_wall", "climb_wall", "pick_lock", "pick_lock",
                     "stealth", "stealth", "listen", "search", "disarm_mechanism"):
        spend_point(spec, data, "thief", skill_id)
    specs[key] = spec
    for key, (race_id, class_id, seed, rules) in DW_KITS.items():
        specs[key] = _dw_kit_spec(key, race_id, class_id, seed, data, rules)
    specs[DW_RESEARCH_KEY] = _dw_research_spec(DW_RESEARCH_KEY, data)
    specs.update(_dw_fairy_magic_specs(data))
    specs[DW_RETAINERS_KEY] = _dw_retainers_spec(DW_RETAINERS_KEY, data)
    specs.update(_dw_optional_rule_specs(data))
    return specs


DW_RETAINERS_KEY = "human-fighter-L3-retainers"


def _dw_retainers_spec(key, data) -> CharacterSpec:
    """Plan 4a Task 8: a Level 3 fighter's company (DPB p134-135), rolled with
    a fixed ``random.Random(key)``: a townsfolk on a Mean wage (2sp a day, no
    share), a Level 1 magician on the default Standard offer (no fee, a half
    share) carrying a premade book (DPB p72), and an elf enchanter on a Decent
    offer (no fee, a two-thirds share) with its glamours rolled. Every uuid
    (retainer, kit and book ids) is renumbered."""
    import random

    from aose.engine import retainers
    from aose.engine.retainer_pay import offer_terms
    spec = _dw_spec(key, "human", data.classes["fighter"], 3, data)
    rng = random.Random(key)
    offers = data.game.retainer_terms

    def take(r, offer_id=None):
        if offer_id is not None:
            r.wage_cp, r.share = offer_terms(r.spec, offers.offer(offer_id))
        spec.retainers.append(r)

    take(retainers.generate_monster_retainer(
        name="Townsfolk", monster_id="townsfolk", alignment="neutral",
        hiring_spec=spec, data=data, rng=rng), "mean")
    take(retainers.generate_retainer(
        name="Magician", class_ids=["magician"], level=1, race_id="human",
        alignment="neutral", hiring_spec=spec, data=data, rng=rng))
    take(retainers.generate_retainer(
        name="Enchanter", class_ids=["enchanter"], level=1, race_id="elf",
        alignment="neutral", hiring_spec=spec, data=data, rng=rng), "decent")
    return _renumber(spec, key)


def _dw_optional_rule_specs(data: GameData) -> dict[str, CharacterSpec]:
    """Plan 4b Task 8: three characters under Dolmenwood's optional rules,
    each fixed by ``random.Random(key)`` where a die is rolled.

    - A breggle fighter with a rolled background (DPB p34), struck to death's
      door and saved by magic: 1 HP and a point lost from a random ability
      score (DPB p168).
    - A grimalkin thief using disallowed gear (DPB p119): a two-handed sword
      (Large, barred to a Small kindred, p41), chainmail (not Light, p75) and
      a shield (the thief has none): −4 Attack, −2 AC a piece (A88).
    - A magician under Simple Spell Books (DPB p78): four spells in one book.
    """
    import random

    from aose.engine import death
    from aose.engine import secondary_skills as skills
    from aose.engine import spells as spell_engine
    from aose.engine.spell_sources import book_target, starting_book_source, write_into_book
    out: dict[str, CharacterSpec] = {}

    key = "breggle-fighter-L2-deaths-door"
    spec = _dw_spec(key, "breggle", data.classes["fighter"], 2, data, rules={"deaths_door": True})
    rng = random.Random(key)
    spec.secondary_skills = skills.roll(data.races["breggle"].backgrounds.entries, rng)
    death.take_damage(spec, data, 100)                       # to 0 HP: dying
    death.heal(spec, data, 1, magical=True, rng=rng)         # revived once
    out[key] = spec

    key = "grimalkin-thief-L3-disallowed"
    spec = _dw_spec(key, "grimalkin", data.classes["thief"], 3, data, rules={"disallowed_gear": True})
    # A Large one-handed lance (barred twice: Large for a grimalkin, and not
    # Small or Medium for a thief), chainmail and a shield: a loadout the
    # equip route lets on under the rule (review M5).
    spec.items = [ItemInstance(instance_id=f"{key}-{cid}", catalog_id=cid, equip=slot)
                  for cid, slot in (("lance", "main_hand"), ("chainmail", "armor"),
                                    ("shield", "off_hand"))]
    out[key] = spec

    key = "human-magician-L2-simple-books"
    cls = data.classes["magician"]
    spec = _dw_spec(key, "human", cls, 2, data, rules={"simple_spell_books": True})
    book = starting_book_source(cls, 0, data).model_copy(update={"instance_id": f"{key}-book"})
    spec.spell_sources.append(book)
    entry = spec.classes[0]
    entry.spellbook = [e.spell_id for e in book.entries]
    fourth = sorted(s.id for s in spell_engine.learnable_spells(entry, cls, data, spec.ruleset)
                    if s.level == 1)[0]
    target = book_target(spec, data, "", fourth)
    spec.classes[0] = spell_engine.learn(entry, cls, data, spec.ruleset, fourth, int_score=13)
    write_into_book(spec, data, fourth, target)
    out[key] = spec
    return out


DW_RESEARCH_KEY = "human-magician-L3-research"
DW_RESEARCH_SPELL = "Fenlight Ward"


def _dw_research_spec(key, data) -> CharacterSpec:
    """Plan 3r Task 8: a Level 3 magician with her first premade starting book
    (DPB p72); one spell of her own, approved and learned into a second book
    (DPB p78, A74); one Rank 1 spell failed at study (``study_failed``: not
    again before the next Level, DPB p78); and a research project under way."""
    from aose.engine import research
    from aose.engine.custom_spells import with_custom_spells, write
    from aose.engine.spell_sources import new_spell_source, starting_book_source
    cls = data.classes["magician"]
    spec = _dw_spec(key, "human", cls, 3, data)
    book = starting_book_source(cls, 0, data).model_copy(update={"instance_id": f"{key}-book1"})
    spec.spell_sources.append(book)
    entry = spec.classes[0]
    entry.spellbook = [e.spell_id for e in book.entries]
    cs = write(spec, data, cls.id, name=DW_RESEARCH_SPELL, level=1,
               description="A pale light that keeps fen-spirits at bay.", in_campaign=False)
    cs.id = "custom_0000000000c1"  # fixed, in the stored pattern
    entry.spellbook.append(cs.id)
    own = new_spell_source("spellbook", "arcane", [cs.id], with_custom_spells(data, spec),
                           name="Fen Folio", language="woldish")
    spec.spell_sources.append(own.model_copy(update={"instance_id": f"{key}-book2"}))
    rank1 = sorted(s.id for s in data.spells.values()
                   if s.level == 1 and set(s.spell_lists) & set(cls.spell_lists)
                   and s.id not in entry.spellbook)
    entry.study_failed = {rank1[0]: entry.level}
    options = [s.id for s in research.spell_options(spec, data, cls.id)
               if s.id not in entry.spellbook and s.id != rank1[0]]
    project = research.start_spell(spec, data, cls.id, options[0], in_campaign=False)
    project.id = "0000000000d1"
    return spec
