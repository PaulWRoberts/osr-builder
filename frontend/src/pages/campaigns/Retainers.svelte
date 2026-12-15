<script>
  // Retainers for hire (aose/campaigns/retainer_pool.py). The referee rolls
  // one up at random (any pick may be Random) or builds one in the wizard,
  // sets its terms, and withdraws it; every member sees what is on offer and
  // may hire one into their own character in this campaign. Players see who
  // is for hire, not their numbers: only the referee sees those.
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  import { app } from '../../lib/state.svelte.js';
  import { offerLabel, reactionHint, shareOptions } from '../../lib/shares.js';
  let { data } = $props();
  const campaign = $derived(data.campaign);
  const csrf = $derived(data.csrf);
  const opts = $derived(data.options);
  const ALIGN = { law: 'Lawful', neutral: 'Neutral', chaos: 'Chaotic', random: 'Random' };
  const RANDOM = 'random';
  const METHOD = { race_and_class: 'Race and class', demihuman_class: 'Demihuman class' };
  // Pay (OSE Advanced, Wages and Upkeep): the referee sets the fee a day and
  // the share of treasure; the retainer keeps them once hired. A game with
  // wage offers (DPB p135) offers one of them instead, read by kind: a
  // townsfolk (no class) takes its daily rate, an adventurer its share.
  const SHARES = $derived(shareOptions(app.game));
  const offers = $derived(app.game?.retainer_terms?.offers ?? []);
  // the roll-up form starts on the game's default offer (Standard)
  let rollOffer = $state(app.game?.retainer_terms?.default_offer ?? '');
  const rollOfferRow = $derived(offers.find((o) => o.id === rollOffer) ?? null);

  // The roll-up form: the method narrows the classes, a race narrows them
  // further and caps the level, the class narrows the alignments.
  // the race method (when the rules leave it open) is the referee's pick
  // svelte-ignore state_referenced_locally
  let method = $state(data.options?.methods?.[0] ?? 'race_and_class');
  let raceId = $state(RANDOM);
  let classPick = $state(RANDOM);
  let alignPick = $state(RANDOM);
  let level = $state(1);
  const methods = $derived(opts?.methods ?? []);
  const effMethod = $derived(methods.length === 1 ? methods[0] : method);
  const showRace = $derived(effMethod === 'race_and_class');
  const race = $derived((opts?.races ?? []).find((r) => r.id === raceId) ?? null);
  const classes = $derived.by(() => {
    if (!opts) return [];
    const pool = opts.classes[effMethod] ?? [];
    return race && effMethod === 'race_and_class' ? pool.filter((c) => race.allowed.includes(c.id)) : pool;
  });
  const monsters = $derived(opts?.monsters ?? []);
  const isMonster = $derived(monsters.some((m) => m.id === classPick));
  const classId = $derived(classPick === RANDOM || isMonster || classes.some((c) => c.id === classPick) ? classPick : RANDOM);
  const aligns = $derived([RANDOM, ...((classes.find((c) => c.id === classId)?.alignments) ?? ['law', 'neutral', 'chaos'])]);
  const alignment = $derived(aligns.includes(alignPick) ? alignPick : RANDOM);
  const cap = $derived(race?.caps?.[classId] ?? null);
  const levelValue = $derived(cap && level > cap ? cap : level);

  const employers = $derived(data.employers ?? []);
  const signed = (n) => (n > 0 ? `+${n}` : `${n}`);
  const confirmWithdraw = (o) => (event) => {
    if (!confirm(`Withdraw ${o.name}? They will no longer be for hire, and their sheet is deleted.`)) event.preventDefault();
  };
</script>

