"""Source / content filter.  Cycle-free: imports only models + the GameData
type.

Content is switched per source. Core content (an object whose ``is_core`` is true: sourced
from the pack's ``core_source``) is always in play, narrowed to what was in the 1981 Basic/Expert game when
``RuleSet.core_content == "bx"`` (objects the loader flagged ``bx``, from
``data/<game>/bx_content.yaml``). Any other source's content is in play only when its
id is in ``RuleSet.content_sources``. :func:`source_content_categories` only
describes what a source adds.
"""
from aose.models import CharacterSpec, RuleSet, CONTENT_CATEGORIES
from aose.models.ruleset import fixed_race_method


def source_enabled(obj, ruleset: RuleSet) -> bool:
    """Whether the book ``obj`` is sourced from is in play at all (the core
    book always is; B/X narrowing is per object, see :func:`content_available`)."""
    return obj.is_core or obj.source in ruleset.content_sources


def content_available(obj, ruleset: RuleSet) -> bool:
    """Whether a class, race, spell list, item or enchantment is in play: one
    of its sources (``source`` plus any ``additional_sources``) is on, and
    core content counts only when the ruleset takes all of it or the object is
    B/X. An item gated by a ``rule`` is in play exactly when that rule is on,
    whatever its source's switch says (energy weapons, CC2 p24)."""
    rule = getattr(obj, "rule", None)
    if rule is not None and getattr(obj, "item_type", None) is not None:
        return bool(getattr(ruleset, rule, False))
    if obj.is_core and (ruleset.core_content == "all" or getattr(obj, "bx", False)):
        return True
    return any(source_id in ruleset.content_sources
               for source_id in (obj.source, *getattr(obj, "additional_sources", ())))


def rule_allows(item, ruleset: RuleSet) -> bool:
    """False only for an item gated by a ``rule`` that is off (an energy
    weapon without its rule). Pickers that offer a class's own listed weapons
    whatever their source use this rather than ``content_available``."""
    rule = getattr(item, "rule", None)
    return rule is None or bool(getattr(ruleset, rule, False))


def class_spell_list_enabled(spell_list, ruleset: RuleSet) -> bool:
    """Whether one of a class's *own* spell lists is usable. Only the list's
    source matters: a class in play keeps its lists even under B/X-only core
    content (a supplement class may cast from the core druid list)."""
    return source_enabled(spell_list, ruleset)


def source_content_categories(data) -> dict[str, list[str]]:
    """Map each source id to the ordered content categories it provides,
    derived from loaded ``GameData`` (no per-item tagging needed).

    - ``classes``     — the source has any class or race (spell lists ride along)
    - ``equipment``   — the source has any non-magic item
    - ``magic_items`` — the source has any magic item or enchantment
    """
    cats: dict[str, set[str]] = {}

    def add(source_id: str, category: str) -> None:
        cats.setdefault(source_id, set()).add(category)

    for cls in data.classes.values():
        add(cls.source, "classes")
    for race in data.races.values():
        add(race.source, "classes")
    for item in data.items.values():
        if getattr(item, "rule", None) is not None:
            continue   # in play by its own rule, not by its source's switch
        is_magic = getattr(item, "item_type", None) == "magic" or getattr(
            item, "magic", False
        )
        for source_id in [item.source, *item.additional_sources]:
            add(source_id, "magic_items" if is_magic else "equipment")
    for ench in data.enchantments.values():
        add(ench.source, "magic_items")

    order = {c: n for n, c in enumerate(CONTENT_CATEGORIES)}
    return {sid: sorted(s, key=lambda c: order[c]) for sid, s in cats.items()}


def separate_race(spec: CharacterSpec) -> bool:
    """Whether this character chose a race and a class separately (as opposed
    to a demihuman class). Reads the character's recorded ``race_method``."""
    return spec.race_method == "race_and_class"


# Rules that belong to a character who chose race and class separately (PB p30,
# p38): a demihuman-class character never has them, whatever the ruleset says.
RACE_AND_CLASS_RULES = frozenset({
    "lift_demihuman_restrictions", "human_racial_abilities", "multiclassing",
})


def rule_in_play(ruleset: RuleSet, race_method: str | None, rule: str) -> bool:
    """Whether the ``RuleSet`` flag ``rule`` is in play for a character with
    this ruleset and race method: on in the ruleset and, for a
    race-and-class-only rule, race and class were chosen separately."""
    if not getattr(ruleset, rule, False):
        return False
    return rule not in RACE_AND_CLASS_RULES or race_method == "race_and_class"


def rule_applies(spec: CharacterSpec, rule: str) -> bool:
    """:func:`rule_in_play` for a saved character."""
    return rule_in_play(spec.ruleset, spec.race_method, rule)


def class_available(cls, ruleset: RuleSet, race_method: str | None = None) -> bool:
    """Whether a class is offerable under this ruleset: its content is in
    play, and it is not a demihuman (race-locked) class hidden by the
    character's race method.

    Race-locked classes are offered only to a ``"demihuman_class"`` character.
    ``race_method=None`` falls back to the method the ruleset fixes; when the
    ruleset leaves it open (``demihumans == "both"``) they are offered
    (catalogue listings)."""
    if not content_available(cls, ruleset):
        return False
    method = race_method or fixed_race_method(ruleset)
    if cls.race_locked and method == "race_and_class":
        return False
    return True


def race_available(race, ruleset: RuleSet) -> bool:
    """Whether a race may be chosen under this ruleset (its content is in play)."""
    return content_available(race, ruleset)


def class_allowed_for_race(class_id: str, race, ruleset: RuleSet) -> bool:
    """Whether a race may take a class under this ruleset.

    ``lift_demihuman_restrictions`` -> any class. An empty ``allowed_classes``
    means "no restriction" (the human-style default); a populated list is
    enforced."""
    if ruleset.lift_demihuman_restrictions:
        return True
    if not race.allowed_classes:
        return True
    return class_id in race.allowed_classes


def race_for_class(cls, default_race_id: str) -> str:
    """The race a race-as-class character takes from its class: a race-locked
    (demihuman or kindred) class's own race, else the default race."""
    return cls.race_locked or default_race_id


def class_open_to_race(cls, race, ruleset: RuleSet, race_method: str | None,
                       default_race_id: str) -> bool:
    """The wizard's class-step pairing gate: whether a character of ``race``
    playing by ``race_method`` may take ``cls``.

    Race and class chosen separately: not a race-locked class, and allowed by
    the race's class list (:func:`class_allowed_for_race`). Race-as-class: the
    race is the one the class gives (:func:`race_for_class`), so a race-locked
    class is played as its own race only."""
    if race_method == "race_and_class":
        return cls.race_locked is None and class_allowed_for_race(cls.id, race, ruleset)
    return race.id == race_for_class(cls, default_race_id)


def class_level_cap(race, class_id: str, ruleset: RuleSet) -> int | None:
    """The demihuman level cap for a race+class, or ``None`` when uncapped or
    when ``lift_demihuman_restrictions`` is on."""
    if ruleset.lift_demihuman_restrictions:
        return None
    return race.class_level_caps.get(class_id)
