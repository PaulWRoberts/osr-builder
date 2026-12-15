"""Research projects (3r Task 4): researching a spell a week at a time, the
failure roll on the last week, rewriting a lost spell book (OSE PB p133-134,
DPB p78), and the sheet's research panel."""
import pytest

from aose.data.loader import GameData
from aose.engine import research
from aose.engine.custom_spells import approve, write
from aose.engine.research import (
    ResearchError, abandon, active, cost, dismiss, expected_terms, pay_weeks, spell_options,
    start_rewrite, start_spell, week_gp,
)
from aose.engine.spell_sources import new_spell_source, starting_book_source
from aose.models import (
    CharacterSpec, ClassEntry, CoinStack, ContainerInstance, ItemInstance, RuleSet,
    StorageLocation,
)
from aose.paths import game_dir
from aose.sheet.research_view import failure_text, research_panel
from tests.test_spell_book_rules import fx, fx_ruleset  # noqa: F401  (fixtures)

ABILITIES = {"STR": 10, "INT": 13, "WIS": 13, "DEX": 10, "CON": 10, "CHA": 10}
L1_A, L1_B = "magic_user_charm_person", "magic_user_detect_magic"
L2 = "magic_user_esp"


@pytest.fixture(scope="module")
def ose():
    return GameData.load(game_dir("ose"))


@pytest.fixture(scope="module")
def dw():
    return GameData.load(game_dir("dolmenwood"))


def _coins(stashed_gp=0, carried_gp=0):
    out = []
    if stashed_gp:
        out.append(CoinStack(denom="gp", count=stashed_gp, location=StorageLocation(kind="stashed")))
    if carried_gp:
        out.append(CoinStack(denom="gp", count=carried_gp))
    return out


def caster(class_id="magic_user", level=3, *, stashed_gp=0, carried_gp=0, advanced=False,
           race_id="human", ruleset=None, race_method=None, **entry):
    return CharacterSpec(
        name="Caster", abilities=ABILITIES, race_id=race_id, alignment="neutral",
        race_method=race_method,
        classes=[ClassEntry(class_id=class_id, level=level, hp_rolls=[3] * level, **entry)],
        ruleset=ruleset or RuleSet(advanced_spell_books=advanced),
        coins=_coins(stashed_gp, carried_gp))


def gp_at(spec, kind):
    return sum(c.count for c in spec.coins if c.denom == "gp" and c.location.kind == kind)


def _roll(monkeypatch, value):
    def fake(dice, rng=None):
        assert dice in ("1d100", "1d6")
        return value
    monkeypatch.setattr("aose.engine.research.roll", fake)


def _finish(spec, data, project, **kw):
    return pay_weeks(spec, data, project.id, project.weeks - project.weeks_done, **kw)


# ── Cost and payment ─────────────────────────────────────────────────────

def test_research_cost_and_first_week(ose):
    spec = caster(level=3, stashed_gp=3000)          # a level-2 spell is castable at level 3
    p = start_spell(spec, ose, "magic_user", L2, in_campaign=False)
    assert (p.weeks, p.gp, p.die, p.fail_at_or_below) == (4, 2000, 100, 15)
    assert pay_weeks(spec, ose, p.id).paid_gp == 500 and gp_at(spec, "stashed") == 2500
    assert spec.research[0].weeks_done == 1 and spec.research[0].gp_paid == 500
    assert expected_terms(spec.research[0], spec, ose) == (4, 2000, 100, 15)


def test_weekly_payments_sum_to_the_total():
    assert [week_gp(1000, 3, n) for n in (1, 2, 3)] == [333, 333, 334]
    assert cost([1, 2], 2, 1000) == (6, 3000)


def test_stash_first_then_carried_then_a_carried_purse(ose):
    pouch = ContainerInstance(instance_id="pouch1", catalog_id="belt_pouch")
    spec = caster(level=3, stashed_gp=200, carried_gp=200)
    spec.containers.append(pouch)
    spec.coins.append(CoinStack(denom="gp", count=200,
                                location=StorageLocation(kind="container", id="pouch1")))
    p = start_spell(spec, ose, "magic_user", L2, in_campaign=False)
    assert pay_weeks(spec, ose, p.id).paid_gp == 500
    assert (gp_at(spec, "stashed"), gp_at(spec, "carried"), gp_at(spec, "container")) == (0, 0, 100)


