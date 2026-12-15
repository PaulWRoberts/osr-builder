import { test } from 'node:test';
import assert from 'node:assert/strict';
import { byLevel, capital, payCost, rewriteCost, weekGp } from '../src/lib/research.js';

test('rewrite cost is per level', () => assert.deepEqual(rewriteCost([1, 1, 2], 1, 1000), { weeks: 4, gp: 4000 }));

test('weekly payments sum to the total, as the server splits them', () => {
  const weeks = [1, 2, 3].map((n) => weekGp(1000, 3, n));
  assert.deepEqual(weeks, [333, 333, 334]);
  assert.equal(payCost(1000, 3, 0, 3), 1000);
  assert.equal(payCost(2000, 4, 1, 2), 1000);
  assert.equal(payCost(2000, 4, 3, 5), 500);   // never past the last week
});

test('options group by level in order', () => {
  const groups = byLevel([{ id: 'b', level: 2 }, { id: 'a', level: 1 }, { id: 'c', level: 2 }]);
  assert.deepEqual(groups.map((g) => [g.level, g.spells.map((s) => s.id)]), [[1, ['a']], [2, ['b', 'c']]]);
  assert.equal(capital('rank'), 'Rank');
});
