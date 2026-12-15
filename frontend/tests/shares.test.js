import { test } from 'node:test';
import assert from 'node:assert/strict';
import { poolSplit, shareSplit, toTwelfths } from '../src/lib/shares.js';

test("the book's example: 5 PCs and a half-share retainer divide 2,750gp by 5.5", () => {
  const split = shareSplit(2750, toTwelfths(5), [{ id: 'w', name: 'Wat', share: 'half' }]);
  assert.equal(split.totalShares, 5.5);
  assert.equal(split.perShare, 500);
  assert.deepEqual(split.rows.map((r) => r.gp), [250]);
  assert.equal(split.total, 250);
});

test('cuts round down to the gp, and a retainer on no share takes nothing', () => {
  const split = shareSplit(100, toTwelfths(2), [
    { id: 'a', name: 'A', share: 'full' }, { id: 'b', name: 'B', share: 'none' }]);
  assert.equal(split.totalShares, 3);
  assert.deepEqual(split.rows.map((r) => [r.id, r.gp]), [['a', 33]]);
  assert.equal(split.perShare, 33.33);
});

test('party shares come in halves', () => {
  assert.equal(toTwelfths(5.5), 66);
  assert.ok(Number.isNaN(toTwelfths(1.25)));
  assert.ok(Number.isNaN(toTwelfths(-1)));
});

test('an award pool matches the server: whole coins, the remainder left to hand out', () => {
  assert.deepEqual(poolSplit(2750, 5, [6]), { each: 500, cuts: [250], left: 0 });
  assert.deepEqual(poolSplit(100, 2, [6, 12]), { each: 28, cuts: [14, 28], left: 2 });
  assert.deepEqual(poolSplit(7, 2, []), { each: 3, cuts: [], left: 1 });
  assert.deepEqual(poolSplit(0, 2, [6]), { each: 0, cuts: [0], left: 0 });
});

test('two games: shares in twelfths, from a quarter to full', async () => {
  const { SHARE_TWELFTHS, SHARE_LABEL, toTwelfths } = await import('../src/lib/shares.js');
  assert.deepEqual(SHARE_TWELFTHS, { none: 0, quarter: 3, third: 4, half: 6, two_thirds: 8, full: 12 });
  assert.equal(SHARE_LABEL.two_thirds, 'two-thirds share');
  const split = shareSplit(2750, 60, [{ id: 'w', name: 'Wat', share: 'half' }]);
  assert.equal(split.perShare, 500);
  assert.deepEqual(split.rows.map((r) => r.gp), [250]);
  assert.equal(split.totalShares, 5.5);
  // DPB p135: 1,300gp, party 4 + a third share → 300 a share, the retainer's 100
  assert.deepEqual(shareSplit(1300, 48, [{ id: 't', share: 'third' }]).rows.map((r) => r.gp), [100]);
  assert.equal(toTwelfths('4.33', 12), 52);
  assert.equal(toTwelfths('5.5', 2), 66);
  assert.ok(Number.isNaN(toTwelfths('5.25', 2)));
  assert.ok(Number.isNaN(toTwelfths('4.1', 12)));
  assert.deepEqual(poolSplit(2750, 5, [6]), { each: 500, cuts: [250], left: 0 });
});

test("an offer reads by the retainer's kind (DPB p135)", async () => {
  const { offerLabel, reactionHint } = await import('../src/lib/shares.js');
  const mean = { id: 'mean', name: 'Mean', reaction: -2, wage_gp: 0.2, share_label: 'quarter share' };
  assert.equal(offerLabel(mean, true), 'Mean (0.2gp a day)');
  assert.equal(offerLabel(mean, false), 'Mean (quarter share)');
  assert.equal(reactionHint(-2), 'reaction −2');
  assert.equal(reactionHint(1), 'reaction +1');
  assert.equal(reactionHint(0), '');
});

test("share options come from the game's own shares, not OSE's three (M3)", async () => {
  const { shareOptions } = await import('../src/lib/shares.js');
  assert.deepEqual(shareOptions({ retainer_terms: { shares: ['half', 'full', 'none'] } }),
    [['half', 'Half share'], ['full', 'Full share'], ['none', 'No share']]);
  assert.deepEqual(shareOptions({ retainer_terms: { shares: ['quarter', 'two_thirds'] } }),
    [['quarter', 'Quarter share'], ['two_thirds', 'Two-thirds share']]);
  // no game yet (first paint): OSE's three
  assert.deepEqual(shareOptions(null).map(([v]) => v), ['half', 'full', 'none']);
});
