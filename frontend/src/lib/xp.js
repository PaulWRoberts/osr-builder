// The XP for Defeated Monsters pricing, mirrored from aose/engine/xp_awards.py
// so the referee sees totals while typing. The server prices again on submit
// and its preview is what counts. `table` is the page's `hd_table` payload.

const HD = /^\s*(?:hd\s*)?(½|1\/2|<\s*1|\d+)\s*(?:([+-])\s*(\d*))?\s*(\**)\s*$/i;
const STEP = 250;

export function parseHd(text) {
  const m = HD.exec(String(text ?? ''));
  if (!m) return null;
  const [, dice, sign, amount, stars] = m;
  let hd = dice === '½' || dice === '1/2' || dice.startsWith('<') ? 0 : Number(dice);
  let plus = false;
  if (sign === '+' && (amount === '' || amount === undefined || Number(amount) > 0)) plus = hd > 0;
  else if (sign === '-' && amount && Number(amount) > 0 && hd === 1) hd = 0;
  return { hd, plus, asterisks: stars.length };
}

function hdRow(hd, plus) {
  if (hd < 1) return 0;
  if (hd <= 6) return 2 * hd - 1 + (plus ? 1 : 0);
  if (hd === 7) return 13;
  if (hd === 8) return 14;
  if (hd <= 10) return 15;
  if (hd <= 12) return 16;
  if (hd <= 16) return 17;
  if (hd <= 20) return 18;
  return 19 + (hd - 21);
}

function rowValues(table, row) {
  const last = table.length - 1;
  if (row <= last) return table[row];
  const extra = row - last;
  return { label: String(21 + extra), base: table[last].base + STEP * extra, bonus: table[last].bonus + STEP * extra };
}

/** One monster line → { row, each, xp } or null when the HD can't be read. */
export function priceMonster(table, monster) {
  const hd = parseHd(monster.hd);
  if (!hd) return null;
  const { label, base, bonus } = rowValues(table, hdRow(hd.hd, hd.plus) + (monster.peril ? 1 : 0));
  const each = base + bonus * hd.asterisks;
  const count = Math.max(1, Math.floor(Number(monster.count) || 1));
  return { row: label, each, xp: each * count };
}

// XP for magic items (optional rule): per item, per plus, or per spell level.
export function magicXp(type, entry) {
  if (!type) return 0;
  const count = Math.max(1, Number(entry.count) || 1);
  if (type.per === 'plus') return type.xp * Math.max(0, Number(entry.plus) || 0) * count;
  if (type.per === 'spell_level') return type.xp * Math.max(0, Number(entry.spell_levels) || 0) * count;
  return type.xp * count;
}

const CP = { pp: 500, gp: 100, ep: 50, sp: 10, cp: 1 };
/** Value of a coin purse in copper pieces (exact). */
export const coinsCp = (coins) => Object.entries(coins ?? {}).reduce((t, [d, n]) => t + (CP[d] ?? 0) * (Number(n) || 0), 0);

// Dividing an adventure's XP once between the survivors, mirrored from
// aose/engine/xp_awards.py `divide_party_xp` so Back in town recalculates as
// the referee ticks. `hauls` are { total, participants: [keys] }.
//   book:      party total // number of survivors each; the rest is left over.
//   per_fight: each haul is divided among its participants who survived; each
//              person's portions are summed as exact fractions (BigInt) and
//              floored once. A haul with no surviving participant is lost.
// Returns { shares: { key: n }, total, leftover, lost } like the server.
const gcd = (a, b) => { while (b) [a, b] = [b, a % b]; return a < 0n ? -a : a; };

export function divideParty(hauls, survivors, division = 'book') {
  const keys = [...new Set(survivors ?? [])];
  const totals = (hauls ?? []).map((h) => Math.max(0, Math.floor(Number(h.total) || 0)));
  const total = totals.reduce((t, n) => t + n, 0);
  if (!keys.length) return { shares: {}, total, leftover: total, lost: 0 };
  let shares;
  let lost = 0;
  if (division === 'per_fight') {
    const alive = new Set(keys);
    const portions = new Map(keys.map((k) => [k, [0n, 1n]]));   // [numerator, denominator]
    hauls.forEach((haul, i) => {
      const takers = [...new Set(haul.participants ?? [])].filter((k) => alive.has(k));
      if (!takers.length) { lost += totals[i]; return; }
      const n = BigInt(totals[i]);
      const d = BigInt(takers.length);
      for (const key of takers) {
        const [pn, pd] = portions.get(key);
        let num = pn * d + n * pd;
        let den = pd * d;
        const g = gcd(num, den) || 1n;
        num /= g; den /= g;
        portions.set(key, [num, den]);
      }
    });
    shares = Object.fromEntries(keys.map((k) => { const [num, den] = portions.get(k); return [k, Number(num / den)]; }));
  } else {
    const each = Math.floor(total / keys.length);
    shares = Object.fromEntries(keys.map((k) => [k, each]));
  }
  const given = Object.values(shares).reduce((t, n) => t + n, 0);
  return { shares, total, leftover: total - given, lost };
}

/** A retainer's XP after its -50% (floor of half, as the server's award). */
export const retainerHalf = (n) => Math.floor(n / 2);
