"""Referee XP: the XP for Defeated Monsters / magic items tables (Referee's
Tome pp10–11), monster encounters split into awards (retainers included),
pending treasure returned to base, and the Maximum XP in One Session cap
(Player's Book p91)."""
import json
import uuid

import pytest

from aose.engine import xp_awards
from aose.engine.xp_awards import encounter_xp, magic_item_xp, monster_xp, parse_hd
from aose.paths import game_dir
from tests.test_campaign_routes import _treasure_campaign, csrf, hosted  # noqa: F401

SPA = {'X-AOSE-SPA': '1', 'Accept': 'application/json'}


# ── the tables ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize('text,expected', [
    ('½', 5), ('1/2', 5), ('<1', 5), ('0', 5), ('1-1', 5),
    ('1', 10), ('1+1', 15), ('1+', 15), ('2', 20), ('2+2', 25),
    ('4*', 125),            # the book's giant scorpion: 75 + 50
    ('3+1**', 100),         # 50 + 2 × 25
    ('7', 450), ('7+3', 450), ('8+2', 650), ('10', 900), ('12+1', 1100),
    ('16', 1350), ('20', 2000), ('21', 2500), ('21+4*', 4500),
    ('22', 2750), ('25*', 3500 + 3000),   # +250 base and bonus per HD above 21
    ('HD 5+2*', 225 + 175),
])
def test_defeated_monster_table(text, expected):
    assert monster_xp(parse_hd(text)).each == expected


@pytest.mark.parametrize('text,peril', [('1', 15), ('6+', 450), ('8', 900), ('11', 1350), ('21', 2750)])
def test_extraordinary_peril_is_one_row_higher(text, peril):
    assert monster_xp(parse_hd(text), peril=True).each == peril


def test_bad_hit_dice_refused():
    for text in ('', 'big', '4d8', '3+x'):
        with pytest.raises(xp_awards.XpError):
            parse_hd(text)


def test_encounter_total_and_partial_award():
    priced = encounter_xp([{'name': 'Orc', 'hd': '1', 'count': 6},
                           {'name': 'Ogre', 'hd': '4+1', 'count': 1, 'peril': True}], 50)
    assert [m['xp'] for m in priced['monsters']] == [60, 175]
    assert (priced['subtotal'], priced['total']) == (235, 117)
    with pytest.raises(xp_awards.XpError):
        encounter_xp([{'hd': '1'}], 0)


def test_magic_item_table():
    assert magic_item_xp('shield', plus=1) == 250 and magic_item_xp('shield', plus=2) == 500
    assert magic_item_xp('ammunition', plus=1, count=20) == 500
    assert magic_item_xp('spell_scroll', spell_levels=4) == 400
    assert magic_item_xp('potion', count=3) == 750 and magic_item_xp('staff') == 5000
    with pytest.raises(xp_awards.XpError):
        magic_item_xp('sword')  # a sword needs its plus


def test_coin_value_and_even_split():
    assert xp_awards.coins_gp({'pp': 2, 'gp': 3, 'ep': 3, 'sp': 9, 'cp': 99}) == 16  # 10 + 3 + 1.5 + 0.9 + 0.99
    assert xp_awards.split_evenly(100, 3) == (33, 1)


def test_session_cap_one_level_per_session():
    from aose.data.loader import GameData
    from aose.engine.leveling import cap_session_xp
    from aose.models import CharacterSpec
    from tests.test_campaign_routes import ROOT
    game_data = GameData.load(game_dir('ose'))
    start = CharacterSpec.model_validate_json((ROOT / 'examples' / 'thorin.json').read_text())
    after = start.model_copy(deep=True)
    after.classes[0].xp = 9000          # fighter: 2nd at 2000, 3rd at 4000
    assert cap_session_xp(after, game_data, start) == 9000 - 3999
    assert after.classes[0].xp == 3999
    # a level-up not yet confirmed counts as the level the XP already reaches
    start.classes[0].xp = 2100
    after.classes[0].xp = 9000
    cap_session_xp(after, game_data, start)
    assert after.classes[0].xp == game_data.classes['fighter'].progression[4].xp_required - 1


# ── campaign flows ──────────────────────────────────────────────────────────

