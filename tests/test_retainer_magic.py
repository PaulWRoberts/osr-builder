"""Hired casters and their fairy magic (two games, Phase 4a Task 7).

A hired NPC has no player to choose for it, so the referee rolls what the
wizard would: a Dolmenwood magician carries one of the premade starting books
(DPB p72); every choice group with a roll table (``roll_dice``) is rolled to
its room (glamours, runes, the mossling's knack, "rolled or chosen at
character creation", DPB p49; D-4a-1); and every grant roll due (Rune Granted,
DPB p92) is made at a modifier of 0. The employer makes the later picks
through the retainer twins of the PC's level-up routes. OSE keeps its random
spell book; an OSE race with a roll table (the tiefling) now rolls it."""
import random

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.games import Games, apply_pins, pinned_spec
from aose.engine import retainers as retainers_engine
from aose.engine.grant_rolls import pending
from aose.engine.level_choices import talent_capacities
from aose.engine.retainers import build_retainer_spec
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR

SPA = {"X-AOSE-SPA": "1"}
ABILITIES = {"STR": 13, "INT": 13, "WIS": 10, "DEX": 13, "CON": 10, "CHA": 13}


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


@pytest.fixture(scope="module")
def ose(games):
    return games.get("ose")


@pytest.fixture
def client_dw(tmp_path, games):
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.characters_dir = tmp_path / "characters"
    return c


def _dw_rules(dw):
    return apply_pins(RuleSet(game="dolmenwood"), dw)


def _hire(dw, class_id, *, race="human", level=1, seed=0):
    return build_retainer_spec(name="N", class_id=class_id, level=level, race_id=race,
                               alignment="neutral", ruleset=_dw_rules(dw),
                               race_method="race_and_class", data=dw, rng=random.Random(seed))


def _spells_in_lists(dw, class_id):
    lists = set(dw.classes[class_id].spell_lists)
    return {sid for sid, s in dw.spells.items() if set(s.spell_lists) & lists}


# --- the hired magician's premade book (DPB p72) ---------------------------

def test_hired_magician_carries_a_premade_book(dw):
    npc = _hire(dw, "magician", seed=3)
    books = {b.name: list(b.spell_ids) for b in dw.classes["magician"].starting_spell_books.books}
    [src] = [s for s in npc.spell_sources if s.kind == "spellbook"]
    assert src.name in books
    assert npc.classes[0].spellbook == books[src.name]
    assert sorted(e.spell_id for e in src.entries) == sorted(books[src.name])
    assert src.location.kind == "carried"


def test_every_premade_book_comes_up(dw):
    names = {_hire(dw, "magician", seed=s).spell_sources[0].name for s in range(40)}
    assert names == {b.name for b in dw.classes["magician"].starting_spell_books.books}


def test_a_higher_level_magician_rolls_ranks_above_the_book(dw):
    """Call 8: the book holds Rank 1; Ranks 2 and up come from the random book."""
    npc = _hire(dw, "magician", level=3, seed=5)
    [src] = npc.spell_sources
    book = next(list(b.spell_ids) for b in dw.classes["magician"].starting_spell_books.books
                if b.name == src.name)
    known = npc.classes[0].spellbook
    assert known[:len(book)] == book
    extra = known[len(book):]
    assert extra and all(dw.spells[sid].level == 2 for sid in extra)
    assert set(extra) <= _spells_in_lists(dw, "magician")


def test_a_promoted_townsfolk_magician_carries_a_book(dw):
    pc = pinned_spec(CharacterSpec(
        name="Wren", abilities=dict(ABILITIES), race_id="human", alignment="neutral",
        classes=[ClassEntry(class_id="fighter", level=3, hp_rolls=[8, 5, 5])],
        ruleset=RuleSet(game="dolmenwood")), dw)
    ret = retainers_engine.generate_monster_retainer(
        name="Hob", monster_id="townsfolk", alignment="neutral", hiring_spec=pc, data=dw,
        rng=random.Random(1))
    ret.spec.abilities = dict(ABILITIES)
    retainers_engine.promote_to_class(ret, "magician", dw, rng=random.Random(2))
    [src] = ret.spec.spell_sources
    assert ret.spec.classes[0].spellbook == [e.spell_id for e in src.entries]


# --- kindred and class tables, rolled (D-4a-1) -----------------------------

def test_hired_enchanter_rolls_its_fairy_magic(dw):
    for seed in range(20):
        npc = _hire(dw, "enchanter", race="elf", level=3, seed=seed)
        fc = npc.feature_choices
        assert len(fc["kindred_glamour"]) == 1 and len(fc["glamours"]) == 3
        assert not (set(fc["kindred_glamour"]) & set(fc["glamours"]))
        assert set(npc.grant_rolls["rune_granted"]) == {2, 3}
        assert pending(npc, dw) == []
        caps = {c.group_id: c for c in talent_capacities(npc, dw)}
        assert all(c.remaining == 0 for c in caps.values()), caps
        assert len(fc["lesser_runes"]) >= 1