def test_a_repeated_payment_is_refused(ose):
    spec = caster(level=3, stashed_gp=3000)
    p = start_spell(spec, ose, "magic_user", L2, in_campaign=False)
    pay_weeks(spec, ose, p.id, expected_done=0)
    with pytest.raises(ResearchError, match="already paid"):
        pay_weeks(spec, ose, p.id, expected_done=0)          # the same form, posted twice
    assert spec.research[0].weeks_done == 1 and gp_at(spec, "stashed") == 2500
    with pytest.raises(ResearchError, match="1 to 3"):
        pay_weeks(spec, ose, p.id, 4)


def test_success_learns_the_spell_and_failure_loses_the_gold(ose, monkeypatch):
    lucky, unlucky = caster(level=3, stashed_gp=3000), caster(level=3, stashed_gp=3000)
    for spec, value, outcome in ((lucky, 16, "succeeded"), (unlucky, 15, "failed")):
        p = start_spell(spec, ose, "magic_user", L2, in_campaign=False)
        pay_weeks(spec, ose, p.id, 3)
        _roll(monkeypatch, value)
        result = pay_weeks(spec, ose, p.id)
        done = spec.research[0]
        assert (done.outcome, done.roll, done.gp_paid) == (outcome, value, 2000)
        assert result.finished and result.succeeded is (outcome == "succeeded")
        assert gp_at(spec, "stashed") == 1000
    assert lucky.classes[0].spellbook == [L2]
    assert unlucky.classes[0].spellbook == []
    assert active(lucky) is None


def test_dolmenwood_failure_is_one_in_six(fx, monkeypatch):
    for value, outcome in ((1, "failed"), (2, "succeeded")):
        spec = caster("fx_scribe", 1, stashed_gp=1000, race_id="fx_kin", ruleset=fx_ruleset(),
                      spellbook=["fx_spark"])
        spec.spell_sources.append(new_spell_source("spellbook", "arcane", ["fx_spark"], fx,
                                                    language="fx_common"))
        p = start_spell(spec, fx, "fx_scribe", "fx_hush", in_campaign=False)
        assert (p.weeks, p.gp, p.die, p.fail_at_or_below) == (2, 1000, 6, 1)
        _roll(monkeypatch, value)
        _finish(spec, fx, p, book=spec.spell_sources[0].instance_id)
        assert spec.research[0].outcome == outcome


def test_dolmenwood_magician_researches_any_listed_rank_1_spell(dw):
    cls = dw.classes["magician"]
    book = starting_book_source(cls, 0, dw)
    known = [e.spell_id for e in book.entries]
    spec = caster("magician", 1, race_id="human", stashed_gp=5000,
                  ruleset=RuleSet(game="dolmenwood", **dw.game.pinned_rules),
                  race_method="race_and_class", spellbook=known)
    spec.spell_sources.append(book)
    rank1 = [s for s in spell_options(spec, dw, "magician")]
    assert rank1 and all(s.level == 1 for s in rank1) and not set(known) & {s.id for s in rank1}
    p = start_spell(spec, dw, "magician", rank1[0].id, in_campaign=False)   # a 4th Rank 1 spell
    assert (p.weeks, p.gp, p.die, p.fail_at_or_below) == (2, 1000, 6, 1)
    rank2 = next(s.id for s in dw.spells.values()
                 if set(s.spell_lists) & set(cls.spell_lists) and s.level == 2)
    abandon(spec, p.id)
    with pytest.raises(ResearchError, match="not castable"):
        start_spell(spec, dw, "magician", rank2, in_campaign=False)


def test_custom_spell_uses_the_referees_failure(ose, monkeypatch):
    spec = caster(level=3, stashed_gp=3000)
    cs = write(spec, ose, "magic_user", name="Ember Ward", level=2, description="Warm air.",
               in_campaign=False)
    approve(spec, ose, cs.id, by="Ref", fail_at_or_below=30)
    p = start_spell(spec, ose, "magic_user", cs.id, in_campaign=False)
    assert (p.die, p.fail_at_or_below) == (100, 30)
    _roll(monkeypatch, 30)
    _finish(spec, ose, p)
    assert spec.research[0].outcome == "failed" and spec.classes[0].spellbook == []


