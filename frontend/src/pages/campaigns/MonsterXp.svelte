<script>
  // Monster XP (Referee's Tome p10–11): tick who took part (retainers too),
  // list the defeated monsters by Hit Dice as the stat block writes them
  // (4, 4+1, 3*, ½…), mark extraordinary peril, optionally a partial award.
  // When it lands (`timing`, default the campaign's `monster_xp_timing`):
  // "Add to the adventure tally" holds it as a pending monster haul until Back
  // in town (by the book); "Award now" splits it evenly into an ordinary award
  // preview (prime requisite adjustments, a retainer's -50% and the
  // one-level-per-session cap apply there). Prices here mirror the server.
  // A game without a foe XP table to hand (`monster_table` false: Dolmenwood,
  // Ruling A87) has the referee type each foe's XP instead of its Hit Dice.
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  import XpParticipants from './XpParticipants.svelte';
  import { untrack } from 'svelte';
  import { priceMonster } from '../../lib/xp.js';

  let { data } = $props();
  const campaign = $derived(data.campaign);
  let checked = $state(untrack(() => [...(data.prefill?.participants ?? [])]));
  let seq = 0;
  const blank = () => ({ uid: ++seq, name: '', hd: '', xp: '', count: 1, peril: false });
  // Opened from an encounter: its defeated monsters, by name and Hit Dice.
  const fromEncounter = $derived(data.prefill ?? null);
  const prefilled = untrack(() => data.prefill?.monsters ?? []);
  let monsters = $state(prefilled.length
    ? prefilled.map((m) => ({ ...blank(), name: m.name, hd: m.hd, xp: m.xp ?? '', count: m.count }))
    : [blank()]);
  let partial = $state(100);
  let timing = $state(untrack(() => data.campaign?.monster_xp_timing ?? 'town'));
  const now = $derived(timing === 'immediate');
  const table = $derived(data.monster_table !== false);
  const typedXp = (v) => (v === '' || v == null || !Number.isInteger(Number(v)) || Number(v) < 0 ? null : Number(v));
  const typed = (m) => {
    const each = typedXp(m.xp);
    return each === null ? null : { each, xp: each * Math.max(1, Math.floor(Number(m.count) || 1)) };
  };
  const priced = $derived(monsters.map((m) => (table ? priceMonster(data.hd_table, m) : typed(m))));
  const subtotal = $derived(priced.reduce((t, p) => t + (p?.xp ?? 0), 0));
  const pct = $derived(Math.min(100, Math.max(1, Math.floor(Number(partial) || 100))));
  const total = $derived(Math.floor((subtotal * pct) / 100));
  const shares = $derived(checked.length);
  const each = $derived(shares ? Math.floor(total / shares) : 0);
  const ready = $derived(shares > 0 && monsters.length > 0 && priced.every(Boolean));
  const posted = $derived(JSON.stringify(monsters.map(({ name, hd, xp, count, peril }) => (table
    ? { name, hd, count: Math.max(1, Math.floor(Number(count) || 1)), peril }
    : { name, xp: typedXp(xp), count: Math.max(1, Math.floor(Number(count) || 1)) }))));
  const remove = (uid) => { monsters = monsters.filter((m) => m.uid !== uid); };
</script>