def test_a_rune_granted_adds_its_rune(dw):
    """Whatever Rune Granted gives at Levels 2 and 3 lands in its group (a
    duplicate rune is kept: it doubles, A82)."""
    from aose.engine.grant_rolls import granted_picks
    for seed in range(20):
        npc = _hire(dw, "enchanter", level=3, seed=seed)
        for group in ("lesser_runes", "greater_runes", "mighty_runes"):
            base = 1 if group == "lesser_runes" else 0
            assert len(npc.feature_choices.get(group, [])) == base + granted_picks(npc, dw, group)


def test_hired_mossling_rolls_its_knack(dw):
    npc = _hire(dw, "fighter", race="mossling", level=2, seed=4)
    knacks = {o.id for o in dw.races["mossling"].feature_choices[0].options}
    assert len(npc.feature_choices["knack"]) == 1 and set(npc.feature_choices["knack"]) <= knacks
    assert len(npc.feature_choices["symbiotic_flesh"]) == 2
    assert "combat_talents" not in npc.feature_choices      # no table: the employer picks


def test_roll_npc_choices_rolls_nothing_twice(dw):
    npc = _hire(dw, "enchanter", race="elf", level=3, seed=9)
    before = (dict(npc.feature_choices), dict(npc.grant_rolls))
    retainers_engine.roll_npc_choices(npc, dw, random.Random(99))
    assert (npc.feature_choices, npc.grant_rolls) == before


# --- OSE ----------------------------------------------------------------------

def test_ose_hire_spells_unchanged(ose):
    """An OSE magic-user keeps its random spell book (pinned before Task 7)."""
    npc = build_retainer_spec(name="M", class_id="magic_user", level=1, race_id="human",
                              alignment="neutral", ruleset=RuleSet(), race_method=None,
                              data=ose, rng=random.Random(7))
    assert npc.classes[0].spellbook == ["magic_user_detect_magic"] and npc.spell_sources == []
    npc = build_retainer_spec(name="M", class_id="magic_user", level=3, race_id="human",
                              alignment="neutral", ruleset=RuleSet(), race_method=None,
                              data=ose, rng=random.Random(7))
    assert npc.classes[0].spellbook == ["magic_user_charm_person", "magic_user_sleep",
                                        "magic_user_phantasmal_force"]
    assert npc.feature_choices == {} and npc.grant_rolls == {}


@pytest.mark.parametrize("kind", ["tiefling", "dragonborn", "mutoid"])
def test_ose_hired_cc3_race_class_rolls_its_tables(ose, kind):
    """Audit 4a-7.1 and the 4a review's M1: D-4a-1 is game-agnostic, so every
    OSE race-as-class with roll tables fills them at hire: Carcass Crawler 3's
    tiefling, dragonborn (Draconic Bloodline, d10) and mutoid (Mutations, d8)."""
    npc = build_retainer_spec(name="T", class_id=kind, level=1, race_id="human",
                              alignment="neutral", ruleset=RuleSet(), race_method=None,
                              data=ose, rng=random.Random(7))
    groups = {g.id: g for g in ose.classes[kind].feature_choices if g.roll_dice}
    assert groups
    for gid, g in groups.items():
        chosen = npc.feature_choices[gid]
        assert len(chosen) == g.pick and set(chosen) <= {o.id for o in g.options}


@pytest.mark.parametrize("kind", ["tiefling", "dragonborn", "mutoid"])
def test_ose_hired_cc3_race_with_a_class_rolls_its_tables(ose, kind):
    """The same with race and class chosen separately: the race's tables."""
    npc = build_retainer_spec(name="T", class_id="fighter", level=1, race_id=kind,
                              alignment="neutral", ruleset=RuleSet(),
                              race_method="race_and_class", data=ose, rng=random.Random(7))
    groups = {g.id: g for g in ose.races[kind].feature_choices if g.roll_dice}
    assert groups
    for gid, g in groups.items():
        chosen = npc.feature_choices[gid]
        assert len(chosen) == g.pick and set(chosen) <= {o.id for o in g.options}


# --- the retainer twins of the level-up routes -------------------------------

def _employ(client, dw, npc, *, xp_for=None):
    pc = pinned_spec(CharacterSpec(
        name="Wren", abilities=dict(ABILITIES), race_id="human", alignment="neutral",
        classes=[ClassEntry(class_id="fighter", level=3, hp_rolls=[8, 5, 5])],
        ruleset=RuleSet(game="dolmenwood")), dw)
    ret = retainers_engine.hire(npc, pc, dw)
    if xp_for is not None:
        cls = dw.classes[npc.classes[0].class_id]
        ret.spec.classes[0].xp = cls.progression[xp_for].xp_required
    pc.retainers = [ret]
    save_character("pc", pc, client.characters_dir)
    return ret.id


