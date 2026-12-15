"""Strict Mode is a live, campaign-wide restriction set by the referee.

It is not a rule a character carries: toggling it applies at once to every
character in the campaign, never bumps ``rules_revision``, never 409s an
in-flight campaign draft and never touches ``rules_overrides``. Outside a
campaign (and in local, auth-off mode) nothing is strict.
"""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.models import RuleSet
from aose.web.app import create_app
from tests.conftest import create_campaign_as, request_join_as
from tests.test_campaign_routes import complete_created_character, csrf, hosted, seeded_id  # noqa: F401
from aose.paths import game_dir

ROOT = Path(__file__).resolve().parents[1]
SPA = {'X-AOSE-SPA': '1', 'Accept': 'application/json'}


def _payload(client, url):
    response = client.get(url, headers=SPA)
    assert response.status_code == 200, response.text
    return response.json()


def _stamp(client, character_id):
    version = _payload(client, f'/character/{character_id}')['versions'][character_id]
    return {'revision': version['revision'], 'character_identity': version['identity']}


def _unchanged_rules_form(client, campaign_id):
    """The campaign rules form exactly as the browser would post it, i.e. with
    the current policy unchanged (only Strict Mode is added by callers)."""
    data = _payload(client, f'/campaigns/{campaign_id}/rules')['data']
    form = {'csrf': csrf(client),
            'rules_revision': str(data['campaign']['rules_revision'])}
    values = data['ruleset']

    def walk(nodes):
        for node in nodes:
            if node['kind'] == 'choice':
                form[node['setting']] = values[node['setting']]
                continue
            if values.get(node['setting']):
                form[node['setting']] = 'on'
            walk(node['children'])

    for group in data['core_groups']:
        if group['kind'] == 'choose_one':
            form[group['setting']] = values[group['setting']]
        walk(group['rules'])
    form['core_content'] = values['core_content']
    for shelf in data['shelves']:
        for book in shelf['books']:
            walk(book['rules'])
            if book['id'] in values['content_sources']:
                form[book['field']] = 'on'
    return form


def _set_strict(client, campaign_id, strict):
    form = _unchanged_rules_form(client, campaign_id)
    if strict:
        form['strict_mode'] = 'on'
    return client.post(f'/campaigns/{campaign_id}/rules', data=form)


@pytest.fixture
def referee_and_player(hosted):  # noqa: F811
    """alice referees a campaign; bob's Thorin (able to level) is assigned to it."""
    from aose.campaigns.service import CampaignService
    from aose.characters.database import HostedCharacters
    from aose.characters.storage import load_character, save_character
    app, clients = hosted
    service = CampaignService(app.state.database, app.state.games)
    cid = create_campaign_as(service, 'uid-alice', 'The Black March', 'Referee')['id']
    token = service.invite(cid, 'uid-alice')['token']
    service.review_join(cid, 'uid-alice', request_join_as(service, token, 'uid-bob', 'Bob')['id'], True)
    thorin = seeded_id(app, 'uid-bob')
    owner = HostedCharacters(app.state.database, 'uid-bob')
    spec = load_character(thorin, owner)
    spec.classes[0].xp = 2500
    save_character(thorin, spec, owner)
    complete_created_character(app, cid, 'uid-bob', thorin)
    return app, clients, service, cid, thorin


def _assignment_row(app, character_id):
    with app.state.database.connect() as conn:
        return dict(conn.execute(
            'SELECT a.rules_overrides, c.rules_revision, c.strict_mode FROM assignments a '
            'JOIN campaigns c ON c.id=a.campaign_id WHERE a.character_id=?', (character_id,)).fetchone())


def _modal(client, character_id):
    sheet = _payload(client, f'/character/{character_id}')['data']['sheet']
    return sheet, next(m for m in sheet['level_up_modals'] if m['class_id'] == 'fighter')


def test_ruleset_has_no_strict_mode():
    assert 'strict_mode' not in RuleSet.model_fields
    from aose.campaigns.projection import RULE_FIELDS
    assert 'strict_mode' not in RULE_FIELDS


def test_settings_form_parser_ignores_strict_mode():
    from tests.settings_helpers import parse_form
    assert parse_form({'strict_mode': 'on'}) == parse_form({})


