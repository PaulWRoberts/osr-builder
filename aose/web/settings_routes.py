"""Settings: the rules-preset builder (built-in presets to copy, the user's own
presets to create, edit and delete, and the default preset new characters
start with), plus the shared rule-form helpers."""
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from aose.web.spa import page
from aose.web.csrf import check_csrf_if_hosted, csrf_or_none

from aose.characters import (
    UserPreset,
    load_user_settings,
    resolve_preset,
    save_user_settings,
)
from aose.characters.settings import all_presets, default_preset, default_preset_id
from aose.data.games import UnknownGameError, apply_pins, ensure_same_game
from aose.engine.presets import CORE_CONTENT_LABELS, builtin_presets, preset_summary
from aose.models import RuleSet
from aose.models.omit import full_dump
from aose.web.game_context import (game_choices, game_data, game_url, listed_game_id,
                                   query_game, request_games,
                                   unoffered_message)
from aose.models.source import SOURCE_GROUPS
from aose.models.optional_rules import (
    SUPPLEMENT_RULES,
    ChoiceOption,
    NestedChoice,
    RuleCatalogue,
    is_bx,
    supplement_bool_nodes,
    supplement_rule_nodes,
)

router = APIRouter()


# Supplement optional rules (Carcass Crawler), one tree per source; core rules
# come from the optional-rules catalogue (data/<game>/optional_rules.yaml).
SOURCE_RULES = SUPPLEMENT_RULES


def flatten_rule_fields(tree):
    """Depth-first list of every rule node's field in a SOURCE_RULES subtree."""
    out = []
    for node in tree:
        out.append(node.get("field"))
        out.extend(flatten_rule_fields(node.get("children", [])))
    return out


# The rules form's shelves after the core game, in order. Each lists its
# books (sources of that group, sources.yaml order); an empty shelf says why,
# and "unit" names one of its books on the content switch ("this issue").
SHELVES = {
    "supplement": ("Supplements", "No supplements in the builder yet.", "book"),
    "carcass_crawler": ("Carcass Crawler", "No Carcass Crawler issues in the builder yet.", "issue"),
    "adventure": ("Adventures", "No adventure content in the builder yet.", "book"),
}

CORE_CONTENT_OPTIONS = [
    {"id": "all", "name": CORE_CONTENT_LABELS["all"], "page": None,
     "description": "Every class, race, spell list, item and magic item in the "
                    "Player's and Referee's Books."},
    {"id": "bx", "name": CORE_CONTENT_LABELS["bx"], "page": "PB p254, RB p253",
     "description": "As in 1981 Basic/Expert: human clerics, fighters, magic-users "
                    "and thieves; dwarf, elf and halfling classes; no dogs; B/X "
                    "magic items only."},
]


