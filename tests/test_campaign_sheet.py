"""A campaign's private projection remains a complete read-only game sheet."""

import pytest

from aose.campaigns.projection import campaign_spec
from aose.data.loader import GameData
from aose.models import CharacterSpec, ClassEntry
from aose.sheet.view import build_sheet
from aose.web.print_render import render_print_sheet
from aose.paths import game_dir


@pytest.fixture(scope='module')
def data():
    return GameData.load(game_dir("ose"))


def caster():
    return CharacterSpec(
        name='Arcanist', race_id='human', alignment='neutral',
        abilities={ability: 10 for ability in ('STR', 'INT', 'WIS', 'DEX', 'CON', 'CHA')},
        classes=[ClassEntry(class_id='magic_user', level=3, hp_rolls=[4, 3, 2],
            spellbook=['magic_user_magic_missile', 'magic_user_sleep'], slots=[
                {'level': 1, 'spell_id': 'magic_user_magic_missile', 'spent': True},
                {'level': 1, 'spell_id': 'magic_user_sleep', 'spent': False}])],
        damage_taken=3, notes='PRIVATE DIARY',
        items=[{'instance_id': 'dagger', 'catalog_id': 'dagger', 'equip': 'main_hand',
                'note': 'PRIVATE EQUIPMENT NOTE'}],
        containers=[{'instance_id': 'pack', 'catalog_id': 'backpack', 'location': {'kind': 'stashed'}}],
        magic_items=[{'instance_id': 'ring', 'catalog_id': 'ring_protection_plus_1', 'equipped': True,
                      'charges_remaining': 3, 'charges_max': 7, 'note': 'PRIVATE MAGIC NOTE'}],
        spell_sources=[
            {'instance_id': 'loose-scroll', 'kind': 'scroll', 'caster_type': 'arcane',
             'name': '<script>alert(1)</script>', 'location': {'kind': 'stashed'},
             'entries': [{'spell_id': 'magic_user_sleep'}, {'spell_id': 'magic_user_sleep'}]},
            {'instance_id': 'book', 'kind': 'spellbook', 'caster_type': 'arcane',
             'name': 'Captured Grimoire', 'location': {'kind': 'container', 'id': 'pack'},
             'entries': [{'spell_id': 'magic_user_magic_missile', 'copy_failed': True}]},
        ],
        coins=[{'denom': 'gp', 'count': 19, 'location': {'kind': 'container', 'id': 'pack'}}],
    )


def test_campaign_sheet_shows_current_hp_known_spells_and_each_memorized_slot(data):
    spec = campaign_spec(caster())
    html = render_print_sheet(build_sheet(spec, data), game=data.game, auto_print=False,
                              campaign_view=True, projected_spec=spec)
    assert 'Current HP' in html
    assert '6 / 9' in html
    assert 'Magic Missile' in html and 'Sleep' in html
    assert 'Known spells' in html and 'Memorized spells' in html
    assert 'Spent' in html and 'Ready' in html
    assert 'Range' in html and 'Duration' in html
    assert 'Dagger' in html and 'Damage' in html and 'To hit' in html
    assert 'PRIVATE' not in html
    assert '<form' not in html and 'action=' not in html and 'href=' not in html


def test_campaign_sheet_includes_stashed_nested_documents_charges_and_treasure(data):
    spec = campaign_spec(caster())
    html = render_print_sheet(build_sheet(spec, data), game=data.game, auto_print=False,
                              campaign_view=True, projected_spec=spec)
    assert 'Captured Grimoire' in html
    assert 'Stashed / Backpack' in html
    assert 'Copy attempt failed' in html
    assert '3 / 7 charges' in html
    assert 'Equipped' in html
    assert '19 gp' in html
    assert '&lt;script&gt;alert(1)&lt;/script&gt;' in html
    assert '<script>' not in html


def test_campaign_sheet_suppresses_notes_even_if_caller_supplies_an_unsanitized_sheet(data):
    raw = caster()
    html = render_print_sheet(build_sheet(raw, data), game=data.game, auto_print=False,
                              campaign_view=True, projected_spec=campaign_spec(raw))
    assert 'PRIVATE' not in html
    owner_print = render_print_sheet(build_sheet(raw, data), game=data.game, auto_print=False)
    assert 'PRIVATE DIARY' in owner_print
    assert 'Memorized spells' not in owner_print


def test_campaign_sheet_includes_innate_daily_uses(data):
    spec = caster()
    spec.race_id = 'dragonborn'
    spec.innate_uses = {'breath_weapon': 1}
    html = render_print_sheet(build_sheet(campaign_spec(spec), data), game=data.game, auto_print=False,
                              campaign_view=True, projected_spec=campaign_spec(spec))
    assert 'Innate abilities' in html and 'Breath Weapon' in html
    assert '0 / 1 uses remaining' in html


def test_campaign_sheet_includes_mental_pools_and_spell_backed_innate_uses(data):
    spec = caster()
    spec.classes = [ClassEntry(class_id='kineticist', level=2, hp_rolls=[5, 3],
                               spellbook=['accelerated_motion'], powers_used=3)]
    spec.race_id = 'tiefling'
    spec.feature_choices = {'fiendish_gifts': ['magic_missile', 'detect_magic']}
    spec.innate_uses = {'magic_missile': 1}
    projected = campaign_spec(spec)
    html = render_print_sheet(build_sheet(projected, data), game=data.game, auto_print=False,
                              campaign_view=True, projected_spec=projected)
    assert 'mental powers' in html and 'Accelerated Motion' in html
    assert '1 / 4 uses remaining' in html
    assert 'Innate spell — Magic Missile' in html
    assert '0 / 1 uses remaining' in html
    assert 'Innate spell — Detect Magic' in html
    assert '<form' not in html and 'PRIVATE' not in html