def test_gm_toggle_applies_live_to_existing_character(referee_and_player):
    app, clients, service, cid, thorin = referee_and_player
    alice, bob = clients['alice'], clients['bob']
    before = _assignment_row(app, thorin)
    assert before['strict_mode'] == 0
    sheet, modal = _modal(bob, thorin)
    assert sheet['strict_mode'] is False and modal['strict_mode'] is False

    # Strict off: the level-up hit die may be re-rolled.
    url = f'/character/{thorin}/level-up/fighter/roll'
    assert bob.post(url, data=_stamp(bob, thorin)).status_code == 303
    assert bob.post(url, data=_stamp(bob, thorin)).status_code == 303

    # The referee turns Strict Mode on: the same character can no longer re-roll.
    assert _set_strict(alice, cid, True).status_code == 303
    after = _assignment_row(app, thorin)
    assert after['strict_mode'] == 1
    assert after['rules_revision'] == before['rules_revision']
    assert after['rules_overrides'] == before['rules_overrides']
    assert service.strict_for_character(thorin) is True
    assert service.strict_for_campaign(cid) is True
    sheet, modal = _modal(bob, thorin)
    assert sheet['strict_mode'] is True and modal['strict_mode'] is True
    response = bob.post(url, data=_stamp(bob, thorin))
    assert response.status_code == 400
    assert 'locked' in response.text

    # The rest-heal roll is locked the same way.
    rest = f'/character/{thorin}/rest/full-day/roll'
    assert bob.post(rest, data=_stamp(bob, thorin)).status_code == 303
    assert bob.post(rest, data=_stamp(bob, thorin)).status_code == 400

    # And off again: live, no grandfathering.
    assert _set_strict(alice, cid, False).status_code == 303
    assert bob.post(url, data=_stamp(bob, thorin)).status_code == 303
    assert _assignment_row(app, thorin)['rules_revision'] == before['rules_revision']


def test_campaign_payload_and_creation_store_strict(hosted):  # noqa: F811
    app, clients = hosted
    alice = clients['alice']
    response = alice.post('/campaigns', data={'csrf': csrf(alice), 'name': 'Iron Keep',
                                              'ruleset_form': '1', 'demihumans': 'race_and_class',
                                              'strict_mode': 'on'})
    assert response.status_code == 303, response.text
    cid = response.headers['location'].rsplit('/', 1)[-1]
    data = _payload(alice, f'/campaigns/{cid}/rules')['data']
    assert data['campaign']['strict_mode'] is True
    assert 'strict_mode' not in data['campaign']['ruleset']
    response = alice.post('/campaigns', data={'csrf': csrf(alice), 'name': 'Loose Keep'})
    loose = response.headers['location'].rsplit('/', 1)[-1]
    assert _payload(alice, f'/campaigns/{loose}/rules')['data']['campaign']['strict_mode'] is False
    listed = {c['id']: c['strict_mode'] for c in _payload(alice, '/campaigns')['data']['campaigns']}
    assert listed == {cid: True, loose: False}


def test_strict_toggle_does_not_409_campaign_draft(referee_and_player):
    from aose.characters.drafts import load_draft, save_draft
    app, clients, service, cid, _ = referee_and_player
    alice, bob = clients['alice'], clients['bob']
    response = bob.post(f'/campaigns/{cid}/characters/new', data={'csrf': csrf(bob)})
    assert response.status_code == 303, response.text
    start = bob.get(response.headers['location'])
    draft_id = start.headers['location'].split('/')[2]
    drafts = app.state.auth_config.users_root / 'uid-bob' / 'drafts'

    def force_abilities():
        draft = load_draft(draft_id, drafts)
        draft['abilities'] = {'STR': 13, 'INT': 12, 'WIS': 11, 'DEX': 10, 'CON': 14, 'CHA': 9}
        save_draft(draft_id, draft, drafts)

    force_abilities()
    assert bob.post(f'/wizard/{draft_id}/abilities/reset').status_code == 303   # strict off
    force_abilities()
    assert _set_strict(alice, cid, True).status_code == 303
    page = bob.get(f'/wizard/{draft_id}/abilities')
    assert page.status_code == 200                                              # no 409
    assert 'Roll again' not in page.text
    assert bob.post(f'/wizard/{draft_id}/abilities/reset').status_code == 400   # live lock
    assert 'strict_mode' not in load_draft(draft_id, drafts)['ruleset']
    assert _set_strict(alice, cid, False).status_code == 303
    assert bob.post(f'/wizard/{draft_id}/abilities/reset').status_code == 303


def test_player_cannot_set_strict(referee_and_player):
    from aose.campaigns.service import CampaignError
    app, clients, service, cid, thorin = referee_and_player
    bob = clients['bob']
    form = _unchanged_rules_form(bob, cid)
    form['strict_mode'] = 'on'
    assert bob.post(f'/campaigns/{cid}/rules', data=form).status_code == 403
    with pytest.raises(CampaignError) as refused:
        service.set_strict(cid, 'uid-bob', True)
    assert refused.value.status == 403
    assert service.strict_for_campaign(cid) is False
    # The GM's toggle only: a player's rules page renders it read-only.
    data = _payload(bob, f'/campaigns/{cid}/rules')['data']
    assert data['campaign']['strict_mode'] is False and data['campaign']['is_referee'] is False


