"""A Dolmenwood campaign on a server offering both games (3r fix wave): a
member's sheet loads with its party stash (C1), the Mentor lesson is not
capped by OSE's standard spell-book limit (I2), research of an approved own
spell writes it into a book (I1), and a failed study bars all learning of
that spell until the next Level (A79)."""
import pytest
from fastapi.testclient import TestClient

from aose.campaigns.awards import AwardsService
from aose.campaigns.service import CampaignService
from aose.characters.database import HostedCharacters
from aose.characters.storage import load_character, new_character_id, save_character
from aose.engine.spell_sources import starting_book_source
from aose.models import (
    CharacterSpec, ClassEntry, CoinStack, ItemInstance, RuleSet, StorageLocation,
)
from aose.web.app import create_app
from aose.web.auth.config import AuthConfig
from aose.web.auth.verify import FakeVerifier, VerifiedUser
from tests.conftest import create_campaign_as, give_username, request_join_as
from tests.test_campaign_routes import ROOT, complete_created_character

SPA = {'X-AOSE-SPA': '1', 'Accept': 'application/json'}
ABILITIES = {"STR": 10, "INT": 13, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10}


@pytest.fixture
def both(tmp_path):
    """An auth-on app offering every game pack (OSE and Dolmenwood)."""
    whitelist = tmp_path / 'whitelist.txt'
    whitelist.write_text('bob@example.org\neve@example.org', encoding='utf-8')
    cfg = AuthConfig(session_secret='dw-campaign-tests', whitelist_path=whitelist,
                     users_root=tmp_path / 'users', firebase_project_id='demo',
                     firebase_api_key='k', firebase_auth_domain='demo.firebaseapp.com',
                     use_emulator=True, emulator_host='localhost:9099', cookie_secure=False)
    tokens = {name: VerifiedUser(uid=f'uid-{name}', email=f'{name}@example.org', email_verified=True)
              for name in ('bob', 'eve')}
    app = create_app(auth_config=cfg, auth_verifier=FakeVerifier(tokens),
                     examples_dir=ROOT / 'examples')
    assert app.state.games.is_available('dolmenwood')
    clients = {name: TestClient(app, follow_redirects=False) for name in tokens}
    for name, client in clients.items():
        assert client.post('/login/session', json={'idToken': name}).status_code == 200
        give_username(app.state.database, f'uid-{name}', name.capitalize())
    return app, clients


class Wood:
    def __init__(self, app, clients, cid, character_id, aid):
        self.app, self.cid, self.character_id, self.aid = app, cid, character_id, aid
        self.bob, self.eve = clients['bob'], clients['eve']
        self.data = app.state.games.get('dolmenwood')
        self.owner = HostedCharacters(app.state.database, 'uid-eve', games=app.state.games)
        self.awards = AwardsService(app.state.database, self.data)

    def spec(self):
        return load_character(self.character_id, self.owner)

    def save(self, spec):
        save_character(self.character_id, spec, self.owner)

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


STARTING = ['fairy_servant', 'ingratiate', 'ventriloquism']    # Charms of the Fey Court


def _magician(data, level=1):
    """A magician who knows her starting book's three spells, carrying that
    book and two blank ones (DPB p72, p116)."""
    return CharacterSpec(
        name='Hollin', abilities=ABILITIES, race_id='human', alignment='neutral',
        classes=[ClassEntry(class_id='magician', level=level, hp_rolls=[2] * level,
                            spellbook=list(STARTING))],
        spell_sources=[starting_book_source(data.classes['magician'], 0, data)],
        items=[ItemInstance(instance_id=f'blank{n}', catalog_id='spell_book_blank')
               for n in (1, 2)],
        coins=[CoinStack(denom='gp', count=5000, location=StorageLocation(kind='stashed'))],
        ruleset=RuleSet(game='dolmenwood'))


@pytest.fixture
def wood(both):
    app, clients = both
    service = CampaignService(app.state.database, app.state.games)
    cid = create_campaign_as(service, 'uid-bob', 'The Wood', 'Bob', game='dolmenwood')['id']
    token = service.invite(cid, 'uid-bob')['token']
    service.review_join(cid, 'uid-bob', request_join_as(service, token, 'uid-eve', 'Eve')['id'], True)
    owner = HostedCharacters(app.state.database, 'uid-eve', games=app.state.games)
    character_id = new_character_id()
    save_character(character_id, _magician(app.state.games.get('dolmenwood')), owner)
    complete_created_character(app, cid, 'uid-eve', character_id)
    with app.state.database.connect() as conn:
        aid = conn.execute('SELECT id FROM assignments WHERE character_id=?',
                           (character_id,)).fetchone()['id']
    return Wood(app, clients, cid, character_id, aid)


