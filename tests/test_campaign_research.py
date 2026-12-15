"""The referee approves or declines a player's new spell (3r Task 5): the
campaign operation and its receipt, the save guard that refuses a forged
approval, and the campaign projection. Bob referees; Eve plays (an OSE
campaign, Strict Mode off)."""
import re

import pytest

from aose.campaigns.awards import AwardsService
from aose.campaigns.content import CampaignContentError
from aose.campaigns.projection import campaign_spec
from aose.campaigns.service import CampaignError, CampaignService
from aose.characters.database import HostedCharacters
from aose.characters.storage import load_character, new_character_id, save_character
from aose.data.loader import GameData
from aose.engine.custom_spells import write
from aose.models import (
    CharacterSpec, ClassEntry, CoinStack, CustomSpell, ResearchProject, RuleSet, StorageLocation,
)
from aose.paths import game_dir
from tests.conftest import create_campaign_as, request_join_as
from tests.test_campaign_routes import complete_created_character, csrf, hosted  # noqa: F401

SPA = {'X-AOSE-SPA': '1', 'Accept': 'application/json'}
ABILITIES = {"STR": 10, "INT": 13, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10}


@pytest.fixture(scope="module")
def ose():
    return GameData.load(game_dir("ose"))


class Campaign:
    def __init__(self, app, clients, cid, character_id, assignment_id, data):
        self.app, self.cid, self.character_id, self.aid = app, cid, character_id, assignment_id
        self.bob, self.eve = clients['bob'], clients['eve']
        self.owner = HostedCharacters(app.state.database, 'uid-eve', games=app.state.games)
        self.awards = AwardsService(app.state.database, data)

    def spec(self):
        return load_character(self.character_id, self.owner)

    def revision(self):
        with self.app.state.database.connect() as conn:
            return conn.execute('SELECT revision FROM characters WHERE id=?',
                                (self.character_id,)).fetchone()['revision']

    def stamp(self):
        page = self.eve.get(f'/character/{self.character_id}', headers=SPA).json()
        version = page['versions'][self.character_id]
        return {'revision': version['revision'], 'character_identity': version['identity']}

    def post(self, path, **form):
        return self.eve.post(f'/character/{self.character_id}{path}', data={**self.stamp(), **form})

    def propose(self, name='Ember Ward', level=1):
        r = self.post('/custom-spells', class_id='magic_user', name=name, level=str(level),
                      description='A ring of warm air.')
        assert r.status_code == 303, r.text
        return next(cs for cs in self.spec().custom_spells if cs.name == name)

    def rule(self, cs_id, action, op, **kw):
        return self.awards.research(self.cid, 'uid-bob', self.aid, cs_id, action,
                                    self.revision(), op, **kw)


@pytest.fixture
def campaign(hosted, ose):  # noqa: F811
    app, clients = hosted
    service = CampaignService(app.state.database, app.state.games)
    cid = create_campaign_as(service, 'uid-bob', 'The Black March', 'Bob')['id']
    token = service.invite(cid, 'uid-bob')['token']
    service.review_join(cid, 'uid-bob', request_join_as(service, token, 'uid-eve', 'Eve')['id'], True)
    owner = HostedCharacters(app.state.database, 'uid-eve')
    character_id = new_character_id()
    spec = CharacterSpec(
        name='Wren', abilities=ABILITIES, race_id='human', alignment='neutral',
        classes=[ClassEntry(class_id='magic_user', level=3, hp_rolls=[3, 3, 3])],
        coins=[CoinStack(denom='gp', count=5000, location=StorageLocation(kind='stashed'))],
        ruleset=RuleSet())
    save_character(character_id, spec, owner)
    complete_created_character(app, cid, 'uid-eve', character_id)
    with app.state.database.connect() as conn:
        aid = conn.execute('SELECT id FROM assignments WHERE character_id=?',
                           (character_id,)).fetchone()['id']
    return Campaign(app, clients, cid, character_id, aid, ose)


def _status(fn, expected):
    with pytest.raises(CampaignError) as error:
        fn()
    assert error.value.status == expected


def test_proposal_waits_for_the_referee(campaign):
    cs = campaign.propose()
    assert (cs.status, cs.approved_by) == ('proposed', '')
    r = campaign.post('/research/start', class_id='magic_user', spell_id=cs.id)
    assert r.status_code == 400 and "referee's approval" in r.text
    panel = campaign.eve.get(f'/character/{campaign.character_id}', headers=SPA).json()['data']['research']
    assert panel['in_campaign'] is True
    assert panel['custom_spells'][0]['status_text'] == 'Awaiting the referee'


