"""The book-shaped optional-rules catalogue (``data/<game>/optional_rules.yaml``).

Every optional rule in the core book is listed in the book's groups and order.
A row bound to a :class:`RuleSet` field (``setting``) is built; a row without
one is hidden everywhere and ignored by presets. Supplement rules (Carcass
Crawler) are not in the catalogue: they live in :data:`SUPPLEMENT_RULES`, one
tree per source, shown in that source's panel.

:func:`validate_catalogue` keeps the catalogue, the supplement trees and
``RuleSet`` in step; ``GameData.load`` runs it.
"""
from __future__ import annotations

import typing
from typing import Any, Literal, Mapping, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator

from aose.models.ruleset import RuleSet

RuleTag = Literal["bx", "adnd"]

# RuleSet bools that are form filters, not optional rules: bound to no row,
# offered by the rule form (when the pack marks B/X rules) or pinned.
FILTER_FIELDS = frozenset({"bx_rules_only"})


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChoiceOption(_Strict):
    """One value of a choose-one rule (a ``Literal`` value of its field).
    ``source``: a non-core book the option comes from; the rule form offers it
    on that book's shelf instead of the core one (Slots, Carcass Crawler 2)."""
    id: str
    name: str
    page: str | None = None
    tag: RuleTag | None = None
    source: str | None = None
    description: str = ""


class NestedChoice(_Strict):
    """A choose-one rule inside a pick-any group (Encumbrance in Adventuring)."""
    id: str
    name: str
    page: str | None = None
    setting: str | None = None
    options: list[ChoiceOption]


class CatalogueRule(_Strict):
    id: str
    name: str
    page: str | None = None
    tag: RuleTag | None = None
    setting: str | None = None
    # A non-core book the rule comes from: the rule form offers it on that
    # book's shelf, and "B/X Options Only" does not filter it (as a supplement rule).
    source: str | None = None
    description: str = ""
    # Choose-one field -> values it must hold for this rule to be available.
    requires: dict[str, list[str]] = Field(default_factory=dict)
    # A book rule the app folds into another rule's setting (no toggle of its own).
    covered_by: str | None = None
    children: list[CatalogueRule] = Field(default_factory=list)


