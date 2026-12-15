"""The public view of a game pack: what people without full access may see,
and what may be published.

``sanitize_pack(pack_dir, out_dir)`` reads a pack's raw YAML and writes a
sanitized copy that ``GameData.load`` reads like any pack. It is the one
sanitizer: the site loads its output for public-tier users, and the export
publishes the same output.

It works on the YAML, not on loaded models, and fails closed:

- A pack is public only if its ``public.yaml`` says ``public: true``; a pack
  without one is private.
- A source is private when ``public.yaml`` lists it in ``private_sources``,
  or names ``public_publishers`` and the source's publisher (in
  ``sources.yaml``) is not one of them: the licence covers its publisher's
  own books, so a new book of theirs is public once it is stripped.
- An entry (a mapping) whose ``source`` is a private source is removed, and so
  is every reference to its id: list items, mapping keys and the entries that
  name it. A ``page:`` naming a private book (``CC2 p28``) marks its entry the
  same way, and ``blocks`` in ``public.yaml`` tag blocks that have no source.
- Every other string is ``closed`` unless tagged: only short strings (names,
  ids, dice, ranges, page references) survive, and longer text becomes a
  pointer to the book. A sentence ("Unharmed by cold.") is the book's own
  words however short, so it becomes a pointer too. Comments never survive,
  because the YAML is rewritten.
- ``product`` in ``public.yaml`` (title, subtitle, legal notices) goes into
  the view's ``game.yaml``: the public site is a third-party product, and its
  licence asks for a title without the game's name and for set notices.

Runs at startup and in the export; pure apart from reading and writing files.
"""
from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import yaml

POLICY_FILE = "public.yaml"

# A string a closed entry may keep: a name, an id, a number with units, a
# page reference. Six words is where the leak check starts counting runs.
MAX_WORDS = 5
MAX_CHARS = 48

# Fields that hold names or game mechanics rather than prose: a spell's range
# and duration, a vehicle's crew, an item's name template. They keep up to
# twelve words ("Concentration, up to 1 round per level").
MECHANIC_KEYS = frozenset({
    "name", "range", "duration", "dimensions", "movement", "required_crew",
    "required_animals", "name_template", "reverse_name",
    # A monster's stat line: game numbers, not prose.
    "attacks_text", "hd_text", "xp_text", "saves_text", "save_as", "morale_text",
    "ac_text", "thac0_text", "number_appearing", "treasure_type", "count_text",
    "damage", "effect", "alignment", "hp_roll",
})
MAX_MECHANIC_WORDS = 12

# Keys whose string value is another entry's id (a table entry's monster or
# item): dropped with the entry they name.
REFERENCE_KEYS = frozenset({"monster", "item"})
MAX_MECHANIC_CHARS = 90

# What replaces closed text: a pointer to the book, with the entry's page when
# it gives one ("See Old-School Essentials, PB p93.").
PLACEHOLDER = "See the rulebook."


def placeholder(book: str | None, page: str | None) -> str:
    if book and page:
        return f"See {book}, {page}."
    if book:
        return f"See {book}."
    if page:
        return f"See {page}."
    return PLACEHOLDER


# A sentence: ends in a full stop (or ! ?), or has one inside ("Mute. Blind").
_SENTENCE = re.compile(r"[.!?][\"')\]]*$|[.!?]\s+[A-Z]")


def is_sentence(text: str) -> bool:
    return len(text.split()) > 1 and bool(_SENTENCE.search(text.strip()))


class PublicPackError(ValueError):
    """The pack's public.yaml is malformed, or the sanitized pack is broken."""


@dataclass(frozen=True)
class Policy:
    public: bool
    private_sources: frozenset[str] = frozenset()
    page_prefixes: dict[str, str] = field(default_factory=dict)
    # A `page:` prefix of a public book and its title ("PB" is the Player's
    # Book), so a pointer reads "See <title>, p. 54." rather than "PB p54".
    page_books: dict[str, str] = field(default_factory=dict)
    blocks: dict[str, str] = field(default_factory=dict)
    # file#dotted.path of mappings whose keys only look like removed ids
    # (strongholds' town_discount has a `stone` that is not the material).
    prune_exempt: frozenset[str] = frozenset()
    # The view's title, subtitle and notices, written into its game.yaml.
    product: dict[str, object] = field(default_factory=dict)


@dataclass
class Report:
    removed_ids: set[str] = field(default_factory=set)
    replaced_strings: int = 0
    removed_blocks: list[str] = field(default_factory=list)