# ── C1: the member's sheet, with the party stash ─────────────────────────

def test_a_dolmenwood_members_sheet_loads_with_its_party_stash(wood):
    page = wood.eve.get(f'/character/{wood.character_id}', headers=SPA)
    assert page.status_code == 200, page.text
    stash = page.json()['data']['party_stash']
    assert stash is not None and stash['campaign'] == 'The Wood'
    assert wood.eve.get(f'/character/{wood.character_id}').status_code == 200


# ── I2: a Mentor lesson is not capped by OSE's standard spell-book limit ──

def test_a_mentor_lesson_in_a_dolmenwood_campaign(wood):
    assert wood.spec().classes[0].spellbook == STARTING            # created knowing three
    r = wood.post('/spells/learn', class_id='magician', spell_id='firelight',
                  book='new', book_name='Embers', language='woldish')
    assert r.status_code == 303, r.text
    spec = wood.spec()
    assert spec.classes[0].spellbook == [*STARTING, 'firelight']
    assert [e.spell_id for e in spec.spell_sources[1].entries] == ['firelight']


# ── I1: research of an approved own spell succeeds into a book ────────────

def _roll(monkeypatch, value):
    monkeypatch.setattr('aose.engine.research.roll', lambda dice, rng=None: value)


def _approved_own_spell(wood):
    r = wood.post('/custom-spells', class_id='magician', name='Fen Ward', level='1',
                  description='A ring of marsh mist.')
    assert r.status_code == 303, r.text
    cs = wood.spec().custom_spells[0]
    wood.awards.research(wood.cid, 'uid-bob', wood.aid, cs.id, 'approve', wood.revision(), 'op1',
                         level=1, fail_at_or_below=1)
    assert wood.spec().custom_spells[0].status == 'approved'
    return cs


def test_research_of_an_approved_own_spell_succeeds_into_a_new_book(wood, monkeypatch):
    cs = _approved_own_spell(wood)
    assert wood.post('/research/start', class_id='magician', spell_id=cs.id).status_code == 303
    project = wood.spec().research[0]
    assert wood.post(f'/research/{project.id}/pay', weeks='1').status_code == 303
    _roll(monkeypatch, 6)
    r = wood.post(f'/research/{project.id}/pay', weeks='1', book='new', book_name='Fen Lore',
                  language='woldish')
    assert r.status_code == 303, r.text
    spec = wood.spec()
    assert spec.research[0].outcome == 'succeeded'
    assert spec.classes[0].spellbook == [*STARTING, cs.id]
    book = next(s for s in spec.spell_sources if s.name == 'Fen Lore')
    assert [e.spell_id for e in book.entries] == [cs.id]
    assert sum(c.count for c in spec.coins if c.denom == 'gp') == 4000      # DPB p78: 1,000gp a Rank


def test_an_unapproved_own_spell_is_refused_in_a_book(wood):
    """The campaign guard admits an own spell into a book only once approved."""
    from aose.models.character import SpellSourceEntry
    r = wood.post('/custom-spells', class_id='magician', name='Fen Ward', level='1',
                  description='A ring of marsh mist.')
    assert r.status_code == 303, r.text
    spec = wood.spec()
    cs = spec.custom_spells[0]
    spec.spell_sources[0].entries.append(SpellSourceEntry(spell_id=cs.id))
    with pytest.raises(Exception, match="referee's approval"):
        wood.save(spec)


# ── M7: the referee's research section speaks the game's terms ────────────

def test_the_referees_research_section_says_rank(wood):
    from tests.conftest import page_markup
    wood.post('/custom-spells', class_id='magician', name='Fen Ward', level='1',
              description='A ring of marsh mist.')
    html = page_markup(wood.bob.get(f'/campaigns/{wood.cid}/characters/{wood.aid}').text)
    section = html[html.index('aria-label="Spell research"'):]
    assert 'Magician · Rank 1' in section
    assert '>Rank<select name="level"' in section
    assert 'setting its Rank' in section
    assert ' · level ' not in section and '>Level<' not in section
