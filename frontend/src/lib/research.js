// Magical research (3r): the drawer's pure arithmetic. The server holds the
// real terms; these only preview them, with the server's own rounding.

/** Rewriting a lost book (PB p133, DPB p78): weeks and gold per spell level. */
export function rewriteCost(levels, weeksPerLevel, gpPerLevel) {
  const total = levels.reduce((n, l) => n + l, 0);
  return { weeks: total * weeksPerLevel, gp: total * gpPerLevel };
}

/** Week ``n``'s share of ``gp`` spread over ``weeks`` (engine.research.week_gp). */
export function weekGp(gp, weeks, n) {
  return Math.floor((gp * n) / weeks) - Math.floor((gp * (n - 1)) / weeks);
}

/** The gold for paying ``n`` more weeks after ``done``. */
export function payCost(gp, weeks, done, n) {
  let total = 0;
  for (let k = done + 1; k <= Math.min(weeks, done + n); k += 1) total += weekGp(gp, weeks, k);
  return total;
}

/** Options grouped by spell level, in level order: [{ level, spells }]. */
export function byLevel(options) {
  const groups = new Map();
  for (const o of options) {
    if (!groups.has(o.level)) groups.set(o.level, []);
    groups.get(o.level).push(o);
  }
  return [...groups.entries()].sort((a, b) => a[0] - b[0]).map(([level, spells]) => ({ level, spells }));
}

/** "rank" -> "Rank": a game term at the head of a label. */
export const capital = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);
