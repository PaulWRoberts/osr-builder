"""No magic in the shop: a live, campaign-wide restriction set by the referee.

When on, a campaign character's sheet shop offers no magic items (potions,
scrolls, rings, ...), no Enchant tab and no Scribe tab, for buying and adding
alike: magic reaches the party only through GM awards. Like Strict Mode it is
not a rule, so toggling it never bumps ``rules_revision``. Outside an active
campaign (and in local, auth-off mode) the shop is unrestricted.
"""
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.data.loader import GameData
from aose.engine import acquire
from aose.models.acquisition import AcquisitionLine
from aose.web.app import create_app
from tests.test_campaign_routes import csrf, hosted  # noqa: F401
from tests.test_campaign_strict import _payload, _stamp, _unchanged_rules_form, referee_and_player  # noqa: F401
from aose.paths import game_dir

ROOT = Path(__file__).resolve().parents[1]
POTION = 'potion_clairaudience'
SCROLL = 'scroll_of_protection_from_elementals'


@pytest.fixture(scope='module')
def data():
    return GameData.load(game_dir("ose"))


def _thorin():
    from aose.models import CharacterSpec, ClassEntry
    return CharacterSpec(
        name='Thorin', race_id='human', alignment='neutral',
        abilities={'STR': 13, 'INT': 10, 'WIS': 10, 'DEX': 10, 'CON': 10, 'CHA': 10},
        classes=[ClassEntry(class_id='fighter', hp_rolls=[8])])


def _shop_ids(catalog):
    return {row['id'] if isinstance(row, dict) else row.id
            for category in (catalog['shop'] if isinstance(catalog, dict) else catalog.shop)
            for row in (category['items'] if isinstance(category, dict) else category.items)}


def _set_no_magic_shop(client, campaign_id, closed):
    form = _unchanged_rules_form(client, campaign_id)
    if closed:
        form['no_magic_shop'] = 'on'
    return client.post(f'/campaigns/{campaign_id}/rules', data=form)


def _line(**kwargs):
    return json.dumps(AcquisitionLine(**kwargs).model_dump(mode='json'))


# ── engine ───────────────────────────────────────────────────────────────

def test_closed_sheet_context_drops_magic_from_catalog(data):
    spec = _thorin()
    open_catalog = acquire.catalog(data, acquire.sheet_context(spec, data))
    closed_catalog = acquire.catalog(data, acquire.sheet_context(spec, data, strict_shop=True))
    assert {POTION, SCROLL} <= _shop_ids(open_catalog)
    assert open_catalog.tabs == ['shop', 'enchant', 'scribe', 'treasure']
    closed_ids = _shop_ids(closed_catalog)
    assert not any(acquire._is_magic(data.items[i]) for i in closed_ids)
    assert {'torch', 'sword'} <= closed_ids
    assert closed_catalog.tabs == ['shop', 'treasure']
    assert closed_catalog.enchant == [] and closed_catalog.scribe is None
    assert closed_catalog.modes == ['buy', 'add']


@pytest.mark.parametrize('mode', ['buy', 'add'])
@pytest.mark.parametrize('line', [
    AcquisitionLine(kind='catalog', catalog_id=POTION),
    AcquisitionLine(kind='catalog', catalog_id=SCROLL),
    AcquisitionLine(kind='enchanted', catalog_id='sword', enchantment_id='generic_plus_1'),
    AcquisitionLine(kind='spell_source', source_kind='scroll', caster_type='arcane'),
], ids=['potion', 'scroll', 'enchanted', 'spell_source'])
def test_closed_sheet_context_refuses_magic(data, line, mode):
    context = acquire.sheet_context(_thorin(), data, strict_shop=True)
    with pytest.raises(acquire.AcquisitionError):
        acquire.validate(line, data, context, mode)


