"""GM preset buttons on the campaign rules page, in a real browser.

Clicking a preset fills the form's fields without submitting, and leaves the
separate Strict Mode checkbox alone.

Needs Playwright's Chromium (``python -m playwright install chromium``);
skips when it is missing.
"""
from __future__ import annotations

import json

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

from tests.test_browser_party_stash import live  # noqa: E402,F401
from tests.conftest import create_campaign_as  # noqa: E402
from tests.content_helpers import sources_except


def test_preset_button_fills_form_without_submitting_or_touching_strict(live, browser):  # noqa: F811
    from aose.campaigns.service import CampaignService
    app, url = live
    service = CampaignService(app.state.database, app.state.games)
    cid = create_campaign_as(service, "uid-bob", "Preset March", "Bob")["id"]

    context = browser.new_context()
    response = context.request.post(f"{url}/login/session", data=json.dumps({"idToken": "bob"}),
                                    headers={"Content-Type": "application/json"})
    assert response.ok, response.text()
    page = context.new_page()
    posts = []
    page.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
    page.goto(f"{url}/campaigns/{cid}/rules")
    page.wait_for_selector("button[data-preset=adnd_hybrid]")

    strict = page.locator("input[name=strict_mode]")
    strict_before = strict.is_checked()
    skills = page.locator("input[name=secondary_skills]")
    assert not skills.is_checked()
    assert not page.locator("input[name=ac_system][value=descending_matrix]").is_checked()

    page.click("button[data-preset=adnd_hybrid]")
    assert page.locator("input[name=ac_system][value=descending_matrix]").is_checked()
    assert skills.is_checked()
    assert strict.is_checked() == strict_before
    assert posts == []
    assert page.url.endswith("/rules")
    context.close()


def _rules_page(live, browser, cid):  # noqa: F811
    app, url = live
    context = browser.new_context()
    response = context.request.post(f"{url}/login/session", data=json.dumps({"idToken": "bob"}),
                                    headers={"Content-Type": "application/json"})
    assert response.ok, response.text()
    page = context.new_page()
    page.goto(f"{url}/campaigns/{cid}/rules")
    page.wait_for_selector("button[data-preset=adnd_hybrid]")
    return context, page


def test_builtin_preset_sets_content_and_clears_books(live, browser):  # noqa: F811
    """A built-in preset is "core and nothing more": it switches every book and
    supplement rule off, and sets the core content (B/X for Pure B/X)."""
    from aose.campaigns.service import CampaignService
    app, _ = live
    service = CampaignService(app.state.database, app.state.games)
    cid = create_campaign_as(service, "uid-bob", "Core Only", "Bob")["id"]
    context, page = _rules_page(live, browser, cid)
    talents = page.locator("input[name=combat_talents]")
    book = page.locator("input[name=source_carcass_crawler_1]")
    book.check()
    talents.check()
    page.click("button[data-preset=pure_bx]")
    bx_content = page.locator("input[name=core_content]")
    assert bx_content.is_checked()
    assert not talents.is_checked()
    assert not book.is_checked()
    page.click("button[data-preset=adnd_hybrid]")
    assert not bx_content.is_checked()
    assert page.locator("input[name=ac_system][value=descending_matrix]").is_checked()
    context.close()


def test_user_preset_fills_books_and_their_rules(live, browser):  # noqa: F811
    from aose.campaigns.service import CampaignService
    from aose.characters.settings import UserPreset, UserSettings, save_user_settings
    from aose.models import RuleSet
    app, _ = live
    save_user_settings(app.state.auth_config.users_root / "uid-bob" / "settings.json",
                       UserSettings(presets=[UserPreset(id="mine1", name="House rules", ruleset=RuleSet(
                           combat_talents=True, content_sources=sources_except("carcass_crawler_1")))]))
    service = CampaignService(app.state.database, app.state.games)
    cid = create_campaign_as(service, "uid-bob", "House Campaign", "Bob")["id"]
    context, page = _rules_page(live, browser, cid)
    talents = page.locator("input[name=combat_talents]")
    cc1 = page.locator("input[name=source_carcass_crawler_1]")
    cc3 = page.locator("input[name=source_carcass_crawler_3]")
    assert not talents.is_checked() and not cc3.is_checked()
    page.click("button[data-preset=mine1]")
    assert talents.is_checked()
    assert cc3.is_checked() and not cc1.is_checked()
    # The closed shelf's summary line follows the form.
    status = page.locator("[data-shelf=carcass_crawler] .shelf-status")
    assert "Issue 2" in status.inner_text() and "1 rule on" in status.inner_text()
    context.close()