def test_referee_approves_with_level_and_failure(campaign):
    cs = campaign.propose()
    receipt = campaign.rule(cs.id, 'approve', 'op1', level=2, fail_at_or_below=25, note='Fine')
    got = campaign.spec().custom_spells[0]
    assert (got.status, got.level, got.fail_at_or_below, got.approved_by, got.referee_note) == (
        'approved', 2, 25, 'Bob', 'Fine')
    assert receipt['kind'] == 'research'
    assert receipt['recipients'][0]['details']['research'] == [
        {'spell': 'Ember Ward', 'action': 'approve', 'level': 2, 'failure': '25%'}]
    assert 'Fine' not in str(receipt)                          # the note is the player's sheet's
    # Research now starts at the referee's terms, and runs to the end in the campaign.
    assert campaign.post('/research/start', class_id='magic_user', spell_id=cs.id).status_code == 303
    project = campaign.spec().research[0]
    assert (project.weeks, project.gp, project.die, project.fail_at_or_below) == (4, 2000, 100, 25)


def test_referee_approves_over_http_and_the_page_shows_the_section(campaign):
    cs = campaign.propose()
    url = f'/campaigns/{campaign.cid}/characters/{campaign.aid}'
    page = campaign.bob.get(url, headers=SPA).json()['data']
    spell = page['custom_spells'][0]
    assert (spell['name'], spell['class_name'], spell['max_level']) == ('Ember Ward', 'Magic-User', 6)
    assert 'referee_note' not in spell and spell['approve_id'] != spell['decline_id']
    assert page['research_failure'] == {'die': 100, 'minimum': 15}
    r = campaign.bob.post(url + '/research', data={
        'csrf': csrf(campaign.bob), 'custom_id': cs.id, 'action': 'approve',
        'revision': str(campaign.revision()), 'operation_id': spell['approve_id'],
        'level': '1', 'failure': '20', 'note': 'Granted'})
    assert r.status_code == 303 and r.headers['location'].startswith('/campaigns/receipts/')
    receipt = campaign.bob.get(r.headers['location'], headers=SPA).json()['data']['receipt']
    assert receipt['kind'] == 'research'
    assert campaign.spec().custom_spells[0].fail_at_or_below == 20
    # The player's view of the campaign page carries no ruling forms.
    assert campaign.eve.get(url, headers=SPA).json()['data']['custom_spells'] == []


def test_failure_below_the_minimum_is_refused(campaign):
    cs = campaign.propose()
    _status(lambda: campaign.rule(cs.id, 'approve', 'op1', fail_at_or_below=10), 400)
    _status(lambda: campaign.rule(cs.id, 'approve', 'op2', level=7), 400)
    _status(lambda: campaign.rule(cs.id, 'fly', 'op3'), 400)
    assert campaign.spec().custom_spells[0].status == 'proposed'


def test_referee_declines_with_a_note(campaign):
    cs = campaign.propose()
    receipt = campaign.rule(cs.id, 'decline', 'op1', note='Too strong')
    got = campaign.spec().custom_spells[0]
    assert (got.status, got.referee_note, got.approved_by) == ('declined', 'Too strong', '')
    assert receipt['recipients'][0]['details']['research'][0]['action'] == 'decline'
    r = campaign.post('/research/start', class_id='magic_user', spell_id=cs.id)
    assert r.status_code == 400


def test_only_the_referee_rules(campaign):
    cs = campaign.propose()
    _status(lambda: campaign.awards.research(campaign.cid, 'uid-eve', campaign.aid, cs.id,
                                             'approve', campaign.revision(), 'op1'), 403)


def test_owner_cannot_forge_an_approval(campaign):
    cs = campaign.propose()
    spec = campaign.spec()
    spec.custom_spells[0] = cs.model_copy(update={'status': 'approved', 'approved_by': 'Bob'})
    with pytest.raises(CampaignContentError, match='Only the referee'):
        save_character(campaign.character_id, spec, campaign.owner)
    # A forged approval POSTed to the referee's route by the player is refused too.
    url = f'/campaigns/{campaign.cid}/characters/{campaign.aid}/research'
    r = campaign.eve.post(url, data={'csrf': csrf(campaign.eve), 'custom_id': cs.id,
                                     'action': 'approve', 'revision': str(campaign.revision()),
                                     'operation_id': 'forged', 'level': '1', 'failure': '15'})
    assert r.status_code in (403, 404)
    assert campaign.spec().custom_spells[0].status == 'proposed'
    # Nor can an approved spell's terms be changed by hand.
    campaign.rule(cs.id, 'approve', 'op1', fail_at_or_below=40)
    spec = campaign.spec()
    spec.custom_spells[0] = spec.custom_spells[0].model_copy(update={'fail_at_or_below': 15})
    with pytest.raises(CampaignContentError, match='Only the referee'):
        save_character(campaign.character_id, spec, campaign.owner)


