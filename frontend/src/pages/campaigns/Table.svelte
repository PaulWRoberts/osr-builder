<script>
  // One rollable table. The campaign's own tables open in an editor: name,
  // kind, die, and rows that each cover a roll or span and may name a
  // catalogue monster or a typed ("slim") one, how many appear, and another
  // table to roll on too. The whole table posts as JSON in `table`; the server
  // checks the rows cover the die once. A book table shows read only. Either
  // way the recent rolls on this table can go to an encounter.
  import { untrack } from 'svelte';
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  import TableResult from '../../components/TableResult.svelte';
  let { data } = $props();
  const campaign = $derived(data.campaign);
  const csrf = $derived(data.csrf);
  const table = $derived(data.table);
  const base = $derived(`/campaigns/${data.campaign.id}/tables`);
  const action = $derived(data.table.id ? `${base}/${data.table.id}` : `${base}/new`);

  const KINDS = [
    { id: 'encounter', label: 'Random encounters' },
    { id: 'wandering', label: 'Wandering monsters' },
    { id: 'treasure', label: 'Treasure' },
    { id: 'other', label: 'Other' },
  ];
  const kindLabel = (id) => KINDS.find((k) => k.id === id)?.label ?? id;
  const DICE = ['1d4', '1d6', '1d8', '1d10', '1d12', '1d20', '2d6', 'd%'];

  const byId = $derived(Object.fromEntries(data.catalogue.map((m) => [m.id, m])));
  const byName = $derived(Object.fromEntries(data.catalogue.map((m) => [m.name.toLowerCase(), m])));

  // ── editor state (the page remounts per table, so start from the payload once) ──
  let seq = 0;
  const blankSlim = () => ({ name: '', hd: '', hp: '', ac: '', morale: '' });
  function row(e = {}) {
    const monster = e.monster ? untrack(() => data.catalogue.find((m) => m.id === e.monster)) : null;
    return {
      key: ++seq, roll: String(e.roll ?? ''), text: e.text ?? '',
      what: e.monster ? 'catalogue' : e.slim ? 'typed' : 'none',
      monster: e.monster ?? '', query: monster?.name ?? e.monster_name ?? e.monster ?? '',
      slim: e.slim ? { ...blankSlim(), ...Object.fromEntries(Object.entries(e.slim).map(([k, v]) => [k, v ?? ''])) } : blankSlim(),
      count: e.count ?? '', table: e.table ?? '', rolls: e.rolls ?? 1,
      item: e.item ?? '', note: e.note ?? '', variant: e.variant ?? null,
    };
  }
  const start = untrack(() => data.table);
  let name = $state(start.name ?? '');
  let kind = $state(start.kind ?? 'encounter');
  let die = $state(start.die ?? '1d6');
  let wilderness = $state(!!start.wilderness);
  let note = $state(start.note ?? '');
  let rows = $state((start.entries ?? []).map(row));

  const addRow = () => { rows.push(row()); };
  const removeRow = (key) => { rows = rows.filter((r) => r.key !== key); };

  function pickByName(r) {
    const m = byName[r.query.trim().toLowerCase()];
    r.monster = m ? m.id : '';
    if (m && !r.text.trim()) r.text = m.name;
  }

  // The die's range: "1d8" → [1, 8], "2d6" → [2, 12], "d%" → [1, 100].
  function range(text) {
    const t = String(text).trim().toLowerCase().replace(/\s/g, '');
    if (['d%', '1d%', 'd100', '1d100'].includes(t)) return [1, 100];
    const m = /^(\d*)d(\d+)$/.exec(t);
    if (!m) return null;
    const n = Number(m[1] || 1), s = Number(m[2]);
    if (!n || !s) return null;
    return [n, n * s];
  }
  const dieRange = $derived(range(die));
  // Spread the die's results evenly over the rows (adding rows when there
  // are none, dropping rows past one per result).
  function numberRows() {
    if (!dieRange) return;
    const [lo, hi] = dieRange;
    const size = hi - lo + 1;
    if (!rows.length) rows = Array.from({ length: Math.min(size, 20) }, () => row());
    if (rows.length > size) rows = rows.slice(0, size);
    const n = rows.length;
    let next = lo;
    rows.forEach((r, i) => {
      const span = Math.floor(size / n) + (i < size % n ? 1 : 0);
      const end = next + span - 1;
      const fmt = (v) => (lo === 1 && hi === 100 && v === 100 ? '00' : String(v));
      r.roll = span === 1 ? fmt(next) : `${fmt(next)}-${fmt(end)}`;
      next = end + 1;
    });
  }

  const num = (v) => (v === '' || v === null || v === undefined ? undefined : Number(v));
  function entryJson(r) {
    const roll = r.roll.trim();
    const e = { roll: /^[1-9]\d*$/.test(roll) ? Number(roll) : roll, text: r.text.trim() };
    if (r.what === 'catalogue' && r.monster) {
      e.monster = r.monster;
      if (r.variant !== null && r.variant !== undefined) e.variant = r.variant;
    }
    if (r.what === 'typed' && (r.slim.name.trim() || r.slim.hd.trim())) {
      const slim = { name: r.slim.name.trim(), hd: String(r.slim.hd).trim() };
      for (const k of ['hp', 'ac', 'morale']) if (num(r.slim[k]) !== undefined) slim[k] = num(r.slim[k]);
      e.slim = slim;
    }
    if (r.what !== 'none' && String(r.count).trim()) e.count = String(r.count).trim();
    if (r.table) { e.table = r.table; e.rolls = Number(r.rolls) || 1; }
    if (r.item) e.item = r.item;
    if (r.note) e.note = r.note;
    return e;
  }
  // A catalogue row whose name matches no monster would save as plain text.
  const unpicked = $derived(rows.findIndex((r) => r.what === 'catalogue' && !r.monster));
  const posted = $derived(JSON.stringify({ name: name.trim(), kind, die: die.trim(), wilderness, note: note.trim(), entries: rows.map(entryJson) }));

  const confirmDelete = (event) => {
    if (!confirm(`Delete ${table.name}? This cannot be undone.`)) event.preventDefault();
  };