def test_set_strict_leaves_rules_revision_and_campaign_revision(referee_and_player):
    app, clients, service, cid, thorin = referee_and_player
    with app.state.database.connect() as conn:
        before = conn.execute('SELECT rules_revision, ruleset FROM campaigns WHERE id=?', (cid,)).fetchone()
    service.set_strict(cid, 'uid-alice', True)
    service.set_strict(cid, 'uid-alice', True)   # idempotent
    with app.state.database.connect() as conn:
        after = conn.execute('SELECT rules_revision, ruleset, strict_mode FROM campaigns WHERE id=?', (cid,)).fetchone()
    assert tuple(after)[:2] == tuple(before)
    assert after['strict_mode'] == 1


def test_withdrawn_or_unassigned_character_is_not_strict(referee_and_player):
    app, clients, service, cid, thorin = referee_and_player
    service.set_strict(cid, 'uid-alice', True)
    assert service.strict_for_character('no-such-character') is False
    with app.state.database.transaction() as conn:
        conn.execute('DELETE FROM assignments WHERE character_id=?', (thorin,))
    assert service.strict_for_character(thorin) is False
    sheet, modal = _modal(clients['bob'], thorin)
    assert sheet['strict_mode'] is False


def test_archived_campaign_is_not_strict(referee_and_player):
    app, clients, service, cid, thorin = referee_and_player
    service.set_strict(cid, 'uid-alice', True)
    with app.state.database.transaction() as conn:
        conn.execute("UPDATE campaigns SET status='archived' WHERE id=?", (cid,))
    assert service.strict_for_campaign(cid) is False
    assert service.strict_for_character(thorin) is False


def test_non_campaign_character_never_strict(tmp_path):
    """Local (auth-off) mode: nothing is strict, whatever the stored data."""
    from aose.characters.storage import list_character_ids, load_character, save_character
    from aose.sheet.view import build_sheet
    characters = tmp_path / 'characters'
    client = TestClient(create_app(data_dir=game_dir("ose"), characters_dir=characters,
                                   drafts_dir=tmp_path / 'drafts', examples_dir=ROOT / 'examples',
                                   settings_path=tmp_path / 'settings.json'), follow_redirects=False)
    thorin = next(cid for cid in list_character_ids(characters)
                  if load_character(cid, characters).name == 'Thorin')
    spec = load_character(thorin, characters)
    spec.classes[0].xp = 2500
    save_character(thorin, spec, characters)
    assert build_sheet(spec, client.app.state.games.get("ose")).strict_mode is False
    url = f'/character/{thorin}/level-up/fighter/roll'
    assert client.post(url).status_code == 303
    assert client.post(url).status_code == 303
    assert _payload(client, f'/character/{thorin}')['data']['sheet']['strict_mode'] is False


def test_engine_takes_strict_explicitly(tmp_path):
    from aose.data.loader import GameData
    from aose.engine.leveling import roll_pending_hp
    from aose.models import CharacterSpec
    from aose.sheet.view import build_sheet
    data = GameData.load(game_dir("ose"))
    spec = CharacterSpec.model_validate(json.loads((ROOT / 'examples' / 'thorin.json').read_text()))
    spec.classes[0].xp = 2500
    roll_pending_hp(spec, data, 'fighter')
    roll_pending_hp(spec, data, 'fighter')                     # default: not strict
    with pytest.raises(ValueError, match='locked'):
        roll_pending_hp(spec, data, 'fighter', strict=True)
    assert build_sheet(spec, data, strict=True).strict_mode is True
    assert build_sheet(spec, data).strict_mode is False


def test_one_shot_level_up_cannot_bypass_strict_lock(referee_and_player):
    """The one-shot level-up route must not replace a locked pending roll."""
    from aose.characters.database import HostedCharacters
    from aose.characters.storage import load_character
    app, clients, service, cid, thorin = referee_and_player
    bob = clients['bob']
    owner = HostedCharacters(app.state.database, 'uid-bob')
    assert bob.post(f'/character/{thorin}/level-up/fighter/roll', data=_stamp(bob, thorin)).status_code == 303
    pending = load_character(thorin, owner).pending_level_up['fighter']
    service.set_strict(cid, 'uid-alice', True)
    response = bob.post(f'/character/{thorin}/level-up/fighter', data=_stamp(bob, thorin))
    assert response.status_code == 400
    after = load_character(thorin, owner)
    assert after.pending_level_up == {'fighter': pending}
    assert after.classes[0].level == 1


def test_level_up_engine_forwards_strict():
    from aose.data.loader import GameData
    from aose.engine.leveling import level_up, roll_pending_hp
    from aose.models import CharacterSpec
    data = GameData.load(game_dir("ose"))
    spec = CharacterSpec.model_validate(json.loads((ROOT / 'examples' / 'thorin.json').read_text()))
    spec.classes[0].xp = 2500
    roll_pending_hp(spec, data, 'fighter')
    with pytest.raises(ValueError, match='locked'):
        level_up(spec, data, 'fighter', strict=True)