def test_owner_cannot_forge_research_terms(campaign):
    cs = campaign.propose()
    campaign.rule(cs.id, 'approve', 'op1', fail_at_or_below=40)
    spec = campaign.spec()
    spec.research.append(ResearchProject(id='a' * 12, kind='spell', class_id='magic_user',
                                         spell_ids=[cs.id], weeks=2, gp=1000, die=100,
                                         fail_at_or_below=15))
    with pytest.raises(CampaignContentError, match="research project"):
        save_character(campaign.character_id, spec, campaign.owner)


def test_owner_edit_returns_an_approved_spell_to_proposed(campaign):
    cs = campaign.propose()
    campaign.rule(cs.id, 'approve', 'op1', level=2, note='Fine')
    r = campaign.post(f'/custom-spells/{cs.id}', name='Ember Ward', level='2',
                      description='A ring of hot air.')
    assert r.status_code == 303
    got = campaign.spec().custom_spells[0]
    assert (got.status, got.approved_by, got.referee_note) == ('proposed', '', '')


def test_guard_admits_a_researched_custom_spell_only_when_approved(campaign, monkeypatch):
    cs = campaign.propose()
    spec = campaign.spec()
    spec.classes[0].spellbook.append(cs.id)                      # learned without approval
    with pytest.raises(CampaignContentError, match="referee's approval"):
        save_character(campaign.character_id, spec, campaign.owner)
    campaign.rule(cs.id, 'approve', 'op1')
    assert campaign.post('/research/start', class_id='magic_user', spell_id=cs.id).status_code == 303
    pid = campaign.spec().research[0].id
    monkeypatch.setattr('aose.engine.research.roll', lambda dice, rng=None: 90)
    r = campaign.post(f'/research/{pid}/pay', weeks='2', weeks_done='0')
    assert r.status_code == 303, r.text
    spec = campaign.spec()
    assert spec.classes[0].spellbook == [cs.id] and spec.research[0].outcome == 'succeeded'
    assert sum(c.count for c in spec.coins if c.denom == 'gp') == 4000


def test_self_approved_spell_needs_the_referee_in_a_campaign(campaign, ose):
    spec = campaign.spec()
    cs = write(spec, ose, 'magic_user', name='Old Notes', level=1, description='d',
               in_campaign=False)                               # written before joining
    assert (cs.status, cs.approved_by) == ('approved', '')
    save_character(campaign.character_id, spec, campaign.owner)  # not a referee approval
    r = campaign.post('/research/start', class_id='magic_user', spell_id=cs.id)
    assert r.status_code == 400 and "referee's approval" in r.text
    panel = campaign.eve.get(f'/character/{campaign.character_id}', headers=SPA).json()['data']['research']
    assert panel['custom_spells'][0]['status_text'] == "Needs the referee's approval"


def test_projection_carries_custom_spells_without_the_note():
    cs = CustomSpell(id='custom_' + 'b' * 12, class_id='magic_user', name='Ember Ward', level=1,
                     description='d', status='approved', approved_by='Bob',
                     referee_note='Fine', fail_at_or_below=20)
    project = ResearchProject(id='c' * 12, kind='spell', class_id='magic_user',
                              spell_ids=[cs.id], weeks=2, gp=1000, die=100, fail_at_or_below=20,
                              weeks_done=1, gp_paid=500)
    spec = CharacterSpec(
        name='Wren', abilities=ABILITIES, race_id='human', alignment='neutral',
        classes=[ClassEntry(class_id='magic_user', level=3, hp_rolls=[3, 3, 3],
                            study_failed={'magic_user_esp': 1})],
        custom_spells=[cs], research=[project])
    p = campaign_spec(spec)
    assert p.custom_spells[0].referee_note == ''
    assert p.custom_spells[0].model_copy(update={'referee_note': 'Fine'}) == cs
    assert p.research == spec.research
    assert p.classes[0].study_failed == {'magic_user_esp': 1}
