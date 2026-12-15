"""Dolmenwood retainers in a real browser (two games, Phase 4a Task 8; DPB
p134-135, p72).

- Townsfolk hired on a Mean wage (2sp a day, no share): three days' pay is
  6sp out of the employer's purse into the townsfolk's, on a phone (375px).
- A random adventurer rolled on the book's hiring tables (kindred d12, class
  by kindred d20) and hired on a Decent offer (no fee, a two-thirds share):
  treasure of 1,400gp split with 4 player characters gives it 200gp.
- A hired magician carries one of the six premade books, and a hired elf
  enchanter has its glamours and lesser rune rolled.

The server's dice are fixed by seeding every unseeded ``random.Random`` while
the test runs. Needs Playwright's Chromium; skips when it is missing.
"""
from __future__ import annotations

import random
import re

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from aose.characters import load_character, save_character  # noqa: E402
from aose.engine import retainers as retainers_engine  # noqa: E402
from aose.models import CharacterSpec, ClassEntry, CoinStack, RuleSet  # noqa: E402
from tests.test_browser_retainer_magic import games, live_dw  # noqa: E402,F401

SEED = 11


@pytest.fixture
def seeded(monkeypatch):
    """Every ``random.Random()`` made without a seed starts from SEED (the
    hire route rolls with a fresh one)."""
    real = random.Random

    class Seeded(real):
        def __init__(self, x=None):
            super().__init__(SEED if x is None else x)

    monkeypatch.setattr(random, "Random", Seeded)
    return real


def _employer(client, dw, *, gp=10, cha=13):
    spec = CharacterSpec(
        name="Wenna", abilities={**{a: 13 for a in ("STR", "INT", "WIS", "DEX", "CON")}, "CHA": cha},
        race_id="human", race_method="race_and_class", alignment="neutral",
        ruleset=RuleSet(game="dolmenwood"), coins=[CoinStack(denom="gp", count=gp)],
        classes=[ClassEntry(class_id="fighter", level=3,
                            xp=dw.classes["fighter"].progression[3].xp_required, hp_rolls=[8, 2, 2])])
    save_character("wenna", spec, client.characters_dir)
    return spec


def _page(browser, *, phone=False):
    if phone:
        context = browser.new_context(viewport={"width": 375, "height": 812}, has_touch=True,
                                      is_mobile=True, reduced_motion="reduce")
    else:
        context = browser.new_context(reduced_motion="reduce")
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    return page, errors


def _open_hire(page, url):
    page.goto(f"{url}/character/wenna")
    page.get_by_role("tab", name="Possessions").click()
    page.get_by_role("button", name="Hire retainer").click()
    return page.locator("#modal-hire")


def _hire(page, form, *, name=None, class_id, offer=None, race_id=None):
    if name is not None:
        form.get_by_label("Retainer name").fill(name)
    if race_id is not None:   # the race filters the classes (townsfolk are human)
        form.get_by_label("Race").select_option(race_id)
    form.get_by_label("Class").select_option(class_id)
    if offer is not None:
        form.get_by_label("Offer").select_option(offer)
    form.get_by_role("button", name="Hire", exact=True).click()


def _full_sheet(page, name):
    page.get_by_role("dialog", name=f"{name} \u2014 retainer").get_by_role(
        "button", name=re.compile("Full sheet")).click()


def _open_pay(page):
    """Open Pay company and let the overlay's own focus land (it focuses its
    first field just after opening), so no fill is typed into the wrong box."""
    page.get_by_role("button", name="Pay company").click()
    page.wait_for_function(
        "() => document.activeElement?.closest('#modal-company-pay') != null")


def _coins(spec, denom):
    return sum(c.count for c in spec.coins if c.denom == denom and c.location.kind == "carried")


def _cp(spec):
    return sum(c.count * {"cp": 1, "sp": 10, "ep": 50, "gp": 100, "pp": 500}[c.denom]
               for c in spec.coins)


def test_hire_townsfolk_on_a_mean_wage_on_a_phone(live_dw, browser, games, seeded):
    client, url = live_dw
    _employer(client, games.get("dolmenwood"), gp=10)
    page, errors = _page(browser, phone=True)
    form = _open_hire(page, url)
    form.get_by_label("Race").select_option("human")
    form.get_by_label("Class").select_option("townsfolk")
    expect(form.get_by_label("Offer").locator("option[value=mean]")).to_have_text("Mean (0.2gp a day)")
    _hire(page, form, name="Hob", class_id="townsfolk", offer="mean")
    row = page.locator("li[data-kind=retainer]", has_text="Hob")
    expect(row).to_contain_text("0.2gp a day · no share")

    spec = load_character("wenna", client.characters_dir)
    (hob,) = spec.retainers
    assert (hob.wage_cp, hob.share) == (20, "none")          # DPB p135: Mean, 2sp a day
    assert hob.spec.items == [] and hob.spec.coins == []     # DPB p134: no starting equipment

    _open_pay(page)
    daily = page.locator("#modal-company-pay [data-pay=daily]")
    daily.get_by_label("Days to pay").fill("3")
    expect(daily).to_contain_text("0.6gp in all")
    daily.get_by_role("button", name="Pay 3 days").click()
    page.wait_for_function("() => !document.querySelector('#modal-company-pay.on')")

    spec = load_character("wenna", client.characters_dir)
    (hob,) = spec.retainers
    assert _cp(spec) == 1000 - 60                            # 10gp less 6sp
    assert (_coins(hob.spec, "sp"), _coins(hob.spec, "cp"), _coins(hob.spec, "gp")) == (6, 0, 0)
    assert (hob.days_paid, hob.wages_paid_cp) == (3, 60)

    page.locator("li[data-kind=retainer]", has_text="Hob").click()
    page.get_by_role("button", name="Full sheet").click()
    expect(page.locator(".ret-paid")).to_contain_text("Paid so far: 0.6gp in fees over 3 days")
    expect(page.locator("[data-no-xp]")).to_be_visible()     # townsfolk earn no XP (DPB p135)
    assert not errors, errors


