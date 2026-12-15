"""The leak check: does a text hold anything only full access may see?

Built from the full packs, it flags, in any text it is given (a page, a JSON
payload, a file of the export, the front-end bundle):

- ``run``: six or more words in a row from the private corpus: every string
  of every pack that the public view would not keep as it is (book prose,
  and everything of a private source or a private pack);
- ``name``: the name of an entry of a private source or pack that is not
  also the name of a public entry (Fighter exists in both games, so it's
  allowed), matched as whole words;
- ``ref``: a page reference to a private book (``DPB p34``; ``CC2 p28`` while
  Carcass Crawler is private) or a private book's title or source id
  (Dolmenwood), all read from the packs and their ``public.yaml``.

It reports where and which rule, never the matched text beyond a short
prefix, so a CI log doesn't repeat the leak.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import yaml

from aose.data.public import keeps, load_policy

RUN = 6
_WORD = re.compile(r"[a-z0-9]+(?:['’][a-z]+)?")
# Names too common to flag on their own (they are ordinary English words).
COMMON = frozenset({
    "hunter", "knight", "bard", "monk", "acrobat", "barbarian", "ranger",
    "paladin", "druid", "cleric", "thief", "fighter", "magician", "friar",
    "elf", "human", "dwarf", "halfling", "gnome", "lantern", "rope", "torch",
    "dagger", "sword", "club", "staff", "sling", "spear", "net", "whip",
    "bone", "stone", "bronze", "steel", "silver", "iron", "wood", "gold",
    "light", "darkness", "sleep", "shield", "fly", "invisibility", "search",
    "starting gold", "starting equipment",
})


def _shingles(ws: list[str]):
    """Runs of RUN words with at least four alphabetic words (a row of dice
    or table numbers is not prose)."""
    for i in range(len(ws) - RUN + 1):
        run = tuple(ws[i:i + RUN])
        if sum(1 for w in run if w[0].isalpha()) >= 4:
            yield run


def words(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).lower()
    text = text.replace("’", "'")
    return _WORD.findall(text)


@dataclass(frozen=True)
class Finding:
    rule: str      # run, name or ref
    where: str     # a file, URL or other label
    hint: str      # a short prefix of the match, never the whole text

    def __str__(self) -> str:
        return f"{self.where}: {self.rule} ({self.hint}…)"


def _strings(node, key=None, out=None):
    if out is None:
        out = []
    if isinstance(node, dict):
        for k, value in node.items():
            _strings(value, k, out)
    elif isinstance(node, list):
        for value in node:
            _strings(value, key, out)
    elif isinstance(node, str):
        out.append((key, node))
    return out


def _entries(node):
    """Every mapping in a YAML tree."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _entries(value)
    elif isinstance(node, list):
        for value in node:
            yield from _entries(value)


def _alternation(items) -> str:
    return "|".join(re.escape(i) for i in sorted(items, key=len, reverse=True))