def test_a_preset_with_the_str_option_off_turns_it_off(live, browser):  # noqa: F811  (review M1)
    from aose.campaigns.service import CampaignService
    from aose.characters.settings import UserPreset, UserSettings, save_user_settings
    from aose.models import RuleSet
    app, _ = live
    save_user_settings(app.state.auth_config.users_root / "uid-bob" / "settings.json",
                       UserSettings(presets=[UserPreset(id="slots", name="Slots",
                                                        ruleset=RuleSet(encumbrance="slots"))]))
    service = CampaignService(app.state.database, app.state.games)
    cid = create_campaign_as(service, "uid-bob", "Slot March", "Bob",
                             ruleset=RuleSet(encumbrance="slots", slot_str_modifier=True))["id"]
    context, page = _rules_page(live, browser, cid)
    str_option = page.locator("input[name=slot_str_modifier]")
    assert str_option.is_checked()
    page.click("button[data-preset=slots]")
    assert page.locator("input[name=encumbrance][value=slots]").is_checked()
    assert not str_option.is_checked()


def test_bx_experience_hides_and_clears_other_rules(live, browser):  # noqa: F811
    """The core shelf header's "B/X Options Only" switch takes B/X content,
    demihuman classes and the attack matrix (their controls go), hides every optional rule the book
    does not mark B/X, switches it off, and is saved with the rules."""
    from aose.campaigns.service import CampaignService
    app, _ = live
    service = CampaignService(app.state.database, app.state.games)
    cid = create_campaign_as(service, "uid-bob", "Basic Table", "Bob")["id"]
    context, page = _rules_page(live, browser, cid)
    page.click("button[data-preset=adnd_hybrid]")
    skills = page.get_by_role("checkbox", name="Secondary skills")
    high = page.get_by_role("checkbox", name="High-level play")
    assert skills.is_checked() and high.is_checked()
    page.locator("input[name=bx_rules_only]").check()
    assert skills.count() == 0
    assert page.locator("[data-group=class_capabilities]").count() == 0
    assert page.locator("input[name=core_content]").count() == 0
    assert page.locator("[data-group=demihumans]").count() == 0
    assert page.locator("[data-group=armour_class]").count() == 0
    # The switch sits in the shelf's header: ticking it leaves the shelf open.
    assert page.locator("[data-shelf=core]").get_attribute("open") is not None
    assert high.is_checked()
    # Encumbrance keeps Basic and Detailed; none ticked is no encumbrance.
    detailed = page.locator("input[name=encumbrance][value=detailed]")
    assert detailed.is_checked() and page.locator("input[name=encumbrance][value=basic]").is_visible()
    detailed.uncheck()
    # Supplement rules are not filtered: firearms' own sub-rules stay offered.
    page.get_by_role("checkbox", name="Black powder firearms").check()
    assert page.get_by_role("checkbox", name="Clerics may use firearms").is_visible()
    status = page.locator("[data-shelf=core] .shelf-status").inner_text()
    assert status.endswith("· 5 rules on")   # the five B/X-marked rules of AD&D hybrid
    with page.expect_response(lambda r: r.request.method == "POST"
                              and r.url.endswith(f"/campaigns/{cid}/rules")):
        page.get_by_role("button", name="Save campaign rules").click()
    rules = service.creation_rules(cid, "uid-bob")["ruleset"]
    assert rules.bx_rules_only and rules.high_level_play and rules.subduing
    assert rules.core_content == "bx" and rules.demihumans == "demihuman_classes"
    assert rules.ac_system == "descending_matrix"
    assert not rules.secondary_skills and not rules.weapon_proficiency
    assert not rules.advanced_hit_dice and rules.encumbrance == "none"
    assert rules.black_powder_firearms
    context.close()


def test_encumbrance_is_at_most_one_checkbox_with_slots_on_issue_2(live, browser):  # noqa: F811
    """Encumbrance is ticked at most one way: Basic and Detailed on the core
    shelf, Slots (and its STR option) on Carcass Crawler Issue 2's; none
    ticked saves "none"."""
    from aose.campaigns.service import CampaignService
    app, _ = live
    service = CampaignService(app.state.database, app.state.games)
    cid = create_campaign_as(service, "uid-bob", "Slot Crawl", "Bob")["id"]
    context, page = _rules_page(live, browser, cid)
    core = page.locator("[data-shelf=core]")
    issue2 = page.locator("[data-source=carcass_crawler_2]")
    assert core.locator("input[name=encumbrance][value=slots]").count() == 0
    assert core.locator("input[name=slot_str_modifier]").count() == 0
    basic = core.locator("input[name=encumbrance][value=basic]")
    slots = issue2.locator("input[name=encumbrance][value=slots]")
    basic.check()
    slots.check()
    assert not basic.is_checked()
    issue2.locator("input[name=slot_str_modifier]").check()

    def save():
        with page.expect_response(lambda r: r.request.method == "POST"
                                  and r.url.endswith(f"/campaigns/{cid}/rules")):
            page.get_by_role("button", name="Save campaign rules").click()
        return service.creation_rules(cid, "uid-bob")["ruleset"]
    rules = save()
    assert rules.encumbrance == "slots" and rules.slot_str_modifier
    page.goto(page.url)
    slots = page.locator("[data-source=carcass_crawler_2] input[name=encumbrance][value=slots]")
    slots.uncheck()
    rules = save()
    assert rules.encumbrance == "none" and not rules.slot_str_modifier
    context.close()
