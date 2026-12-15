<script>
  // A Back in town award's breakdown (source kind 'town'), on the preview and
  // the receipt: one row per recipient sharing the XP (a character, or a
  // retainer under its employer), with the share, the retainer's -50%, what
  // landed after prime requisite and class division, the XP the one-level-
  // per-session cap took and the level it reaches (levelling stays manual).
  // A player's receipt holds only their own recipients, so only their rows show.
  let { source, recipients } = $props();
  const RULE = { book: 'By the book: survivors share everything', per_fight: 'Per fight: each fight among those in it' };
  const gained = (lines) => (lines ?? []).reduce((t, l) => t + (l.delta ?? 0), 0);
  const level = (lines) => (lines ?? []).map((l) => (l.level == null ? '' : l.reaches > l.level
    ? `${l.level} → ${l.reaches}` : `${l.level}`)).filter(Boolean).join(' / ');
  const n = (v) => (v ?? 0).toLocaleString();
  const parts = $derived([
    source.monster_xp ? `${n(source.monster_xp)} XP for monsters` : '',
    `${n(source.treasure_xp)} XP for treasure`,
    source.magic_xp ? `${n(source.magic_xp)} XP for magic items` : '',
    source.other_xp ? `${n(source.other_xp)} other XP${source.other_reason ? ` (${source.other_reason})` : ''}` : '',
  ].filter(Boolean).join(' · '));
  const rows = $derived.by(() => {
    const out = [];
    for (const [key, share] of Object.entries(source.shares ?? {})) {
      const [kind, aid, rid] = key.split(':');
      const recipient = recipients.find((r) => r.assignment_id === aid);
      if (!recipient) continue;
      if (kind === 'a') {
        const d = recipient.details;
        out.push({ key, name: recipient.name, share, halved: null, gains: gained(d.xp), lost: d.xp_lost ?? 0, level: level(d.xp) });
      } else {
        const r = (recipient.details.retainers ?? []).find((x) => x.id === rid);
        if (!r) continue;
        out.push({ key, name: `${r.name} (retainer of ${recipient.name})`, share, halved: share - Math.floor(share / 2),
                   gains: gained(r.xp), lost: r.xp_lost ?? 0, level: level(r.xp) });
      }
    }
    return out;
  });
</script>

<section class="group" data-town-breakdown><div class="bar">Back in town<span class="meta">{(source.total ?? 0).toLocaleString()} XP</span></div><div class="gbody">
  <p>{RULE[source.division] ?? source.division}. {parts}.</p>
  <div class="campaign-table-wrap"><table class="town-breakdown">
    <thead><tr><th>Recipient</th><th class="num">Share</th><th class="num">Retainer −50%</th><th class="num">Gains</th><th class="num">Session cap lost</th><th class="num">Level</th></tr></thead>
    <tbody>{#each rows as r (r.key)}<tr data-breakdown={r.key}><td>{r.name}</td><td class="num">{r.share.toLocaleString()}</td><td class="num">{r.halved == null ? '—' : `−${r.halved.toLocaleString()}`}</td><td class="num" data-breakdown-gains>{r.gains.toLocaleString()}</td><td class="num">{r.lost ? r.lost.toLocaleString() : '—'}</td><td class="num">{r.level}</td></tr>{/each}</tbody>
  </table></div>
  <p class="campaign-meta" data-town-leftover>{#if source.leftover}{source.leftover.toLocaleString()} XP left over{#if source.lost}, {source.lost.toLocaleString()} of it lost (no one in that fight made it home){/if}: dropped.{:else}Nothing left over.{/if}{#if source.hauls?.length}{' '}Hauls: {source.hauls.map((h) => h.name).join(', ')}.{/if}</p>
</div></section>

<style>
  .town-breakdown{width:auto;min-width:min(100%,640px)}
  .town-breakdown .num{text-align:right;font-family:var(--num)}
  .town-breakdown th.num{font-family:var(--sc)}
</style>