class RuleGroup(_Strict):
    id: str
    name: str
    kind: Literal["choose_one", "pick_any"]
    setting: str | None = None
    options: list[ChoiceOption] = Field(default_factory=list)
    rules: list[Union[NestedChoice, CatalogueRule]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _shape(self) -> "RuleGroup":
        if self.kind == "choose_one" and (self.rules or not self.options):
            raise ValueError(f"choose-one group {self.id!r} needs options and no rules")
        if self.kind == "pick_any" and (self.options or self.setting):
            raise ValueError(f"pick-any group {self.id!r} takes rules, not options/setting")
        return self


class PresetDef(_Strict):
    id: str
    name: str
    include_tags: list[RuleTag] = Field(default_factory=list)
    rules: list[str] = Field(default_factory=list)
    choices: dict[str, str] = Field(default_factory=dict)
    # Core content the preset takes: everything, or B/X only. Built-in presets
    # never switch on supplements, Carcass Crawler or adventures.
    content: Literal["all", "bx"] = "all"


def _built_rule(rule):
    """A copy of ``rule`` with unbuilt descendants pruned, or None if unbuilt."""
    if rule.setting is None:
        return None
    if isinstance(rule, NestedChoice):
        return rule.model_copy()
    children = [c for c in (_built_rule(c) for c in rule.children) if c is not None]
    return rule.model_copy(update={"children": children})


def is_bx(row) -> bool:
    """A row the book marks as a B/X optional rule: a rule tagged ``bx``, or a
    nested choice with a ``bx`` option (Encumbrance: basic or detailed)."""
    if isinstance(row, NestedChoice):
        return any(o.tag == "bx" for o in row.options)
    return row.tag == "bx"


def iter_rules(rules):
    """Depth-first over catalogue rows (rules and nested choices)."""
    for rule in rules:
        yield rule
        yield from iter_rules(getattr(rule, "children", []))


class RuleCatalogue(_Strict):
    groups: list[RuleGroup] = Field(default_factory=list)
    presets: list[PresetDef] = Field(default_factory=list)
    # Choose-one field -> values of its ``Literal`` the pack deliberately does
    # not offer (Dolmenwood has no "no encumbrance"). A ruleset holding one is
    # refused at import and on the rules forms.
    unoffered: dict[str, list[str]] = Field(default_factory=dict)

    def unoffered_values(self, ruleset: RuleSet) -> list[str]:
        """The ``"field=value"`` pairs of ``ruleset`` this pack does not offer."""
        return [f"{field}={getattr(ruleset, field)}"
                for field, values in self.unoffered.items()
                if getattr(ruleset, field) in values]

    def built_groups(self) -> list[RuleGroup]:
        """The groups as the rule form shows them: unbuilt rules, options and
        groups pruned (a child of an unbuilt rule is pruned with it)."""
        out = []
        for group in self.groups:
            if group.kind == "choose_one":
                if group.setting is not None:
                    out.append(group.model_copy())
                continue
            rules = [r for r in (_built_rule(r) for r in group.rules) if r is not None]
            if rules:
                out.append(group.model_copy(update={"rules": rules}))
        return out

    def ruled_out_by(self, pinned: Mapping[str, Any]) -> set[str]:
        """Settings of built pick-any rules that ``pinned`` choose-one values
        rule out: a rule whose ``requires`` names a pinned field that does not
        hold, and every rule nested under it. Rules that require nothing
        pinned are never listed."""
        out: set[str] = set()

        def settings_below(rule):
            for child in getattr(rule, "children", []):
                if not isinstance(child, NestedChoice):
                    out.add(child.setting)
                    settings_below(child)

        def walk(rules):
            for rule in rules:
                if isinstance(rule, NestedChoice):
                    continue
                if any(f in pinned and pinned[f] not in allowed
                       for f, allowed in rule.requires.items()):
                    out.add(rule.setting)
                    settings_below(rule)
                else:
                    walk(rule.children)

        for group in self.built_groups():
            if group.kind == "pick_any":
                walk(group.rules)
        return out

    def rows(self):
        """Every row (rule or nested choice) in every group, depth-first."""
        for group in self.groups:
            yield from iter_rules(group.rules)

    def marks_bx(self) -> bool:
        """Whether any built row is marked B/X, so the rule form's "B/X rules
        only" filter (:data:`FILTER_FIELDS`) means something for this pack."""
        def walk(rows):
            return any(is_bx(r) or walk(getattr(r, "children", [])) for r in rows)
        return any(walk(g.rules) for g in self.built_groups())

    def bound_settings(self) -> set[str]:
        out = {g.setting for g in self.groups if g.setting is not None}
        return out | {r.setting for r in self.rows() if r.setting is not None}

    def choices(self) -> list[tuple[str, str, list[ChoiceOption]]]:
        """Built choose-one settings: ``(field, name, options)`` in book order."""
        out = []
        for group in self.groups:
            if group.kind == "choose_one" and group.setting is not None:
                out.append((group.setting, group.name, group.options))
            for row in iter_rules(group.rules):
                if isinstance(row, NestedChoice) and row.setting is not None:
                    out.append((row.setting, row.name, row.options))
        return out

    def setting_names(self) -> dict[str, str]:
        """Bound field -> display name (the group name for a choose-one group)."""
        names = {g.setting: g.name for g in self.groups if g.setting is not None}
        names.update({r.setting: r.name for r in self.rows() if r.setting is not None})
        return names


# ── Supplement rule trees ───────────────────────────────────────────────────

def _supplement_rule(field, name, description, *children):
    return {"kind": "rule", "field": field, "name": name,
            "description": description, "children": list(children)}


def _supplement_choice(field, name, options):
    """A choose-one supplement rule (binds a ``Literal`` field of ``RuleSet``);
    ``options`` are ``(id, name)`` pairs, nested under the rule it refines."""
    return {"kind": "choice", "field": field, "name": name,
            "options": [ChoiceOption(id=i, name=n) for i, n in options], "children": []}


# Optional rules from supplements, attributed to their source, in display
# order. Nesting expresses dependencies: a child is unavailable while any
# ancestor is unchecked. Sources absent here contribute no optional rules.
SUPPLEMENT_RULES = {
    "carcass_crawler_1": [
        _supplement_rule(
            "combat_talents", "Combat talents",
            "Fighters may select a combat talent at 1st, 5th, and 10th level "
            "(Cleave, Defender, Leader, Main gauche, Slayer, Weapon specialist)."),
        _supplement_rule(
            "black_powder_firearms", "Black powder firearms",
            "Matchlock, wheellock and flintlock pistols, blunderbusses and muskets "
            "(Issue 1 p24). Independent of this issue's content.",
            _supplement_rule(
                "firearms_for_clerics", "Clerics may use firearms",
                "Religious weapon doctrine does not forbid firearms."),
            _supplement_rule(
                "firearm_armour_penetration", "Armour penetration",
                "Firearms gain +2 to hit against non-magical, pre-modern metal "
                "armour (Issue 1 p27).")),
        _supplement_rule(
            "d6_thief_skills", "D6 thief skills",
            "Thieves roll their skills on a d6: every skill starts at 1-in-6, and a thief "
            "spends 4 expertise points at 1st level and 2 more per level, up to 5-in-6 "
            "(Issue 1 p29). Other classes keep their percentile skills."),
    ],
    "carcass_crawler_2": [
        _supplement_rule(
            "energy_weapons", "Energy weapons",
            "Futuristic ion, plasma and laser blades and guns, powered by "
            "rechargeable cells (Issue 2 p24). Independent of this issue's content.",
            _supplement_choice(
                "energy_weapon_availability", "Availability",
                [("commonplace", "Commonplace"),
                 ("exceptional", "Exceptional (×10 price)"),
                 ("artefacts", "Artefacts (not sold)")]),
            _supplement_rule(
                "energy_guns_for_clerics", "Clerics may use energy guns",
                "Religious weapon doctrine does not forbid energy guns."),
            _supplement_rule(
                "set_to_stun", "Set to stun",
                "Energy guns may fire a non-lethal stun shot (Issue 2 p27).")),
        _supplement_rule(
            "quick_equipment", "Quick equipment",
            "Players may roll a starting kit instead of buying: basic gear, 3d6 gp, "
            "armour and weapons by class, and two pieces of adventuring gear "
            "(Issue 2 p16). Classes without a kit row buy as usual. "
            "Independent of this issue's content."),
    ],
    "carcass_crawler_4": [
        _supplement_rule(
            "cults_carcass_crawler_4", "Deities and cults (Issue 4)",
            "Clerical spell casters may worship Austerus, the Black Alderman, "
            "Klath-Karnath or Moumb: alternative cleric spells and marks of "
            "servitude as they gain spell levels."),
    ],
    "carcass_crawler_6": [
        _supplement_rule(
            "cults_carcass_crawler_6", "Deities and cults (Issue 6)",
            "Clerical spell casters may worship Assedh, Barg or Ghredga: "
            "alternative cleric spells and marks of servitude as they gain "
            "spell levels."),
    ],
    "ose_demonic_grimoire": [
        _supplement_rule(
            "cults_demonic_grimoire", "Demon lord cults",
            "Chaotic clerical spell casters may worship one of the eight demon "
            "lords: alternative cleric spells, marks of servitude, and (clerics "
            "only) the cult's weapons instead of blunt weapons."),
    ],
    "carcass_crawler_5": [
        _supplement_rule(
            "cantrips", "Cantrips",
            "Dedicated arcane spell casters (magic-users, illusionists) know minor "
            "level-0 spells called cantrips: 2 at levels 1–2, 3 at 3–4, 4 at 5+ "
            "(both known and memorised).",
            _supplement_rule(
                "read_magic_cantrip", "Read magic cantrip",
                "Read magic is demoted from a 1st-level spell to a cantrip that "
                "arcane casters know automatically, in addition to their normal "
                "cantrips. Makes found scrolls easier to use.")),
        _supplement_rule(
            "weaker_materials", "Weaker materials",
            "Weapons and armour of bone, bronze or stone: penalties and breakage, "
            "priced by the setting's dominant material (Issue 5 p16).",
            _supplement_choice(
                "dominant_material", "Dominant material",
                [("bone", "Bone"), ("stone", "Stone"), ("bronze", "Bronze"),
                 ("steel", "Steel")])),
        _supplement_rule(
            "enhanced_materials", "Enhanced materials",
            "Adamantine, mithral and silver weapons and armour, made to order at "
            "10\u2013100\u00d7 the price (Issue 5 p17)."),
    ],
}


def supplement_rule_nodes(tree=None):
    """Depth-first rule nodes of the supplement trees (all sources by default)."""
    trees = SUPPLEMENT_RULES.values() if tree is None else [tree]
    for t in trees:
        for node in t:
            yield node
            yield from supplement_rule_nodes(node.get("children", []))


def supplement_bool_nodes_of(trees):
    """The pick-any nodes of the given ``{source id: tree}`` mapping."""
    return (n for t in trees.values() for n in supplement_rule_nodes(t)
            if n.get("kind") != "choice")


def supplement_bool_nodes(tree=None):
    """The pick-any (checkbox) nodes of the supplement trees."""
    return (n for n in supplement_rule_nodes(tree) if n.get("kind") != "choice")


# ── Validation ──────────────────────────────────────────────────────────────

def _literal_values(field: str) -> tuple | None:
    annotation = RuleSet.model_fields[field].annotation
    if typing.get_origin(annotation) is Literal:
        return typing.get_args(annotation)
    return None


# RuleSet fields that are not rules: the game id and the content switches
# (they have their own controls), so a pack neither binds nor pins them.
NON_RULE_FIELDS = frozenset({"game", "core_content", "content_sources"})


def validate_catalogue(catalogue: RuleCatalogue, supplement_fields=None,
                       pinned: Mapping[str, Any] | None = None,
                       *, sources) -> None:
    """Raise ``ValueError`` unless the catalogue and the supplement trees bind
    ``RuleSet`` exactly: every ``setting`` is a field, choose-one options are
    values of the field's ``Literal``, no field is bound twice, and every rule
    field (bool or choose-one, bar :data:`NON_RULE_FIELDS`) is either bound or
    pinned by the game pack, never both. ``pinned`` keys must be fields and
    ``RuleSet(**pinned)`` must validate. A rule's or option's ``source`` must
    be a source of the pack. A supplement tree counts as bound only
    when its source id is in ``sources`` (required, so no call passes with
    "every source" by default). ``covered_by``
    / ``requires`` / presets name real rules and values. A choose-one value
    may lack an option only if ``catalogue.unoffered`` lists it, and an
    unoffered value must be a value of the field that no option offers."""
    pinned = dict(pinned or {})
    trees = {k: v for k, v in SUPPLEMENT_RULES.items() if k in sources}
    if supplement_fields is None:
        supplement_fields = [n["field"] for n in supplement_bool_nodes_of(trees)]
    fields = RuleSet.model_fields
    bound: list[str] = []

    def check_choice(owner, setting, options):
        if setting is None:
            return
        if setting not in fields:
            raise ValueError(f"{owner!r} binds unknown RuleSet field {setting!r}")
        allowed = _literal_values(setting)
        if allowed is None:
            raise ValueError(f"choose-one {owner!r} binds non-choice field {setting!r}")
        for opt in options:
            if opt.id not in allowed:
                raise ValueError(f"{owner!r} option {opt.id!r} is not a value of {setting!r}")
        offered = {o.id for o in options}
        unoffered = catalogue.unoffered.get(setting, [])
        for value in unoffered:
            if value not in allowed:
                raise ValueError(f"unoffered value {value!r} is not a value of {setting!r}")
            if value in offered:
                raise ValueError(f"{owner!r} offers {value!r}, which unoffered lists "
                                 f"for {setting!r}")
        missing = [v for v in allowed if v not in offered and v not in unoffered]
        if missing:
            raise ValueError(f"{owner!r} has no option for {setting!r} values {missing}")
        bound.append(setting)

    for tree in trees.values():
        for node in supplement_rule_nodes(tree):
            if node.get("kind") == "choice":
                check_choice(node["field"], node["field"], node["options"])

    choose = {f for f, _n, _o in catalogue.choices()}
    for field in catalogue.unoffered:
        if field not in choose:
            raise ValueError(f"unoffered names {field!r}, which is not a choose-one rule "
                             "this pack offers")

    ids: dict[str, object] = {}
    built_rows: set[str] = set()   # rows with a setting and a fully built ancestry

    def walk(rules, parent_built):
        for row in rules:
            if row.id in ids:
                raise ValueError(f"duplicate optional rule id {row.id!r}")
            ids[row.id] = row
            for owner, src in [(row.id, getattr(row, "source", None)),
                               *((f"{row.id}.{o.id}", o.source)
                                 for o in getattr(row, "options", []))]:
                if src is not None and src not in sources:
                    raise ValueError(f"{owner!r} names unknown source {src!r}")
            if row.setting is not None:
                if not parent_built:
                    raise ValueError(
                        f"rule {row.id!r} binds {row.setting!r} under an unbuilt ancestor "
                        "(it would never be rendered or parsed)")
                built_rows.add(row.id)
            if isinstance(row, NestedChoice):
                check_choice(row.id, row.setting, row.options)
                continue
            if row.setting is not None:
                if row.setting not in fields:
                    raise ValueError(f"rule {row.id!r} binds unknown RuleSet field {row.setting!r}")
                if fields[row.setting].annotation is not bool:
                    raise ValueError(f"pick-any rule {row.id!r} binds non-bool field {row.setting!r}")
                bound.append(row.setting)
            for field, values in row.requires.items():
                allowed = _literal_values(field) if field in fields else None
                if allowed is None:
                    raise ValueError(f"rule {row.id!r} requires unknown choice {field!r}")
                bad = [v for v in values if v not in allowed]
                if bad:
                    raise ValueError(f"rule {row.id!r} requires unknown {field!r} values {bad}")
            walk(row.children, parent_built and row.setting is not None)

    for group in catalogue.groups:
        if group.kind == "choose_one":
            check_choice(group.id, group.setting, group.options)
        walk(group.rules, True)

    for row in ids.values():
        cover = getattr(row, "covered_by", None)
        if cover is not None and cover not in built_rows:
            raise ValueError(
                f"rule {row.id!r} is covered_by {cover!r}, which is not a built rule")

    for field in supplement_fields:
        if field not in fields or fields[field].annotation is not bool:
            raise ValueError(f"supplement rule binds unknown bool field {field!r}")
    bound.extend(supplement_fields)

    seen: set[str] = set()
    for field in bound:
        if field in seen:
            raise ValueError(f"RuleSet field {field!r} is bound more than once")
        seen.add(field)
    for field in pinned:
        if field not in fields:
            raise ValueError(f"pinned rule {field!r} is not a RuleSet field")
        if field in NON_RULE_FIELDS:
            raise ValueError(f"pinned rule {field!r} is not a rule")
        if field in seen:
            raise ValueError(f"RuleSet field {field!r} is both bound and pinned")
    RuleSet(**pinned)   # pydantic raises ValueError on a bad pinned value
    # A form filter is bound to no row; the form offers it. "B/X Options Only"
    # is offered when the pack marks some built rule B/X, and pinned otherwise.
    offered_filters = set(FILTER_FIELDS) if catalogue.marks_bx() else set()
    for field in offered_filters & set(pinned):
        raise ValueError(f"RuleSet field {field!r} is both offered and pinned")
    unbound = sorted(f for f in fields
                     if f not in NON_RULE_FIELDS and f not in seen and f not in pinned
                     and f not in offered_filters)
    if unbound:
        raise ValueError(
            f"RuleSet fields bound to no optional rule and not pinned: {', '.join(unbound)}")

    choice_values = {field: {o.id for o in options} for field, _n, options in catalogue.choices()}
    for preset in catalogue.presets:
        for rule_id in preset.rules:
            if rule_id not in built_rows or isinstance(ids[rule_id], NestedChoice):
                raise ValueError(f"preset {preset.id!r} names unbuilt rule {rule_id!r}")
        for field, value in preset.choices.items():
            if value not in choice_values.get(field, ()):
                raise ValueError(f"preset {preset.id!r} choice {field}={value!r} is not an option")