def _hire(app, aid, name='Gimli'):
    """Give the assignment's character a retainer (a copy of itself)."""
    from aose.models import CharacterSpec, Retainer
    with app.state.database.transaction() as conn:
        row = conn.execute('SELECT c.id,c.spec FROM assignments a JOIN characters c ON c.id=a.character_id '
                           'WHERE a.id=?', (aid,)).fetchone()
        spec = CharacterSpec.model_validate_json(row['spec'])
        hireling = spec.model_copy(deep=True)
        hireling.name, hireling.retainers = name, []
        rid = uuid.uuid4().hex
        spec.retainers.append(Retainer(id=rid, spec=hireling, loyalty=7))
        conn.execute('UPDATE characters SET spec=?,revision=revision+1 WHERE id=?',
                     (spec.model_dump_json(), row['id']))
    return rid


def _spec(app, aid):
    from aose.models import CharacterSpec
    with app.state.database.connect() as conn:
        row = conn.execute('SELECT c.spec FROM assignments a JOIN characters c ON c.id=a.character_id '
                           'WHERE a.id=?', (aid,)).fetchone()
    return CharacterSpec.model_validate_json(row['spec'])


def _confirm(client, location):
    cid, _, op = location.removeprefix('/campaigns/').split('/')
    response = client.post(f'/campaigns/{cid}/awards/{op}/confirm', data={'csrf': csrf(client)})
    assert response.status_code == 303, response.text
    return response.headers['location']


