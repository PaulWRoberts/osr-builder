<script>
  // The referee's tables: recent results (each monster can go to an
  // encounter), a wandering monster check, treasure types, the campaign's own
  // tables and the books' tables. Rolls are made by the server, thrown as dice
  // and kept on the recent results.
  import { untrack } from 'svelte';
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  import TableResult from '../../components/TableResult.svelte';
  let { data } = $props();
  const campaign = $derived(data.campaign);
  const csrf = $derived(data.csrf);
  const base = $derived(`/campaigns/${data.campaign.id}/tables`);

  // ── wandering monster check ──
  const wanderingTables = $derived([
    ...data.custom.filter((t) => t.kind === 'encounter' || t.kind === 'wandering'),
    ...data.book.flatMap((g) => g.tables).filter((t) => t.kind === 'wandering'),
  ]);
  let chance = $state(1);
  let sides = $state(6);
  let tableId = $state('');
  let terrain = $state('');
  function preset(name) {
    terrain = name;
    const c = data.chances.find((x) => x.terrain === name);
    if (!c) return;
    chance = c.chance;
    sides = c.sides;
    if (c.table && wanderingTables.some((t) => t.id === c.table)) tableId = c.table;
  }
  const presetChance = $derived(data.chances.find((x) => x.terrain === terrain) ?? null);

  // ── treasure ──
  let letter = $state(untrack(() => data.treasure[0]?.letter ?? ''));
  const treasureType = $derived(data.treasure.find((t) => t.letter === letter) ?? data.treasure[0] ?? null);
  const treasureLabel = (t) => `${t.letter}${t.individual ? ' (individual)' : t.lair ? ' (lair)' : ''}`;

  // ── book tables ──
  let query = $state('');
  const bookCount = $derived(data.book.reduce((n, g) => n + g.tables.length, 0));
  const bookShown = $derived.by(() => {
    const q = query.trim().toLowerCase();
    if (!q) return data.book;
    return data.book.map((g) => ({ ...g, tables: g.tables.filter((t) => t.name.toLowerCase().includes(q)) }))
      .filter((g) => g.tables.length);
  });
  const KINDS = { encounter: 'Random encounters', wandering: 'Wandering monsters', treasure: 'Treasure', other: 'Other' };
</script>

{#snippet rollForm(t)}
  <form method="post" action="{base}/{t.id}/roll" class="campaign-inline"><Token {csrf} /><button class="btn" aria-label="Roll on {t.name}">Roll</button></form>
{/snippet}

<Shell title="Tables — {campaign.name}">
  <header class="campaign-heading"><h1>Tables</h1><p>{campaign.name} · Roll on the books' tables and your own, check for wandering monsters and roll treasure types. Only you see these rolls; send the monsters they turn up to an encounter.</p>
    <div class="campaign-actions"><a class="btn" href="/campaigns/{campaign.id}/encounters">Encounters</a><a class="btn" href="/campaigns/{campaign.id}">Back to roster</a></div></header>

  <section class="group" data-results><div class="bar">Recent results<span class="meta">newest first</span></div><div class="gbody">
    {#if data.results.length}
      {#each data.results as r (r.id)}<TableResult result={r} campaignId={campaign.id} {csrf} encounters={data.encounters} />{/each}
      <form method="post" action="{base}/results/clear" class="campaign-actions"><Token {csrf} /><button class="btn danger">Clear results</button></form>
    {:else}<p class="campaign-meta">Rolls, checks and treasure appear here.</p>{/if}
  </div></section>

  <div class="campaign-columns">
    <section class="group" data-check><div class="bar">Wandering monster check</div><div class="gbody">
      <form method="post" action="{base}/check" class="campaign-form"><Token {csrf} />
        {#if data.chances.length}
          <label>Where<select value={terrain} onchange={(e) => preset(e.currentTarget.value)} aria-label="Terrain">
            <option value="">Choose a terrain…</option>
            {#each data.chances as c (c.terrain)}<option value={c.terrain}>{c.terrain} ({c.chance} in {c.sides})</option>{/each}
          </select></label>
          {#if presetChance?.when}<p class="campaign-meta">Check {presetChance.when}{#if presetChance.page} · {presetChance.page}{/if}</p>{/if}
        {/if}
        <div class="enc-inline">
          <label>Chance<input type="number" name="chance" min="0" max={sides} bind:value={chance} aria-label="Chance"></label>
          <label>In<input type="number" name="sides" min="2" max="100" bind:value={sides} aria-label="Sides"></label>
        </div>
        <label>Table to roll on an encounter<select name="table_id" bind:value={tableId} aria-label="Wandering table">
          <option value="">No table</option>
          {#each wanderingTables as t (t.id)}<option value={t.id}>{t.name}{t.custom ? ' (yours)' : ''}</option>{/each}
        </select></label>
        <button class="btn dark">Wandering check</button>
      </form>
    </div></section>

    {#if data.treasure.length}
      <section class="group" data-treasure><div class="bar">Treasure</div><div class="gbody">
        <form method="post" action="{base}/treasure" class="campaign-form"><Token {csrf} />
          <div class="enc-inline">
            <label>Treasure type<select name="letter" bind:value={letter} aria-label="Treasure type">
              {#each data.treasure as t (t.letter)}<option value={t.letter}>{treasureLabel(t)}</option>{/each}
            </select></label>
            {#if treasureType?.individual}<label>Individuals<input type="number" name="individuals" min="1" max="1000" value="1" aria-label="Individuals"></label>{/if}
          </div>
          <button class="btn dark">Roll treasure</button>
        </form>
      </div></section>
    {/if}
  </div>

  <section class="group" data-custom><div class="bar">Your tables<span class="meta">{data.custom.length}</span></div><div class="gbody">
    {#if data.custom.length}<ul class="campaign-list">{#each data.custom as t (t.id)}
      <li data-table={t.id}><span><strong>{t.name}</strong> <span class="campaign-meta campaign-item-detail">{KINDS[t.kind] ?? t.kind} · {t.die} · {t.entries} {t.entries === 1 ? 'entry' : 'entries'}</span></span>
        <span class="campaign-actions">{@render rollForm(t)}<a class="btn" href="{base}/{t.id}">Open</a></span></li>{/each}</ul>
    {:else}<p>No tables of your own yet: make random encounter, wandering monster or treasure tables.</p>{/if}
    <a class="btn dark" href="{base}/new">New table</a>
  </div></section>

  {#if bookCount}
    <section class="group" data-book><div class="bar">Book tables<span class="meta">{bookCount}</span></div><div class="gbody">
      {#if bookCount > 15}<label class="tables-search">Search<input type="search" bind:value={query} placeholder="Dungeon level 1, magic swords…" aria-label="Search book tables"></label>{/if}
      {#each bookShown as g (g.name)}
        <h3 class="tables-group">{g.name}</h3>
        <ul class="campaign-list">{#each g.tables as t (t.id)}
          <li data-table={t.id}><span><strong>{t.name}</strong> <span class="campaign-meta campaign-item-detail">{t.die}{#if t.source_name} · {t.source_name}{/if}{#if t.page}, {t.page}{/if}</span></span>
            <span class="campaign-actions">{@render rollForm(t)}<a class="btn" href="{base}/{t.id}" aria-label="View {t.name}">View</a></span></li>{/each}</ul>
      {:else}<p class="campaign-meta">No table matches.</p>{/each}
    </div></section>
  {/if}
</Shell>

<style>
  .tables-group{margin:14px 0 2px;font:400 16px var(--unc)}
  .tables-search{display:grid;gap:5px;max-width:40ch;font:500 13px var(--display);letter-spacing:.04em}
</style>
