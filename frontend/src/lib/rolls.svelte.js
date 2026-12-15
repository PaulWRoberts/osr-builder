// On-sheet dice (aose/web/roll_routes.py): the sheet's big figures roll when
// pressed, and the dice box rolls any mix of dice. The server rolls; this
// only posts what was pressed, with who should see it and the situational
// modifier for the next roll.
//
// Who sees a roll matters only in an active campaign (the sheet payload's
// `roll_campaign`): "self" (the roller alone), "public" (everyone in the
// campaign) or "referee" (the referee alone, hidden even from the roller).
// The choice is remembered per browser; until then it is "self".
import { postForm } from './state.svelte.js';

const KEY = 'aose.rollVisibility';
export const VISIBILITIES = [
  { id: 'self', label: 'Me', short: 'Me', title: 'Only you see these rolls' },
  { id: 'public', label: 'Everyone', short: 'All', title: 'Everyone in the campaign sees these rolls' },
  { id: 'referee', label: 'Referee', short: 'Ref', title: 'Only the referee sees these rolls — not even you' },
];
const IDS = VISIBILITIES.map((v) => v.id);

// Until the player picks, a roll is their own: sharing is a choice, never a surprise.
function initialVisibility() {
  if (typeof window === 'undefined') return 'self';
  try {
    const saved = window.localStorage.getItem(KEY);
    if (IDS.includes(saved)) return saved;
  } catch { /* storage blocked */ }
  return 'self';
}

export const rolls = $state({
  visibility: initialVisibility(),
  /** situational modifier for the next roll: −4 … +4 by the book, then back to 0 */
  modifier: 0,
});

export function setVisibility(id) {
  if (!IDS.includes(id)) return;
  rolls.visibility = id;
  try { window.localStorage.setItem(KEY, id); } catch { /* ignore */ }
}

export const MAX_MODIFIER = 20;
export function nudgeModifier(by) {
  rolls.modifier = Math.max(-MAX_MODIFIER, Math.min(MAX_MODIFIER, rolls.modifier + by));
}

/**
 * Roll the sheet figure `key` of `kind` ("ability", "save", "skill",
 * "attack", "damage", or "dice" with `expr`) for character `cid`.
 * `inCampaign` sends the chosen visibility; outside a campaign every roll is
 * the roller's own. `keepOpen` leaves the overlay it came from open. `weapon`
 * names an attack row's weapon, so the server rolls that weapon's row.
 * `sub` rolls for someone in the character's company instead: a retainer
 * (`retainer/<id>`, which also takes "loyalty") or an animal
 * (`animal/<id>`: "attack", "damage", "save", "morale").
 */
export function roll(cid, kind, key = '', { expr = '', inCampaign = false, keepOpen = false, weapon = '', sub = '' } = {}) {
  const form = new FormData();
  form.set('kind', kind);
  form.set('key', key);
  if (expr) form.set('expr', expr);
  if (weapon) form.set('weapon', weapon);
  // a situational modifier is for checks, saves and attacks; not the box's
  // dice, a printed-table percentage, an ability column's chance, a turning nor a spell's dice
  if (kind !== 'dice' && kind !== 'table' && kind !== 'column' && kind !== 'turn' && kind !== 'spell') {
    form.set('modifier', String(rolls.modifier));
    rolls.modifier = 0;
  }
  form.set('visibility', inCampaign ? rolls.visibility : 'self');
  const base = `/character/${encodeURIComponent(cid)}` + (sub ? `/${sub}` : '');
  return postForm(`${base}/roll`, form, { inDrawer: keepOpen, brief: true, quiet: keepOpen });
}

/** An onclick for a roll button inside a clickable row: roll, and keep the
 *  row's own overlay trigger (data-modal) from opening too. */
export function rollClick(...args) {
  return (event) => {
    event.preventDefault();
    event.stopPropagation();
    roll(...args);
  };
}

/** Dice box notation: {4: 2, 6: 1}, +1 → "2d4+1d6+1" (d100 included). */
export function expression(counts, flat = 0) {
  const terms = Object.entries(counts)
    .filter(([, n]) => n > 0)
    .sort(([a], [b]) => Number(a) - Number(b))
    .map(([sides, n]) => `${n}d${sides}`);
  if (!terms.length) return '';
  const text = terms.join('+');
  return flat ? `${text}${flat > 0 ? '+' : '-'}${Math.abs(flat)}` : text;
}