def test_a_custom_spell_is_learned_and_known(ose, monkeypatch):
    spec = caster(level=3, stashed_gp=3000)
    cs = write(spec, ose, "magic_user", name="Ember Ward", level=1, description="Warm air.",
               in_campaign=False)
    p = start_spell(spec, ose, "magic_user", cs.id, in_campaign=False)
    assert (p.weeks, p.gp) == (2, 1000)
    _roll(monkeypatch, 99)
    _finish(spec, ose, p)
    assert spec.classes[0].spellbook == [cs.id]


def test_a_proposed_custom_spell_needs_the_referee_in_a_campaign(ose):
    spec = caster(level=3, stashed_gp=3000)
    cs = write(spec, ose, "magic_user", name="Ember Ward", level=1, description="d",
               in_campaign=True)
    with pytest.raises(ResearchError, match="referee's approval"):
        start_spell(spec, ose, "magic_user", cs.id, in_campaign=True)


def test_a_proposed_spell_outside_a_campaign_researches_to_success(ose, monkeypatch):
    """I4: one predicate at the start and on the final week. A spell left
    proposed (its campaign archived) may be researched outside a campaign,
    and its final week learns it rather than stranding the gold."""
    spec = caster(level=3, stashed_gp=3000)
    cs = write(spec, ose, "magic_user", name="Orphan", level=1, description="d",
               in_campaign=True)
    assert cs.status == "proposed"
    p = start_spell(spec, ose, "magic_user", cs.id, in_campaign=False)
    _roll(monkeypatch, 99)
    _finish(spec, ose, p)
    assert spec.research[0].outcome == "succeeded" and spec.classes[0].spellbook == [cs.id]


def test_a_withdrawn_approval_refuses_the_final_week(ose):
    spec = caster(level=3, stashed_gp=3000)
    cs = write(spec, ose, "magic_user", name="Orphan", level=1, description="d",
               in_campaign=True)
    approve(spec, ose, cs.id, by="Ref")
    p = start_spell(spec, ose, "magic_user", cs.id, in_campaign=True)
    pay_weeks(spec, ose, p.id, in_campaign=True)
    spec.custom_spells[0].status = "proposed"                  # the approval withdrawn
    with pytest.raises(ResearchError, match="isn't approved by the referee"):
        pay_weeks(spec, ose, p.id, in_campaign=True)


def test_only_castable_levels_may_be_researched(ose):
    spec = caster(level=1, stashed_gp=3000)
    with pytest.raises(ResearchError, match="not castable"):
        start_spell(spec, ose, "magic_user", L2, in_campaign=False)
    assert spec.research == []


def test_standard_cap_applies_to_research(ose):
    spec = caster(level=1, stashed_gp=3000, spellbook=[L1_A])
    with pytest.raises(ResearchError, match="Standard spell-book rules"):
        start_spell(spec, ose, "magic_user", L1_B, in_campaign=False)
    advanced = caster(level=1, stashed_gp=3000, advanced=True, spellbook=[L1_A])
    assert start_spell(advanced, ose, "magic_user", L1_B, in_campaign=False).weeks == 2


def test_cleric_research_offers_only_its_own_spells(ose):
    spec = caster("cleric", 3, stashed_gp=3000)
    assert spell_options(spec, ose, "cleric") == []
    cs = write(spec, ose, "cleric", name="Quiet Vigil", level=1, description="d",
               in_campaign=False)
    assert start_spell(spec, ose, "cleric", cs.id, in_campaign=False).gp == 1000


def test_one_project_at_a_time(ose):
    spec = caster(level=3, stashed_gp=9000)
    start_spell(spec, ose, "magic_user", L2, in_campaign=False)
    with pytest.raises(ResearchError, match="already under way"):
        start_spell(spec, ose, "magic_user", L1_A, in_campaign=False)


def test_final_week_refused_when_the_spell_can_no_longer_be_added(ose, monkeypatch):
    spec = caster(level=3, stashed_gp=3000)
    p = start_spell(spec, ose, "magic_user", L2, in_campaign=False)
    pay_weeks(spec, ose, p.id, 3)
    spec.classes[0].spellbook.append(L2)                       # learned another way
    _roll(monkeypatch, 99)
    with pytest.raises(ResearchError, match="already known"):
        pay_weeks(spec, ose, p.id)
    assert gp_at(spec, "stashed") == 1500 and spec.research[0].weeks_done == 3
    abandon(spec, p.id)
    assert spec.research == []


