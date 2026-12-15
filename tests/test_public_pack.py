"""The public view of a pack (aose/data/public.py): what people without full
access may see. Private sources vanish with every reference to them, closed
text becomes a pointer to the book, and the numbers don't change.

The private-source tests run on a copy of the OSE pack that keeps Carcass
Crawler private (tests/restricted.py); the real pack makes every Necrotic
Gnome source public, which the tests at the end check."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from aose.data.loader import GameData
from aose.data.public import (
    MAX_WORDS, PublicPackError, is_sentence, keeps, load_policy, sanitize_pack)
from aose.paths import game_dir
from aose.sheet.view import build_sheet
from tests.golden_specs import golden_magic_specs, golden_specs
from tests.restricted import restricted_data_root

REAL_OSE = game_dir("ose")
OSE = restricted_data_root() / "ose"


@pytest.fixture(scope="module")
def public_ose(tmp_path_factory):
    out = tmp_path_factory.mktemp("public") / "ose"
    report = sanitize_pack(OSE, out)
    return out, report, GameData.load(out)


@pytest.fixture(scope="module")
def full_ose():
    return GameData.load(OSE)


@pytest.fixture(scope="module")
def real_public_ose(tmp_path_factory):
    out = tmp_path_factory.mktemp("real-public") / "ose"
    report = sanitize_pack(REAL_OSE, out)
    return out, report, GameData.load(out)


def _strings(node, key=None):
    """(field, string) for every string leaf and mapping key."""
    if isinstance(node, dict):
        for k, value in node.items():
            yield from _strings(k)
            yield from _strings(value, k)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value, key)
    elif isinstance(node, str):
        yield key, node


def _numbers(node, path=""):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _numbers(value, f"{path}.{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from _numbers(value, f"{path}[{i}]")
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        yield path, node


def test_dolmenwood_and_unmarked_packs_are_private(tmp_path):
    assert load_policy(game_dir("dolmenwood")).public is False
    assert load_policy(tmp_path).public is False
    with pytest.raises(PublicPackError):
        sanitize_pack(game_dir("dolmenwood"), tmp_path / "out")


def test_the_public_pack_loads_without_any_private_source(public_ose, full_ose):
    _, report, public = public_ose
    private = load_policy(OSE).private_sources
    assert not private & set(public.sources)
    for name in ("classes", "races", "spells", "items", "cults", "materials", "specialists"):
        full, kept = getattr(full_ose, name), getattr(public, name)
        expected = {k for k, v in full.items() if getattr(v, "source", None) not in private}
        assert set(kept) == expected, name
    assert "quick_equipment.yaml" in report.removed_blocks
    assert public.quick_equipment.classes == {}


def test_private_rules_are_pinned_off_and_unoffered(public_ose):
    _, _, public = public_ose
    pinned = public.game.pinned_rules
    for field in ("combat_talents", "d6_thief_skills", "quick_equipment", "cantrips",
                  "slot_str_modifier", "read_magic_cantrip"):
        assert pinned[field] is False, field
    assert "slots" in public.optional_rules.unoffered["encumbrance"]


def test_no_closed_text_survives(public_ose):
    out, _, _ = public_ose
    long = []
    for path in out.rglob("*.yaml"):
        for key, text in _strings(yaml.safe_load(path.read_text(encoding="utf-8"))):
            if not keeps(text, key) and not text.startswith("See "):
                long.append((path.name, text))
    assert long == []
    assert MAX_WORDS < 6  # the leak check counts runs of six words


def test_no_private_id_or_name_survives(public_ose, full_ose):
    out, report, _ = public_ose
    text = "\n".join(p.read_text(encoding="utf-8") for p in out.rglob("*.yaml"))
    # RuleSet field names still carry the source's name until they're renamed
    # (the closed-content-out-of-code step); they're pinned, never shown.
    # The Referee's Book's own carcass crawler (the monster the magazine is
    # named for) is core content in the bestiary.
    creature = {"- id: carcass_crawler", "name: Carcass Crawler",
                # ...and the encounter tables that roll it.
                "text: Carcass Crawler", "monster: carcass_crawler"}
    prose = "\n".join(line for line in text.splitlines()
                      if not line.strip().startswith("cults_carcass_crawler_")
                      and line.strip() not in creature)
    assert "carcass" not in prose.lower()
    assert "CC2" not in text
    private = load_policy(OSE).private_sources
    for name in ("classes", "spells", "items"):
        for entry in getattr(full_ose, name).values():
            if entry.source in private:
                assert f"id: {entry.id}\n" not in text, entry.id
    assert not (out / "public.yaml").exists()


def test_closed_text_points_to_the_book(public_ose):
    _, _, public = public_ose
    spell = public.spells["detect_evil"]
    assert spell.name == "Detect Evil"
    assert spell.description == "See Old-School Essentials Player's Book, p. 142."
    assert spell.range == "120’" and spell.duration == "6 turns"
    cure = public.spells["cleric_cure_light_wounds"]
    assert cure.range == "The caster or a creature touched"


def test_sanitizing_changes_no_number_on_any_sheet(public_ose, full_ose):
    _, _, public = public_ose
    specs = {**golden_specs(public), **golden_magic_specs(public)}
    assert len(specs) > 50
    for key, spec in specs.items():
        full = dict(_numbers(build_sheet(spec, full_ose).model_dump(mode="json")))
        safe = dict(_numbers(build_sheet(spec, public).model_dump(mode="json")))
        # The full pack lists private spells among those a caster may learn.
        differ = [p for p in set(full) | set(safe)
                  if full.get(p) != safe.get(p) and ".learnable" not in p]
        assert differ == [], (key, sorted(differ)[:5])


def test_a_malformed_policy_is_refused(tmp_path):
    (tmp_path / "public.yaml").write_text("public: yes please\n", encoding="utf-8")
    with pytest.raises(PublicPackError):
        load_policy(tmp_path)
    (tmp_path / "public.yaml").write_text(
        "public: true\nprivate_sources: [a]\nblocks: {x.yaml: b}\n", encoding="utf-8")
    with pytest.raises(PublicPackError):
        load_policy(tmp_path)


def test_sanitizing_is_deterministic(tmp_path):
    sanitize_pack(OSE, tmp_path / "a")
    sanitize_pack(OSE, tmp_path / "b")
    for path in (tmp_path / "a").rglob("*.yaml"):
        twin = tmp_path / "b" / path.relative_to(tmp_path / "a")
        assert path.read_bytes() == twin.read_bytes()


def test_keeps_counts_words_and_characters():
    assert keeps("Detect Evil") and keeps("120'") and keeps("PB p93")
    assert not keeps("one two three four five six")
    assert not keeps("x" * 49)
    assert keeps("Concentration, up to 1 round per level", "duration")
    assert not keeps("Concentration, up to 1 round per level", "description")


def test_public_view_has_its_own_game_id(public_ose):
    assert Path(public_ose[0]).name == "ose"
    assert public_ose[2].game.id == "ose"


def test_every_public_entry_names_its_page(full_ose):
    """Each class, race, spell, item and enchantment of a public book names
    its page in that book, so the public view's pointer can say where to
    read (a new entry needs one: ``page: "PB p96"``)."""
    policy = load_policy(OSE)
    missing = []
    for name in ("classes", "races", "spells", "items", "enchantments", "spell_lists"):
        for entry in getattr(full_ose, name).values():
            if entry.source in policy.private_sources:
                continue
            prefix = entry.page.split(" ")[0]
            if prefix not in policy.page_books:
                missing.append(f"{name}:{entry.id}")
    assert missing == []


def test_a_public_book_prefix_cannot_be_private(tmp_path):
    (tmp_path / "public.yaml").write_text(
        "public: true\nprivate_sources: [a]\npage_prefixes: {A1: a}\n"
        "page_books: {A1: Book}\n", encoding="utf-8")
    with pytest.raises(PublicPackError):
        load_policy(tmp_path)


def test_the_public_view_keeps_only_public_races_portraits(public_ose):
    out, _, view = public_ose
    assert "dwarf-male" in view.portraits
    assert "ratling" not in view.portraits and "changeling-male" not in view.portraits
    # the CC3 tiefling goes; the Demonic Grimoire's stays
    assert view.portraits["tiefling-male"].races == ["tiefling_demonic_grimoire"]
    files = {p.name for p in (out / "portraits").glob("*.webp")}
    assert files == {name for p in view.portraits.values() for name in (p.sheet_file, p.thumb_file)}
    assert view.portrait_dir == out / "portraits"


def test_a_portrait_left_with_no_race_is_dropped(tmp_path):
    """A portrait of private races that carries no source of its own (its races
    from two private sources) loses them all in the view; it goes, rather than
    break the view's load."""
    import shutil
    pack = tmp_path / "ose"
    shutil.copytree(OSE, pack)
    manifest = pack / "portraits" / "portraits.yaml"
    entries = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    mixed = next(e for e in entries if e["id"] == "ratling")
    mixed["races"] = ["ratling", "changeling"]
    mixed.pop("source", None)
    manifest.write_text(yaml.safe_dump(entries, sort_keys=False), encoding="utf-8")
    out = tmp_path / "out" / "ose"
    sanitize_pack(pack, out)
    view = GameData.load(out)
    assert "ratling" not in view.portraits and "dwarf-male" in view.portraits


