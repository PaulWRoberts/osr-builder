<script>
  // Back in town (Referee's Book p10): everything the party brought home
  // (pending treasure and monster hauls) plus any Other XP is divided once
  // between the survivors and becomes one award preview. Division by the book
  // shares the party total evenly between the survivors; per fight shares
  // each haul among those in it who survived. The table recalculates in place
  // as the referee ticks (lib/xp.js `divideParty` mirrors the server); prime
  // requisite and the one-level-per-session cap are shown on the preview.
  import { untrack } from 'svelte';
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  import { divideParty, retainerHalf } from '../../lib/xp.js';
  let { data } = $props();
  const campaign = $derived(data.campaign);
  const base = $derived(`/campaigns/${data.campaign.id}`);
  const xp = (n) => `${(n ?? 0).toLocaleString()} XP`;

  const people = $derived((data.roster ?? []).flatMap((r) => [r, ...(r.retainers ?? [])])
    .filter((p) => p.earns_xp !== false));
  let division = $state(untrack(() => data.division ?? 'book'));
  let hauls = $state(untrack(() => (data.hauls ?? []).filter((h) => h.ticked).map((h) => h.id)));
  let survivors = $state(untrack(() => (data.roster ?? []).flatMap((r) => [r, ...(r.retainers ?? [])])
    .filter((p) => p.survivor && p.earns_xp !== false).map((p) => p.key)));
  let otherXp = $state(untrack(() => data.other_xp ?? 0));
  let close = $state(true);

  const chosen = $derived((data.hauls ?? []).filter((h) => hauls.includes(h.id)));
  const other = $derived(Math.max(0, Math.floor(Number(otherXp) || 0)));
  const order = $derived(people.filter((p) => survivors.includes(p.key)).map((p) => p.key));
  const divided = $derived(divideParty([
    ...chosen.map((h) => ({ total: h.total, participants: h.participants.map((p) => p.key) })),
    ...(other ? [{ total: other, participants: order }] : []),
  ], order, division));
  const rows = $derived(people.filter((p) => survivors.includes(p.key)).map((p) => {
    const share = divided.shares[p.key] ?? 0;
    const retainer = p.kind === 'retainer';
    return { ...p, share, retainer, gains: retainer ? retainerHalf(share) : share };
  }));
  const ready = $derived(order.length > 0 && (chosen.length > 0 || other > 0));
  const toggle = (list, key, on) => (on ? [...list, key] : list.filter((k) => k !== key));
  const KIND = { monsters: 'Monsters', treasure: 'Treasure' };
  const DEATH = { dying: 'dying', dead: 'dead', dead_final: 'dead' };
</script>