def test_hire_a_random_adventurer_on_a_decent_share(live_dw, browser, games, seeded):
    client, url = live_dw
    dw = games.get("dolmenwood")
    employer = _employer(client, dw, gp=10)
    # The same seeded dice the route rolls: kindred on the d12, class on the d20.
    class_id, race_id = retainers_engine.random_class_and_race(
        class_id="random", race_id="random",
        candidates=retainers_engine.retainer_class_ids(employer, dw),
        ruleset=employer.ruleset, race_method=employer.race_method, data=dw,
        rng=seeded(SEED))
    page, errors = _page(browser)
    form = _open_hire(page, url)
    form.get_by_label("Race").select_option("random")
    form.get_by_label("Alignment").select_option("random")
    _hire(page, form, class_id="random", offer="decent")
    descriptor = f"{dw.races[race_id].name} {dw.classes[class_id].name} 1"
    expect(page.locator("li[data-kind=retainer]")).to_contain_text(
        f"{descriptor} · no fee · two-thirds share")

    spec = load_character("wenna", client.characters_dir)
    (ret,) = spec.retainers
    assert (ret.spec.race_id, ret.spec.classes[0].class_id) == (race_id, class_id)
    assert (ret.wage_cp, ret.share) == (0, "two_thirds")      # DPB p135: Decent, ⅔ share
    gp_before = _coins(ret.spec, "gp")

    _open_pay(page)
    share = page.locator("#modal-company-pay [data-pay=share]")
    share.get_by_label("Treasure recovered (gp)").fill("1400")
    share.get_by_label("Player characters").fill("4")
    # 1,400gp ÷ (4 + ⅔) = 300gp a share; the retainer's two-thirds is 200gp.
    expect(share.locator("[data-share-split]")).to_contain_text("300gp a share")
    expect(share.locator("[data-share-split]")).to_contain_text("The retainers take 200gp")
    share.get_by_role("button", name="Pay shares").click()
    page.wait_for_function("() => !document.querySelector('#modal-company-pay.on')")

    spec = load_character("wenna", client.characters_dir)
    (ret,) = spec.retainers
    assert _coins(spec, "gp") == 10                           # out of the treasure
    assert _coins(ret.spec, "gp") == gp_before + 200 and ret.shares_paid_cp == 20_000
    assert not errors, errors


def test_hired_magician_shows_its_premade_book_and_an_elf_its_rolled_magic(live_dw, browser, games, seeded):
    client, url = live_dw
    dw = games.get("dolmenwood")
    _employer(client, dw, gp=10)
    page, errors = _page(browser)
    form = _open_hire(page, url)
    _hire(page, form, name="Ambrose", class_id="magician", race_id="human")
    expect(page.locator("li[data-kind=retainer]", has_text="Ambrose")).to_contain_text(
        "Human Magician 1 · no fee · half share")              # the default offer: Standard
    page.get_by_role("button", name="Hire retainer").click()
    _hire(page, page.locator("#modal-hire"), name="Ysolde", class_id="enchanter", race_id="elf")
    expect(page.locator("li[data-kind=retainer]", has_text="Ysolde")).to_be_visible()

    spec = load_character("wenna", client.characters_dir)
    ambrose, ysolde = spec.retainers
    (book,) = ambrose.spec.spell_sources
    premade = {b.name: b.spell_ids for b in dw.classes["magician"].starting_spell_books.books}
    assert book.name in premade                                # DPB p72: one of six books
    assert [e.spell_id for e in book.entries] == premade[book.name]
    assert ambrose.spec.classes[0].spellbook == premade[book.name]
    # Rolled at hire (D-4a-1), one roll each on its table: the elf's kindred
    # glamour (DPB p35), the enchanter's glamour and its Level 1 lesser rune
    # (p92-93). The rune, a daily power, shows in her Grimoire.
    choices = ysolde.spec.feature_choices
    assert [len(choices[g]) for g in ("kindred_glamour", "glamours", "lesser_runes")] == [1, 1, 1]
    group = next(g for g in dw.classes["enchanter"].feature_choices if g.id == "lesser_runes")
    rune_name = next(o.name for o in group.options if o.id == choices["lesser_runes"][0])

    page.locator("li[data-kind=retainer]", has_text="Ambrose").click()
    _full_sheet(page, "Ambrose")
    page.get_by_role("tab", name="Their Grimoire").click()
    grimoire = page.get_by_role("tabpanel", name=re.compile("Their Grimoire"))
    expect(grimoire).to_contain_text(book.name)
    for spell_id in premade[book.name]:
        expect(grimoire).to_contain_text(dw.spells[spell_id].name)

    page.goto(f"{url}/character/wenna")
    page.get_by_role("tab", name="Possessions").click()
    page.locator("li[data-kind=retainer]", has_text="Ysolde").click()
    _full_sheet(page, "Ysolde")
    page.get_by_role("tab", name="Their Grimoire").click()
    expect(page.get_by_role("tabpanel", name=re.compile("Their Grimoire"))).to_contain_text(rune_name)
    assert not errors, errors
