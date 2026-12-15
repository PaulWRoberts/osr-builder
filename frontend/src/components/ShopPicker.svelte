<script>
  // The one acquisition picker. Pure presentation: it renders the server's
  // `catalog` (AcquisitionCatalog) and calls `onpick(line, mode)` with an
  // AcquisitionLine; the host posts it. Its shape follows the catalog's modes:
  //   • buy and add (the sheet): two intents, Market (buy with your coins)
  //     and Found or given (record it, no coins), so every row has one button;
  //   • buy only (the wizard): the Market alone;
  //   • add only (the referee's pickers): Items · Enchanted · Spell books and
  //     scrolls · Treasure, every button an add.
  // `addLabel` (when given) names every free-add button; `notUsableTitle` is
  // the reason shown on rows the owner's class cannot use. `start` opens the
  // picker on an intent and a choice ({intent: 'found', choice: 'scribe'}).
  import { SvelteSet } from 'svelte/reactivity';
  import DetailCard from './DetailCard.svelte';
  import SpellSourceAdd from './SpellSourceAdd.svelte';
  import { app } from '../lib/state.svelte.js';
  import { catalogLine, defaultMaterial, enchantedLine, materialOption } from '../lib/acquire.js';
  import { money } from '../lib/format.js';
  import { categoryIndex } from '../lib/shop.js';

  let {
    catalog, gold = null, onpick, addLabel = null, notUsable = null,
    notUsableTitle = 'Your class cannot use this item', treasureExtra = null, start = null,
  } = $props();

  const canBuy = $derived(catalog.modes.includes('buy'));
  const canAdd = $derived(catalog.modes.includes('add'));
  const dual = $derived(canBuy && canAdd);
  const freeAdds = $derived(catalog.free_adds !== false);

  // Which list is showing. Dual: intent (market | found) and, in found, the
  // choice (shop | enchant | scribe | treasure | note). Add only: the tab.
  let intent = $state('market');
  let choice = $state('shop');
  $effect.pre(() => {
    if (!start) return;
    if (start.intent) intent = start.intent;
    if (start.choice) choice = start.choice;
  });
  const CHOICE_LABELS = { shop: 'Item', enchant: 'Enchanted item', scribe: 'Spell book or scroll',
    treasure: 'Gems, jewellery & coins', note: 'Something else' };
  const TAB_LABELS = { shop: 'Items', enchant: 'Enchanted', scribe: 'Spell books & scrolls', treasure: 'Treasure' };
  const choices = $derived([...catalog.tabs, ...(catalog.tabs.includes('treasure') ? ['note'] : [])]);
  const choiceOpen = (c) => freeAdds || c === 'note';
  // a strict shop leaves only the note open
  const current = $derived(!dual ? choice
    : intent === 'market' ? 'market'
      : choiceOpen(choice) && choices.includes(choice) ? choice : 'note');
  const listMode = $derived(current === 'market' || current === 'shop');
  const rowMode = $derived(current === 'market' || (!dual && !canAdd) ? 'buy' : 'add');

  // Material drop-downs: a row's pick (kept while its option still exists),
  // else the option the server marks default (the setting's dominant material).
  let matPicks = $state({});
  const matOf = (item) => {
    const pick = matPicks[item.id];
    return pick !== undefined && materialOption(item, pick) ? pick : defaultMaterial(item);
  };
  const optOf = (item) => materialOption(item, matOf(item));
  const priceOf = (item) => optOf(item)?.cost_gp ?? item.cost_gp;
  const bundleOf = (item) => optOf(item)?.bundle_count ?? item.bundle_count;
  const weightOf = (item) => optOf(item)?.weight_cn ?? item.weight_cn;
  const poor = (item) => gold !== null && priceOf(item) > gold;
  // a host-supplied list of ids it can't use overrides the server's per-row flag
  const usable = (item) => (notUsable ? !notUsable.includes(item.id) : item.class_allowed);
  // What a row offers: the Market sells only what is for sale.
  const forSale = (item) => !item.magic && item.buyable !== false;
  const inList = (item) => (rowMode === 'buy' ? forSale(item) : true);

  let query = $state('');
  const q = $derived(query.trim().toLowerCase());
  const matches = (item) => inList(item) && (!q || item.name.toLowerCase().includes(q));

  // Folding: the catalog's folded categories (rarely bought, or all of them
  // for the referee) start closed; a search opens every category it
  // matches, and the player's own choices last for the visit.
  const startsFolded = (category) => (catalog.folded ?? []).includes(category.id);
  let openCats = $state({});
  const isOpen = (category) => (q ? true : (openCats[category.id] ?? !startsFolded(category)));
  // The player's choice is taken from the summary's click and the state drives
  // the details (the browser's own toggle is cancelled). Read from the toggle
  // event instead, it came a task later, after a search may have begun and
  // opened everything, so a close was lost (Vehicles came back open when the
  // search was cleared).
  const onSummary = (category, event) => {
    if (q) return;            // a search holds every match open
    event.preventDefault();
    openCats[category.id] = !isOpen(category);
  };
  // Rows the owner can't use sink below the rest of their category.
  const usableFirst = (items) => [...items.filter(usable), ...items.filter((it) => !usable(it))];
  const index = $derived(categoryIndex(catalog.shop, inList));
  const shownCats = $derived(catalog.shop.filter((c) => c.items.some(inList)));
  let jump = $state('');
  function jumpTo(id) {
    if (!id) return;
    query = '';
    openCats[id] = true;
    requestAnimationFrame(() => {
      const el = document.querySelector(`details.shop-cat-group[data-shop-category="${id}"]`);
      el?.scrollIntoView({ block: 'start', behavior: 'smooth' });
      el?.querySelector('summary')?.focus({ preventScroll: true });
    });
    jump = '';
  }

  const expanded = new SvelteSet();
  function toggleDetail(event, uid) {
    if (event.target.closest('form, button:not(.row-name), a, select')) return;
    if (expanded.has(uid)) expanded.delete(uid); else expanded.add(uid);
  }

  // Enchant: the base list follows the chosen enchantment.
  const enchants = $derived(catalog.enchant);
  let enchPick = $state('');
  const enchId = $derived(enchants.some((c) => c.id === enchPick) ? enchPick : (enchants[0]?.id ?? ''));
  let basePick = $state('');
  const enchBases = $derived(enchants.find((c) => c.id === enchId)?.bases ?? []);
  const baseId = $derived(enchBases.some((b) => b.id === basePick) ? basePick : (enchBases[0]?.id ?? ''));
  // The base's material ("" = steel); back to steel whenever the base changes.
  let enchMatPick = $state('');
  const enchBase = $derived(enchBases.find((b) => b.id === baseId) ?? null);
  const enchMaterials = $derived(enchBase?.materials ?? []);
  const enchMat = $derived(enchMaterials.some((m) => m.id === enchMatPick) ? enchMatPick : '');
  const addEnchanted = () => {
    if (enchBase) onpick(enchantedLine(enchBase, enchId, enchMat), 'add');
  };

  // A pick that went through clears the entry boxes; a refused one keeps them.
  const afterPick = (result, clear) => Promise.resolve(result).then((ok) => { if (ok !== false) clear(); });

  // Scribe
  const addSource = (fields) => onpick({ kind: 'spell_source', count: 1, ...fields }, 'add');

  // Treasure: gems and jewellery
  let gemValue = $state('100');
  let gemCustom = $state('');
  let gemCount = $state(1);
  let gemLabel = $state('');
  const addGem = () => {
    const value = parseInt(gemCustom, 10) || parseInt(gemValue, 10);
    afterPick(onpick({ kind: 'gem', value, count: Math.max(1, parseInt(gemCount, 10) || 1), label: gemLabel }, 'add'),
      () => { gemCustom = ''; gemCount = 1; gemLabel = ''; });
  };
  let jewMode = $state('random');
  let jewValue = $state('');
  let jewLabel = $state('');
  let jewDamaged = $state(false);
  const jewSet = $derived(jewMode === 'set');
  const jewGp = $derived(parseInt(jewValue, 10) || 0);
  const addJewellery = () => {
    if (jewSet && jewGp < 1) return;
    afterPick(onpick({ kind: 'jewellery', value: jewSet ? jewGp : null, label: jewLabel, damaged: jewDamaged }, 'add'),
      () => { jewValue = ''; jewLabel = ''; jewDamaged = false; });
  };

  // Other Possessions: a free-text note
  let possession = $state('');
  const addPossession = () => {
    const text = possession.trim();
    if (!text) return;
    afterPick(onpick({ kind: 'possession', text }, 'add'), () => { possession = ''; });
  };

  const weightHead = $derived(catalog.weight === 'slots' ? 'Slots' : catalog.weight === 'cn' ? 'cn' : null);
  const cols = $derived(weightHead ? 4 : 3);
  const weightCell = (item) => (catalog.weight === 'slots' ? (item.slots ?? '')
    : (weightOf(item) > 0 ? weightOf(item) * bundleOf(item) : ''));