def _count(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def source_adds(data, source_id: str) -> str:
    """What switching a book on adds, for the hint under its switch: its
    classes and races by name, then counts of items, magic items and spells.
    "Classes: Chaos Knight, Cultist · Race: Tiefling · 3 items · 48 magic items"
    (the game's own words for race and races)."""
    classes = sorted(c.name for c in data.classes.values() if c.source == source_id)
    races = sorted(r.name for r in data.races.values() if r.source == source_id)
    items = magic = 0
    for item in data.items.values():
        # Rule-gated items (energy weapons) come with their optional rule.
        if item.rule is None and source_id in (item.source, *item.additional_sources):
            if getattr(item, "item_type", None) == "magic" or getattr(item, "magic", False):
                magic += 1
            else:
                items += 1
    magic += sum(1 for e in data.enchantments.values() if e.source == source_id)
    # Cults (and their spells) and rule-bundled spells (cantrips) come with
    # their optional rule, not with the book's content switch.
    spells = sum(1 for s in data.spells.values()
                 if s.source == source_id and not s.cult and s.rule is None)
    parts = []
    if classes:
        parts.append(("Class: " if len(classes) == 1 else "Classes: ") + ", ".join(classes))
    if races:
        terms = data.game.terms
        parts.append((f"{terms.race}: " if len(races) == 1 else f"{terms.races}: ")
                     + ", ".join(races))
    if items:
        parts.append(_count(items, "item"))
    if magic:
        parts.append(_count(magic, "magic item"))
    if spells:
        parts.append(_count(spells, "spell"))
    return " · ".join(parts) or "No content yet"


def shelves_payload(data, hidden=frozenset()) -> list[dict]:
    """The non-core shelves of the rules form: per book, its content switch
    (field ``source_<id>``), what it adds, and its optional rules. ``hidden``:
    groups left out (a public view's groups emptied by sanitizing)."""
    out = []
    for group in SOURCE_GROUPS:
        if group not in SHELVES or group in hidden:
            continue
        name, empty, unit = SHELVES[group]
        books = [{
            "id": src.id, "name": src.label, "full_name": src.name,
            "field": f"source_{src.id}", "adds": source_adds(data, src.id),
            "rules": [_supplement_payload(n) for n in SOURCE_RULES.get(src.id, [])],
        } for src in data.sources.values() if not src.core and src.group == group]
        out.append({"id": group, "name": name, "empty": empty, "unit": unit,
                    "books": books})
    return out


def source_names(data) -> dict[str, str]:
    """Source id -> display name for read-only views ("Carcass Crawler Issue 1")."""
    return {s.id: s.name.removeprefix("Old-School Essentials ") if not s.core else s.name
            for s in data.sources.values()}


def _option_payload(opt: ChoiceOption) -> dict:
    """One choose-one option for the form; ``bx``: the book marks it for B/X
    play (what "B/X Options Only" keeps), ``source``: the non-core book whose
    shelf offers it."""
    return {"id": opt.id, "name": opt.name, "page": opt.page, "description": opt.description,
            "bx": opt.tag == "bx", "source": opt.source}


def bx_rules_offered(data) -> bool:
    """Whether the rule form offers "B/X Options Only" for ``data``'s pack: it
    marks some built rule B/X and does not pin the switch."""
    return ("bx_rules_only" not in data.game.pinned_rules
            and data.optional_rules.marks_bx())


def _row_payload(row) -> dict:
    """One built catalogue row for the form: names, page refs and descriptions,
    plus ``bx`` (offered while "B/X Options Only" is on) and ``source`` (a
    non-core book whose shelf offers the rule). The tag itself is never
    shown."""
    if isinstance(row, NestedChoice):
        return {"kind": "choice", "id": row.id, "name": row.name, "page": row.page,
                "setting": row.setting, "bx": is_bx(row),
                "options": [_option_payload(o) for o in row.options]}
    return {"kind": "rule", "id": row.id, "name": row.name, "page": row.page,
            "setting": row.setting, "description": row.description, "bx": is_bx(row),
            "source": row.source, "requires": row.requires,
            "children": [_row_payload(c) for c in row.children]}


def _supplement_payload(node) -> dict:
    """A supplement tree node in the same row shape as the core catalogue."""
    if node.get("kind") == "choice":
        return {"kind": "choice", "id": node["field"], "name": node["name"], "page": None,
                "setting": node["field"],
                "options": [_option_payload(o) for o in node["options"]]}
    return {"kind": "rule", "id": node["field"], "name": node["name"], "page": None,
            "setting": node["field"], "description": node["description"], "requires": {},
            "children": [_supplement_payload(c) for c in node.get("children", [])]}


def core_groups_payload(catalogue: RuleCatalogue) -> list[dict]:
    return [{
        "id": g.id, "name": g.name, "kind": g.kind, "setting": g.setting,
        "options": [_option_payload(o) for o in g.options],
        "rules": [_row_payload(r) for r in g.rules],
    } for g in catalogue.built_groups()]


def _covered_names(catalogue: RuleCatalogue) -> dict[str, list[str]]:
    """Rule id -> names of book rules the app folds into it (``covered_by``)."""
    out: dict[str, list[str]] = {}
    for row in catalogue.rows():
        cover = getattr(row, "covered_by", None)
        if cover:
            out.setdefault(cover, []).append(row.name)
    return out


def _supplement_items(tree, ruleset, items):
    """Names of the supplement rules on; a choice under an on rule reads
    "Dominant material: Bronze". Children of an off rule are skipped."""
    for node in tree:
        if node.get("kind") == "choice":
            label = next((o.name for o in node["options"]
                          if o.id == getattr(ruleset, node["field"])), "")
            items.append(f"{node['name']}: {label}")
        elif getattr(ruleset, node["field"], False) is True:
            items.append(node["name"])
            _supplement_items(node.get("children", []), ruleset, items)


def ruleset_summary_view(ruleset, data, *, strict: bool | None = None,
                         no_magic_shop: bool | None = None) -> list[dict]:
    """A read-only digest of a ruleset for players: first the content (core,
    all or B/X, then each book switched on), then choose-one groups show the
    chosen option, pick-any groups the rules that are on (a covered book rule
    follows its parent as "including ..."), then one entry per book with rules
    on, then (campaign views only) the campaign restrictions. Never shows
    B/X / AD&D rule tags."""
    catalogue = data.optional_rules
    covered = _covered_names(catalogue)
    names = source_names(data)
    on = set(ruleset.content_sources)
    out: list[dict] = [{"group": "Content", "items": [
        *([CORE_CONTENT_LABELS[ruleset.core_content]] if data.has_bx_content else []),
        *(names[s.id] for s in data.sources.values() if not s.core and s.id in on)]}]

    def rule_items(rows, items):
        for row in rows:
            if isinstance(row, NestedChoice):
                value = getattr(ruleset, row.setting)
                if value != "none":
                    label = next((o.name for o in row.options if o.id == value), str(value))
                    items.append(f"{row.name} ({label.lower()})")
            elif getattr(ruleset, row.setting) is True:
                items.append(row.name)
                items.extend(f"including {n}" for n in covered.get(row.id, []))
                rule_items(row.children, items)

    for group in catalogue.built_groups():
        if group.kind == "choose_one":
            value = getattr(ruleset, group.setting)
            items = [next((o.name for o in group.options if o.id == value), str(value))]
        else:
            items = []
            rule_items(group.rules, items)
        if items:
            out.append({"group": group.name, "items": items})

    names = source_names(data)
    for src in data.sources.values():
        if src.core:
            continue
        items: list[str] = []
        _supplement_items(SOURCE_RULES.get(src.id, []), ruleset, items)
        if items:
            out.append({"group": names[src.id], "items": items})

    restrictions = []
    if strict is not None:
        restrictions.append("Strict Mode on" if strict else "Strict Mode off")
    if no_magic_shop:
        restrictions.append("Strict shop")
    if restrictions:
        out.append({"group": "Campaign restrictions", "items": restrictions})
    return out


def ruleset_for_form(ruleset, data) -> dict:
    """Every rule of ``ruleset`` for a rule form (OmitWhen leaves some out of
    an ordinary dump while off), but the rules of books ``data`` lacks: they
    are pinned, and a public view mustn't name them."""
    foreign = {n["field"] for source, tree in SOURCE_RULES.items() if source not in data.sources
               for n in supplement_rule_nodes(tree) if n["field"] in data.game.pinned_rules}
    return {k: v for k, v in full_dump(ruleset).items() if k not in foreign}


def _emptied_groups(request, data) -> set[str]:
    """Source groups the full pack has books in and its public view has none
    (Carcass Crawler, for OSE): the view doesn't show their shelf at all."""
    games = request_games(request)
    if not games.is_public_view:
        return set()
    full = games.full.get(data.game.id)
    groups = lambda d: {s.group for s in d.sources.values() if not s.core}  # noqa: E731
    return groups(full) - groups(data)


def _settings_path(request: Request) -> Path:
    return request.state.settings_path


def _ruleset_view_context(request, ruleset):
    """Shared context for the rule form (settings, wizard rules step, campaign
    pages): the core game (its content choice and the catalogue's built
    groups), then the shelves of supplements, Carcass Crawler issues and
    adventures, each book with one content switch and its own rules.
    `ruleset` must be a RuleSet object; its own game's data is used, and its
    pins are applied (the form judges each rule's ``requires`` on these
    values, so one stored before a pin still greys what the pin rules out)."""
    data = game_data(request, ruleset)
    ruleset = apply_pins(ruleset, data)
    catalogue = data.optional_rules
    core = next((s for s in data.sources.values() if s.core), None)
    rule_names = catalogue.setting_names()
    # Only the panels of the pack's own books: a public view, which has no
    # private sources, names none of theirs.
    own_nodes = [n for source, tree in SOURCE_RULES.items() if source in data.sources
                 for n in supplement_rule_nodes(tree)]
    rule_names.update({n["field"]: n["name"] for n in own_nodes})
    rule_names.update(content_sources="Books")
    if data.has_bx_content:
        rule_names["core_content"] = "Core content"
    if bx_rules_offered(data):
        rule_names["bx_rules_only"] = "B/X Options Only"
    choice_names = {field: {o.id: o.name for o in options}
                    for field, _name, options in catalogue.choices()}
    for node in own_nodes:
        if node.get("kind") == "choice":
            choice_names[node["field"]] = {o.id: o.name for o in node["options"]}
    if data.has_bx_content:
        choice_names["core_content"] = dict(CORE_CONTENT_LABELS)
    return {
        # Every rule, for the form, but the rules of books the pack lacks:
        # those are pinned, and a public view mustn't name them.
        "ruleset": ruleset_for_form(ruleset, data),
        "core_source": {"id": core.id, "name": core.name} if core else None,
        # a pack without the Basic/Expert split (data.has_bx_content) has nothing to choose
        "core_content_options": CORE_CONTENT_OPTIONS if data.has_bx_content else [],
        "core_groups": core_groups_payload(catalogue),
        "bx_rules_offered": bx_rules_offered(data),
        "shelves": shelves_payload(data, _emptied_groups(request, data)),
        "rule_names": rule_names,
        "choice_names": choice_names,
        "source_names": source_names(data),
    }


def _enforce_rule_tree(bools, tree):
    """Force every descendant off when an ancestor rule is unchecked."""
    for node in tree:
        if node.get("kind") == "choice":
            continue
        field = node.get("field")
        children = node.get("children", [])
        if not bools.get(field, False):
            for f in flatten_rule_fields(children):
                if f in bools:
                    bools[f] = False
        else:
            _enforce_rule_tree(bools, children)


def parse_ruleset_from_form(form, data) -> RuleSet:
    """Build a :class:`RuleSet` from the rule form used by the settings page,
    the wizard's /rules step and the campaign pages.

    Choose-one rules are radios named by their RuleSet field (an absent or
    unknown value keeps the field's default). Pick-any rules are checkboxes:
    a rule is on only when ticked, its parent is on (``children``) and every
    ``requires`` choice holds. Supplement trees nest the same way. Strict Mode
    is not a rule (it is a campaign restriction), so a ``strict_mode`` field is
    ignored. ``core_content`` is a radio (absent keeps "all");
    ``content_sources`` lists every non-core book of ``data`` whose ``source_<id>``
    checkbox was ticked. With the ``bx_rules_only`` checkbox ("B/X
    experience") ticked (a pack that offers it, :func:`bx_rules_offered`), the
    core content is B/X only (a pack with B/X content), a choose-one group
    with B/X options takes one of them (the first, if another was posted),
    every core rule the book does not mark B/X is off but a rule from another
    book (``source``), and a nested choice without B/X options keeps its
    default. The books and the catalogue are ``data``'s (a ``GameData``), and
    the result carries its game with the pack's pinned rules applied. A
    choose-one value the pack lists as ``unoffered`` (a forged form) is
    refused with a 400."""
    catalogue = data.optional_rules
    pins = data.game.pinned_rules
    bx_only = bool(pins.get("bx_rules_only", bx_rules_offered(data) and "bx_rules_only" in form))
    values: dict = {"bx_rules_only": bx_only}
    nested_non_bx = {r.setting for r in catalogue.rows()
                     if isinstance(r, NestedChoice) and not is_bx(r)} if bx_only else set()
    for field, _name, options in catalogue.choices():
        if field in nested_non_bx:
            continue
        chosen = form.get(field)
        if chosen is not None and chosen in catalogue.unoffered.get(field, ()):
            raise HTTPException(400, unoffered_message(data, [f"{field}={chosen}"]))
        if chosen in {o.id for o in options}:
            values[field] = chosen
    if bx_only:
        for group in catalogue.built_groups():
            bx_ids = [o.id for o in group.options if o.tag == "bx"]
            if group.kind == "choose_one" and bx_ids and values.get(group.setting) not in bx_ids:
                values[group.setting] = bx_ids[0]
    # Every pinned value is what gets stored, so ``requires`` is judged on it.
    # A pack never offers a pinned field, so pins are seeded here rather than
    # met in the loop above.
    values.update(pins)

    def current(field):
        return values.get(field, RuleSet.model_fields[field].default)

    def walk(rows, parent_on):
        for row in rows:
            if isinstance(row, NestedChoice):
                continue
            on = (parent_on and row.setting in form
                  and (is_bx(row) or not bx_only or row.source is not None)
                  and all(current(f) in allowed for f, allowed in row.requires.items()))
            values[row.setting] = on
            walk(row.children, on)

    for group in catalogue.built_groups():
        walk(group.rules, True)

    bools = {n["field"]: n["field"] in form for n in supplement_bool_nodes()}
    for tree in SOURCE_RULES.values():
        _enforce_rule_tree(bools, tree)
    # A supplement choice applies only while its parent rule is on.
    for parent in supplement_rule_nodes():
        for child in parent.get("children", []):
            if child.get("kind") == "choice":
                chosen = form.get(child["field"])
                if bools.get(parent["field"]) and chosen in {o.id for o in child["options"]}:
                    bools[child["field"]] = chosen

    core_content = form.get("core_content")
    if core_content in CORE_CONTENT_LABELS:
        values["core_content"] = core_content
    if bx_only and data.has_bx_content:
        values["core_content"] = "bx"
    source_ids = [s.id for s in data.sources.values() if not s.core]
    content_sources = [sid for sid in source_ids if f"source_{sid}" in form]
    return apply_pins(RuleSet(**{**bools, **values}, game=data.game.id,
                              content_sources=content_sources), data)


def ruleset_from_request_form(request, form, data) -> RuleSet:
    """Parse a posted rule form against ``data``, the game's pack the caller
    resolved for its subject (content keys, optional-rules catalogue, pins)."""
    return parse_ruleset_from_form(form, data)


# ── The preset builder ─────────────────────────────────────────────────────

PRESET_NAME_MAX = 60
PRESET_NO_GAME_MESSAGE = "This preset belongs to a game this site doesn't have."


def _preset_data(request, preset):
    """The pack of a stored preset's own game; 404 when this site has none."""
    try:
        return game_data(request, preset.ruleset)
    except UnknownGameError:
        raise HTTPException(404, PRESET_NO_GAME_MESSAGE)


def _preset_name(form) -> str:
    name = " ".join(str(form.get("name", "")).split())[:PRESET_NAME_MAX]
    return name or "Untitled preset"


def _user_preset_index(user_settings, preset_id) -> int:
    """Index of the user's own preset; 404 for built-ins and unknown ids."""
    for i, preset in enumerate(user_settings.presets):
        if preset.id == preset_id:
            return i
    raise HTTPException(404, "No such preset of yours.")


@router.get("/settings", response_class=HTMLResponse)
async def get_settings(request: Request):
    user_settings = load_user_settings(_settings_path(request))
    q = request.query_params
    context = {"saved": q.get("saved") == "1", "deleted": q.get("deleted") == "1",
               "defaulted": q.get("default") == "1", "csrf": csrf_or_none(request)}
    # The editor: a name plus the rule form, for one of the user's presets
    # (in the preset's own game) or a new one seeded from the game's default
    # preset. The preset lists are left out.
    if q.get("edit"):
        preset = user_settings.presets[_user_preset_index(user_settings, q["edit"])]
        data = _preset_data(request, preset)
        cancel = game_url(request, "/settings", listed_game_id(request, data.game.id))
        context["game_id"] = data.game.id
        context["editor"] = {"id": preset.id, "name": preset.name,
                             "action": f"/settings/presets/{preset.id}", "cancel": cancel}
        context["back_url"] = cancel
        context.update(_ruleset_view_context(request, apply_pins(preset.ruleset, data)))
        return page(request, "settings", context)
    game_id = query_game(request)
    data = game_data(request, game_id)
    list_url = game_url(request, "/settings", game_id)
    context["game_id"] = game_id
    if q.get("new") == "1":
        seed = default_preset(data, user_settings).ruleset
        context["editor"] = {"id": None, "name": "", "cancel": list_url,
                             "action": game_url(request, "/settings/presets", game_id)}
        context["back_url"] = list_url
        context.update(_ruleset_view_context(request, seed))
    else:
        default_id = default_preset_id(data, user_settings)

        def row(p, mine):
            urls = {"default": game_url(request, f"/settings/default/{p.id}", game_id)}
            if mine:
                urls["edit"] = game_url(request, "/settings", game_id, edit=p.id)
                urls["delete"] = game_url(request, f"/settings/presets/{p.id}/delete", game_id)
            else:
                urls["copy"] = game_url(request, f"/settings/presets/copy/{p.id}", game_id)
            return {"id": p.id, "name": p.name, "summary": preset_summary(p.ruleset, data),
                    "default": p.id == default_id, "urls": urls}
        games = game_choices(request)
        if games is not None:
            context["games"] = games
        context.update(editor=None, back_url="/",
                       new_url=game_url(request, "/settings", game_id, new=1),
                       builtin=[row(p, False) for p in builtin_presets(data)],
                       mine=[row(p, True) for p in all_presets(data, user_settings)
                             if not p.builtin])
    return page(request, "settings", context)


@router.post("/settings/presets")
async def create_preset(request: Request):
    form = await request.form()
    check_csrf_if_hosted(request, form)
    game_id = query_game(request)
    data = game_data(request, game_id)
    path = _settings_path(request)
    user_settings = load_user_settings(path)
    user_settings.presets.append(UserPreset(
        id=uuid.uuid4().hex, name=_preset_name(form),
        ruleset=ruleset_from_request_form(request, form, data)))
    save_user_settings(path, user_settings)
    return RedirectResponse(game_url(request, "/settings", game_id, saved=1), status_code=303)


@router.post("/settings/presets/copy/{builtin_id}")
async def copy_builtin_preset(request: Request, builtin_id: str):
    check_csrf_if_hosted(request, await request.form())
    game_id = query_game(request)
    data = game_data(request, game_id)
    builtin = next((p for p in builtin_presets(data) if p.id == builtin_id), None)
    if builtin is None:
        raise HTTPException(404, "No such built-in preset.")
    path = _settings_path(request)
    user_settings = load_user_settings(path)
    pid = uuid.uuid4().hex
    user_settings.presets.append(UserPreset(
        id=pid, name=f"Copy of {builtin.name}"[:PRESET_NAME_MAX], ruleset=builtin.ruleset))
    save_user_settings(path, user_settings)
    return RedirectResponse(game_url(request, "/settings", game_id, edit=pid), status_code=303)


@router.post("/settings/presets/{preset_id}")
async def update_preset(request: Request, preset_id: str):
    form = await request.form()
    check_csrf_if_hosted(request, form)
    path = _settings_path(request)
    user_settings = load_user_settings(path)
    i = _user_preset_index(user_settings, preset_id)
    old = user_settings.presets[i]
    data = _preset_data(request, old)
    new = ruleset_from_request_form(request, form, data)
    ensure_same_game(old.ruleset, new)
    user_settings.presets[i] = UserPreset(id=preset_id, name=_preset_name(form), ruleset=new)
    save_user_settings(path, user_settings)
    return RedirectResponse(game_url(request, "/settings", listed_game_id(request, old.ruleset.game),
                                      saved=1), status_code=303)


@router.post("/settings/default/{preset_id}")
async def set_default_preset(request: Request, preset_id: str):
    """Make a built-in or own preset the one new characters of its game start with."""
    check_csrf_if_hosted(request, await request.form())
    game_id = query_game(request)
    data = game_data(request, game_id)
    path = _settings_path(request)
    user_settings = load_user_settings(path)
    preset = resolve_preset(data, user_settings, preset_id)
    if preset is None:
        raise HTTPException(404, "No such preset.")
    defaults = {**user_settings.default_presets, preset.ruleset.game: preset_id}
    save_user_settings(path, user_settings.model_copy(update={"default_presets": defaults}))
    return RedirectResponse(game_url(request, "/settings", preset.ruleset.game, default=1),
                            status_code=303)


@router.post("/settings/presets/{preset_id}/delete")
async def delete_preset(request: Request, preset_id: str):
    check_csrf_if_hosted(request, await request.form())
    path = _settings_path(request)
    user_settings = load_user_settings(path)
    removed = user_settings.presets.pop(_user_preset_index(user_settings, preset_id))
    # Deleting a game's default hands that game's default back to its first
    # preset; the other games' defaults stay.
    game_id = removed.ruleset.game
    if user_settings.default_presets.get(game_id) == preset_id:
        del user_settings.default_presets[game_id]
    save_user_settings(path, user_settings)
    return RedirectResponse(game_url(request, "/settings", listed_game_id(request, game_id),
                                      deleted=1), status_code=303)