def test_not_enough_coin_changes_nothing(ose):
    spec = caster(level=3, stashed_gp=300, carried_gp=100)
    p = start_spell(spec, ose, "magic_user", L2, in_campaign=False)
    with pytest.raises(ResearchError, match="500gp"):
        pay_weeks(spec, ose, p.id)
    assert (gp_at(spec, "stashed"), gp_at(spec, "carried")) == (300, 100)
    assert spec.research[0].weeks_done == 0


def test_abandon_and_dismiss(ose, monkeypatch):
    spec = caster(level=3, stashed_gp=3000)
    p = start_spell(spec, ose, "magic_user", L1_A, in_campaign=False)
    with pytest.raises(ResearchError, match="still under way"):
        dismiss(spec, p.id)
    _roll(monkeypatch, 50)
    _finish(spec, ose, p)
    with pytest.raises(ResearchError, match="finished"):
        abandon(spec, p.id)
    dismiss(spec, p.id)
    assert spec.research == [] and spec.classes[0].spellbook == [L1_A]
    with pytest.raises(ResearchError, match="No such"):
        dismiss(spec, p.id)


# ── Rewriting a lost book ────────────────────────────────────────────────

def test_rewrite_cost_matches_the_book(ose):
    spec = caster(level=3, stashed_gp=3000, spellbook=[L1_A, L2])
    p = start_rewrite(spec, ose, "magic_user", [L1_A, L2], book_name="Recovered",
                      language="Common")
    assert (p.weeks, p.gp, p.die) == (3, 3000, None)          # PB p133: one 1st and one 2nd level spell
    assert expected_terms(p, spec, ose) == (3, 3000, None, None)
    pay_weeks(spec, ose, p.id, 3)
    book = spec.spell_sources[0]
    assert (book.name, [e.spell_id for e in book.entries]) == ("Recovered", [L1_A, L2])
    assert book.location.kind == "carried" and spec.research[0].outcome == "succeeded"
    with pytest.raises(ResearchError, match="knows"):
        start_rewrite(spec, ose, "magic_user", [L1_B], book_name="", language="Common")


def test_a_caster_rewrites_their_own_invented_spells(fx):
    """A80 (DPB p78, PB p133): a caster rewrites the spells they have learned
    into a blank book, their own inventions included."""
    spec = _fx_scribe([ItemInstance(instance_id="blank1", catalog_id="fx_blank_book")],
                      stashed_gp=5000)
    cs = write(spec, fx, "fx_scribe", name="Moth Call", level=1, description="d",
               in_campaign=False)
    spec.classes[0].spellbook.append(cs.id)
    (rewrite,) = research_panel(spec, fx, in_campaign=False).rewrites
    assert cs.id in [s.id for s in rewrite.spells]
    p = start_rewrite(spec, fx, "fx_scribe", ["fx_spark", cs.id], book_name="Recovered",
                      language="fx_common")
    _finish(spec, fx, p)
    assert [e.spell_id for e in spec.spell_sources[0].entries] == ["fx_spark", cs.id]


def _fx_scribe(fx_items=(), **kw):
    spec = caster("fx_scribe", 3, race_id="fx_kin", ruleset=fx_ruleset(),
                  spellbook=["fx_spark", "fx_ward", "fx_glimmer", "fx_hush"], **kw)
    spec.items.extend(fx_items)
    return spec


def test_dolmenwood_rewrite_needs_a_blank_book_and_holds_three(fx):
    spec = _fx_scribe(stashed_gp=5000)
    with pytest.raises(ResearchError, match="at most 3"):
        start_rewrite(spec, fx, "fx_scribe", ["fx_spark", "fx_ward", "fx_glimmer", "fx_hush"],
                      book_name="Recovered", language="fx_common")
    with pytest.raises(ResearchError, match="blank spell book"):
        start_rewrite(spec, fx, "fx_scribe", ["fx_spark"], book_name="R", language="fx_common")
    spec.items.append(ItemInstance(instance_id="blank1", catalog_id="fx_blank_book"))
    with pytest.raises(ResearchError, match="language"):
        start_rewrite(spec, fx, "fx_scribe", ["fx_spark"], book_name="R", language="elvish")
    p = start_rewrite(spec, fx, "fx_scribe", ["fx_spark", "fx_ward", "fx_glimmer"],
                      book_name="Recovered", language="fx_common")
    _finish(spec, fx, p)
    assert not any(i.catalog_id == "fx_blank_book" for i in spec.items)
    book = spec.spell_sources[0]
    assert (book.name, book.language, book.location.kind) == ("Recovered", "fx_common", "carried")
    assert [e.spell_id for e in book.entries] == ["fx_spark", "fx_ward", "fx_glimmer"]
    assert gp_at(spec, "stashed") == 2000


