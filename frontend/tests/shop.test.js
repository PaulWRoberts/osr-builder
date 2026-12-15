import test from 'node:test';
import assert from 'node:assert/strict';
import { categoryIndex, gearSummary, loadText, purseText, receiptName } from '../src/lib/shop.js';

test('the purse shows every coin, highest first', () => {
  assert.equal(purseText([{ denom: 'sp', count: 6 }, { denom: 'gp', count: 34 }, { denom: 'cp', count: 0 }]),
    '34 gp 6 sp');
  assert.equal(purseText([]), '0 gp');
  assert.equal(purseText([{ denom: 'pp', count: 1 }, { denom: 'gp', count: 1200 }]), '1 pp 1,200 gp');
});

test('the load line follows the encumbrance rule', () => {
  const game = { movement_display: 'feet' };
  assert.equal(loadText({ carried_weight_cn: 640, movement_base: 60, encumbrance_table: { mode: 'detailed' } }, game),
    'Load 640 cn · 60′');
  assert.equal(loadText({ carried_weight_cn: 300, movement_base: 120, encumbrance_table: { mode: 'basic' } }, game), null);
  assert.equal(loadText({ carried_weight_cn: null, movement_base: 120 }, game), null);
  const dw = { movement_display: 'speed', terms: { movement: 'Speed', equipped: 'Equipped', packed: 'Stowed' } };
  assert.equal(loadText({ movement_base: 40, movement_encounter: 40,
    slot_encumbrance: { equipped: 3, packed: 9, equipped_bands: [3, 5, 7, 10], packed_bands: [4, 8, 12, 16] } }, dw),
  'Equipped 3/10 · Stowed 9/16 · Speed 40');
});

test('the category index puts the rarely bought after the everyday', () => {
  const cats = [
    { id: 'weapons', name: 'Weapons', items: [{ magic: false }, { magic: true }] },
    { id: 'animals', name: 'Animals', rarely: true, items: [{ magic: false }] },
    { id: 'rings', name: 'Rings', items: [{ magic: true }] },
  ];
  const index = categoryIndex(cats, (it) => !it.magic);
  assert.deepEqual(index.everyday, [{ id: 'weapons', name: 'Weapons', rarely: false, count: 1 }]);
  assert.deepEqual(index.rarely.map((c) => c.id), ['animals']);
});

test('a receipt line names its bundle', () => {
  assert.equal(receiptName({ name: 'Arrows', units: 20 }), 'Arrows ×20');
  assert.equal(receiptName({ name: 'Lantern', units: 1 }), 'Lantern');
});

test('the gear summary has one line per place', () => {
  const groups = [
    { kind: 'carried', caps: { bucket_label: 'Carried' },
      equipped_attacks: [{ name: 'Mace' }, { name: 'Unarmed', unarmed: true }], equipped_worn: [{ item_name: 'Leather', slot: 'armor' }],
      loose: [{ name: 'Torch', count: 6 }], ammo: [],
      containers: [{ name: 'Backpack', contents: [{ name: 'Rations', count: 7 }] }] },
    { kind: 'stashed', label: 'Stashed', loose: [], containers: [] },
    { kind: 'animal', id: 'm1', label: 'Mule', loose: [], containers: [] },
  ];
  assert.deepEqual(gearSummary(groups).map((l) => [l.label, l.text]), [
    ['Worn', 'Mace, Leather'],
    ['Carried', 'Torch ×6, Backpack (Rations ×7)'],
    ['Mule', 'carrying nothing'],
  ]);
});