class LeakCheck:
    def __init__(self, runs: set[tuple[str, ...]], names: set[str],
                 prefixes: set[str] | frozenset[str] = frozenset(),
                 titles: set[str] | frozenset[str] = frozenset()):
        self.runs = runs
        self.names = names
        # A private book's page prefix followed by a page ("DPB p34").
        self._ref_re = (re.compile(r"\b(?:" + _alternation(prefixes) + r") ?pp?\.? ?\d+",
                                   re.IGNORECASE) if prefixes else None)
        # A private book's title or source id, as words ("Dolmenwood",
        # "carcass_crawler_2"; "Carcass Crawler" alone is also an OSE monster).
        self._title_re = (re.compile(r"(?<![a-z0-9])(?:" + _alternation(titles) + r")(?![a-z0-9])",
                                     re.IGNORECASE) if titles else None)
        self._name_re = (re.compile(r"\b(?:" + "|".join(
            re.escape(n) for n in sorted(names, key=len, reverse=True)) + r")\b", re.IGNORECASE)
            if names else None)

    @classmethod
    def from_packs(cls, data_root: Path) -> LeakCheck:
        """The check for every pack under ``data_root``."""
        runs: set[tuple[str, ...]] = set()
        private_names: set[str] = set()
        public_names: set[str] = set()
        public_words: set[str] = set()   # every word of a public pack
        kept_runs: set[tuple[str, ...]] = set()   # runs the public view shows
        prefixes: set[str] = set()   # private books' page prefixes
        titles: set[str] = set()     # private books' titles and source ids
        for pack in sorted(p for p in Path(data_root).iterdir() if (p / "game.yaml").is_file()):
            policy = load_policy(pack)
            prefixes.update(policy.page_prefixes)
            sources = yaml.safe_load((pack / "sources.yaml").read_text(encoding="utf-8")) \
                if (pack / "sources.yaml").is_file() else []
            for source in sources or []:
                if isinstance(source, dict) and (not policy.public
                                                 or source.get("id") in policy.private_sources):
                    titles.update(str(source[k]) for k in ("id", "name") if source.get(k))
            if not policy.public:
                game = yaml.safe_load((pack / "game.yaml").read_text(encoding="utf-8")) or {}
                titles.update(str(game[k]) for k in ("id", "name", "short_name") if game.get(k))
            for path in sorted(pack.rglob("*.yaml")):
                if path.name == "public.yaml":
                    continue
                raw = yaml.safe_load(path.read_text(encoding="utf-8"))
                for key, text in _strings(raw):
                    if not policy.public or not keeps(text, key):
                        runs.update(_shingles(words(text)))
                    else:
                        kept_runs.update(_shingles(words(text)))
                    if policy.public:
                        public_words.update(words(text))
                for entry in _entries(raw):
                    # A public monster's family ("Toad, Giant") is a public name.
                    family = entry.get("family")
                    if policy.public and isinstance(family, str) and \
                            entry.get("source") not in policy.private_sources:
                        public_names.add(family.strip())
                    name = entry.get("name")
                    # Entities only (a class, spell, item...: an id and a
                    # name), not every labelled option or table row.
                    if not isinstance(name, str) or not name.strip() or "id" not in entry:
                        continue
                    private = (not policy.public
                               or entry.get("source") in policy.private_sources)
                    page = entry.get("page")
                    if isinstance(page, str) and page.split()[:1] and \
                            page.split()[0] in policy.page_prefixes:
                        private = True
                    if not policy.public and isinstance(page, str) and \
                            re.fullmatch(r"[A-Z]{2,4}\d?", page.split()[0] if page.split() else ""):
                        prefixes.add(page.split()[0])
                    (private_names if private else public_names).add(name.strip())
        # A name or mechanic the public view shows verbatim is public, even if
        # a private pack's prose repeats it.
        runs -= kept_runs
        lowered_public = {n.lower() for n in public_names}
        public_name_text = "\n".join(sorted(lowered_public))
        # A one-word name is flagged only if the public view never uses the
        # word (Magic, Weapon and Holy are everywhere); longer names unless
        # they are also public names.
        names = {n for n in private_names
                 if n.lower() not in lowered_public and n.lower() not in COMMON
                 and len(n) >= 4
                 and (len(words(n)) > 1 or words(n)[0] not in public_words)
                 and not re.search(r"\b" + re.escape(n.lower()) + r"\b", public_name_text)}
        return cls(runs, names, prefixes, titles)

    def scan(self, text: str, where: str = "") -> list[Finding]:
        findings: list[Finding] = []
        for pattern in (self._ref_re, self._title_re):
            if pattern is not None:
                for m in pattern.finditer(text):
                    findings.append(Finding("ref", where, m.group(0)[:12]))
        if self._name_re is not None:
            for m in self._name_re.finditer(text):
                findings.append(Finding("name", where, m.group(0)[:12]))
        for run in _shingles(words(text)):
            if run in self.runs:
                findings.append(Finding("run", where, " ".join(run[:2])))
                break  # one run per text is enough to fail
        return findings