<Shell title="Back in town — {campaign.name}">
  <header class="campaign-heading"><h1>Back in town{#if data.adventure}: {data.adventure.name}{/if}</h1>
    <p>{campaign.name} · All characters who survive an adventure and return to safety gain XP from the treasure recovered and the monsters defeated, divided evenly between the survivors, retainers included.</p>
    <div class="campaign-actions"><a class="btn" href="{base}/session">Session</a><a class="btn" href="{base}/xp/treasure">Treasure XP</a><a class="btn" href="{base}">Back to roster</a></div></header>
  <form method="post" action="{base}/town" class="campaign-award-form" data-town><Token csrf={data.csrf} />
    <section class="group"><div class="bar">Division</div><div class="gbody">
      <fieldset class="town-choice"><legend class="campaign-meta">How the XP is divided</legend>
        {#each data.divisions as d (d.id)}<label class="campaign-check"><input type="radio" name="division" value={d.id} bind:group={division}>{d.label}</label>{/each}
      </fieldset>
    </div></section>
    <div class="campaign-columns">
      <section class="group" data-came-home><div class="bar">1 · What came home<span class="meta">{xp(chosen.reduce((t, h) => t + h.total, 0))}</span></div><div class="gbody">
        <ul class="town-list">
          {#each data.hauls as h (h.id)}
            <li><label class="campaign-check"><input type="checkbox" name="haul" value={h.id} checked={hauls.includes(h.id)}
              onchange={(e) => { hauls = toggle(hauls, h.id, e.currentTarget.checked); }}>
              <span class="town-what"><span>{h.name} <span class="tag">{KIND[h.kind] ?? h.kind}</span></span>
                <span class="campaign-meta">{#if h.monster_xp}{xp(h.monster_xp)} for monsters{/if}{#if h.treasure_xp}{h.monster_xp ? ' · ' : ''}{xp(h.treasure_xp)} for treasure{/if}{#if h.magic_xp}{' '}· {xp(h.magic_xp)} for magic items{/if} · {h.participants.length} in it</span></span>
              <strong class="num town-xp">{xp(h.total)}</strong></label></li>
          {:else}<li>Nothing is pending. Record treasure or end a fight first.</li>{/each}
        </ul>
        <div class="town-other campaign-inline">
          <label>Other XP<input type="number" name="other_xp" min="0" max="10000000" bind:value={otherXp}></label>
          <label>Reason<input name="other_reason" maxlength="200" placeholder="Rescued the miller's daughter"></label>
        </div>
      </div></section>
      <section class="group" data-made-it-back><div class="bar">2 · Who made it back<span class="meta">{order.length} sharing</span></div><div class="gbody">
        <ul class="town-list">
          {#each people as p (p.key)}
            <li class:town-retainer={p.kind === 'retainer'}><label class="campaign-check"><input type="checkbox" name="survivor" value={p.key} checked={survivors.includes(p.key)}
              onchange={(e) => { survivors = toggle(survivors, p.key, e.currentTarget.checked); }}>
              {p.name}{#if p.kind === 'retainer'}{' '}<span class="campaign-meta">retainer, −50%</span>{/if}{#if !p.alive}{' '}<span class="campaign-meta town-dead">{DEATH[p.death_state] ?? 'dead'}</span>{/if}</label></li>
          {/each}
        </ul>
        <p class="campaign-meta">The dead are unticked; tick one raised before getting home.</p>
      </div></section>
    </div>
    <section class="group" data-town-shares><div class="bar">3 · Shares<span class="meta">{division === 'book' ? 'by the book' : 'per fight'}</span></div><div class="gbody">
      <div class="campaign-table-wrap"><table class="town-table">
        <thead><tr><th>Recipient</th><th class="num">Share</th><th class="num">Retainer −50%</th><th class="num">Gains before prime requisite</th></tr></thead>
        <tbody>{#each rows as r (r.key)}<tr data-share={r.key}><td>{r.name}</td><td class="num" data-share-xp>{r.share.toLocaleString()}</td><td class="num">{r.retainer ? `−${(r.share - r.gains).toLocaleString()}` : '—'}</td><td class="num" data-gains>{r.gains.toLocaleString()}</td></tr>
        {:else}<tr><td colspan="4">Tick who made it back.</td></tr>{/each}</tbody>
      </table></div>
      <p data-town-summary aria-live="polite">{#if order.length}{#if division === 'book'}{xp(divided.total)} / {order.length} = {Math.floor(divided.total / order.length).toLocaleString()} each{#if divided.leftover}, {divided.leftover} left over (dropped){/if}.{:else}{xp(divided.total)} shared fight by fight{#if divided.lost}; {xp(divided.lost)} lost (no one in it made it back){/if}{#if divided.leftover - divided.lost > 0}; {divided.leftover - divided.lost} left over in rounding (dropped){/if}.{/if}{/if}</p>
      <p class="campaign-meta">Prime requisite adjustments and the limit of one level per session are applied on the preview.</p>
    </div></section>
    <section class="group"><div class="bar">Award</div><div class="gbody campaign-form">
      {#if data.adventure}<label class="campaign-check"><input type="checkbox" bind:checked={close}>End the adventure <span class="campaign-meta">the next session starts a new one</span></label>{/if}
      <input type="hidden" name="close_adventure" value={close && data.adventure ? '1' : '0'}>
      <label>Session label<input name="session_label" maxlength="200" list="town-sessions" value={data.session_label}></label>
      <datalist id="town-sessions">{#each data.sessions ?? [] as s (s)}<option value={s}></option>{/each}</datalist>
      <label>Note (optional)<input name="note" maxlength="500"></label>
      <div class="campaign-actions"><button class="btn dark" disabled={!ready}>Preview award</button><a class="btn" href="{base}/session">Cancel</a></div>
    </div></section>
  </form>
</Shell>

<style>
  .town-choice{border:0;padding:0;margin:0;display:grid;gap:6px}
  .town-list{list-style:none;margin:0 0 var(--gap);padding:0}
  .town-list li{border-bottom:1.5px solid var(--rule);padding:5px 0}
  .town-list li.town-retainer{padding-left:22px}
  .town-list .campaign-check{display:flex;align-items:center;gap:8px}
  .town-what{display:flex;flex-direction:column;flex:1 1 0;min-width:0}
  .town-list .campaign-check{width:100%;box-sizing:border-box}
  .town-xp{white-space:nowrap}
  .town-dead{color:var(--rubric-dk)}
  .town-table{width:auto;min-width:min(100%,560px)}
  .town-table .num{text-align:right;font-family:var(--num)}
  .town-table th.num{font-family:var(--sc)}
</style>
