"""Build flat, render-ready detail "entries" for the wizard's book-style
surfaces (modal + spell expander).

Pure presentation: turns a CharClass / Race / Spell model into a dict the
``book_entry`` macro renders. No engine imports, no formatting decisions in
templates. An entry is::

    {
        "kind":  "class" | "race" | "spell",
        "name":  str,
        "stats": [{"label": str, "value": str}, ...],   # the green-box block
        "features": [{"name": str, "text": str}, ...],   # markdown per section
        "body":  str | None,                              # spell description only
    }
"""

from aose.models.character_class import CharClass
from aose.models.game import Terms
from aose.models.race import Race
from aose.models.ruleset import RuleSet
from aose.models.spell import Spell

_ALIGN = {"law": "Law", "neutral": "Neutral", "chaos": "Chaos"}


def _titlecase(value: str) -> str:
    return value.replace("_", " ").title()


def _fmt_reqs(reqs) -> str:
    return ", ".join(f"{ab.value} {v}" for ab, v in reqs.items()) or "None"


def _fmt_allowed(value) -> str:
    if value == "all":
        return "Any"
    return ", ".join(_titlecase(v) for v in value) or "None"


def _fmt_mods(mods) -> str:
    return ", ".join(f"{ab.value} {d:+d}" for ab, d in mods.items()) or "None"


def class_entry(cls: CharClass, ruleset: RuleSet | None = None,
                terms: Terms | None = None) -> dict:
    """``terms`` (the game's words; default OSE's) label the prime requisite row.
    ``ruleset`` (the draft's) drops features whose ``mechanical.requires_rule``
    is off and adds each feature's ``rule_text`` for the rules it has on;
    without one the entry shows every feature with its plain text."""
    on = lambda r: bool(getattr(ruleset, r, False))
    def gated_off(f) -> bool:
        rule = (f.mechanical or {}).get("requires_rule")
        if ruleset is None:
            return False
        if rule is not None and not on(rule):
            return True
        return bool(getattr(f, "excluded_when_rule", None) and on(f.excluded_when_rule))
    shown = [f for f in cls.features if not gated_off(f)]
    armour = _fmt_allowed(cls.armor_allowed)
    if cls.shields_allowed and armour != "Any":
        armour = f"{armour}, shields"
    align = ", ".join(_ALIGN[a] for a in cls.allowed_alignments) or "Any"
    stats = [
        {"label": "Requirements", "value": _fmt_reqs(cls.ability_requirements)},
        {"label": (terms or Terms()).prime_requisite,
         "value": ", ".join(a.value for a in cls.prime_requisites)},
        {"label": "Hit Dice", "value": (f"{cls.hit_die} (Advanced {cls.advanced_hit_die})"
                                        if cls.advanced_hit_die else cls.hit_die)},
        {"label": "Maximum level", "value": str(cls.max_level)},
        {"label": "Armour", "value": armour},
        {"label": "Weapons", "value": _fmt_allowed(cls.weapons_allowed)},
        {"label": "Alignment", "value": align},
    ]
    features = [{"name": f.name, "text": f.text_under(on)} for f in shown]
    features += _choice_entries(cls.feature_choices, ruleset)
    return {
        "kind": "class",
        "name": cls.name,
        "stats": stats,
        "features": features,
        "body": None,
    }


def _choice_entries(groups, ruleset: RuleSet | None = None) -> list[dict]:
    """Each feature-choice group as a book feature: its text, then its options.
    A group's own options (the fighter's combat talents) are listed in full; a
    shared table's (glamours, runes) by name only, as they're long. Groups and
    options the draft's ruleset turns off are left out, as features are."""
    on = lambda r: bool(getattr(ruleset, r, False))
    out = []
    for g in groups:
        if ruleset is not None and g.requires_rule and not on(g.requires_rule):
            continue
        opts = [o for o in g.options
                if ruleset is None or not (o.excluded_when_rule and on(o.excluded_when_rule))]
        if g.options_from:
            listing = "Options: " + ", ".join(o.name for o in opts) + "." if opts else ""
        else:
            listing = "\n".join(f"- **{o.name}:** {o.text}" if o.text else f"- **{o.name}**"
                                 for o in opts)
        text = "\n\n".join(t for t in (g.text, listing) if t)
        out.append({"name": g.name, "text": text})
    return out


def race_entry(race: Race, in_play: set[str] | None = None) -> dict:
    """``in_play`` (class ids offerable under the draft's ruleset) hides
    allowed classes from sources not in play, e.g. a drow's Demonic Grimoire
    classes in a core-only game."""
    if race.allowed_classes:
        classes = ", ".join(
            f"{_titlecase(cid)}"
            + (f" {race.class_level_caps[cid]}" if cid in race.class_level_caps else "")
            for cid in race.allowed_classes
            if in_play is None or cid in in_play
        )
    else:
        classes = "Any"
    stats = [
        {"label": "Requirements", "value": _fmt_reqs(race.ability_requirements)},
        {"label": "Ability modifiers", "value": _fmt_mods(race.ability_modifiers)},
        {"label": "Languages",
         "value": ", ".join(_titlecase(l) for l in race.languages) or "None"},
    ]
    if race.infravision:
        stats.append({"label": "Infravision", "value": f"{race.infravision}'"})
    stats.append({"label": "Available classes", "value": classes})
    return {
        "kind": "race",
        "name": race.name,
        "stats": stats,
        "features": ([{"name": f.name, "text": f.text} for f in race.features]
                     + _choice_entries(race.feature_choices)),
        "body": None,
    }


def spell_entry(spell: Spell, terms=None) -> dict:
    from aose.engine.detail import spell_level_label
    stats = [
        {"label": spell_level_label(terms), "value": str(spell.level)},
        {"label": "Range", "value": spell.range},
        {"label": "Duration", "value": spell.duration},
    ]
    if spell.reversible:
        stats.append({"label": "Reversible",
                      "value": spell.reverse_name or "Yes"})
    return {
        "kind": "spell",
        "name": spell.name,
        "stats": stats,
        "features": [],
        "body": spell.description,
    }