</script>

<div class={['equip-ui', dual && 'dual']}>
  {#if dual}
    <div class="intent-tabs" role="group" aria-label="What you are doing">
      <button type="button" class={['intent', intent === 'market' && 'on']} data-intent="market"
              aria-pressed={intent === 'market'} onclick={() => { intent = 'market'; }}>
        <span class="intent-name">Market</span><span class="intent-hint">buy with your coins</span></button>
      <button type="button" class={['intent', intent === 'found' && 'on']} data-intent="found"
              aria-pressed={intent === 'found'} onclick={() => { intent = 'found'; }}>
        <span class="intent-name">Found or given</span><span class="intent-hint">record it, no coins</span></button>
    </div>
    <div class="found-head" hidden={intent !== 'found'}>
      {#if !freeAdds}
        <p class="shop-banner" data-testid="strict-shop-banner"><b>Your campaign has a strict shop.</b>
          Your referee records what you find from the award page, so items and treasure can’t be added here.
          You can still write a note.</p>
      {/if}
      <div class="found-choices" role="group" aria-label="What you found or were given">
        {#each choices as c (c)}
          <button type="button" class={['gbtn', 'plain', 'found-choice', current === c && 'on']} data-tab={c}
                  aria-pressed={current === c} disabled={!choiceOpen(c)} onclick={() => { choice = c; }}>{CHOICE_LABELS[c]}</button>
        {/each}
      </div>
    </div>
  {:else if canAdd && catalog.tabs.length > 1}
    <div class="tabs" id="equip-tabs" role="group" aria-label="What to add">
      {#each catalog.tabs as t (t)}
        <button type="button" class={['tab', current === t && 'on']} data-tab={t}
                aria-pressed={current === t} onclick={() => { choice = t; }}>{TAB_LABELS[t]}</button>
      {/each}
    </div>
  {/if}

  {#if catalog.tabs.includes('shop')}
    <div data-pane="shop" hidden={!listMode}>
      <div class="shop-findbar">
        <input type="search" id="shop-search" class="search" placeholder="Search by name…"
               aria-label="Search items" bind:value={query}>
        {#if index.everyday.length + index.rarely.length > 1}
          <select class="shop-jump" aria-label="Jump to a category" bind:value={jump} onchange={() => jumpTo(jump)}>
            <option value="">Jump to…</option>
            {#each index.everyday as c (c.id)}<option value={c.id}>{c.name} ({c.count})</option>{/each}
            {#if index.rarely.length}
              <optgroup label="Rarely bought">
                {#each index.rarely as c (c.id)}<option value={c.id}>{c.name} ({c.count})</option>{/each}
              </optgroup>
            {/if}
          </select>
        {/if}
      </div>
      {#if index.everyday.length + index.rarely.length > 1}
        <nav class="shop-index" aria-label="Categories">
          {#each index.everyday as c (c.id)}
            <button type="button" class="shop-index-link" onclick={() => jumpTo(c.id)}>{c.name} <span class="num">{c.count}</span></button>
          {/each}
          {#if index.rarely.length}
            <span class="shop-index-bar" aria-hidden="true"></span><span class="shop-index-cap">Rarely bought</span>
            {#each index.rarely as c (c.id)}
              <button type="button" class="shop-index-link" onclick={() => jumpTo(c.id)}>{c.name} <span class="num">{c.count}</span></button>
            {/each}
          {/if}
        </nav>
      {/if}

      {#each shownCats as category (category.id)}
        {@const shown = category.items.some(matches)}
        {@const count = category.items.filter(matches).length}
        <details class={['shop-cat-group', category.rarely && 'rarely']} data-shop-category={category.id} open={isOpen(category)}
                 style:display={shown ? null : 'none'}>
          <summary class="shop-cat" data-shop-category={category.id} onclick={(e) => onSummary(category, e)}><span class="shop-cat-name">{category.name}</span>{#if category.id === 'animals' || category.id === 'vehicles'} <span class="shop-cat-note">joins your Company, and carries its own load</span>{/if}<span class="shop-cat-count"><span class="num">{count}</span> {count === 1 ? 'item' : 'items'}</span></summary>
          {#if category.weight_note && weightHead}<p class="hint shop-weight-note">{category.weight_note}.</p>{/if}
          <table class="dtable shop-table" data-shop-category={category.id}>
            <thead><tr><th>Item</th><th class="n">Cost</th>{#if weightHead}<th class="n">{weightHead}</th>{/if}<th><span class="sr-only">Action</span></th></tr></thead>
            <tbody>
              {#each usableFirst(category.items) as item (item.id)}
                {@const uid = `shop-${category.id}-${item.id}`}
                {@const hasDetail = !!(item.detail || !usable(item) || optOf(item)?.wait)}
                <tr class={['shop-row', rowMode === 'buy' && poor(item) && 'out', !usable(item) && 'unusable']}
                    data-item={item.id}
                    data-shop-name={item.name.toLowerCase()} data-detail-toggle={uid}
                    style:display={matches(item) ? null : 'none'}
                    onclick={(e) => hasDetail && toggleDetail(e, uid)}>
                  <td>
                    {#if hasDetail}
                      <button type="button" class="row-name" aria-expanded={expanded.has(uid) ? 'true' : 'false'}
                              aria-controls="{uid}-detail" onclick={(e) => { e.stopPropagation(); toggleDetail(e, uid); }}>{item.name}</button>
                    {:else}<span class="row-name">{item.name}</span>{/if}
                    {#if bundleOf(item) > 1} <span class="tag faint bundle">×{bundleOf(item)}</span>{/if}
                    {#if !usable(item)} <span class="tag not-usable">Not usable</span>{/if}
                    {#if item.materials?.length}
                      <select class="material-select" data-material-for={item.id} aria-label="Material for {item.name}"
                              value={matOf(item)} onchange={(e) => { matPicks[item.id] = e.currentTarget.value; }}>
                        {#each item.materials as m (m.id)}<option value={m.id}>{m.name}{m.bundle_count === 1 && item.bundle_count > 1 ? ', sold singly' : ''}{rowMode === 'buy' ? ` · ${money(m.cost_gp)} gp` : ''}</option>{/each}
                      </select>
                    {/if}
                  </td>
                  <td class="n cost">{#if item.magic}—{:else}<span class="num">{money(priceOf(item))}</span> gp{/if}</td>
                  {#if weightHead}<td class="n wt num">{weightCell(item)}</td>{/if}
                  <td class="n act">
                    {#if rowMode === 'buy'}
                      <button class="gbtn buy" type="button" data-pick="buy" data-item={item.id}
                              aria-label="Buy {item.name}, {money(priceOf(item))} gp{usable(item) ? '' : ', not usable by you'}"
                              disabled={poor(item)} onclick={() => onpick(catalogLine(item, matOf(item)), 'buy')}><span class="gem"></span>Buy</button>
                    {:else}
                      <button class="gbtn add" type="button" data-pick="add" data-item={item.id}
                              aria-label="{addLabel ?? 'Add'} {item.name}"
                              onclick={() => onpick(catalogLine(item, matOf(item)), 'add')}><span class="gem"></span>{addLabel ?? 'Add'}</button>
                    {/if}
                  </td>
                </tr>
                {#if hasDetail}
                  <tr class={['row-detail', !expanded.has(uid) && 'collapsed']} data-detail-for={uid} id="{uid}-detail">
                    <td colspan={cols}>
                      <!-- The reason in words, not only a hover title (phones have no hover). -->
                      {#if !usable(item)}<p class="not-usable-why">Not usable. {notUsableTitle}.</p>{/if}
                      {#if optOf(item)?.wait}<p class="material-wait">{optOf(item).wait}</p>{/if}
                      {#if item.detail}<DetailCard card={item.detail} />{/if}
                    </td>
                  </tr>
                {/if}
              {/each}
            </tbody>
          </table>
        </details>
      {/each}
      {#if !shownCats.some((c) => c.items.some(matches))}
        <p class="hint">Nothing here matches “{query}”.</p>
      {/if}

      {#if canAdd && !dual}
        <div class="ov-section" style="margin-top:12px">
          <h4>Other Possessions</h4>
          <div class="inline-form">
            <input type="text" name="text" placeholder="A note, e.g. bronze key…" aria-label="Custom item"
                   style="flex:1;min-width:0;font-size:13px" bind:value={possession}
                   onkeydown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addPossession(); } }}>
            <button type="button" class="btn" data-pick="possession" onclick={addPossession}>Add</button>
          </div>
        </div>
      {/if}
    </div>
  {/if}

  {#if catalog.tabs.includes('enchant')}
    <div data-pane="enchant" hidden={current !== 'enchant'}>
      {#if enchants.length}
        <div class="ov-section"><h4>Add an enchanted item</h4>
          <div class="enchant-add-form">
            <label class="f"><span class="lab">Enchantment</span>
              <select id="ench-select" value={enchId}
                      onchange={(e) => { enchPick = e.currentTarget.value; basePick = ''; enchMatPick = ''; }}>
                {#each enchants as c (c.id)}
                  <option value={c.id}>{c.name_template.replace('{base}', '…')} ({c.kind})</option>
                {/each}
              </select>
            </label>
            <label class="f"><span class="lab">Base item</span>
              <select id="ench-base-select" value={baseId}
                      onchange={(e) => { basePick = e.currentTarget.value; enchMatPick = ''; }}>
                {#each enchants as c (c.id)}
                  {#each c.bases as b (b.id)}
                    <option value={b.id} data-ench={c.id} hidden={c.id !== enchId}>{b.name}</option>
                  {/each}
                {/each}
              </select>
            </label>
            {#if enchMaterials.length}
              <label class="f"><span class="lab">Material</span>
                <select id="ench-material-select" value={enchMat}
                        onchange={(e) => { enchMatPick = e.currentTarget.value; }}>
                  {#each enchMaterials as m (m.id)}<option value={m.id}>{m.name}</option>{/each}
                </select>
              </label>
            {/if}
            <button class="gbtn" type="button" data-pick="enchanted" onclick={addEnchanted}><span class="gem"></span>{addLabel ?? 'Add enchanted item'}</button>
          </div>
        </div>
      {/if}
    </div>
  {/if}

  {#if catalog.tabs.includes('scribe')}
    <div data-pane="scribe" hidden={current !== 'scribe'}>
      {#if catalog.scribe}
        <div class="ov-section"><h4>Add a spell book or scroll</h4>
          {#key app.dataVersion}
            <SpellSourceAdd options={catalog.scribe} onadd={addSource} submitLabel={addLabel ?? undefined} />
          {/key}
        </div>
      {/if}
    </div>
  {/if}

  {#if catalog.tabs.includes('treasure')}
    <div data-pane="treasure" hidden={current !== 'treasure'}>
      {@render treasureExtra?.()}

      <div class="ov-section"><h4>Gems</h4>
        <div style="margin-top:8px">
          <label class="f"><span class="lab">Value</span>
            <select bind:value={gemValue}>
              <option value="10">10 gp</option>
              <option value="50">50 gp</option>
              <option value="100">100 gp</option>
              <option value="500">500 gp</option>
              <option value="1000">1,000 gp</option>
            </select>
          </label>
          <label class="f"><span class="lab">or custom gp (overrides dropdown)</span><input type="number" min="1" bind:value={gemCustom}></label>
          <label class="f"><span class="lab">Count</span><input type="number" min="1" bind:value={gemCount}></label>
          <label class="f"><span class="lab">Label (optional)</span><input type="text" placeholder="e.g. ruby" bind:value={gemLabel}></label>
          <button class="gbtn" type="button" data-pick="gem" onclick={addGem}><span class="gem"></span>{addLabel ?? 'Add gem'}</button>
        </div>
      </div>

      <div class="ov-section"><h4>Jewellery</h4>
        <div style="margin-top:8px">
          <label class="f"><span class="lab">Value</span>
            <select bind:value={jewMode}>
              <option value="random">Random (3d6 × 100)</option>
              <option value="set">Set value</option>
            </select>
          </label>
          <label class="f"><span class="lab">gp (if set)</span><input type="number" min="1" bind:value={jewValue}></label>
          <label class="f"><span class="lab">Label (optional)</span><input type="text" placeholder="e.g. gold necklace" bind:value={jewLabel}></label>
          <label class="f"><span class="lab">Damaged</span><input type="checkbox" bind:checked={jewDamaged}></label>
          <button class="gbtn" type="button" data-pick="jewellery" disabled={jewSet && jewGp < 1} onclick={addJewellery}><span class="gem"></span>{addLabel ?? 'Add jewellery'}</button>
        </div>
      </div>
    </div>
  {/if}

  {#if dual && catalog.tabs.includes('treasure')}
    <div data-pane="note" class="ov-section" hidden={current !== 'note'}>
      <h4>Something else</h4>
      <p class="hint">A line under Other possessions: a bronze key, a letter, a debt owed.</p>
      <div class="inline-form">
        <input type="text" name="text" placeholder="A note, e.g. bronze key…" aria-label="Custom item"
               style="flex:1;min-width:0" bind:value={possession}
               onkeydown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addPossession(); } }}>
        <button type="button" class="gbtn" data-pick="possession" onclick={addPossession}><span class="gem"></span>Add note</button>
      </div>
    </div>
  {/if}
</div>
