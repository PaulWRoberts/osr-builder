"""Dolmenwood's fairy magic and kindred-classes in a real browser (plan 3b Task 12).

- An elf rolls its kindred glamour at Class Setup (d20, DPB p37 and p93), then
  takes a different one by hand (A67: a roll and a hand pick), on a 375px phone.
- A Level 1 enchanter with 1,750 XP reaches Level 2 (DPB p63) and makes the
  Rune Granted roll (2d6 plus the referee's modifier, p92): a total of 6 grants
  a lesser rune, rolled on the d6 table; its uses show on the sheet.
- A breggle kindred-class reaches Level 4 (8,000 XP, p181) and gains its Gaze,
  once a day; the ability card names the period.
- A mossling fighter reaches Level 2 and picks a Symbiotic Flesh trait by hand
  (p49: one at each Level), on a 375px phone.

The dice the server rolls are fixed by patching the engine's roll, as the
research tests do. Needs Playwright's Chromium (``python -m playwright install
chromium``); skips when it is missing. Chromium only: desktop and a 375px phone.
"""
from __future__ import annotations

import random
import re

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from aose.characters import load_character  # noqa: E402
from aose.characters.drafts import load_draft, save_draft  # noqa: E402
from aose.characters.storage import save_character  # noqa: E402
from aose.data.games import Games, pinned_spec  # noqa: E402
from aose.engine import feature_choices as fc  # noqa: E402
from aose.models import CharacterSpec, ClassEntry, RuleSet  # noqa: E402
from aose.paths import DATA_ROOT  # noqa: E402
from tests.test_browser_dolmenwood import ABILITIES, live_server  # noqa: E402,F401

OVERFLOW = "document.documentElement.scrollWidth - document.documentElement.clientWidth"


@pytest.fixture(scope="module")
def dw():
    return Games.load(DATA_ROOT).get("dolmenwood")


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


def _save(tmp_path, char_id, dw, race_id, class_id, level, xp, *, method="race_and_class", **kw):
    spec = pinned_spec(CharacterSpec(
        name=char_id.title(), abilities={a: 13 for a in ABILITIES}, race_id=race_id,
        race_method=method, alignment="neutral", ruleset=RuleSet(game="dolmenwood"),
        classes=[ClassEntry(class_id=class_id, level=level, xp=xp, hp_rolls=[4] * level)], **kw), dw)
    save_character(char_id, spec, tmp_path / "characters")


def _level_up(page, to, class_name):
    record = page.get_by_role("tabpanel", name="I The Record")
    record.get_by_role("button", name=f"Level up → {to}").click()
    dialog = page.get_by_role("dialog", name=f"Level Up: {class_name}")
    dialog.get_by_role("button", name="Roll HP").click()
    dialog.get_by_role("button", name="Confirm Level Up").click()
    expect(dialog).not_to_have_class(re.compile(r"\bon\b"))   # closed (overlays stay in the DOM)
    return record


def test_an_elf_rolls_then_picks_its_glamour_on_a_phone(live_server, browser, tmp_path, dw, monkeypatch):
    import httpx

    real = fc.roll_choice
    monkeypatch.setattr("aose.web.wizard.roll_choice",
                        lambda group, rng=None, **kw: real(group, random.Random(3), **kw))
    group = next(g for g in dw.races["elf"].feature_choices if g.id == "kindred_glamour")
    (rolled,) = real(group, random.Random(3))
    names = {o.id: o.name for o in group.options}
    chosen = "moon_sight_glamour" if rolled != "moon_sight_glamour" else "awe"

    drafts = tmp_path / "drafts"
    with httpx.Client(base_url=live_server, follow_redirects=False) as http:
        draft_id = http.get("/wizard/new?game=dolmenwood").headers["location"].strip("/").split("/")[1]
        draft = load_draft(draft_id, drafts)
        draft["abilities"] = dict(zip(ABILITIES, (13, 12, 11, 14, 12, 13)))
        save_draft(draft_id, draft, drafts)
        for step, form in (("abilities", {}), ("method", {"race_method": "race_and_class"}),
                           ("race", {"race_id": "elf"}), ("class", {"class_id": "thief"}),
                           ("adjust", {}), ("hp/roll", None)):
            assert http.post(f"/wizard/{draft_id}/{step}", data=form).status_code == 303, step

    page, errors = _page(browser, phone=True)
    page.goto(f"{live_server}/wizard/{draft_id}/class_setup")
    expect(page.get_by_role("heading", name="Glamour")).to_be_visible()
    assert page.evaluate(OVERFLOW) <= 0
    page.get_by_role("button", name="Roll d20").click()
    expect(page.get_by_role("button", name="Re-roll d20")).to_be_visible()
    expect(page.get_by_role("checkbox", name=re.compile(rf"^{re.escape(names[rolled])}"))).to_be_checked()
    assert load_draft(draft_id, drafts)["feature_choices"]["kindred_glamour"] == [rolled]
    assert page.evaluate(OVERFLOW) <= 0

    # A67: the roll is a suggestion; the player may take another glamour by hand.
    page.get_by_role("checkbox", name=re.compile(rf"^{re.escape(names[rolled])}")).uncheck()
    page.get_by_role("checkbox", name=re.compile(rf"^{re.escape(names[chosen])}")).check()
    page.get_by_role("button", name=re.compile(r"^Next: Identity")).click()
    expect(page).to_have_url(re.compile(r"/identity$"))
    assert load_draft(draft_id, drafts)["feature_choices"]["kindred_glamour"] == [chosen]
    assert not errors, errors
    page.context.close()