def test_rewrite_has_no_failure_roll(fx, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("rewriting rolls no die")
    monkeypatch.setattr("aose.engine.research.roll", boom)
    spec = _fx_scribe([ItemInstance(instance_id="blank1", catalog_id="fx_blank_book")],
                      stashed_gp=1000)
    p = start_rewrite(spec, fx, "fx_scribe", ["fx_spark"], book_name="R", language="fx_common")
    assert pay_weeks(spec, fx, p.id).succeeded is True


def test_rewrite_final_week_needs_the_blank_book_still(fx):
    spec = _fx_scribe([ItemInstance(instance_id="blank1", catalog_id="fx_blank_book")],
                      stashed_gp=2000)
    p = start_rewrite(spec, fx, "fx_scribe", ["fx_spark", "fx_ward"], book_name="R",
                      language="fx_common")
    pay_weeks(spec, fx, p.id)
    spec.items = []                                            # the blank book is lost
    with pytest.raises(ResearchError, match="blank spell book"):
        pay_weeks(spec, fx, p.id)
    assert gp_at(spec, "stashed") == 1000 and spec.research[0].weeks_done == 1


# ── A74: a researched spell is written into a book ───────────────────────

def test_dolmenwood_research_writes_into_a_book_with_room(fx, monkeypatch):
    spec = caster("fx_scribe", 1, stashed_gp=1000, race_id="fx_kin", ruleset=fx_ruleset())
    full = new_spell_source("spellbook", "arcane", ["fx_spark", "fx_ward", "fx_glimmer"], fx)
    spec.spell_sources.append(full)
    p = start_spell(spec, fx, "fx_scribe", "fx_hush", in_campaign=False)
    pay_weeks(spec, fx, p.id)
    _roll(monkeypatch, 6)
    for book in ("", full.instance_id, "new"):                 # none, full, no blank book
        with pytest.raises(ResearchError):
            pay_weeks(spec, fx, p.id, book=book, language="fx_common")
    assert gp_at(spec, "stashed") == 500                       # nothing more moved
    spec.items.append(ItemInstance(instance_id="blank1", catalog_id="fx_blank_book"))
    pay_weeks(spec, fx, p.id, book="new", book_name="Hush Folio", language="fx_common")
    new = spec.spell_sources[1]
    assert (new.name, [e.spell_id for e in new.entries]) == ("Hush Folio", ["fx_hush"])
    assert spec.classes[0].spellbook == ["fx_hush"] and spec.items == []
    assert (spec.research[0].book_name, spec.research[0].language) == ("Hush Folio", "fx_common")


def test_a_researched_custom_spell_goes_into_a_new_book(fx, monkeypatch):
    spec = caster("fx_scribe", 1, stashed_gp=1000, race_id="fx_kin", ruleset=fx_ruleset())
    spec.items.append(ItemInstance(instance_id="blank1", catalog_id="fx_blank_book"))
    cs = write(spec, fx, "fx_scribe", name="Moth Call", level=1, description="d",
               in_campaign=False)
    p = start_spell(spec, fx, "fx_scribe", cs.id, in_campaign=False)
    _roll(monkeypatch, 4)
    _finish(spec, fx, p, book="new", book_name="Moths", language="fx_common")
    assert [e.spell_id for e in spec.spell_sources[0].entries] == [cs.id]


# ── The panel ────────────────────────────────────────────────────────────

def test_fighter_has_no_research_panel(ose):
    assert research_panel(caster("fighter", 3), ose, in_campaign=False) is None


def test_panel_lists_options_with_costs(ose, monkeypatch):
    spec = caster(level=3, stashed_gp=3000, spellbook=[L1_A])
    panel = research_panel(spec, ose, in_campaign=False)
    assert panel.failure_text == "15%" and panel.can_start and panel.project is None
    mu = panel.classes[0]
    assert (mu.class_id, mu.levels, mu.max_level) == ("magic_user", [1, 2], 6)
    esp = next(o for o in mu.spells if o.id == L2)
    assert (esp.weeks, esp.gp) == (4, 2000)
    assert L1_A not in {o.id for o in mu.spells}
    (rewrite,) = panel.rewrites
    assert [o.id for o in rewrite.spells] == [L1_A] and rewrite.gp_per_level == 1000
    p = start_spell(spec, ose, "magic_user", L2, in_campaign=False)
    pay_weeks(spec, ose, p.id)
    view = research_panel(spec, ose, in_campaign=False).project
    assert (view.title, view.weeks_done, view.gp_paid, view.next_week_gp) == ("ESP", 1, 500, 500)
    assert view.failure_text == "15%"


def test_an_own_spell_above_the_castable_level_is_not_offered(ose):
    """M4: a level-3 own spell at magic-user Level 3 (castable to level 2)
    offers no Research, says why, and the refusal names the spell."""
    spec = caster(level=3, stashed_gp=9000)
    cs = write(spec, ose, "magic_user", name="Ember Ward", level=3, description="d",
               in_campaign=False)
    (view,) = research_panel(spec, ose, in_campaign=False).custom_spells
    assert (view.ready, view.status_text) == (False, "Castable from a higher level")
    with pytest.raises(ResearchError, match=r"^Ember Ward \(level 3\) is not castable yet$"):
        start_spell(spec, ose, "magic_user", cs.id, in_campaign=False)


def test_custom_spell_status_texts(ose):
    spec = caster(level=3)
    cs = write(spec, ose, "magic_user", name="Ember Ward", level=1, description="d",
               in_campaign=True)
    status = lambda in_campaign: research_panel(  # noqa: E731
        spec, ose, in_campaign=in_campaign).custom_spells[0]
    assert status(True).status_text == "Awaiting the referee" and not status(True).ready
    assert status(False).status_text == "Your own spell"
    approve(spec, ose, cs.id, by="Bob", fail_at_or_below=20)
    view = status(True)
    assert (view.status_text, view.ready, view.failure_text, view.weeks, view.gp) == (
        "Approved by Bob", True, "20%", 2, 1000)


def test_failure_text():
    assert (failure_text(100, 15), failure_text(6, 1), failure_text(None, None)) == (
        "15%", "1-in-6", "")


def test_the_book_picker_offers_only_books_that_take_the_spell(fx):
    """M6: a book already holding the spell, or in a tongue the character
    can't read (the study language gate), is not offered for it."""
    from aose.engine.spell_sources import books_with_room
    spec = caster("fx_scribe", 1, stashed_gp=1000, race_id="fx_kin", ruleset=fx_ruleset())
    holds = new_spell_source("spellbook", "arcane", ["fx_hush"], fx, name="Holds it",
                             language="fx_common")
    foreign = new_spell_source("spellbook", "arcane", ["fx_spark"], fx, name="Foreign",
                               language="elvish")
    room = new_spell_source("spellbook", "arcane", ["fx_spark"], fx, name="Room",
                            language="fx_common")
    spec.spell_sources.extend([holds, foreign, room])
    assert [s.name for s in books_with_room(spec, fx, spell_id="fx_hush")] == ["Room"]
    assert [s.name for s in books_with_room(spec, fx)] == ["Holds it", "Room"]
    p = start_spell(spec, fx, "fx_scribe", "fx_hush", in_campaign=False)
    pay_weeks(spec, fx, p.id)
    view = research_panel(spec, fx, in_campaign=False).project
    assert [t.name for t in view.book_targets] == ["Room"]
    from aose.engine.spell_sources import SpellSourceError, book_target
    with pytest.raises(SpellSourceError, match="can't read"):
        book_target(spec, fx, foreign.instance_id, "fx_hush")


def test_each_arcane_class_rewrites_its_own_spells(ose):
    """M11: a character with two arcane classes gets a rewrite form per class."""
    spec = caster(level=3, stashed_gp=3000, spellbook=[L1_A])
    spec.classes.append(ClassEntry(class_id="illusionist", level=3, hp_rolls=[3, 3, 3],
                                   spellbook=["illusionist_light"]))
    views = research_panel(spec, ose, in_campaign=False).rewrites
    assert [(v.class_id, [s.id for s in v.spells]) for v in views] == [
        ("magic_user", [L1_A]), ("illusionist", ["illusionist_light"])]
