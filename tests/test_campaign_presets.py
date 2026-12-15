"""GM preset buttons on the campaign rule forms (campaign page + creation)."""
from tests.conftest import create_campaign_as, request_join_as
from tests.test_campaign_routes import hosted  # noqa: F401

SPA = {'X-AOSE-SPA': '1', 'Accept': 'application/json'}
BUILTIN = {'pure_bx', 'adnd_hybrid', 'beginner'}


def _data(client, url):
    response = client.get(url, headers=SPA)
    assert response.status_code == 200, response.text
    return response.json()['data']


def _campaign(app):
    from aose.campaigns.service import CampaignService
    service = CampaignService(app.state.database, app.state.games)
    cid = create_campaign_as(service, 'uid-alice', 'The Black March', 'Referee')['id']
    token = service.invite(cid, 'uid-alice')['token']
    service.review_join(cid, 'uid-alice', request_join_as(service, token, 'uid-bob', 'Bob')['id'], True)
    return cid


def test_referee_rules_page_has_builtin_presets_first(hosted):  # noqa: F811
    app, clients = hosted
    cid = _campaign(app)
    presets = _data(clients['alice'], f'/campaigns/{cid}/rules')['presets']
    assert {p['id'] for p in presets[:3]} == BUILTIN
    assert all(set(p) >= {'id', 'name', 'ruleset'} for p in presets)
    assert next(p for p in presets if p['id'] == 'adnd_hybrid')['ruleset']['ac_system'] == 'descending_matrix'


def test_referee_presets_include_own_user_presets(hosted):  # noqa: F811
    from aose.characters.settings import UserPreset, UserSettings, save_user_settings
    from aose.models import RuleSet
    app, clients = hosted
    cid = _campaign(app)
    save_user_settings(app.state.auth_config.users_root / 'uid-alice' / 'settings.json',
                       UserSettings(presets=[UserPreset(id='mine1', name='House rules',
                                                        ruleset=RuleSet(ac_system='ascending'))]))
    presets = _data(clients['alice'], f'/campaigns/{cid}/rules')['presets']
    assert {p['id'] for p in presets[:3]} == BUILTIN
    assert [p['id'] for p in presets][3:] == ['mine1']
    assert presets[-1]['ruleset']['ac_system'] == 'ascending'


def test_player_rules_page_has_no_presets(hosted):  # noqa: F811
    app, clients = hosted
    cid = _campaign(app)
    data = _data(clients['bob'], f'/campaigns/{cid}/rules')
    assert not data.get('presets')


def test_campaign_creation_page_has_presets(hosted):  # noqa: F811
    _, clients = hosted
    data = _data(clients['alice'], '/campaigns')
    assert {p['id'] for p in data['presets'][:3]} == BUILTIN


def test_presets_are_marked_builtin_or_not(hosted):  # noqa: F811
    from aose.characters.settings import UserPreset, UserSettings, save_user_settings
    from aose.models import RuleSet
    app, clients = hosted
    cid = _campaign(app)
    save_user_settings(app.state.auth_config.users_root / 'uid-alice' / 'settings.json',
                       UserSettings(presets=[UserPreset(id='mine1', name='House rules',
                                                        ruleset=RuleSet())]))
    presets = _data(clients['alice'], f'/campaigns/{cid}/rules')['presets']
    assert {p['id'] for p in presets if p['builtin']} == BUILTIN
    assert [p['id'] for p in presets if not p['builtin']] == ['mine1']


def test_presets_carry_every_rule_so_one_resets_what_it_leaves_off(hosted):  # noqa: F811  (review M1)
    """The form merges a preset over its values: a rule the preset left out
    of its dump (``slot_str_modifier`` while off) would keep the form's old
    value. Preset payloads are full dumps."""
    from aose.characters.settings import UserPreset, UserSettings, save_user_settings
    from aose.models import RuleSet
    app, clients = hosted
    cid = _campaign(app)
    save_user_settings(app.state.auth_config.users_root / 'uid-alice' / 'settings.json',
                       UserSettings(presets=[UserPreset(id='mine1', name='Slots',
                                                        ruleset=RuleSet(encumbrance='slots'))]))
    data = _data(clients['alice'], f'/campaigns/{cid}/rules')
    assert all(set(p['ruleset']) == set(RuleSet.model_fields) for p in data['presets'])
    assert data['presets'][-1]['ruleset']['slot_str_modifier'] is False
    assert set(data['ruleset']) == set(RuleSet.model_fields)
