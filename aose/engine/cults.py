"""Deities and cults (CC4 p10-17, CC6 p10-15, DG p15-63). Pure; imports only
models, the loader's GameData and the cycle-free spell/source helpers.

A clerical spell caster (a class casting from the cleric list) may worship one
cult whose book's cult rule is on (the cults come with that optional rule,
not with the book's content switch) and whose worshipper alignments admit the
character. Everything downstream asks :func:`active_cult`, so switching a rule
off hides the faith (its spells, marks and weapons) without forgetting it.
"""
from __future__ import annotations

from aose.data.loader import GameData
from aose.models import CharacterSpec, CharClass, ClassEntry, Cult, RuleSet
from aose.models.cult import CULT_RULE_BY_SOURCE

CLERIC_LIST = "cleric"
ALIGNMENT_NAMES = {"law": "Lawful", "neutral": "Neutral", "chaos": "Chaotic"}
_ORDER = ("law", "neutral", "chaos")


def is_clerical_caster(cls: CharClass) -> bool:
    """Casts clerical spells: has the cleric list and spell slots at some level
    (the acolyte carries the list but never casts)."""
    return CLERIC_LIST in cls.spell_lists and any(
        row.spell_slots for row in cls.progression.values())


def clerical_entries(spec: CharacterSpec, data: GameData) -> list[ClassEntry]:
    return [e for e in spec.classes
            if e.class_id in data.classes and is_clerical_caster(data.classes[e.class_id])]


def cult_available(cult: Cult, ruleset: RuleSet, data: GameData | None = None) -> bool:
    """Its book's cult rule is on (whether or not the book's content is)."""
    field = CULT_RULE_BY_SOURCE.get(cult.source)
    return field is not None and bool(getattr(ruleset, field, False))


def available_cults(ruleset: RuleSet, data: GameData) -> list[Cult]:
    """Cults in play, in sources.yaml order then by name."""
    order = {sid: i for i, sid in enumerate(data.sources)}
    return sorted((c for c in data.cults.values() if cult_available(c, ruleset, data)),
                  key=lambda c: (order.get(c.source, len(order)), c.name.lower()))


def alignments_label(alignments) -> str:
    """"Lawful or Neutral", "Chaotic", or "Any" for all three."""
    values = [a for a in _ORDER if a in set(alignments)]
    if len(values) == 3:
        return "Any"
    return " or ".join(ALIGNMENT_NAMES[a] for a in values)


def cult_alignment_block(cult: Cult, classes: list[CharClass]) -> str | None:
    """Why ``classes`` can never worship ``cult`` (no alignment both allow), or
    None. E.g. "Paladins must be Lawful"."""
    from aose.engine.alignment import allowed_alignments
    allowed = allowed_alignments(classes)
    if allowed & set(cult.alignments):
        return None
    restricted = [c for c in classes if c.allowed_alignments]
    if restricted:
        who = restricted[0]
        return f"{who.name}s must be {alignments_label(who.allowed_alignments)}"
    return f"Worshippers must be {alignments_label(cult.alignments)}"


def cult_eligible(cult: Cult, classes: list[CharClass], ruleset: RuleSet,
                  data: GameData, alignment: str | None = None) -> bool:
    """May a character of ``classes`` (and ``alignment``, when known) worship
    ``cult`` under ``ruleset``?"""
    if not cult_available(cult, ruleset, data):
        return False
    if not any(is_clerical_caster(c) for c in classes):
        return False
    if cult_alignment_block(cult, classes) is not None:
        return False
    return alignment is None or alignment in cult.alignments


def active_cult(spec: CharacterSpec, data: GameData) -> Cult | None:
    """The cult the character worships, while it is in force: it exists, its
    rule and book are on, the character still casts clerical spells and their
    alignment is one the cult admits."""
    cult = data.cults.get(spec.cult) if spec.cult else None
    if cult is None or not cult_available(cult, spec.ruleset, data):
        return None
    if not clerical_entries(spec, data) or spec.alignment not in cult.alignments:
        return None
    return cult


def marks_earned(spec: CharacterSpec, data: GameData, cult: Cult) -> list[tuple[int, str]]:
    """The marks of servitude for every spell level a clerical class can cast."""
    from aose.engine.spells import accessible_levels
    levels: set[int] = set()
    for entry in clerical_entries(spec, data):
        levels |= accessible_levels(entry, data.classes[entry.class_id])
    return [(lvl, cult.marks[lvl]) for lvl in sorted(levels) if lvl in cult.marks]


def apply_weapon_doctrine(classes: list[CharClass], cult: Cult | None) -> list[CharClass]:
    """Classes with the blunt-only holy doctrine take the cult's cleric weapons
    instead (DG p15); every other class is returned unchanged."""
    if cult is None or not cult.cleric_weapons:
        return list(classes)
    return [c.model_copy(update={"weapons_allowed": list(cult.cleric_weapons),
                                 "weapon_qualities_allowed": []})
            if c.cult_weapon_restrictions else c
            for c in classes]