def _ret(client, rid):
    return next(r for r in load_character("pc", client.characters_dir).retainers if r.id == rid)


def test_retainer_twin_rolls_after_a_level_up(client_dw, dw):
    npc = _hire(dw, "enchanter", race="elf", level=2, seed=1)
    rid = _employ(client_dw, dw, npc, xp_for=3)
    base = f"/character/pc/retainer/{rid}"
    assert client_dw.post(f"{base}/levelup", data={"class_id": "enchanter"}).status_code == 303
    before = _ret(client_dw, rid).spec
    assert len(before.feature_choices["glamours"]) == 2

    sheet = client_dw.get("/character/pc", headers=SPA).json()["data"]["sheet"]
    card = next(c for c in sheet["companions"]["retainers"] if c["id"] == rid)
    kinds = {(c["kind"], c["group_id"]) for c in card["sheet"]["level_choices"]}
    assert {("talent", "glamours"), ("grant_roll", "rune_granted")} <= kinds
    assert card["sheet"]["talent_rolls"]["glamours"] == "d20"

    assert client_dw.post(f"{base}/talent/roll", data={"group_id": "glamours"}).status_code == 303
    after = _ret(client_dw, rid).spec
    assert len(after.feature_choices["glamours"]) == 3
    assert not set(after.feature_choices["glamours"]) & set(after.feature_choices["kindred_glamour"])
    assert client_dw.post(f"{base}/talent/roll", data={"group_id": "glamours"}).status_code == 400

    assert client_dw.post(f"{base}/grant-roll", data={"roll_id": "rune_granted"}).status_code == 303
    assert set(_ret(client_dw, rid).spec.grant_rolls["rune_granted"]) == {2, 3}
    assert load_character("pc", client_dw.characters_dir).grant_rolls == {}   # the PC's untouched


def test_retainer_twin_adds_a_combat_talent(client_dw, dw):
    npc = _hire(dw, "fighter", level=2, seed=2)
    rid = _employ(client_dw, dw, npc)
    group = next(g for g in dw.classes["fighter"].feature_choices if g.id == "combat_talents")
    talent = next(o for o in group.options if o.param is None)
    r = client_dw.post(f"/character/pc/retainer/{rid}/talent/add",
                       data={"group_id": "combat_talents", "option_id": talent.id})
    assert r.status_code == 303
    assert _ret(client_dw, rid).spec.feature_choices["combat_talents"] == [talent.id]


def test_retainer_grant_roll_twin_keeps_the_strict_lock(client_dw, dw, monkeypatch):
    from tests.conftest import set_strict
    set_strict(monkeypatch)
    npc = _hire(dw, "enchanter", level=2, seed=6)
    rid = _employ(client_dw, dw, npc, xp_for=3)
    base = f"/character/pc/retainer/{rid}"
    assert client_dw.post(f"{base}/levelup", data={"class_id": "enchanter"}).status_code == 303
    r = client_dw.post(f"{base}/grant-roll", data={"roll_id": "rune_granted", "modifier": "2"})
    assert r.status_code == 400 and "The referee sets the modifier (Strict Mode)." in r.text
    assert set(_ret(client_dw, rid).spec.grant_rolls["rune_granted"]) == {2}
    r = client_dw.post(f"{base}/grant-roll", data={"roll_id": "rune_granted", "modifier": "0"})
    assert r.status_code == 303
    assert set(_ret(client_dw, rid).spec.grant_rolls["rune_granted"]) == {2, 3}


def test_the_retainer_sheet_offers_its_rolls(client_dw, dw):
    """The retainer's record renders the level-up picker posting to its own
    twins, and its carried premade book reaches the spells drawer."""
    npc = _hire(dw, "enchanter", level=2, seed=1)
    rid = _employ(client_dw, dw, npc, xp_for=3)
    client_dw.post(f"/character/pc/retainer/{rid}/levelup", data={"class_id": "enchanter"})
    payload = client_dw.get("/character/pc", headers=SPA).json()["data"]
    card = next(c for c in payload["sheet"]["companions"]["retainers"] if c["id"] == rid)
    assert "talent_options" in card["sheet"] and "grant_roll_results" in card["sheet"]
    mag = _hire(dw, "magician", seed=3)
    rid2 = _employ(client_dw, dw, mag)
    payload = client_dw.get("/character/pc", headers=SPA).json()["data"]
    card = next(c for c in payload["sheet"]["companions"]["retainers"] if c["id"] == rid2)
    assert [s["name"] for s in card["sheet"]["spell_sources"]] == [mag.spell_sources[0].name]
