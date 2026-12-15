// How an innate ability's uses read on the sheet: "2/day" for the usual daily
// count, "1 per Level" / "1 per week" / "1 per year" / "1 ever" otherwise.
// ``period`` is absent from the payload at "day".

const PER = { level: 'per Level', week: 'per week', year: 'per year', ever: 'ever' };

/** The count and its period, after an ability's pips. */
export function usesPer(ab) {
  const per = PER[ab.period];
  return per ? `${ab.max_uses} ${per}` : `${ab.max_uses}/day`;
}

const RENEWAL = {
  level: 'remaining this Level · restored at the next Level.',
  week: 'remaining this week · restore by hand when the week is out.',
  year: 'remaining this year · restore by hand when the year is out.',
  ever: 'remaining · never restored.',
};

/** The modal's "uses remaining" line. */
export function usesRemaining(ab) {
  return `${ab.remaining} / ${ab.max_uses} uses ${RENEWAL[ab.period] ?? 'remaining today · resets on rest.'}`;
}

const TIMES = (n) => (n === 1 ? 'Once' : n === 2 ? 'Twice' : `${n} times`);
const PHRASE = { day: 'a day', week: 'a week', year: 'a year', level: 'per Level' };
const RESTORED = {
  day: 'restored by a night’s rest',
  level: 'restored at each new Level',
  week: 'restore by hand when the week is out',
  year: 'restore by hand when the year is out',
  ever: 'never restored',
};

/** An ability card's period line, from the payload's ``period``: "Once a
 *  day · restored by a night's rest", "Twice a week · restore by hand when
 *  the week is out", "Once only · never restored". */
export function usesPeriod(ab) {
  const period = RESTORED[ab.period] ? ab.period : 'day';
  const when = period === 'ever' ? `${TIMES(ab.max_uses)} only` : `${TIMES(ab.max_uses)} ${PHRASE[period]}`;
  return `${when} · ${RESTORED[period]}.`;
}