def test_strict_shop_still_sells_mundane_gear_and_takes_notes(data):
    context = acquire.sheet_context(_thorin(), data, strict_shop=True)
    acquire.validate(AcquisitionLine(kind='catalog', catalog_id='sword'), data, context, 'buy')
    acquire.validate(AcquisitionLine(kind='possession', text='a bronze key'), data, context, 'add')


@pytest.mark.parametrize('line', [
    AcquisitionLine(kind='catalog', catalog_id='sword'),
    AcquisitionLine(kind='gem', value=50),
    AcquisitionLine(kind='jewellery', value=200),
], ids=['item', 'gem', 'jewellery'])
def test_strict_shop_closes_free_additions(data, line):
    """The referee records finds from the award page: a player adds nothing
    free but a note (decided 2026-12-14)."""
    context = acquire.sheet_context(_thorin(), data, strict_shop=True)
    with pytest.raises(acquire.AcquisitionDisabled):
        acquire.validate(line, data, context, 'add')


def test_rules_summary_lists_the_restriction(data):
    from aose.models import RuleSet
    from aose.web.settings_routes import ruleset_summary_view

    def restrictions(**kwargs):
        rows = ruleset_summary_view(RuleSet(), data, **kwargs)
        return next((r['items'] for r in rows if r['group'] == 'Campaign restrictions'), None)

    assert restrictions(strict=False, no_magic_shop=True) == ['Strict Mode off', 'Strict shop']
    assert restrictions(strict=True, no_magic_shop=False) == ['Strict Mode on']
    assert restrictions() is None


# ── campaign service and routes ──────────────────────────────────────────

def test_gm_toggle_applies_live_to_player_shop(referee_and_player):
    app, clients, service, cid, thorin = referee_and_player
    alice, bob = clients['alice'], clients['bob']
    with app.state.database.connect() as conn:
        before = conn.execute('SELECT rules_revision FROM campaigns WHERE id=?', (cid,)).fetchone()[0]

    acquisition = _payload(bob, f'/character/{thorin}')['data']['acquisition']
    assert POTION in _shop_ids(acquisition) and 'scribe' in acquisition['tabs']

    assert _set_no_magic_shop(alice, cid, True).status_code == 303
    assert service.magic_shop_closed_for_character(thorin) is True
    rules = _payload(alice, f'/campaigns/{cid}/rules')['data']
    assert rules['campaign']['no_magic_shop'] is True
    assert rules['campaign']['rules_revision'] == before
    assert 'no_magic_shop' not in rules['campaign']['ruleset']

    acquisition = _payload(bob, f'/character/{thorin}')['data']['acquisition']
    assert POTION not in _shop_ids(acquisition) and SCROLL not in _shop_ids(acquisition)
    assert acquisition['tabs'] == ['shop', 'treasure']
    for line, mode in [(_line(kind='catalog', catalog_id=POTION), 'add'),
                       (_line(kind='catalog', catalog_id=POTION), 'buy'),
                       (_line(kind='enchanted', catalog_id='sword', enchantment_id='generic_plus_1'), 'add')]:
        response = bob.post(f'/character/{thorin}/acquire',
                            data={'csrf': csrf(bob), 'line': line, 'mode': mode, **_stamp(bob, thorin)})
        assert response.status_code in (400, 403), response.text
    # Strict shop: no free additions but a note; the coin form is closed too.
    response = bob.post(f'/character/{thorin}/acquire',
                        data={'csrf': csrf(bob), 'line': _line(kind='catalog', catalog_id='torch'),
                              'mode': 'add', **_stamp(bob, thorin)})
    assert response.status_code == 403, response.text
    response = bob.post(f'/character/{thorin}/coins/add',
                        data={'csrf': csrf(bob), 'denom': 'gp', 'count': '100', **_stamp(bob, thorin)})
    assert response.status_code == 403, response.text
    response = bob.post(f'/character/{thorin}/acquire',
                        data={'csrf': csrf(bob), 'line': _line(kind='possession', text='a bronze key'),
                              'mode': 'add', **_stamp(bob, thorin)})
    assert response.status_code == 303, response.text
    assert _payload(bob, f'/character/{thorin}')['data']['acquisition']['free_adds'] is False

    # The player's read-only rules digest shows it.
    summary = _payload(bob, f'/campaigns/{cid}/rules')['data']['rules_summary']
    assert 'Strict shop' in next(r for r in summary if r['group'] == 'Campaign restrictions')['items']

    assert _set_no_magic_shop(alice, cid, False).status_code == 303
    assert POTION in _shop_ids(_payload(bob, f'/character/{thorin}')['data']['acquisition'])


