// Animal and vehicle load / team status (engine/companions.py AnimalStatus,
// VehicleStatus) as the sheet words it. Over capacity is a soft cap: the
// carrier keeps its load but cannot move.

/** The loud flag for a carrier that cannot move ('' when it can). */
export function stopFlag(status) {
  switch (status?.state) {
    case 'over_capacity': return 'Over capacity · cannot move';
    case 'unhitched': return 'No team · cannot move';
    case 'under_teamed': return 'Too few animals · cannot move';
    default: return status && status.can_move === false ? 'Cannot move' : '';
  }
}

/** A quiet note for a carrier that moves, slowed or hitched ('' otherwise). */
export function bandNote(status) {
  return status?.state === 'encumbered' ? 'encumbered' : '';
}

/** Half-draft-horse units as draft-horse equivalents: 3 → "1½". */
export function horses(units) {
  const whole = Math.floor(units / 2);
  const half = units % 2 ? '½' : '';
  return whole || !half ? `${whole}${half}` : half;
}

/** "1,250" — loads read like the book. */
export function cn(n) {
  return Number(n ?? 0).toLocaleString('en-GB');
}