def test_an_enchanter_rolls_rune_granted_at_level_2(live_server, browser, tmp_path, dw, monkeypatch):
    seen = []

    def two_d6(dice, rng=None):
        seen.append(dice)
        return 5
    monkeypatch.setattr("aose.engine.grant_rolls.roll_dice", two_d6)
    _save(tmp_path, "wren", dw, "human", "enchanter", 1, 1750,
          feature_choices={"glamours": ["awe"], "lesser_runes": ["fog_cloud"]})
    page, errors = _page(browser)
    page.goto(f"{live_server}/character/wren")
    record = _level_up(page, 2, "Enchanter")

    record.get_by_role("button", name=re.compile(r"Choices")).click()
    choices = page.get_by_role("dialog", name="Level-up choices")
    expect(choices).to_contain_text("Rune Granted (1 to roll)")
    expect(choices).to_contain_text("Glamours (1 to choose)")          # 2 glamours at Level 2, p63
    choices.get_by_label("Referee modifier").select_option("1")
    choices.get_by_role("button", name="Roll", exact=True).click()
    record.get_by_role("button", name=re.compile(r"Choices")).click()   # the roll reloads the sheet
    # 2d6 (5) + no Level modifier at 2 + the referee's +1 = 6: a lesser rune (p92).
    expect(choices).to_contain_text("Level 2: 6 · 1 lesser rune (randomly selected).")
    expect(choices).to_contain_text("Lesser Runes (1 to choose)")
    assert seen == ["2d6"]
    assert load_character("wren", tmp_path / "characters").grant_rolls == {"rune_granted": {2: 6}}

    lesser = choices.locator("[data-kind=talent]").filter(has_text="Lesser Runes")
    lesser.get_by_role("button", name="Roll d6").click()
    record.get_by_role("button", name=re.compile(r"Choices")).click()
    expect(choices).not_to_contain_text("Lesser Runes (1 to choose)")
    expect(choices).to_contain_text("Glamours (1 to choose)")
    stored = load_character("wren", tmp_path / "characters")
    runes = {o.id: o.name for o in dw.choice_tables["lesser_runes"].options}
    assert len(stored.feature_choices["lesser_runes"]) == 2
    assert set(stored.feature_choices["lesser_runes"]) <= set(runes)
    page.keyboard.press("Escape")

    # The new rune's uses: a lesser rune is once a day below Level 5 (p93).
    new = stored.feature_choices["lesser_runes"][1]
    innate = page.get_by_role("tabpanel", name="II Particulars").get_by_label("Innate abilities")
    expect(innate.get_by_role("listitem").filter(has_text=runes[new])).to_contain_text(
        "2/day" if new == "fog_cloud" else "1/day")
    assert not errors, errors
    page.context.close()


def test_a_breggle_kindred_class_gains_its_gaze_at_level_4(live_server, browser, tmp_path, dw):
    _save(tmp_path, "bram", dw, "breggle", "breggle", 3, 8000, method="demihuman_class")
    page, errors = _page(browser)
    page.goto(f"{live_server}/character/bram")
    particulars = page.get_by_role("tabpanel", name="II Particulars")
    expect(particulars.get_by_label("Special abilities")).not_to_contain_text("Gaze")
    _level_up(page, 4, "Breggle")
    stored = load_character("bram", tmp_path / "characters")
    assert stored.classes[0].level == 4 and len(stored.classes[0].hp_rolls) == 4

    # Longhorn at Level 4: Gaze once a day (DPB p181).
    gaze = particulars.get_by_label("Innate abilities").get_by_role("listitem").filter(has_text="Gaze")
    expect(gaze).to_contain_text(re.compile(r"Gaze\s*breggle · 1/day"))
    page.get_by_role("tab", name=re.compile("Particulars")).press("Enter")
    particulars.get_by_label("Special abilities").get_by_role("listitem").filter(has_text="Gaze").click()
    card = page.get_by_role("dialog", name="Detail")
    expect(card).to_have_class(re.compile(r"\bon\b"))
    expect(card).to_contain_text("Once a day · restored by a night’s rest.")
    assert not errors, errors
    page.context.close()


