// Shares of treasure (OSE Advanced, Retainers: "Fractional shares of treasure
// are calculated by dividing the treasure by the total number of shares";
// DPB p135, a quarter to a full share). shareSplit mirrors
// aose/engine/retainer_pay.py for the sheet's live totals (paying divides
// again on the server). poolSplit only suggests each retainer's coins on the
// award page: the referee may change them, and the server takes the posted
// figures, checking only that they fit the pool.
// Shares are counted in twelfths so the maths stays in whole numbers for
// every share either game offers: five PCs and a half-share retainer are 66
// twelfths, and 2,750gp ÷ 5.5 = 500gp a share. Callers convert.

/** A retainer's share of treasure, in twelfths. */
export const SHARE_TWELFTHS = { none: 0, quarter: 3, third: 4, half: 6, two_thirds: 8, full: 12 };

/** "half share", for prose. */
export const SHARE_LABEL = {
  none: 'no share', quarter: 'quarter share', third: 'third share',
  half: 'half share', two_thirds: 'two-thirds share', full: 'full share',
};

/**
 * Party shares (e.g. 5, 5.5 or 4.33) as a whole number of twelfths, counted in
 * multiples of 1/unit (the game's share unit: OSE 2, Dolmenwood 12). NaN
 * unless a multiple: halves exactly; a finer unit rounds a typed decimal
 * within 0.01 of a multiple (4.33 is 4⅓), as the server does.
 */
export function toTwelfths(shares, unit = 2) {
  const n = Number(shares);
  if (!Number.isFinite(n) || n < 0 || !(unit > 0) || 12 % unit) return NaN;
  const k = Math.round(n * unit);
  if (unit === 2 ? !Number.isInteger(n * 2) : Math.abs(n - k / unit) > 0.01) return NaN;
  return k * (12 / unit);
}

/**
 * Divide `treasureGp` between `partyTwelfths` (everyone else's shares, in
 * twelfths) and the retainers listed (`{ id, name, share }`). Each retainer's
 * cut is rounded down to the gp.
 */
export function shareSplit(treasureGp, partyTwelfths, retainers) {
  const treasure = Math.max(0, Math.floor(Number(treasureGp) || 0));
  const sharing = retainers.filter((r) => SHARE_TWELFTHS[r.share] > 0);
  const total = partyTwelfths + sharing.reduce((n, r) => n + SHARE_TWELFTHS[r.share], 0);
  if (!treasure || !(total > 0)) {
    return { totalShares: (total || 0) / 12, perShare: 0, rows: sharing.map((r) => ({ ...r, gp: 0 })), total: 0 };
  }
  const rows = sharing.map((r) => ({ ...r, gp: Math.floor((treasure * SHARE_TWELFTHS[r.share]) / total) }));
  return {
    totalShares: Math.round((total / 12) * 100) / 100,
    perShare: Math.floor((treasure * 12 * 100) / total) / 100,
    rows,
    total: rows.reduce((n, r) => n + r.gp, 0),
  };
}

/**
 * One denomination of an award's coin pool: `fullShares` full shares (the
 * characters and the party stash) and retainers taking `twelfths` (6 = a half
 * share, 12 = a full share). Returns each full share's coins, each
 * retainer's, and the remainder the referee hands out.
 */
export function poolSplit(amount, fullShares, twelfths) {
  const coins = Math.max(0, Math.floor(Number(amount) || 0));
  const total = fullShares * 12 + twelfths.reduce((n, t) => n + t, 0);
  if (!coins || !total) return { each: 0, cuts: twelfths.map(() => 0), left: coins };
  const each = Math.floor((coins * 12) / total);
  const cuts = twelfths.map((t) => Math.floor((coins * t) / total));
  return { each, cuts, left: coins - each * fullShares - cuts.reduce((n, c) => n + c, 0) };
}

/**
 * A wage offer (DPB p135) as a select option, by the retainer's kind:
 * "Mean (0.2gp a day)" for a daily-rate retainer (townsfolk), "Mean (quarter
 * share)" for a classed one. `offer` is a company-block offer row.
 */
export function offerLabel(offer, dailyRate) {
  const gp = Number((Number(offer.wage_gp) || 0).toFixed(2)).toLocaleString('en-GB', { maximumFractionDigits: 2 });
  return `${offer.name} (${dailyRate ? `${gp}gp a day` : offer.share_label})`;
}

/** An offer's hiring-reaction modifier as a hint ("reaction −2"); blank at 0. */
export function reactionHint(n) {
  const v = Math.trunc(Number(n) || 0);
  return v ? `reaction ${v < 0 ? `−${-v}` : `+${v}`}` : '';
}

/**
 * The game's shares of treasure as select options, `[id, "Half share"]`, in
 * the pack's order (`game.retainer_terms.shares`). Before the game is known,
 * OSE's three.
 */
export function shareOptions(game) {
  const shares = game?.retainer_terms?.shares ?? ['half', 'full', 'none'];
  return shares.map((v) => {
    const label = SHARE_LABEL[v] ?? v;
    return [v, label.charAt(0).toUpperCase() + label.slice(1)];
  });
}