<Shell title="Monster XP — {campaign.name}">
  <header class="campaign-heading"><h1>Monster XP</h1><p>{campaign.name} · XP for monsters defeated (slain, outsmarted, captured, scared away…) is divided evenly between everyone who took part, retainers included. By the book it waits on the adventure tally until the party is back in town.</p>
    {#if fromEncounter}<p data-from-encounter>Filled in from the encounter <a href="/campaigns/{campaign.id}/encounters/{fromEncounter.id}">{fromEncounter.name}</a>: check the list before previewing.</p>{/if}
    <div class="campaign-actions"><a class="btn" href="/campaigns/{campaign.id}/encounters">Encounters</a><a class="btn" href="/campaigns/{campaign.id}/xp/treasure">Treasure XP</a><a class="btn" href="/campaigns/{campaign.id}">Back to roster</a></div></header>
  <form method="post" action="/campaigns/{campaign.id}/xp/monsters" class="campaign-award-form" data-monster-xp><Token csrf={data.csrf} />
    <div class="campaign-columns">
      <section class="group"><div class="bar">Who took part?<span class="meta">{shares} sharing</span></div><div class="gbody">
        <XpParticipants participants={data.participants} bind:checked />
        <p class="campaign-meta">A retainer takes a full share; its own -50% applies to what it receives.</p>
      </div></section>
      <section class="group"><div class="bar">Encounter</div><div class="gbody campaign-form">
        <label>Session<input name="session_label" maxlength="200" list="xp-sessions" value={data.current_session} placeholder="Session 12"></label>
        <datalist id="xp-sessions">{#each data.sessions as s (s)}<option value={s}></option>{/each}</datalist>
        <p class="campaign-meta">Awards under the same session label count together for the rule that no character advances more than one level in a session.</p>
        <label>Note (optional)<input name="note" maxlength="500" placeholder="The goblin warren" value={fromEncounter?.name ?? ''}></label>
        <label>Partial award (%)<input type="number" name="partial_pct" min="1" max="100" bind:value={partial}></label>
        <p class="campaign-meta">For an encounter the party learnt from without defeating the monsters, for example 50%.</p>
      </div></section>
    </div>
    <section class="group"><div class="bar">Monsters defeated<span class="meta">{subtotal.toLocaleString()} XP</span></div><div class="gbody">
      <div class="campaign-table-wrap"><table class="xp-table"><thead><tr>{#if table}<th>Monster</th><th>Hit Dice</th><th>Number</th><th>Extraordinary peril</th><th>XP each</th>{:else}<th>Foe</th><th>XP each</th><th>Number</th>{/if}<th>XP</th><th></th></tr></thead><tbody>
        {#each monsters as m, i (m.uid)}
          {#if !table}
          <tr data-monster-row>
            <td><input aria-label="Foe {i + 1} name" maxlength="120" bind:value={m.name} placeholder="Bog troll"></td>
            <td><input aria-label="Foe {i + 1} XP each" type="number" min="0" max="10000000" step="1" bind:value={m.xp} required size="8"></td>
            <td><input aria-label="Foe {i + 1} number" type="number" min="1" max="10000" bind:value={m.count}></td>
            <td data-monster-xp-line>{priced[i]?.xp.toLocaleString() ?? ''}</td>
            <td><button type="button" class="btn" onclick={() => remove(m.uid)} aria-label="Remove foe {i + 1}">Remove</button></td>
          </tr>
          {:else}
          <tr data-monster-row>
            <td><input aria-label="Monster {i + 1} name" maxlength="120" bind:value={m.name} placeholder="Orc"></td>
            <td><input aria-label="Monster {i + 1} Hit Dice" maxlength="40" bind:value={m.hd} placeholder="1, 4+1, 3*" required size="8"></td>
            <td><input aria-label="Monster {i + 1} number" type="number" min="1" max="10000" bind:value={m.count}></td>
            <td><input aria-label="Monster {i + 1} extraordinary peril" type="checkbox" bind:checked={m.peril}></td>
            <td>{#if priced[i]}{priced[i].each.toLocaleString()} <span class="campaign-meta">({priced[i].row})</span>{:else if m.hd}<span class="campaign-meta">HD like 4, 4+1, 3*, ½</span>{/if}</td>
            <td data-monster-xp-line>{priced[i]?.xp.toLocaleString() ?? ''}</td>
            <td><button type="button" class="btn" onclick={() => remove(m.uid)} aria-label="Remove monster {i + 1}">Remove</button></td>
          </tr>
          {/if}
        {/each}
      </tbody></table></div>
      <button type="button" class="btn" onclick={() => { monsters = [...monsters, blank()]; }}>{table ? 'Add monster' : 'Add foe'}</button>
      {#if table}<p class="campaign-meta">Each asterisk after the Hit Dice is a special ability (bonus XP). Extraordinary peril prices a monster one HD row higher.</p>
      {:else}<p class="campaign-meta">Give each foe's XP from its stat block (by its Level and potent special traits).</p>{/if}
      <input type="hidden" name="monsters" value={posted}>
    </div></section>
    <section class="group"><div class="bar">Award</div><div class="gbody">
      <fieldset class="mxp-timing"><legend class="campaign-meta">When the XP lands</legend>
        <label class="campaign-check"><input type="radio" name="timing" value="town" bind:group={timing}>Add to the adventure tally <span class="campaign-meta">paid at Back in town to whoever makes it home</span></label>
        <label class="campaign-check"><input type="radio" name="timing" value="immediate" bind:group={timing}>Award now <span class="campaign-meta">an award preview at once</span></label>
      </fieldset>
      {#if fromEncounter}<input type="hidden" name="encounter" value={fromEncounter.id}><input type="hidden" name="name" value={fromEncounter.name}>{/if}
      <p data-monster-total><strong>{total.toLocaleString()} XP</strong>{#if pct !== 100} ({pct}% of {subtotal.toLocaleString()}){/if}{#if now && shares}{' '}· {each.toLocaleString()} each for {shares} {shares === 1 ? 'character' : 'characters'}{#if total % shares} · {total % shares} left over{/if}{:else if !now}{' '}· held for Back in town{/if}</p>
      <div class="campaign-actions"><button class="btn dark" disabled={!ready}>{now ? 'Preview award' : 'Add to the tally'}</button><a class="btn" href="/campaigns/{campaign.id}">Cancel</a></div>
    </div></section>
  </form>
</Shell>

<style>
  .mxp-timing{border:0;padding:0;margin:0 0 var(--gap);display:grid;gap:6px}
</style>