{#snippet payFields(wage, share)}
  <label>Fee (gp a day)<input type="number" name="wage_gp" min="0" max="1000000" value={wage}></label>
  <label>Share of treasure<select name="share" value={share}>
    {#each SHARES as [v, label] (v)}<option value={v}>{label}</option>{/each}
  </select></label>
{/snippet}

{#snippet offerField(o)}<!-- DPB p135: one offer, read by the retainer's kind -->
  <label>Offer<select name="offer" value={o.offer ?? ''}>
    {#if !o.offer}<option value="" disabled>Custom</option>{/if}
    {#each offers as w (w.id)}<option value={w.id}>{offerLabel(w, o.monster)}</option>{/each}
  </select></label>
{/snippet}

{#snippet stats(s)}
  <div class="retainer-offer-stats" data-offer-stats>
    <span class="campaign-meta">{#each s.abilities as a (a.ability)}<span class="offer-ab" data-ability={a.ability}>{a.ability} {a.score}{#if a.modifier} ({signed(a.modifier)}){/if}</span> {/each}</span>
    <span class="campaign-meta"><span data-offer-hp>HP {s.hp}</span> · AC {s.ac} [{s.ac_ascending}] · THAC0 {s.thac0} · Saves {s.saves.map((v) => `${v.label} ${v.value}`).join(', ')}</span>
    {#if s.gear.length}<span class="campaign-meta">Gear: {s.gear.join(', ')}</span>{/if}
    {#if s.spells.length}<span class="campaign-meta">Spells: {s.spells.join(', ')}</span>{/if}
  </div>
{/snippet}

<Shell title="Retainers for hire — {campaign.name}">
  <header class="campaign-heading"><h1>Retainers for hire</h1>
    <p>{campaign.name} · {campaign.is_referee
      ? 'Hirelings you offer the party. Each has a full sheet you manage until they are hired. Players see who is for hire and your terms, not the numbers.'
      : 'Hirelings the referee offers. Hire one into your character to add them to its company.'}</p>
    <div class="campaign-actions">
      {#if campaign.is_referee}<form method="post" action="/campaigns/{campaign.id}/retainers/build"><Token {csrf} /><button class="btn dark">Build a retainer</button></form>{/if}
      <a class="btn" href="/campaigns/{campaign.id}">Back to roster</a></div></header>

  {#if campaign.is_referee && opts}
    <section class="group" data-roll-up><div class="bar">Roll up a retainer</div><div class="gbody">
      <form method="post" action="/campaigns/{campaign.id}/retainers/generate" class="campaign-form"><Token {csrf} />
        <label>Name<input name="name" maxlength="80" autocomplete="off" placeholder="optional: the race and class"></label>
        {#if methods.length > 1}
          <label>Method<select name="race_method" bind:value={method}>
            {#each methods as m (m)}<option value={m}>{METHOD[m]}</option>{/each}
          </select></label>
        {/if}
        {#if showRace}
          <label>Race<select name="race_id" bind:value={raceId}>
            <option value={RANDOM}>Random</option>
            {#each opts.races as r (r.id)}<option value={r.id}>{r.name}</option>{/each}
          </select></label>
        {/if}
        <label>Class<select name="class_id" value={classId} onchange={(e) => { classPick = e.currentTarget.value; }}>
          <option value={RANDOM}>Random</option>
          {#each classes as c (c.id)}<option value={c.id}>{c.name}</option>{/each}
          {#each monsters as m (m.id)}<option value={m.id}>{m.name} (no class)</option>{/each}
        </select></label>
        {#if !isMonster}
          <label>Level<input type="number" name="level" min="1" max={cap ?? opts.max_level} value={levelValue}
            oninput={(e) => { level = parseInt(e.currentTarget.value, 10) || 1; }}></label>
        {/if}
        <label>Alignment<select name="alignment" value={alignment} onchange={(e) => { alignPick = e.currentTarget.value; }}>
          {#each aligns as a (a)}<option value={a}>{ALIGN[a]}</option>{/each}
        </select></label>
        {#if offers.length}
          <label>Offer<select name="offer" bind:value={rollOffer}>
            {#each offers as w (w.id)}<option value={w.id}>{offerLabel(w, isMonster)}</option>{/each}
          </select></label>
          {#if rollOfferRow && reactionHint(rollOfferRow.reaction)}<span class="campaign-meta" data-offer-reaction>{reactionHint(rollOfferRow.reaction)}</span>{/if}
        {:else}
          {@render payFields(1, 'half')}
        {/if}
        <label>Note (optional)<input name="note" maxlength="500" autocomplete="off" placeholder="paid by the adventure, wants a mule…"></label>
        <p class="campaign-meta">Abilities are 3d6 in order, rolled again until they meet the race's and class's minimums; each level's hit die is rolled (the sheet adds CON). A normal human rolls 1d4 hit points, plus CON.</p>
        <button class="btn dark">Roll up</button>
      </form>
    </div></section>
  {/if}

  <section class="group" data-shelf="offered"><div class="bar">For hire<span class="meta">{data.offered.length}</span></div><div class="gbody">
    {#if data.offered.length}
      <ul class="campaign-list">{#each data.offered as o (o.id)}
        <li data-offer={o.id}>
          <span><strong>{o.name}</strong> <span class="tag">{o.descriptor}</span> <span class="campaign-meta">{ALIGN[o.alignment] ?? o.alignment}</span>
            <span class="campaign-meta campaign-item-detail" data-offer-terms>{o.terms_text}</span>
            {#if o.note}<span class="campaign-meta campaign-item-detail" data-offer-note>{o.note}</span>{/if}
            {#if o.stats}{@render stats(o.stats)}{/if}</span>
          <div class="campaign-actions">
            {#if campaign.is_referee}
              {#if o.character_id}<a class="btn dark" href="/character/{o.character_id}">Open sheet</a>{/if}
              <details class="campaign-inline"><summary class="btn">Terms</summary>
                <form method="post" action="/campaigns/{campaign.id}/retainers/{o.id}" class="campaign-form"><Token {csrf} />
                  <input type="hidden" name="revision" value={o.revision}>
                  {#if offers.length}{@render offerField(o)}{:else}{@render payFields(o.wage_gp, o.share)}{/if}
                  <label>Note<input name="note" maxlength="500" value={o.note}></label>
                  <button class="btn">Save terms</button></form></details>
              <form method="post" action="/campaigns/{campaign.id}/retainers/{o.id}/withdraw" onsubmit={confirmWithdraw(o)}><Token {csrf} /><button class="btn danger" aria-label="Withdraw {o.name}">Withdraw</button></form>
            {/if}
            {#if employers.length}
              {@const able = employers.filter((e) => !e.refusals[o.id])}
              {#if able.length}
                <form method="post" action="/campaigns/{campaign.id}/retainers/{o.id}/hire" class="campaign-inline"><Token {csrf} />
                  {#if able.length > 1}
                    <select name="character_id" aria-label="Hire {o.name} for">{#each able as e (e.id)}<option value={e.id}>{e.name}</option>{/each}</select>
                  {:else}<input type="hidden" name="character_id" value={able[0].id}>{/if}
                  <button class="btn dark" aria-label="Hire {o.name}">Hire{able.length === 1 ? ` for ${able[0].name}` : ''}</button></form>
              {:else}
                <span class="campaign-meta" data-hire-refused>{employers[0].refusals[o.id]}</span>
              {/if}
            {/if}
          </div>
        </li>{/each}</ul>
    {:else}
      <p>{campaign.is_referee ? 'No one is for hire yet. Roll one up or build one.' : 'No one is for hire right now.'}</p>
    {/if}
    {#if !campaign.is_referee && !employers.length}<p class="campaign-meta">You need a character in this campaign to hire a retainer.</p>{/if}
  </div></section>

  {#if campaign.is_referee && data.hired.length}
    <section class="group" data-shelf="hired"><div class="bar">Hired<span class="meta">{data.hired.length}</span></div><div class="gbody">
      <ul class="campaign-list">{#each data.hired as o (o.id)}
        <li data-offer={o.id}><span><strong>{o.name}</strong> <span class="tag">{o.descriptor}</span> <span class="campaign-meta">hired by {o.hired_by}</span></span>
          <form method="post" action="/campaigns/{campaign.id}/retainers/{o.id}/withdraw"><Token {csrf} /><button class="btn" aria-label="Clear {o.name}">Clear</button></form></li>{/each}</ul>
      <p class="campaign-meta">A hired retainer now lives on their employer's sheet. Clearing them here changes nothing there.</p>
    </div></section>
  {/if}
</Shell>
