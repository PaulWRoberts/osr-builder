import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fitScale, stepSheet, sheetFromHash, pileOrder, toHitRow, attackCells, encMarks } from '../src/lib/sheaf.js';

test('fitScale follows the spec formula and clamps to [0.8, 1.25]', () => {
  // k = min((W - 40) / 1180, (H - plaque - 34) / 890)
  assert.equal(fitScale(1220, 2000, 60), 1);
  assert.equal(fitScale(5000, 890 + 60 + 34, 60), 1);
  assert.equal(fitScale(5000, 5000, 60), 1.25);
  assert.equal(fitScale(600, 600, 60), 0.8);
  const k = fitScale(1440, 900, 60);
  assert.ok(Math.abs(k - (900 - 60 - 34) / 890) < 1e-9);
});

test('stepSheet walks sheets in order, not pile order, and stops at the ends', () => {
  const ids = ['s1', 's2', 's3', 's4'];
  assert.equal(stepSheet(ids, 's1', 1), 's2');
  assert.equal(stepSheet(ids, 's3', -1), 's2');
  assert.equal(stepSheet(ids, 's4', 1), null);
  assert.equal(stepSheet(ids, 's1', -1), null);
});

test('sheetFromHash reads #sheet-n within range only', () => {
  const ids = ['s1', 's2', 's3'];
  assert.equal(sheetFromHash('#sheet-2', ids), 's2');
  assert.equal(sheetFromHash('#sheet-3', ids), 's3');
  assert.equal(sheetFromHash('#sheet-4', ids), null);
  assert.equal(sheetFromHash('#sheet-0', ids), null);
  assert.equal(sheetFromHash('', ids), null);
  assert.equal(sheetFromHash('#nope', ids), null);
});

test('pileOrder lifts the chosen sheet and keeps the rest in their pile order', () => {
  assert.deepEqual(pileOrder(['s1', 's2', 's3', 's4'], 's3'), ['s3', 's1', 's2', 's4']);
  assert.deepEqual(pileOrder(['s3', 's1', 's2'], 's2'), ['s2', 's3', 's1']);
  assert.deepEqual(pileOrder(['s1', 's2'], 'zz'), ['s1', 's2']);
});

test('toHitRow gives the roll needed against descending AC 9..0 (= ascending 10..19)', () => {
  const row = toHitRow(19);
  assert.deepEqual(row.map((c) => c.desc), [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]);
  assert.deepEqual(row.map((c) => c.asc), [10, 11, 12, 13, 14, 15, 16, 17, 18, 19]);
  assert.deepEqual(row.map((c) => c.roll), [10, 11, 12, 13, 14, 15, 16, 17, 18, 19]);
  assert.equal(toHitRow(17)[0].roll, 8);
});

test('encMarks places thresholds as percentages of the maximum load', () => {
  const marks = encMarks([400, 600, 800, 1600], 1600);
  assert.deepEqual(marks.map((m) => m.pct), [25, 37.5, 50, 100]);
  assert.deepEqual(encMarks([], 1600), []);
  assert.deepEqual(encMarks([400], 0), []);
});

test('capState caps a phone list at its clip and counts the rows hidden below it', async () => {
  const { capState } = await import('../src/lib/sheaf.js');
  // content fits: no cap
  assert.deepEqual(capState(180, 186, [0, 31, 62], 186), { capped: false, hidden: 0 });
  // 9 rows of 31px starting at 0, clipped at 186 (6 rows): 3 hidden
  const rows = Array.from({ length: 9 }, (_, i) => i * 31);
  assert.deepEqual(capState(279, 186, rows, 186), { capped: true, hidden: 3 });
  // a row straddling the clip counts as hidden
  assert.deepEqual(capState(300, 186, [0, 170, 200], 186), { capped: true, hidden: 2 });
});

// The base rows below are what the server sends (attack_bonus.attack_matrix_row /
// weapon_matrix_row); the helper must show them, never recompute from to_hit_thac0.
const ROW = (thac0) => [9, 8, 7, 6, 5, 4, 3, 2, 1, 0, -1, -2, -3].map((ac) => (
  { ac, roll: Math.min(20, Math.max(2, thac0 - ac)) }));
const matrixSheet = (thac0) => ({ ac_system: 'descending_matrix', thac0, attack_matrix: ROW(thac0) });

test('attackCells shows the matrix row for AC 9..-3 with rolls clamped to 2..20', () => {
  const row = attackCells(matrixSheet(19));
  assert.deepEqual(row.map((c) => c.desc), [9, 8, 7, 6, 5, 4, 3, 2, 1, 0, -1, -2, -3]);
  assert.deepEqual(row.map((c) => c.roll), [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 20, 20]);
  assert.equal(attackCells(matrixSheet(5))[0].roll, 2);
  assert.equal(attackCells({ ac_system: 'descending_thac0', thac0: 5 })[0].roll, -4);
  assert.equal(attackCells({ ac_system: 'descending_thac0', thac0: 5 }).length, 10);
});

test('attackCells per weapon: the modifier comes off the matrix entry (PB p239)', () => {
  // THAC0 19 with +2 to hit: AC -3's entry is 20, so the natural roll needed is 18.
  const plus2 = { to_hit_thac0: 17, matrix: [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 18, 18] };
  const cells = attackCells(matrixSheet(19), plus2);
  assert.equal(cells.at(-1).desc, -3);
  assert.equal(cells.at(-1).roll, 18);
  // THAC0 10 with a -1 penalty: AC 9's entry is 2, so the natural roll needed is 3.
  const minus1 = { to_hit_thac0: 11, matrix: [3, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14] };
  const low = attackCells(matrixSheet(10), minus1);
  assert.equal(low[0].desc, 9);
  assert.equal(low[0].roll, 3);
  // THAC0 / ascending modes still compute from the weapon's own THAC0.
  const sheet = { ac_system: 'descending_thac0', thac0: 19 };
  assert.deepEqual(attackCells(sheet, { to_hit_thac0: 17 }), toHitRow(17));
});