def test_monster_xp_splits_evenly_with_a_retainer(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, aid = _treasure_campaign(app)
    rid = _hire(app, aid)
    page = alice.get(f'/campaigns/{cid}/xp/monsters', headers=SPA)
    assert page.status_code == 200, page.text
    body = page.json()
    assert body['page'] == 'campaigns/monster_xp'
    keys = [p['key'] for p in body['data']['participants']]
    assert keys == [f'a:{aid}', f'r:{aid}:{rid}']
    assert body['data']['hd_table'][0] == {'label': 'Less than 1', 'base': 5, 'bonus': 1}

    response = alice.post(f'/campaigns/{cid}/xp/monsters', data={'timing': 'immediate',
        'csrf': csrf(alice), 'participant': keys, 'session_label': 'Session 1', 'partial_pct': '100',
        'monsters': json.dumps([{'name': 'Giant scorpion', 'hd': '4*', 'count': 2}])})
    assert response.status_code == 303, response.text
    preview = alice.get(response.headers['location'], headers=SPA).json()['data']['preview']
    assert preview['source']['kind'] == 'monsters' and preview['source']['total'] == 250
    assert 'Giant scorpion' in preview['reason'] and '125 each' in preview['reason'] and 'between 1 character and 1 retainer' in preview['reason']
    details = preview['recipients'][0]['details']
    assert details['base_xp'] == 125
    assert details['xp'][0]['delta'] == 137          # STR 16: +10%
    retainer, = details['retainers']
    assert (retainer['name'], retainer['base_xp'], retainer['xp'][0]['delta']) == ('Gimli', 125, 68)  # 62 +10%

    receipt = _confirm(alice, response.headers['location'])
    spec = _spec(app, aid)
    assert spec.classes[0].xp == 137 and spec.retainers[0].spec.classes[0].xp == 68
    shown = alice.get(receipt, headers=SPA).json()['data']['receipt']
    assert shown['source']['participants'] == ['Thorin', 'Gimli']


def test_monster_xp_refusals_are_toasts(hosted):
    app, clients = hosted
    alice, bob = clients['alice'], clients['bob']
    _, cid, aid = _treasure_campaign(app)
    base = {'csrf': csrf(alice), 'participant': [f'a:{aid}'], 'monsters': json.dumps([{'hd': 'huge'}])}
    refused = alice.post(f'/campaigns/{cid}/xp/monsters', data=base)
    assert refused.status_code == 400 and 'Hit Dice' in refused.json()['detail']
    nobody = alice.post(f'/campaigns/{cid}/xp/monsters', data={
        'csrf': csrf(alice), 'monsters': json.dumps([{'hd': '1'}])})
    assert nobody.status_code == 400
    assert bob.get(f'/campaigns/{cid}/xp/monsters').status_code == 404


def test_session_cap_spans_awards_with_the_same_label(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, aid = _treasure_campaign(app)

    def award(hd, count, label):
        response = alice.post(f'/campaigns/{cid}/xp/monsters', data={'timing': 'immediate',
            'csrf': csrf(alice), 'participant': [f'a:{aid}'], 'session_label': label,
            'monsters': json.dumps([{'name': 'Dragon', 'hd': hd, 'count': count}])})
        assert response.status_code == 303, response.text
        preview = alice.get(response.headers['location'], headers=SPA).json()['data']['preview']
        _confirm(alice, response.headers['location'])
        return preview['recipients'][0]['details']

    first = award('10', 2, 'Night one')        # 1800 → 1980 with +10%
    assert 'xp_lost' not in first and _spec(app, aid).classes[0].xp == 1980
    second = award('10', 3, 'Night one')       # would reach 4950: capped at 3999
    assert second['xp_lost'] == 4950 - 3999 and _spec(app, aid).classes[0].xp == 3999
    award('1', 1, 'Night two')                 # a new session: no cap from night one
    assert _spec(app, aid).classes[0].xp == 3999 + 11


def test_treasure_pending_until_returned_to_base(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, aid = _treasure_campaign(app)
    rid = _hire(app, aid)
    keys = [f'a:{aid}', f'r:{aid}:{rid}']
    entries = [{'kind': 'coins', 'label': 'Purse', 'coins': {'gp': 300, 'sp': 55}},
               {'kind': 'valuable', 'label': 'Ruby', 'gp': 500},
               {'kind': 'magic', 'label': 'Shield', 'item_type': 'shield', 'plus': 2, 'count': 1}]
    made = alice.post(f'/campaigns/{cid}/xp/treasure', data={
        'csrf': csrf(alice), 'name': 'Goblin hoard', 'participant': keys, 'entries': json.dumps(entries)})
    assert made.status_code == 303, made.text
    shelves = alice.get(f'/campaigns/{cid}/xp/treasure', headers=SPA).json()['data']
    haul, = shelves['pending']
    assert (haul['treasure_xp'], haul['magic_xp'], haul['total']) == (805, 0, 805)  # magic rule off
    assert _spec(app, aid).classes[0].xp == 0                                      # nothing yet

    # the optional rule counts the shield +2 (500 XP)
    from aose.campaigns.service import CampaignService
    CampaignService(app.state.database).set_magic_item_xp(cid, 'uid-alice', True)
    haul = alice.get(f'/campaigns/{cid}/xp/treasure', headers=SPA).json()['data']['pending'][0]
    assert (haul['magic_xp'], haul['total']) == (500, 1305)

    # only participants share it; the retainer stayed behind (dead, say)
    stranger = alice.post(f'/campaigns/{cid}/xp/treasure/{haul["id"]}/return', data={
        'csrf': csrf(alice), 'participant': ['a:nobody']})
    assert stranger.status_code == 400
    back = alice.post(f'/campaigns/{cid}/xp/treasure/{haul["id"]}/return', data={
        'csrf': csrf(alice), 'participant': [f'a:{aid}'], 'session_label': 'S1'})
    assert back.status_code == 303, back.text
    preview = alice.get(back.headers['location'], headers=SPA).json()['data']['preview']
    assert preview['source']['kind'] == 'treasure' and preview['recipients'][0]['details']['base_xp'] == 1305
    receipt = _confirm(alice, back.headers['location'])
    assert _spec(app, aid).classes[0].xp == 1435     # +10%
    shelves = alice.get(f'/campaigns/{cid}/xp/treasure', headers=SPA).json()['data']
    assert shelves['pending'] == [] and shelves['awarded'][0]['awarded_operation_id'] == receipt.rsplit('/', 1)[1]
    # editing or returning it again is refused
    again = alice.post(f'/campaigns/{cid}/xp/treasure/{haul["id"]}/return', data={
        'csrf': csrf(alice), 'participant': [f'a:{aid}']})
    assert again.status_code == 409

    # reversing the award puts the treasure back to pending
    page = alice.get(receipt, headers=SPA).json()['data']
    reversed_ = alice.post(f'/campaigns/{cid}/awards/{receipt.rsplit("/", 1)[1]}/reverse', data={
        'csrf': csrf(alice), 'reversal_id': page['reversal_id']})
    assert reversed_.status_code == 303, reversed_.text
    assert alice.get(f'/campaigns/{cid}/xp/treasure', headers=SPA).json()['data']['pending'][0]['id'] == haul['id']
    assert _spec(app, aid).classes[0].xp == 0


def test_treasure_haul_edit_and_delete(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, aid = _treasure_campaign(app)
    alice.post(f'/campaigns/{cid}/xp/treasure', data={
        'csrf': csrf(alice), 'name': 'Chest', 'participant': [f'a:{aid}'], 'entries': '[]'})
    haul = alice.get(f'/campaigns/{cid}/xp/treasure', headers=SPA).json()['data']['pending'][0]
    editor = alice.get(f'/campaigns/{cid}/xp/treasure/{haul["id"]}', headers=SPA).json()
    assert editor['page'] == 'campaigns/treasure_haul' and editor['data']['haul']['name'] == 'Chest'
    saved = alice.post(f'/campaigns/{cid}/xp/treasure/{haul["id"]}', data={
        'csrf': csrf(alice), 'revision': str(haul['revision']), 'name': 'Chest', 'participant': [f'a:{aid}'],
        'entries': json.dumps([{'kind': 'valuable', 'gp': 40}])})
    assert saved.status_code == 303, saved.text
    stale = alice.post(f'/campaigns/{cid}/xp/treasure/{haul["id"]}', data={
        'csrf': csrf(alice), 'revision': str(haul['revision']), 'name': 'Chest', 'participant': [f'a:{aid}']})
    assert stale.status_code == 409
    bad = alice.post(f'/campaigns/{cid}/xp/treasure', data={
        'csrf': csrf(alice), 'name': 'X', 'participant': [f'a:{aid}'],
        'entries': json.dumps([{'kind': 'magic', 'item_type': 'sword'}])})
    assert bad.status_code == 400 and 'plus' in bad.json()['detail']
    deleted = alice.post(f'/campaigns/{cid}/xp/treasure/{haul["id"]}/delete', data={'csrf': csrf(alice)})
    assert deleted.status_code == 303
    assert alice.get(f'/campaigns/{cid}/xp/treasure', headers=SPA).json()['data']['pending'] == []


def test_xp_pages_render(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, aid = _treasure_campaign(app)
    _hire(app, aid)
    alice.post(f'/campaigns/{cid}/xp/treasure', data={
        'csrf': csrf(alice), 'name': 'Chest', 'participant': [f'a:{aid}'],
        'entries': json.dumps([{'kind': 'magic', 'item_type': 'potion', 'count': 2}])})
    haul = alice.get(f'/campaigns/{cid}/xp/treasure', headers=SPA).json()['data']['pending'][0]
    for path, text in ((f'/campaigns/{cid}/xp/monsters', 'Monsters defeated'),
                       (f'/campaigns/{cid}/xp/treasure', 'Return to base'),
                       (f'/campaigns/{cid}/xp/treasure/new', 'Who helped recover it?'),
                       (f'/campaigns/{cid}/xp/treasure/{haul["id"]}', 'optional XP for magic items rule is off'),
                       (f'/campaigns/{cid}', 'Monster XP'),
                       (f'/campaigns/{cid}/rules', 'XP for magic items')):
        page = alice.get(path)
        assert page.status_code == 200, (path, page.text[:500])
        assert text in page.text, path


def test_training_takes_precedence_over_session_cap():
    from aose.data.loader import GameData
    from aose.engine.leveling import cap_session_xp, grant_xp
    from aose.models import CharacterSpec
    from tests.test_campaign_routes import ROOT
    game_data = GameData.load(game_dir('ose'))
    start = CharacterSpec.model_validate_json((ROOT / 'examples' / 'thorin.json').read_text())
    start.ruleset = start.ruleset.model_copy(update={'training': True})
    after = start.model_copy(deep=True)
    grant_xp(after, game_data, 9000)
    assert after.classes[0].xp == 2000                 # training stops it at the next level
    assert cap_session_xp(after, game_data, start) == 0


# ── treasure handed out by an award becomes pending treasure XP ─────────────

LOOT = [{'kind': 'gem', 'value': 100, 'count': 2, 'label': 'Rubies'},
        {'kind': 'enchanted', 'catalog_id': 'sword', 'enchantment_id': 'sword_plus_1', 'count': 1},
        {'kind': 'catalog', 'catalog_id': 'potion_clairvoyance', 'count': 1},
        {'kind': 'catalog', 'catalog_id': 'arrow', 'count': 20}]      # mundane: no XP


def _award_loot(client, cid, aid, finders, *, stash=False, treasure=True):
    data = {'csrf': csrf(client), 'recipient': aid, 'xp_mode': 'each', 'xp_amount': '0',
            'coin_mode': 'each', 'coin_gp': '250', 'coin_sp': '50', f'lines_{aid}': json.dumps(LOOT),
            'session_label': 'Delve'}
    if treasure:
        data.update({'treasure_xp': '1', 'treasure_name': 'Crypt hoard', 'treasure_participant': finders})
    response = client.post(f'/campaigns/{cid}/awards/preview', data=data)
    assert response.status_code == 303, response.text
    return response.headers['location']


def test_award_records_its_treasure_as_pending_xp(hosted):
    from aose.campaigns.service import CampaignService
    app, clients = hosted
    alice = clients['alice']
    _, cid, aid = _treasure_campaign(app)
    rid = _hire(app, aid)
    CampaignService(app.state.database).set_magic_item_xp(cid, 'uid-alice', True)
    allocate = alice.post(f'/campaigns/{cid}/awards/allocate', headers=SPA,
                          data={'csrf': csrf(alice), 'recipient': aid}).json()['data']
    assert [p['key'] for p in allocate['participants']] == [f'a:{aid}', f'r:{aid}:{rid}']

    finders = [f'a:{aid}', f'r:{aid}:{rid}']
    location = _award_loot(alice, cid, aid, finders)
    preview = alice.get(location, headers=SPA).json()['data']['preview']
    treasure = preview['pending_treasure']
    # 250 gp + 5 gp (50 sp) + 200 gp of rubies = 455; sword +1 500 + potion 250 = 750
    assert (treasure['treasure_xp'], treasure['magic_xp'], treasure['total']) == (455, 750, 1205)
    assert treasure['names'] == ['Thorin', 'Gimli'] and treasure['name'] == 'Crypt hoard'
    kinds = sorted((e['kind'], e.get('item_type', '')) for e in treasure['entries'])
    assert kinds == [('coins', ''), ('magic', 'potion'), ('magic', 'sword'), ('valuable', '')]

    loot_receipt = _confirm(alice, location)
    loot_id = loot_receipt.rsplit('/', 1)[1]
    assert _spec(app, aid).classes[0].xp == 0                 # the loot lands, not its XP
    haul, = alice.get(f'/campaigns/{cid}/xp/treasure', headers=SPA).json()['data']['pending']
    assert haul['found_operation_id'] == loot_id and haul['total'] == 1205
    assert [p['key'] for p in haul['participants']] == finders

    back = alice.post(f'/campaigns/{cid}/xp/treasure/{haul["id"]}/return', data={
        'csrf': csrf(alice), 'participant': finders, 'session_label': 'Delve'})
    xp_receipt = _confirm(alice, back.headers['location'])
    spec = _spec(app, aid)
    assert spec.classes[0].xp == 662 and spec.retainers[0].spec.classes[0].xp == 331   # 602 +10%; 301 +10%

    # the loot award can't be reversed while its treasure XP stands
    page = alice.get(loot_receipt, headers=SPA).json()['data']
    refused = alice.post(f'/campaigns/{cid}/awards/{loot_id}/reverse', data={
        'csrf': csrf(alice), 'reversal_id': page['reversal_id']})
    assert refused.status_code == 409
    xp_page = alice.get(xp_receipt, headers=SPA).json()['data']
    assert alice.post(f'/campaigns/{cid}/awards/{xp_receipt.rsplit("/", 1)[1]}/reverse', data={
        'csrf': csrf(alice), 'reversal_id': xp_page['reversal_id']}).status_code == 303
    assert alice.get(f'/campaigns/{cid}/xp/treasure', headers=SPA).json()['data']['pending'][0]['id'] == haul['id']


def test_reversing_the_loot_award_drops_its_pending_treasure(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, aid = _treasure_campaign(app)
    receipt = _confirm(alice, _award_loot(alice, cid, aid, [f'a:{aid}']))
    assert len(alice.get(f'/campaigns/{cid}/xp/treasure', headers=SPA).json()['data']['pending']) == 1
    page = alice.get(receipt, headers=SPA).json()['data']
    assert alice.post(f'/campaigns/{cid}/awards/{receipt.rsplit("/", 1)[1]}/reverse', data={
        'csrf': csrf(alice), 'reversal_id': page['reversal_id']}).status_code == 303
    assert alice.get(f'/campaigns/{cid}/xp/treasure', headers=SPA).json()['data']['pending'] == []


def test_award_without_treasure_xp_records_nothing(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, aid = _treasure_campaign(app)
    _confirm(alice, _award_loot(alice, cid, aid, [], treasure=False))
    assert alice.get(f'/campaigns/{cid}/xp/treasure', headers=SPA).json()['data']['pending'] == []
    refused = alice.post(f'/campaigns/{cid}/awards/preview', data={
        'csrf': csrf(alice), 'recipient': aid, 'xp_mode': 'each', 'xp_amount': '0', 'coin_gp': '5',
        'treasure_xp': '1'})
    assert refused.status_code == 400 and 'who helped' in refused.json()['detail']


def test_magic_item_table_rows_for_catalog_items():
    from aose.campaigns.treasure_xp import magic_type
    from aose.data.loader import GameData
    data = GameData.load(game_dir('ose'))
    row = lambda **e: magic_type(e, data)  # noqa: E731
    assert row(kind='item', catalog_id='potion_clairvoyance') == ('potion', 0, 0)
    assert row(kind='magic_item', catalog_id='wand_cold') == ('wand', 0, 0)
    assert row(kind='magic_item', catalog_id='staff_healing') == ('staff', 0, 0)
    assert row(kind='magic_item', catalog_id='rod_striking') == ('rod', 0, 0)
    assert row(kind='item', catalog_id='scroll_of_protection_from_undead') == ('protection_scroll', 0, 0)
    assert row(kind='item', catalog_id='rope') is None
    plate = next(e for e in data.enchantments.values() if e.kind == 'armor')
    assert row(kind='enchanted', catalog_id='plate_mail', enchantment_id=plate.id)[0] == 'plate_mail'
    assert row(kind='enchanted', catalog_id='leather_armor', enchantment_id=plate.id)[0] == 'leather_armour'
    spell = next(s for s in data.spells.values() if s.level == 3)
    assert row(kind='spell_source', source_kind='scroll', spell_ids=[spell.id]) == ('spell_scroll', 0, 3)
    assert row(kind='spell_source', source_kind='spellbook', spell_ids=[spell.id]) is None


def test_session_cap_uses_high_level_play_thresholds():
    from aose.data.loader import GameData
    from aose.engine.high_level import level_row
    from aose.engine.leveling import cap_session_xp
    from aose.models import CharacterSpec
    from tests.test_campaign_routes import ROOT
    game_data = GameData.load(game_dir('ose'))
    fighter = game_data.classes['fighter']
    start = CharacterSpec.model_validate_json((ROOT / 'examples' / 'thorin.json').read_text())
    start.race_id = 'human'  # no race level cap
    start.ruleset = start.ruleset.model_copy(update={'high_level_play': True})
    start.classes[0].level = 14
    start.classes[0].xp = level_row(fighter, 14).xp_required
    after = start.model_copy(deep=True)
    after.classes[0].xp = level_row(fighter, 20).xp_required
    assert cap_session_xp(after, game_data, start) > 0
    assert after.classes[0].xp == level_row(fighter, 16).xp_required - 1
    # without the rule, 14th is the top: no cap applies
    start.ruleset = start.ruleset.model_copy(update={'high_level_play': False})
    after = start.model_copy(deep=True)
    after.classes[0].xp = 10_000_000
    assert cap_session_xp(after, game_data, start) == 0


def test_award_reports_xp_withheld_by_training(hosted):
    from aose.campaigns.service import CampaignService
    from aose.models import RuleSet
    app, clients = hosted
    alice = clients['alice']
    _, cid, aid = _treasure_campaign(app)
    service = CampaignService(app.state.database, app.state.games)
    with app.state.database.connect() as conn:
        rules = RuleSet.model_validate_json(conn.execute('SELECT ruleset FROM campaigns WHERE id=?', (cid,)).fetchone()['ruleset'])
    service.update_rules(cid, 'uid-alice', rules.model_copy(update={'training': True}))
    response = alice.post(f'/campaigns/{cid}/xp/monsters', data={'timing': 'immediate',
        'csrf': csrf(alice), 'participant': [f'a:{aid}'],
        'monsters': json.dumps([{'name': 'Hill giant', 'hd': '8', 'count': 4}])})
    details = alice.get(response.headers['location'], headers=SPA).json()['data']['preview']['recipients'][0]['details']
    assert details['xp'][0]['after'] == 2000 and details['xp_lost_training'] == 2860 - 2000
    assert 'xp_lost' not in details      # training, not the session cap
