import { test } from 'node:test';
import assert from 'node:assert/strict';
import { divideParty, retainerHalf } from '../src/lib/xp.js';

// The worked example (spec 2026-12-14): goblins 15 XP, ogre 125 XP, chest
// 635 XP. Thorin, Bram and Osric (a retainer) in all; Mira held back for the
// ogre; Wendel died in the ogre fight and never made it home.
const ALL = ['thorin', 'bram', 'osric', 'mira', 'wendel'];
const HAULS = [
  { total: 15, participants: ALL },
  { total: 125, participants: ['thorin', 'bram', 'osric', 'wendel'] },
  { total: 635, participants: ['thorin', 'bram', 'osric', 'mira'] },
];
const SURVIVORS = ['thorin', 'bram', 'osric', 'mira'];

test('by the book: the survivors share the party total evenly, the rest left over', () => {
  const result = divideParty(HAULS, SURVIVORS, 'book');
  assert.deepEqual(result.shares, { thorin: 193, bram: 193, osric: 193, mira: 193 });
  assert.equal(result.total, 775);
  assert.equal(result.leftover, 3);
  assert.equal(result.lost, 0);
});

test('per fight: each fight among those in it who survived, floored once per person', () => {
  const result = divideParty(HAULS, SURVIVORS, 'per_fight');
  // Thorin 15/4 + 125/3 + 635/4 = 204 1/6; Mira 15/4 + 635/4 = 162 1/2.
  assert.deepEqual(result.shares, { thorin: 204, bram: 204, osric: 204, mira: 162 });
  assert.equal(result.shares.wendel ?? 0, 0);
  assert.equal(result.leftover, 775 - 204 * 3 - 162);
  assert.equal(result.lost, 0);
});

test('per fight: a dead survivor ticked still gets only the fights he was in', () => {
  const result = divideParty(HAULS, [...SURVIVORS, 'wendel'], 'per_fight');
  assert.equal(result.shares.wendel, 3 + 31);  // 15/5 + 125/4 = 34.25
});

test('per fight: a haul with no surviving participant is lost', () => {
  const result = divideParty([{ total: 100, participants: ['wendel'] }, { total: 10, participants: ['mira'] }],
    ['mira'], 'per_fight');
  assert.deepEqual(result.shares, { mira: 10 });
  assert.equal(result.lost, 100);
  assert.equal(result.leftover, 100);
});

test('per fight sums exact fractions: thirds add up to a whole', () => {
  const thirds = Array.from({ length: 3 }, () => ({ total: 1, participants: ['a', 'b', 'c'] }));
  assert.deepEqual(divideParty(thirds, ['a', 'b', 'c'], 'per_fight').shares, { a: 1, b: 1, c: 1 });
});

test('no survivors shares nothing; a retainer keeps the floor of half', () => {
  assert.deepEqual(divideParty(HAULS, [], 'book'), { shares: {}, total: 775, leftover: 775, lost: 0 });
  assert.equal(retainerHalf(193), 96);
  assert.equal(retainerHalf(204), 102);
});
