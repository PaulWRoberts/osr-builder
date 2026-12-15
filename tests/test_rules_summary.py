"""Read-only campaign rules summary: the view builder, the campaign wizard's
first step, and the campaign rules page for players."""
import re

import pytest

from aose.data.loader import GameData
from aose.engine.presets import builtin_presets
from aose.models import RuleSet
from aose.web.settings_routes import ruleset_summary_view
from tests.conftest import create_campaign_as, request_join_as
from tests.test_campaign_routes import hosted  # noqa: F401
from aose.paths import game_dir

SPA = {'X-AOSE-SPA': '1', 'Accept': 'application/json'}


@pytest.fixture(scope="module")
def game_data():
    return GameData.load(game_dir("ose"))


@pytest.fixture(scope="module")
def presets(game_data):
    return {p.id: p for p in builtin_presets(game_data)}


def test_summary_for_beginner(game_data, presets):
    view = ruleset_summary_view(presets["beginner"].ruleset, game_data, strict=False)
    assert view[0] == {"group": "Content", "items": ["All core content"]}
    assert view[1] == {"group": "Armour Class and Attack Rolls", "items": ["Ascending AC and attack bonus"]}
    assert {"group": "Combat Options", "items": ["Variable weapon damage"]} in view
    assert view[-1] == {"group": "Campaign restrictions", "items": ["Strict Mode off"]}
    assert all(e["group"] != "Campaign restrictions"
               for e in ruleset_summary_view(presets["beginner"].ruleset, game_data))


def test_summary_strict_on(game_data):
    view = ruleset_summary_view(RuleSet(), game_data, strict=True)
    assert view[-1] == {"group": "Campaign restrictions", "items": ["Strict Mode on"]}


def test_summary_lists_child_rules_after_parent(game_data):
    view = ruleset_summary_view(RuleSet(weapon_proficiency=True, non_proficient_attacks=True,
                                        weapon_specialisation=True), game_data)
    items = next(e for e in view if "Weapon proficiency" in e["items"])["items"]
    i = items.index("Weapon proficiency")
    assert items[i + 1:i + 3] == ["Non-proficient attacks", "Weapon specialisation"]
    view = ruleset_summary_view(RuleSet(weapon_proficiency=True, weapon_specialisation=False), game_data)
    items = next(e for e in view if "Weapon proficiency" in e["items"])["items"]
    assert "Non-proficient attacks" not in items and "Weapon specialisation" not in items


def test_summary_names_nested_choice_and_skips_none(game_data):
    on = ruleset_summary_view(RuleSet(encumbrance="basic"), game_data)
    assert any(i.startswith("Encumbrance") for e in on for i in e["items"])
    off = ruleset_summary_view(RuleSet(encumbrance="none"), game_data)
    assert not any(i.startswith("Encumbrance") for e in off for i in e["items"])


def test_summary_content_and_book_rules(game_data):
    view = ruleset_summary_view(RuleSet(
        core_content="bx", combat_talents=True,
        content_sources=["carcass_crawler_3", "ose_demonic_grimoire"]), game_data)
    by_group = {e["group"]: e["items"] for e in view}
    # Books in sources.yaml order: supplements before Carcass Crawler.
    assert by_group["Content"] == ["B/X content only", "Demonic Grimoire", "Carcass Crawler Issue 3"]
    assert "Combat talents" in by_group["Carcass Crawler Issue 1"]   # a rule needs no content
    plain = {e["group"] for e in ruleset_summary_view(RuleSet(), game_data)}
    assert "Carcass Crawler Issue 1" not in plain


def _campaign(app):
    from aose.campaigns.service import CampaignService
    service = CampaignService(app.state.database, app.state.games)
    cid = create_campaign_as(service, 'uid-alice', 'The Black March', 'Referee',
                             ruleset=RuleSet(ac_system='ascending'))['id']
    token = service.invite(cid, 'uid-alice')['token']
    service.review_join(cid, 'uid-alice', request_join_as(service, token, 'uid-bob', 'Bob')['id'], True)
    return cid, service


def _start_wizard(client, cid):
    page = client.get('/campaigns')
    token = re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)
    r = client.post(f'/campaigns/{cid}/characters/new', data={'csrf': token})
    assert r.status_code == 303, r.text
    r = client.get(r.headers['location'])
    assert r.status_code == 303
    return r.headers['location']


def test_campaign_wizard_shows_rules(hosted):  # noqa: F811
    app, clients = hosted
    cid, service = _campaign(app)
    service.set_strict(cid, 'uid-alice', True)
    bob = clients['bob']
    where = _start_wizard(bob, cid)
    data = bob.get(where, headers=SPA).json()['data']
    summary = data['campaign_rules']
    assert summary[0] == {'group': 'Content', 'items': ['All core content']}
    assert summary[1] == {'group': 'Armour Class and Attack Rolls', 'items': ['Ascending AC and attack bonus']}
    assert summary[-1] == {'group': 'Campaign restrictions', 'items': ['Strict Mode on']}
    html = bob.get(where)
    assert 'Campaign rules' in html.text and 'campaign-rules' in html.text


def test_player_sees_summary_not_form(hosted):  # noqa: F811
    app, clients = hosted
    cid, _ = _campaign(app)
    data = clients['bob'].get(f'/campaigns/{cid}/rules', headers=SPA).json()['data']
    assert data['rules_summary'][1]['items'] == ['Ascending AC and attack bonus']
    html = clients['bob'].get(f'/campaigns/{cid}/rules').text
    assert 'name="ac_system"' not in html
    assert 'campaign-rules' in html
    gm_html = clients['alice'].get(f'/campaigns/{cid}/rules').text
    assert 'name="ac_system"' in gm_html


def test_override_labels_come_from_catalogue(hosted):  # noqa: F811
    app, clients = hosted
    cid, _ = _campaign(app)
    data = clients['bob'].get(f'/campaigns/{cid}/rules', headers=SPA).json()['data']
    assert data['rule_names']['demihumans'] == 'Demihuman Characters'
    assert data['choice_names']['demihumans']['race_and_class'] == 'Race + class only'
