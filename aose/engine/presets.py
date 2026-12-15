"""Built-in rule presets, computed from the optional-rules catalogue.

A rule is on in a preset when its tag is in the preset's ``include_tags`` (or
its id is in ``rules``), it is built (bound to a RuleSet field), its parent is
on, and its ``requires`` holds under the preset's choose-one ``choices`` and
the game's pinned rules (which win).
Core content is the preset's ``content`` (all, or B/X only); no other source's
content is on. Every other pick-any rule is off; everything else stays at the
``RuleSet`` defaults.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from aose.data.games import apply_pins
from aose.models.optional_rules import CatalogueRule, NestedChoice, PresetDef, RuleCatalogue
from aose.models.ruleset import RuleSet

BUILTIN_ORDER = ("beginner", "pure_bx", "adnd_hybrid")


@dataclass(frozen=True)
class Preset:
    id: str
    name: str
    ruleset: RuleSet
    builtin: bool = True


def _walk(rules, defn: PresetDef, choices: dict[str, str], on: dict[str, bool]) -> None:
    for rule in rules:
        if not isinstance(rule, CatalogueRule) or rule.setting is None:
            continue   # nested choices are chosen via `choices`; unbuilt rows are skipped
        wanted = rule.id in defn.rules or (rule.tag is not None and rule.tag in defn.include_tags)
        met = all(choices.get(f) in values for f, values in rule.requires.items())
        # A pick-any rule the preset doesn't switch on is off, as an unticked
        # box on the rules form is, even where its field defaults to on
        # (DW p19's optional ``buy_equipment``).
        on[rule.setting] = bool(wanted and met)
        if wanted and met:
            _walk(rule.children, defn, choices, on)


def _ruleset_for(defn: PresetDef, catalogue: RuleCatalogue, pinned: Mapping[str, Any],
                 game_id: str) -> RuleSet:
    defaults = RuleSet()
    choices = {field: getattr(defaults, field) for field, _n, _o in catalogue.choices()}
    choices.update(defn.choices)
    # Every pin is seeded and wins, so a rule is judged against the values that
    # will be stored (a pack offers no pinned field, so ``choices()`` lacks it).
    choices.update(pinned)
    on: dict[str, bool] = {}
    for group in catalogue.groups:
        if group.kind == "pick_any":
            _walk(group.rules, defn, choices, on)
    return RuleSet(**{**on, **defn.choices}, game=game_id, core_content=defn.content,
                   content_sources=[])


def builtin_presets(data) -> list[Preset]:
    """The pack's built-in presets, each ruleset passed through ``apply_pins``."""
    catalogue = data.optional_rules
    defs = {d.id: d for d in catalogue.presets}
    order = [i for i in BUILTIN_ORDER if i in defs] + [i for i in defs if i not in BUILTIN_ORDER]
    return [Preset(i, defs[i].name, apply_pins(_ruleset_for(
        defs[i], catalogue, data.game.pinned_rules, data.game.id), data), True) for i in order]


CORE_CONTENT_LABELS = {"all": "All core content", "bx": "B/X content only"}


def content_summary(ruleset: RuleSet, sources) -> str:
    """"All core content" or "B/X content only", then the books switched on
    ("+ Demonic Grimoire, Carcass Crawler 1, 3"), in sources.yaml order."""
    text = CORE_CONTENT_LABELS[ruleset.core_content]
    on = set(ruleset.content_sources)
    books, issues = [], []
    for src in sources.values():
        if src.id not in on:
            continue
        if src.group == "carcass_crawler":
            issues.append(src.label.removeprefix("Issue ").strip())
        else:
            books.append(src.label)
    if issues:
        books.append("Carcass Crawler " + ", ".join(issues))
    if books:
        text += " + " + ", ".join(books)
    return text


def preset_summary(ruleset: RuleSet, data) -> str:
    """Content first, then choose-one option names, joined with " · ", then
    the count of other rules on.

    A choose-one group shows its option name ("Ascending AC and attack
    bonus"); a choice nested in a pick-any group shows as "Encumbrance
    (basic)", and is left out while it is "none" (the rule is not in play).
    Supplement rules the game doesn't pin count towards the "more rules" too."""
    from aose.models.optional_rules import supplement_bool_nodes
    catalogue = data.optional_rules
    nested = {r.setting for r in catalogue.rows() if isinstance(r, NestedChoice)}
    parts = [content_summary(ruleset, data.sources)]
    for field, name, options in catalogue.choices():
        value = getattr(ruleset, field)
        label = next((o.name for o in options if o.id == value), str(value))
        if field in nested:
            if value == "none":
                continue
            label = f"{name} ({label.lower()})"
        parts.append(label)
    count = sum(1 for r in catalogue.rows()
                if isinstance(r, CatalogueRule) and r.setting is not None
                and getattr(ruleset, r.setting) is True)
    pinned = data.game.pinned_rules     # a pinned supplement rule isn't optional here
    count += sum(1 for n in supplement_bool_nodes()
                 if getattr(ruleset, n["field"], False) is True and n["field"] not in pinned)
    if count:
        parts.append(f"{count} more rule{'s' if count != 1 else ''}")
    return " · ".join(parts)