def test_campaign_creation_stores_restriction(hosted):  # noqa: F811
    app, clients = hosted
    alice = clients['alice']
    response = alice.post('/campaigns', data={'csrf': csrf(alice), 'name': 'Dry Keep',
                                              'no_magic_shop': 'on'})
    assert response.status_code == 303, response.text
    cid = response.headers['location'].rsplit('/', 1)[-1]
    assert _payload(alice, f'/campaigns/{cid}/rules')['data']['campaign']['no_magic_shop'] is True
    response = alice.post('/campaigns', data={'csrf': csrf(alice), 'name': 'Wet Keep'})
    other = response.headers['location'].rsplit('/', 1)[-1]
    assert _payload(alice, f'/campaigns/{other}/rules')['data']['campaign']['no_magic_shop'] is False


def test_player_cannot_set_restriction(referee_and_player):
    from aose.campaigns.service import CampaignError
    app, clients, service, cid, thorin = referee_and_player
    bob = clients['bob']
    form = _unchanged_rules_form(bob, cid)
    form['no_magic_shop'] = 'on'
    assert bob.post(f'/campaigns/{cid}/rules', data=form).status_code == 403
    with pytest.raises(CampaignError) as refused:
        service.set_no_magic_shop(cid, 'uid-bob', True)
    assert refused.value.status == 403
    assert service.magic_shop_closed_for_character(thorin) is False


def test_unassigned_or_archived_character_shop_is_open(referee_and_player):
    app, clients, service, cid, thorin = referee_and_player
    service.set_no_magic_shop(cid, 'uid-alice', True)
    assert service.magic_shop_closed_for_character('no-such-character') is False
    with app.state.database.transaction() as conn:
        conn.execute("UPDATE campaigns SET status='archived' WHERE id=?", (cid,))
    assert service.magic_shop_closed_for_character(thorin) is False
    acquisition = _payload(clients['bob'], f'/character/{thorin}')['data']['acquisition']
    assert POTION in _shop_ids(acquisition)


def test_local_mode_shop_is_open(tmp_path):
    from aose.characters.storage import list_character_ids
    characters = tmp_path / 'characters'
    client = TestClient(create_app(data_dir=game_dir("ose"), characters_dir=characters,
                                   drafts_dir=tmp_path / 'drafts', examples_dir=ROOT / 'examples',
                                   settings_path=tmp_path / 'settings.json'), follow_redirects=False)
    character_id = list_character_ids(characters)[0]
    acquisition = _payload(client, f'/character/{character_id}')['data']['acquisition']
    assert POTION in _shop_ids(acquisition)
    assert acquisition['tabs'] == ['shop', 'enchant', 'scribe', 'treasure']


# ── hosted DB migration ──────────────────────────────────────────────────

def test_older_database_gains_the_column(tmp_path):
    from aose.characters.database import Database
    from tests.test_shape_migration import seed_old_shape_db
    db = seed_old_shape_db(tmp_path)
    Database(db)
    Database(db)  # idempotent: no second ALTER
    with sqlite3.connect(db) as conn:
        columns = [row[1] for row in conn.execute('PRAGMA table_info(campaigns)')]
        values = {row[0] for row in conn.execute('SELECT no_magic_shop FROM campaigns')}
    assert columns.count('no_magic_shop') == 1
    assert values == {0}   # existing campaigns keep an unrestricted shop