def load_policy(pack_dir: Path) -> Policy:
    """The pack's public policy; a pack without ``public.yaml`` is private."""
    path = Path(pack_dir) / POLICY_FILE
    if not path.is_file():
        return Policy(public=False)
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict) or not isinstance(raw.get("public"), bool):
        raise PublicPackError(f"{path}: needs `public: true` or `public: false`")
    unknown = set(raw) - {"public", "default_license", "private_sources", "page_prefixes", "blocks",
                          "prune_exempt", "page_books", "product", "public_publishers"}
    if unknown:
        raise PublicPackError(f"{path}: unknown keys {sorted(unknown)}")
    if raw.get("default_license", "closed") != "closed":
        raise PublicPackError(f"{path}: default_license must be closed")
    private = frozenset(raw.get("private_sources") or ())
    if "public_publishers" in raw:
        private |= _other_publishers(Path(pack_dir), frozenset(raw["public_publishers"] or ()))
    prefixes = dict(raw.get("page_prefixes") or {})
    blocks = dict(raw.get("blocks") or {})
    for label, value in (*prefixes.items(), *blocks.items()):
        if value not in private:
            raise PublicPackError(f"{path}: {label} names {value!r}, not a private source")
    page_books = {str(k): str(v) for k, v in (raw.get("page_books") or {}).items()}
    if set(page_books) & set(prefixes):
        raise PublicPackError(f"{path}: a page_books prefix is also a private page prefix")
    product = dict(raw.get("product") or {})
    if set(product) - PRODUCT_KEYS:
        raise PublicPackError(f"{path}: unknown product keys {sorted(set(product) - PRODUCT_KEYS)}")
    return Policy(public=raw["public"], private_sources=private,
                  page_prefixes=prefixes, blocks=blocks, page_books=page_books,
                  prune_exempt=frozenset(raw.get("prune_exempt") or ()), product=product)


PRODUCT_KEYS = frozenset({"title", "subtitle", "notices"})


def _other_publishers(pack_dir: Path, publishers: frozenset[str]) -> frozenset[str]:
    """The pack's sources not published by one of ``publishers`` (a source
    that names no publisher is one of them: fail closed)."""
    path = pack_dir / "sources.yaml"
    entries = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else []
    return frozenset(e["id"] for e in entries or []
                     if isinstance(e, dict) and e.get("publisher") not in publishers)


def is_public_pack(pack_dir: Path) -> bool:
    return load_policy(pack_dir).public


def keeps(text: str, key=None) -> bool:
    """Whether a closed string may be shown as it is (``key``: its field)."""
    if is_sentence(text):
        return False
    if key in MECHANIC_KEYS:
        return (len(text) <= MAX_MECHANIC_CHARS and len(text.split()) <= MAX_MECHANIC_WORDS
                and "\n" not in text)
    return len(text) <= MAX_CHARS and len(text.split()) <= MAX_WORDS


def _rule_fixups(raw, sanitizer: "_Sanitizer") -> tuple[dict[str, list[str]], set[str]]:
    """Optional rules that come from a private source: ``(unoffered values by
    setting, settings to pin)``. A removed option of a choose-one setting is
    recorded as unoffered; a removed rule with a setting of its own is pinned
    to its default, so the sanitized pack still validates."""
    unoffered: dict[str, list[str]] = {}
    pins: set[str] = set()

    def visit(node, setting=None):
        if isinstance(node, dict):
            if sanitizer.is_private(node):
                if isinstance(node.get("setting"), str):
                    pins.add(node["setting"])
                elif setting and isinstance(node.get("id"), str):
                    unoffered.setdefault(setting, []).append(node["id"])
                return
            own = node.get("setting") if isinstance(node.get("setting"), str) else setting
            for value in node.values():
                visit(value, own)
        elif isinstance(node, list):
            for value in node:
                visit(value, setting)

    visit(raw)
    return unoffered, pins


def _pin_default(setting: str):
    from aose.models import RuleSet  # the sanitizer reads only the defaults
    info = RuleSet.model_fields.get(setting)
    if info is None:
        raise PublicPackError(f"optional rule setting {setting!r} is not a RuleSet field")
    return info.get_default(call_default_factory=True)


