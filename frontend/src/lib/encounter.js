// Helpers for the referee's encounter page (pages/campaigns/Encounter.svelte
// and its components): hit point states and the initiative strip's words.

/**
 * A combatant's hit point state for its bar and turn-order row: `out` at 0
 * or less (or fled), `critical` at a quarter or less, `wounded` at half or
 * less, otherwise `calm`. Unknown hit points (a member who left) read calm.
 */
export function hpState(hp, max, { fled = false } = {}) {
  if (fled) return 'out';
  if (hp === null || hp === undefined || !max) return 'calm';
  if (hp <= 0) return 'out';
  if (hp * 4 <= max) return 'critical';
  if (hp * 2 <= max) return 'wounded';
  return 'calm';
}

/** The bar's fill, 0–100. */
export function hpPercent(hp, max) {
  return Math.max(0, Math.min(100, Math.round((hp / Math.max(1, max)) * 100)));
}

/**
 * What the turn order's initiative strip says: before combat, whether
 * initiative is rolled yet; in a round with no values (a new round clears
 * them), the prompt to roll again; otherwise nothing.
 */
export function initiativePrompt(round, order) {
  const rolled = (order ?? []).some((c) => c.initiative !== null && c.initiative !== undefined);
  if (!round) return rolled ? 'Initiative rolled · Start combat' : 'Roll initiative, then start combat';
  return rolled ? '' : `Round ${round}: roll initiative`;
}