# ── The real pack ───────────────────────────────────────────────────────────

def test_every_necrotic_gnome_source_is_public(real_public_ose):
    """The licence covers every official OSE book, so the policy makes public
    each source whose publisher is Necrotic Gnome; any other stays private."""
    _, report, view = real_public_ose
    assert load_policy(REAL_OSE).private_sources == frozenset()
    assert report.removed_ids == set()
    assert {"carcass_crawler_1", "carcass_crawler_6", "ose_demonic_grimoire"} <= set(view.sources)
    assert "acolyte" in view.classes and "grue" in view.bestiary
    assert view.classes["acolyte"].features[0].text == "See Carcass Crawler Issue 1, p. 6."


def test_a_source_from_another_publisher_is_private(tmp_path):
    (tmp_path / "sources.yaml").write_text(
        "- {id: core, name: Core, publisher: Necrotic Gnome, core: true}\n"
        "- {id: zine, name: Zine, publisher: Someone Else}\n"
        "- {id: anon, name: Anon}\n", encoding="utf-8")
    (tmp_path / "public.yaml").write_text(
        "public: true\npublic_publishers: [Necrotic Gnome]\n", encoding="utf-8")
    assert load_policy(tmp_path).private_sources == {"zine", "anon"}


def test_no_sentence_of_book_text_survives(real_public_ose):
    """However short, a sentence is the book's own words ("Unharmed by
    cold."): it becomes a pointer. Names and stat lines stay."""
    out, _, view = real_public_ose
    sentences = []
    for path in out.rglob("*.yaml"):
        if path.name == "game.yaml":
            continue  # the product's own notices
        for key, text in _strings(yaml.safe_load(path.read_text(encoding="utf-8"))):
            if is_sentence(text) and not text.startswith("See "):
                sentences.append((path.name, key, text))
    assert sentences == []
    assert not keeps("Unharmed by cold.") and keeps("Ice javelin")
    assert view.bestiary["avaraz_demon_lord"].attacks_text.startswith("Ice javelin")


def test_the_view_names_the_public_product_and_its_notices(real_public_ose):
    _, _, view = real_public_ose
    assert "OSE" not in view.game.title and "Old-School Essentials" not in view.game.title
    assert "Requires Old-School Essentials." in view.game.notices
    assert any("used with permission of Necrotic Gnome, under license" in n
               for n in view.game.notices)
    assert GameData.load(REAL_OSE).game.notices == []  # the full pack has none


def test_every_carcass_crawler_entry_names_its_page(real_public_ose):
    """A pointer names the issue and page: no bare "See Carcass Crawler Issue 2."."""
    out, _, _ = real_public_ose
    bare = [p.name for p in out.rglob("*.yaml")
            if re.search(r"See Carcass Crawler Issue \d\.", p.read_text(encoding="utf-8"))]
    assert bare == []