class _Sanitizer:
    def __init__(self, policy: Policy, books: dict[str, str] | None = None):
        self.policy = policy
        self.books = books or {}
        self.report = Report()

    def is_private(self, node: dict) -> bool:
        source = node.get("source")
        if isinstance(source, str) and source in self.policy.private_sources:
            return True
        extra = node.get("additional_sources")
        if isinstance(extra, list) and extra and all(s in self.policy.private_sources for s in extra) \
                and node.get("source") is None:
            return True
        page = node.get("page")
        if isinstance(page, str):
            book = page.split()[0] if page.split() else ""
            if book in self.policy.page_prefixes:
                return True
        return False

    def book_page(self, book: str | None, page: str) -> tuple[str | None, str]:
        """``PB p54`` -> (the Player's Book's title, ``p. 54``); a page
        without a known prefix stays as it is, under the source's book."""
        prefix, _, rest = page.partition(" ")
        title = self.policy.page_books.get(prefix)
        if title and rest:
            return title, re.sub(r"^pp?\.?\s*", "p. ", rest)
        return book, page

    def _drop(self, node: dict, key=None) -> None:
        ident = node.get("id")
        if isinstance(ident, str):
            self.report.removed_ids.add(ident)
        if isinstance(key, str):
            self.report.removed_ids.add(key)

    def strip(self, node, ref: tuple[str | None, str | None] = (None, None), key=None):
        """Remove private entries and replace closed text with a pointer to
        the entry's book (``ref``: its book name and page, inherited)."""
        if isinstance(node, dict):
            book, page = ref
            if isinstance(node.get("source"), str) and node["source"] in self.books:
                book, page = self.books[node["source"]], None
            if isinstance(node.get("page"), str) and keeps(node["page"]):
                book, page = self.book_page(book, node["page"])
            elif isinstance(node.get("page"), int) and not isinstance(node["page"], bool):
                page = f"p. {node['page']}"  # a page of the entry's own source
            out = {}
            for key, value in node.items():
                if isinstance(value, dict) and self.is_private(value):
                    self._drop(value, key)
                    continue
                out[key] = self.strip(value, (book, page), key)
            return out
        if isinstance(node, list):
            kept = []
            for value in node:
                if isinstance(value, dict) and self.is_private(value):
                    self._drop(value)
                    continue
                kept.append(self.strip(value, ref, key))
            return kept
        if isinstance(node, str) and not keeps(node, key):
            self.report.replaced_strings += 1
            return placeholder(*ref)
        return node

    def prune(self, node, path: str = ""):
        """Remove every reference to a removed id (``path`` is ``file#a.b``)."""
        removed = self.report.removed_ids
        if isinstance(node, dict):
            exempt = path in self.policy.prune_exempt
            out = {}
            for key, value in node.items():
                if isinstance(key, str) and key in removed and not exempt:
                    continue
                if isinstance(value, dict) and value.get("id") in removed:
                    continue
                # A rollable table's entry naming a removed monster or item
                # keeps its text and loses the link.
                if key in REFERENCE_KEYS and isinstance(value, str) and value in removed and not exempt:
                    continue
                sep = "#" if "#" not in path else "."
                out[key] = self.prune(value, f"{path}{sep}{key}")
            return out
        if isinstance(node, list):
            return [self.prune(v, path) for v in node
                    if not (isinstance(v, str) and v in removed)
                    and not (isinstance(v, dict) and v.get("id") in removed)]
        return node


def _block_of(rel: str, blocks: dict[str, str]) -> tuple[bool, list[str]]:
    """(whole file is private, private top-level keys) for one file."""
    whole = rel in blocks
    keys = [label.split("#", 1)[1] for label in blocks if label.startswith(rel + "#")]
    return whole, keys