</script>

{#snippet rollButton()}
  <form method="post" action="{base}/{table.id}/roll" class="campaign-inline"><Token {csrf} /><input type="hidden" name="back" value="table"><button class="btn dark" aria-label="Roll on {table.name}">Roll</button></form>
{/snippet}

<Shell title="{table.id ? table.name : 'New table'} — {campaign.name}">
  <header class="campaign-heading"><h1>{table.id ? table.name : 'New table'}</h1>
    <p>{campaign.name} · {kindLabel(table.kind)} · {table.die}{#if !table.custom && table.source_name} · {table.source_name}{#if table.page}, {table.page}{/if}{/if}</p>
    <div class="campaign-actions">{#if table.id}{@render rollButton()}{/if}<a class="btn" href={base}>All tables</a><a class="btn" href="/campaigns/{campaign.id}/encounters">Encounters</a></div></header>

  {#if table.results?.length}
    <section class="group" data-results><div class="bar">Recent rolls<span class="meta">newest first</span></div><div class="gbody">
      {#each table.results as r (r.id)}<TableResult result={r} campaignId={campaign.id} {csrf} encounters={data.encounters} />{/each}
    </div></section>
  {/if}

  {#if table.custom}
    <form method="post" {action} data-table-form><Token {csrf} /><input type="hidden" name="table" value={posted}>
      <section class="group"><div class="bar">Table</div><div class="gbody campaign-form">
        <label>Name<input bind:value={name} maxlength="120" required autocomplete="off" placeholder="Haunted forest encounters" aria-label="Table name"></label>
        <div class="enc-inline">
          <label>Kind<select bind:value={kind} aria-label="Kind">{#each KINDS as k (k.id)}<option value={k.id}>{k.label}</option>{/each}</select></label>
          <label>Die<input bind:value={die} required size="6" placeholder="1d6" aria-label="Die"></label>
          <span class="campaign-actions tables-dice">{#each DICE as d (d)}<button type="button" class="btn" class:dark={die === d} onclick={() => (die = d)} aria-label="Use {d}">{d}</button>{/each}</span>
        </div>
        <label class="campaign-check"><input type="checkbox" bind:checked={wilderness}>Use the monsters' wilderness/lair number appearing</label>
        <label>Note (optional)<textarea bind:value={note} rows="2" maxlength="2000" aria-label="Note"></textarea></label>
      </div></section>

      <section class="group"><div class="bar">Entries<span class="meta">{rows.length}</span></div><div class="gbody">
        <datalist id="table-catalogue">{#each data.catalogue as m (m.id)}<option value={m.name}>HD {m.hd}{m.number_appearing ? ` · NA ${m.number_appearing}` : ''}</option>{/each}</datalist>
        {#each rows as r, i (r.key)}
          {@const picked = r.monster ? byId[r.monster] : null}
          <div class="tables-row" data-entry={i}>
            <div class="enc-inline">
              <label>Roll<input bind:value={r.roll} required size="5" placeholder="3 or 4-5" aria-label="Row {i + 1} roll"></label>
              <label class="tables-text">Text<input bind:value={r.text} required maxlength="300" placeholder="2d4 goblins" aria-label="Row {i + 1} text"></label>
              <label>What<select bind:value={r.what} aria-label="Row {i + 1} what">
                <option value="none">Nothing</option>
                {#if data.catalogue.length}<option value="catalogue">Catalogue monster</option>{/if}
                <option value="typed">Typed monster</option>
              </select></label>
              {#if r.what === 'catalogue'}
                <label>Monster<input list="table-catalogue" bind:value={r.query} oninput={() => pickByName(r)} onchange={() => pickByName(r)} placeholder="Search the catalogue" aria-label="Row {i + 1} monster"></label>
                {#if r.query && !picked}<span class="campaign-meta">Not in the catalogue</span>{/if}
              {:else if r.what === 'typed'}
                <label>Name<input bind:value={r.slim.name} maxlength="120" size="10" placeholder="Orc" aria-label="Row {i + 1} monster name"></label>
                <label>HD<input bind:value={r.slim.hd} maxlength="40" size="4" placeholder="1" aria-label="Row {i + 1} hit dice"></label>
                <label>HP<input type="number" bind:value={r.slim.hp} min="1" max="100000" placeholder="roll" aria-label="Row {i + 1} hit points"></label>
                <label>AC<input type="number" bind:value={r.slim.ac} min="-20" max="39" aria-label="Row {i + 1} AC"></label>
                <label>Morale<input type="number" bind:value={r.slim.morale} min="2" max="12" aria-label="Row {i + 1} morale"></label>
              {/if}
              {#if r.what !== 'none'}<label>Number<input bind:value={r.count} size="6" maxlength="20" placeholder={picked?.number_appearing || '1d6'} aria-label="Row {i + 1} number appearing"></label>{/if}
              <label>Then roll on<select bind:value={r.table} aria-label="Row {i + 1} linked table">
                <option value="">No table</option>
                {#each data.linkable as t (t.id)}<option value={t.id}>{t.name}{t.custom ? ' (yours)' : ''}</option>{/each}
              </select></label>
              {#if r.table}<label>Times<input type="number" bind:value={r.rolls} min="1" max="20" aria-label="Row {i + 1} times"></label>{/if}
              <button type="button" class="btn danger" onclick={() => removeRow(r.key)} aria-label="Remove row {i + 1}">Remove</button>
            </div>
          </div>
        {:else}<p class="campaign-meta">No entries yet.</p>{/each}
        <div class="campaign-actions">
          <button type="button" class="btn" onclick={addRow}>Add row</button>
          <button type="button" class="btn" onclick={numberRows} disabled={!dieRange}>Number rows {dieRange ? `${dieRange[0]}…${dieRange[1]}` : '1…N'} to fit the die</button>
        </div>
        <p class="campaign-meta">Each roll of the die must come up on exactly one row: a single number ("3") or a span ("4-5"). Leave Number blank to use the monster's number appearing.</p>
      </div></section>
      <div class="campaign-actions"><button class="btn dark" disabled={unpicked >= 0}>Save table</button>{#if unpicked >= 0}<span class="campaign-meta" role="status">Row {unpicked + 1}: pick a monster from the catalogue list.</span>{/if}<a class="btn" href={base}>Cancel</a></div>
    </form>
    {#if table.id}
      <form method="post" action="{base}/{table.id}/delete" onsubmit={confirmDelete} class="campaign-actions tables-delete"><Token {csrf} /><button class="btn danger">Delete table</button></form>
    {/if}
  {:else}
    <section class="group" data-entries><div class="bar">Entries<span class="meta">{table.entries.length}</span></div><div class="gbody">
      {#if table.note}<p>{table.note}</p>{/if}
      <div class="campaign-table-wrap"><table class="tables-view">
        <thead><tr><th>{table.die}</th><th>Result</th><th>Monster</th><th>Number</th><th>Then roll on</th></tr></thead>
        <tbody>{#each table.entries as e, i (i)}
          <tr><td class="num">{e.roll}</td><td>{e.text}{#if e.note} <span class="campaign-meta">{e.note}</span>{/if}</td>
            <td>{#if e.monster_name}{e.monster_name}{#if e.number_appearing} <span class="campaign-meta">NA {e.number_appearing}</span>{/if}{/if}</td>
            <td>{e.count ?? ''}</td>
            <td>{#if e.table_name}{e.table_name}{#if e.rolls > 1} × {e.rolls}{/if}{/if}</td></tr>
        {/each}</tbody>
      </table></div>
    </div></section>
  {/if}
</Shell>

<style>
  .tables-row{padding:8px 0;border-bottom:1px solid var(--hair)}
  .tables-text{flex:1 1 16ch}
  .tables-dice{gap:4px}
  .tables-delete{margin-top:var(--gap)}
  .tables-view{width:100%;border-collapse:collapse}
  .tables-view th, .tables-view td{text-align:left;padding:4px 8px;border-bottom:1px solid var(--hair);vertical-align:top}
</style>
