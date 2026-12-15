"""GM-owned campaign rules, creation entry, and explicit dangerous departures."""
import re

from tests.test_campaign_routes import hosted, csrf, create_campaign
from tests.conftest import create_campaign_as, request_join_as


def test_existing_characters_cannot_be_assigned_and_creation_inherits_policy(hosted):
    from aose.campaigns.service import CampaignService
    from aose.models import RuleSet
    from aose.characters.drafts import load_draft
    app, clients = hosted
    alice = clients['alice']
    service = CampaignService(app.state.database, app.state.games)
    cid = create_campaign_as(service, 'uid-alice', 'Campaign creation', 'Referee',
                         RuleSet(ac_system="ascending", encumbrance='detailed'))['id']
    target = '/campaigns/' + cid
    page = alice.get(target)
    assert 'Create a character for this campaign' in page.text
    assert 'Assign selected characters' not in page.text
    assert alice.post(target + '/assign', data={'csrf': csrf(alice), 'slug': 'thorin'}).status_code == 404
    assert alice.get('/wizard/new?campaign_id=' + cid).status_code == 403
    response = alice.post(target + '/characters/new', data={'csrf': csrf(alice)})
    assert response.status_code == 303
    start = alice.get(response.headers['location'])
    assert start.status_code == 303
    assert start.headers['location'].endswith('/abilities')
    draft_id = start.headers['location'].split('/')[2]
    draft = load_draft(draft_id, app.state.auth_config.users_root / 'uid-alice' / 'drafts')
    assert draft['campaign_id'] == cid and draft['ruleset']['ac_system'] == "ascending"
    assert 'strict_mode' not in draft['ruleset']
    assert alice.post(f'/wizard/{draft_id}/rules', data={'strict_mode': 'on'}).status_code == 403


def test_gm_only_rule_updates_use_revision_and_apply_policy(hosted):
    from aose.campaigns.service import CampaignService
    app, clients = hosted
    alice, bob = clients['alice'], clients['bob']
    target = create_campaign(alice)
    cid = target.rsplit('/', 1)[-1]
    service = CampaignService(app.state.database, app.state.games)
    token = service.invite(cid, 'uid-alice')['token']
    request = request_join_as(service, token, 'uid-bob', 'Briar')
    service.review_join(cid, 'uid-alice', request['id'], True)
    page = alice.get(target + '/rules')
    assert page.status_code == 200
    version = re.search(r'name="rules_revision" value="([^"]+)"', page.text).group(1)
    assert bob.post(target + '/rules', data={'csrf': csrf(bob), 'rules_revision': version}).status_code == 403
    response = alice.post(target + '/rules', data={
        'csrf': csrf(alice), 'rules_revision': version, 'ac_system': 'ascending',
        'demihumans': 'race_and_class', 'encumbrance': 'detailed',
    })
    assert response.status_code == 303
    rules = service.creation_rules(cid, 'uid-bob')['ruleset']
    assert rules.ac_system == 'ascending' and rules.encumbrance == 'detailed'
    assert rules.content_sources == [] and rules.core_content == 'all'   # no book ticked
    assert alice.post(target + '/rules', data={
        'csrf': csrf(alice), 'rules_revision': version,
    }).status_code == 409
    assert 'Save campaign rules' not in bob.get(target + '/rules').text


def test_campaign_creation_post_requires_csrf_and_member(hosted):
    app, clients = hosted
    target = create_campaign(clients['alice'])
    assert clients['alice'].post(target + '/characters/new').status_code == 403
    assert clients['bob'].post(target + '/characters/new', data={'csrf': csrf(clients['bob'])}).status_code == 404
    assert clients['bob'].post(target + '/leave', data={'csrf': csrf(clients['bob'])}).status_code == 404


def test_leave_campaign_is_explicit_danger_confirmation(hosted):
    from aose.campaigns.service import CampaignService
    app, clients = hosted
    alice, bob = clients['alice'], clients['bob']
    target = create_campaign(alice)
    cid = target.rsplit('/', 1)[-1]
    service = CampaignService(app.state.database, app.state.games)
    token = service.invite(cid, 'uid-alice')['token']
    request = request_join_as(service, token, 'uid-bob', 'Briar')
    service.review_join(cid, 'uid-alice', request['id'], True)
    assert bob.post(target + '/leave', data={'csrf': csrf(bob)}).status_code == 400
    page = bob.get(target + '/leave')
    assert page.status_code == 200 and 'Danger' in page.text
    assert 'cannot be re-added' in page.text
    assert bob.post(target + '/leave', data={'csrf': csrf(bob), 'confirm_exit': 'yes'}).status_code == 303
    assert bob.get(target).status_code == 404