def test_a_mossling_picks_symbiotic_flesh_at_level_2_on_a_phone(live_server, browser, tmp_path, dw):
    _save(tmp_path, "moss", dw, "mossling", "fighter", 1, 2000,
          feature_choices={"knack": ["bird_friend"], "symbiotic_flesh": ["green_jelly"]})
    page, errors = _page(browser, phone=True)
    page.goto(f"{live_server}/character/moss")
    record = _level_up(page, 2, "Fighter")
    record.get_by_role("button", name=re.compile(r"Choices")).click()
    choices = page.get_by_role("dialog", name="Level-up choices")
    expect(choices).to_contain_text("Symbiotic Flesh (1 to choose)")   # one trait a Level, p49
    assert page.evaluate(OVERFLOW) <= 0
    flesh = choices.locator("[data-kind=talent]").filter(has_text="Symbiotic Flesh")
    flesh.get_by_label("Symbiotic Flesh").select_option(label="Semi-sentient mushroom growing from top of head")
    flesh.get_by_role("button", name="Add").click()
    record.get_by_role("button", name=re.compile(r"Choices")).click()   # a fighter's combat talent is still due
    expect(choices).not_to_contain_text("Symbiotic Flesh (1 to choose)")
    expect(choices).to_contain_text("Combat Talents (1 to choose)")      # DPB p64, Level 2
    stored = load_character("moss", tmp_path / "characters")
    assert stored.classes[0].level == 2
    assert stored.feature_choices["symbiotic_flesh"] == ["green_jelly", "crown_mushroom"]
    page.keyboard.press("Escape")
    abilities = page.get_by_role("tabpanel", name="II Particulars").get_by_label("Special abilities")
    expect(abilities).to_contain_text("Semi-sentient mushroom growing from top of head")
    assert page.evaluate(OVERFLOW) <= 0
    assert not errors, errors
    page.context.close()


def test_a_no_rune_result_stays_on_the_sheet_after_the_roll(live_server, browser, tmp_path, dw, monkeypatch):
    """3b fix wave I4: at Level 4 a 2d6 of 2, +1 for the Level and −1 from the
    referee, totals 2: fickle displeasure, no rune (DPB p92). Nothing else is
    pending, so the Choices dialog goes; the result stays in Particulars, with
    the earlier Levels' results."""
    monkeypatch.setattr("aose.engine.grant_rolls.roll_dice", lambda dice, rng=None: 2)
    _save(tmp_path, "wren", dw, "human", "enchanter", 4, 8000,
          feature_choices={"glamours": ["awe", "beguilement", "cloak_of_darkness"],
                           "lesser_runes": ["fog_cloud", "deathly_blossom", "rune_of_vanishing"]},
          grant_rolls={"rune_granted": {2: 6, 3: 6}})
    page, errors = _page(browser)
    page.goto(f"{live_server}/character/wren")
    record = page.get_by_role("tabpanel", name="I The Record")
    record.get_by_role("button", name=re.compile(r"Choices")).click()
    choices = page.get_by_role("dialog", name="Level-up choices")
    choices.get_by_label("Referee modifier").select_option("-1")
    choices.get_by_role("button", name="Roll", exact=True).click()
    expect(record.get_by_role("button", name=re.compile(r"Choices"))).to_have_count(0)
    assert load_character("wren", tmp_path / "characters").grant_rolls == {"rune_granted": {2: 6, 3: 6, 4: 2}}

    page.reload()
    rolls = page.get_by_role("tabpanel", name="II Particulars").get_by_label("Rune Granted")
    expect(rolls.get_by_role("listitem")).to_have_count(3)
    expect(rolls.get_by_role("listitem").last).to_contain_text(re.compile(r"Level 4\s*·\s*2\s*Fickle displeasure"))
    expect(rolls.get_by_role("listitem").first).to_contain_text("1 lesser rune")
    assert not errors, errors
    page.context.close()
