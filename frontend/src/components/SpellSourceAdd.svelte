<script>
  // Add-spell-document picker: stage spells (with charges) and hand the host one
  // spell id per charge, plus a parallel ``reversed`` flag per charge (a
  // reversible spell may be written in its reversed form, e.g. Darkness). Kind/caster/list pick the pool; changing any of them
  // clears the staged picks. The server re-validates everything. Remounted per
  // data refresh by the parent.
  import { spellTerms } from '../lib/format.js';
  import { app } from '../lib/state.svelte.js';

  let { options, onadd, submitLabel = 'Add to inventory' } = $props();
  // "L1" / "Divine" (OSE), "R1" / "Holy" (Dolmenwood).
  const st = $derived(spellTerms(app.game?.terms));

  const MAX_SCROLL_SPELLS = 7;
  // svelte-ignore state_referenced_locally
  let kind = $state(options.advanced ? 'spellbook' : 'scroll');
  let casterPick = $state('arcane');
  // svelte-ignore state_referenced_locally
  let listId = $state(options.arcane_lists[0]?.list_id ?? '');
  let qty = $state(1);
  let staged = $state([]);
  let pickId = $state('');
  let pickReversed = $state(false);
  // svelte-ignore state_referenced_locally
  let language = $state(options.languages[0]?.id ?? 'Common');
  let sourceName = $state('');
  let author = $state('');

  const isBook = $derived(kind === 'spellbook');
  const caster = $derived(isBook ? 'arcane' : casterPick);
  const allSpells = $derived([
    ...options.arcane_lists.flatMap((g) => g.spells.map((s) => ({ ...s, caster: 'arcane', list: g.list_id }))),
    ...options.divine_spells.map((s) => ({ ...s, caster: 'divine', list: '' })),
  ]);
  const visible = (s) => s.caster === caster && (!isBook || s.list === listId);
  const pick = $derived(allSpells.some((s) => s.id === pickId && visible(s))
    ? pickId : (allSpells.find(visible)?.id ?? ''));
  const total = $derived(staged.reduce((t, it) => t + it.n, 0));
  const pickSpell = $derived(allSpells.find((s) => s.id === pick && visible(s)));
  const canReverse = $derived(!!pickSpell?.reversible);

  function reset() { staged = []; pickId = ''; }
  function emit() {
    onadd({
      source_kind: kind, caster_type: caster, list_id: isBook ? listId : '',
      language, name: sourceName, author,
      spell_ids: staged.flatMap((it) => Array.from({ length: it.n }, () => it.id)),
      reversed: staged.flatMap((it) => Array.from({ length: it.n }, () => it.reversed)),
    });
  }
  function add() {
    const spell = pickSpell;
    if (!spell) return;
    const reversed = !!(spell.reversible && pickReversed);
    const written = reversed ? (spell.reverse_name || spell.name) : spell.name;
    const label = `${written} (${st.short(spell.level)})${reversed ? ' — reversed' : ''}`;
    const key = `${spell.id}:${reversed ? 'r' : 'n'}`;
    let n = Math.max(1, parseInt(qty, 10) || 1);
    if (isBook) {
      // a book records each spell once, in one form
      if (staged.some((it) => it.id === spell.id)) return;
      staged = [...staged, { key, id: spell.id, reversed, label, n: 1 }];
      return;
    }
    const room = MAX_SCROLL_SPELLS - total;
    if (room <= 0) return;
    n = Math.min(n, room);
    const existing = staged.find((it) => it.key === key);
    staged = existing
      ? staged.map((it) => (it === existing ? { ...it, n: it.n + n } : it))
      : [...staged, { key, id: spell.id, reversed, label, n }];
  }
</script>

<div id="spell-source-add-form">
  <label class="f"><span class="lab">Type</span>
    <select id="ss-kind" bind:value={kind} onchange={reset}>
      {#if options.advanced}<option value="spellbook">Spell Book (arcane)</option>{/if}
      <option value="scroll">Spell Scroll</option>
    </select>
  </label>
  <label class="f"><span class="lab">Magic</span>
    <select id="ss-caster-type" value={caster} disabled={isBook}
            onchange={(e) => { casterPick = e.currentTarget.value; reset(); }}>
      <option value="arcane">{st.caster('arcane')}</option>
      <option value="divine">{st.caster('divine')}</option>
    </select>
  </label>
  <label id="ss-list-label" class="f" style:display={isBook ? '' : 'none'}><span class="lab">Spell list</span>
    <select id="ss-list" bind:value={listId} disabled={!isBook} onchange={reset}>
      {#each options.arcane_lists as grp (grp.list_id)}<option value={grp.list_id}>{grp.label}</option>{/each}
    </select>
  </label>
  <label id="ss-language-label" class="f" style:display={(!isBook && caster === 'divine') || (isBook && options.book_language) ? '' : 'none'}><span class="lab">Language</span>
    <select id="ss-language" bind:value={language}>
      {#each options.languages as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
    </select>
  </label>
  <label class="f"><span class="lab">Name (optional)</span>
    <input type="text" bind:value={sourceName} placeholder="e.g. Rival's grimoire">
  </label>
  <label class="f"><span class="lab">Author (optional)</span>
    <input type="text" id="ss-author" bind:value={author} placeholder="e.g. Neem, Frogmancer">
  </label>
  <div class="f"><span class="lab">Add spells<span id="ss-spell-cap" class="hint" style="font-weight:400;text-transform:none;letter-spacing:0" style:display={isBook ? 'none' : ''}> — a scroll holds up to 7 charges</span></span>
    <div class="inline-form">
      <select id="ss-spell-pick" aria-label="Spell to add" value={pick} onchange={(e) => { pickId = e.currentTarget.value; }}>
        {#each allSpells as s (`${s.caster}:${s.list}:${s.id}`)}
          <option value={s.id} data-caster={s.caster} data-list={s.list} data-label="{s.name} ({st.short(s.level)})" hidden={!visible(s)}>{s.name} ({st.short(s.level)})</option>
        {/each}
      </select>
      <label id="ss-reversed-label" class="small" style:display={canReverse ? '' : 'none'}
             title="Write it in its reversed form">
        <input type="checkbox" id="ss-reversed" bind:checked={pickReversed} disabled={!canReverse}>
        {pickSpell?.reverse_name ? `Reversed (${pickSpell.reverse_name})` : 'Reversed'}
      </label>
      <input type="number" id="ss-spell-qty" bind:value={qty} min="1" max="7" style="width:56px" style:display={isBook ? 'none' : ''}>
      <button type="button" class="btn" id="ss-add-spell" onclick={add}>Add</button>
    </div>
  </div>
  <ul id="ss-staged" style="list-style:none;padding:0;margin:6px 0">
    {#each staged as it, idx (it.key)}
      <li>{it.label}{it.n > 1 ? `  ×${it.n}` : ''}  <button type="button" class="btn link"
        onclick={() => { staged = staged.filter((_, i) => i !== idx); }}>remove</button></li>
    {/each}
  </ul>
  <button class="btn solid" type="button" id="ss-submit" disabled={staged.length === 0} onclick={emit}>{submitLabel}</button>
</div>