def sanitize_pack(pack_dir: Path, out_dir: Path) -> Report:
    """Write the public view of ``pack_dir`` to ``out_dir`` (replaced)."""
    pack_dir, out_dir = Path(pack_dir), Path(out_dir)
    policy = load_policy(pack_dir)
    if not policy.public:
        raise PublicPackError(f"{pack_dir.name} is not a public pack")
    books: dict[str, str] = {}
    sources_file = pack_dir / "sources.yaml"
    if sources_file.is_file():
        for entry in yaml.safe_load(sources_file.read_text(encoding="utf-8")) or []:
            if isinstance(entry, dict) and entry.get("id") not in policy.private_sources:
                books[entry["id"]] = str(entry.get("name", entry["id"]))
    core = next((e.get("id") for e in yaml.safe_load(sources_file.read_text(encoding="utf-8")) or []
                 if isinstance(e, dict) and e.get("core")), None) if sources_file.is_file() else None
    sanitizer = _Sanitizer(policy, books)
    docs: dict[str, object] = {}
    rule_pins: dict[str, object] = {}
    rule_unoffered: dict[str, list[str]] = {}
    for path in sorted(pack_dir.rglob("*.yaml")):
        rel = path.relative_to(pack_dir).as_posix()
        if rel == POLICY_FILE:
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        whole, keys = _block_of(rel, policy.blocks)
        if whole:
            sanitizer.report.removed_blocks.append(rel)
            continue
        if isinstance(raw, dict):
            for key in keys:
                if key in raw:
                    del raw[key]
                    sanitizer.report.removed_blocks.append(f"{rel}#{key}")
            if sanitizer.is_private(raw):
                sanitizer._drop(raw)
                continue
        if rel == "optional_rules.yaml" and isinstance(raw, dict):
            rule_unoffered, pins = _rule_fixups(raw, sanitizer)
            rule_pins = {setting: _pin_default(setting) for setting in sorted(pins)}
        if rel == "sources.yaml" and isinstance(raw, list):
            sanitizer.report.removed_ids.update(policy.private_sources)
        # An entry naming no source is core: its pointer names the core book.
        docs[rel] = sanitizer.strip(raw, (books.get(core), None))
    # Pruning can empty an entry that named a removed id; repeat until stable.
    while True:
        before = len(sanitizer.report.removed_ids)
        docs = {rel: sanitizer.prune(raw, rel) for rel, raw in docs.items()}
        if len(sanitizer.report.removed_ids) == before:
            break
    # After pruning too. Rules of a private source's supplement panel: pinned to their defaults.
    from aose.models.optional_rules import SUPPLEMENT_RULES, supplement_rule_nodes
    for source in sorted(policy.private_sources & set(SUPPLEMENT_RULES)):
        for node in supplement_rule_nodes(SUPPLEMENT_RULES[source]):
            if isinstance(node.get("field"), str):
                rule_pins.setdefault(node["field"], _pin_default(node["field"]))
    if policy.product and isinstance(docs.get("game.yaml"), dict):
        docs["game.yaml"].update(policy.product)
    if rule_pins and isinstance(docs.get("game.yaml"), dict):
        pinned = docs["game.yaml"].setdefault("pinned_rules", {})
        for setting, value in rule_pins.items():
            pinned.setdefault(setting, value)
    # After pruning, which would take the removed option ids out again.
    if rule_unoffered and isinstance(docs.get("optional_rules.yaml"), dict):
        unoffered = docs["optional_rules.yaml"].setdefault("unoffered", {})
        for setting, values in rule_unoffered.items():
            listed = unoffered.setdefault(setting, [])
            listed.extend(v for v in values if v not in listed)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    for rel, raw in docs.items():
        if raw is None or raw == []:
            continue
        target = out_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(yaml.safe_dump(raw, sort_keys=False, allow_unicode=True, width=100),
                          encoding="utf-8")
    if isinstance(docs.get(PORTRAITS_MANIFEST), list):
        # every race it showed went with a private source: nothing to offer it for
        docs[PORTRAITS_MANIFEST] = [e for e in docs[PORTRAITS_MANIFEST] if e.get("races")]
        target = out_dir / PORTRAITS_MANIFEST
        if target.exists():
            target.write_text(yaml.safe_dump(docs[PORTRAITS_MANIFEST], sort_keys=False,
                                             allow_unicode=True, width=100), encoding="utf-8")
    _copy_portraits(pack_dir, out_dir, docs.get(PORTRAITS_MANIFEST))
    return sanitizer.report


PORTRAITS_MANIFEST = "portraits/portraits.yaml"


def _copy_portraits(pack_dir: Path, out_dir: Path, kept) -> None:
    """The image files of the portraits the view keeps (and no others), so a
    dropped portrait can't be served from the view's folder."""
    from aose.models.portrait import SHEET_SUFFIX, THUMB_SUFFIX

    for entry in kept or []:
        for suffix in (SHEET_SUFFIX, THUMB_SUFFIX):
            name = f"{entry['id']}{suffix}"
            shutil.copyfile(pack_dir / "portraits" / name, out_dir / "portraits" / name)


# ── The public view at run time ─────────────────────────────────────────────

# Catalogues whose ids a character may name without depending on them: a
# portrait the view lacks falls back to the race's default (engine/portraits.py),
# so it never refuses a character or a campaign.
COSMETIC_FIELDS = frozenset({"portraits"})


def lacked_ids(full, view) -> frozenset[str]:
    """Ids the full pack has and its view lacks: the keys of every catalogue
    (classes, races, spells, items, materials, cults, enchantments, ...)."""
    import dataclasses

    lacked: set[str] = set()
    for f in dataclasses.fields(full):
        if f.name in COSMETIC_FIELDS:
            continue
        mine, theirs = getattr(full, f.name), getattr(view, f.name)
        if isinstance(mine, dict) and isinstance(theirs, dict):
            lacked.update(k for k in mine if isinstance(k, str) and k not in theirs)
    return frozenset(lacked)


_VIEWS: dict[Path, tuple[object, frozenset[str]]] = {}


def public_pack(pack_dir: Path):
    """``(GameData, removed ids)`` for the public view of ``pack_dir``, built
    once per process into a temporary folder; ``None`` for a private pack."""
    import tempfile

    from aose.data.loader import GameData

    pack_dir = Path(pack_dir).resolve()
    if pack_dir not in _VIEWS:
        if not is_public_pack(pack_dir):
            return None
        out = Path(tempfile.mkdtemp(prefix="aose-public-")) / pack_dir.name
        sanitize_pack(pack_dir, out)
        view = GameData.load(out)
        _VIEWS[pack_dir] = (view, lacked_ids(GameData.load(pack_dir), view))
    return _VIEWS[pack_dir]
