<script>
  // One top-level inventory location as a collapsible ledger section (C5
  // "quiet ledger"): a small-caps ruled header, then ruled rows with a glyph,
  // a rubric ×N quantity, a muted note and the cn column. The PC's own pane
  // splits into "Worn & wielded" and "Carried". `prefix` is the modal
  // id-prefix for loose rows; `open` opens the pane initially (the user's
  // toggle then sticks). `meta` (sheet.item_meta) gives per-catalog glyphs
  // (each row carries its own effective weight); `pursed` drops coin rows the
  // Purse already shows (its circles open the same overlays); `hideEmpty` hides a location with nothing in it (it
  // stays a Move destination in every overlay). `card` is the id of the
  // owner's companion card (animals, vehicles): a ☞ on the header opens it.
  // `weighed={false}` hides the cn column (slot encumbrance counts items, not
  // weight; the containers show their slot fill instead).
  import { itemName, signed, slotFill, title } from '../../lib/format.js';
  import { app } from '../../lib/state.svelte.js';

  let { group, prefix, open = false, manageTreasure = true, meta = {}, pursed = false, hideEmpty = false, card = null, weighed = true } = $props();

  const caps = $derived(group.caps);
  const attacks = $derived(group.equipped_attacks.filter((a) => !a.unarmed));
  const nEquipped = $derived(attacks.length + group.equipped_worn.length + group.equipped_magic.length);
  const coins = $derived(pursed && group.kind === 'carried' ? [] : group.coins);
  const nBucket = $derived(group.loose.length + group.containers.length + group.ammo.length
    + group.spell_sources.length + group.magic_items.length + group.enchanted.length
    + group.treasure_gems.length + group.treasure_jewellery.length);
  const split = $derived(group.kind === 'carried' && caps.has_equipped);
  const nItems = $derived(nBucket + (split ? 0 : nEquipped));
  const empty = $derived(!split && nItems === 0 && coins.length === 0);
  const eqPrefix = $derived(
    group.kind === 'carried' ? 'equipped'
      : group.kind === 'retainer' ? `retainer-${group.id}-eq`
        : group.kind === 'animal' ? `animal-${group.id}-eq`
          : group.kind === 'vehicle' ? `vehicle-${group.id}-eq` : '');
  const stowed = $derived(caps.bucket_label === 'Stowed');
  const coinClickable = $derived(manageTreasure);
  const noArmour = $derived(!group.equipped_worn.some((e) => e.slot === 'armor'));
  const name = $derived(group.kind === 'carried' ? caps.bucket_label : group.label);

  const cn = (n) => (n > 0 ? n.toLocaleString('en-GB') : '—');
  const glyph = (id) => meta[id]?.glyph ?? null;
  const handNote = (a) => (a.hand === 'main' ? 'primary −2' : a.hand === 'off' ? 'off-hand −4' : null);
  const range = (a) => (a.range_ft ? ` · ${a.range_ft[0]}/${a.range_ft[1]}/${a.range_ft[2]}′` : '');
  // A thrown weapon's missile use: "thrown +4 · 1d4 · 10/20/30′".
  const thrownText = (a) => (a.thrown
    ? ` · ${a.thrown.label} ${signed(a.thrown.to_hit_ascending)} · ${a.thrown.damage}${range(a.thrown)}` : '');
  const coinSummary = $derived(coins.map((c) => `${c.count} ${c.denom}`).join(' · '));
</script>

{#snippet gi(g)}{#if g}<i class="gi" style="--i:url(/static/icons/{g}.svg)" aria-hidden="true"></i>{/if}{/snippet}
{#snippet qty(n)}{#if n > 1} <span class="x">×{n}</span>{/if}{/snippet}
{#snippet wrecked(row)}{#if row.destroyed} <span class="tag stamp">Destroyed</span>{/if}{/snippet}

{#snippet equipped()}
  {#each attacks as atk, i (i)}
    {@const click = atk.manageable_item_id && eqPrefix}
    <li class={click ? 'clickable' : undefined}
        data-modal={click ? `modal-item-${eqPrefix}-${atk.manageable_item_id}` : undefined}>
      {@render gi(glyph(atk.weapon_id))}<span class="nm">{atk.name}</span>{@render qty(atk.count)}
      <em>{signed(atk.to_hit_ascending)} · {atk.damage}{range(atk)}{thrownText(atk)}{#if handNote(atk)} · {handNote(atk)}{/if}</em>
      {#if atk.specialised}<span class="tag">spec</span>{/if}
      {#if !atk.proficient}<span class="tag">non-prof</span>{/if}
      {#if atk.unloaded}<span class="tag stamp">{atk.unloaded_label ?? 'unloaded'}</span>{:else if atk.loaded_ammo_name}<span class="tag">{atk.loaded_ammo_name}</span>{/if}
      <span class="w">{cn((atk.weight_cn || 0) * (atk.count || 1))}</span>
    </li>
  {/each}
  {#each group.equipped_worn as e, i (i)}
    {@const click = e.item_id && eqPrefix}
    <li class={click ? 'clickable' : undefined}
        data-modal={click ? `modal-item-${eqPrefix}-${e.item_id}` : undefined}>
      {@render gi(glyph(e.catalog_id || e.item_id))}<span class="nm">{e.item_name}</span> <em>{title(e.slot.replace('_', ' '))}</em>
      <span class="w">{cn(e.weight_cn || 0)}</span>
    </li>
  {/each}
  {#each group.equipped_magic as mi (mi.instance_id)}
    <li class="clickable" data-modal="modal-magic-{mi.instance_id}">
      {@render gi(glyph(mi.catalog_id))}<span class="nm">{mi.name}</span> <span class="tag stamp">magic</span>
      <em>{mi.modifier_summary.join(', ')}</em><span class="w"></span>
    </li>
  {/each}
{/snippet}

{#if split}
  <details class={['inv-pane', !weighed && 'unweighed']} open data-pane-kind="worn">
    <summary class="inv-pane-head">
      <span class="inv-pane-name">Worn &amp; wielded</span>
      <span class="inv-pane-summary w">cn</span>
    </summary>
    <div class="inv-pane-body">
      <ul class="inv-list">
        {@render equipped()}
        {#if noArmour}<li class="empty">no armour</li>{/if}
      </ul>
    </div>
  </details>
{/if}

{#if !(hideEmpty && empty)}
<details class={['inv-pane', !weighed && 'unweighed']} {open} data-pane-kind={group.kind}>
  <summary class="inv-pane-head">
    <span class="inv-pane-name">{name}</span>
    {#if card}<button type="button" class="inv-pane-card" data-modal={card} aria-label="Open {name}'s card">card ☞</button>{/if}
    <span class="inv-pane-summary">{nItems} item{nItems === 1 ? '' : 's'}{#if coinSummary} · {coinSummary}{/if}</span>
  </summary>
  <div class="inv-pane-body">
    <ul class="inv-list">
    {#if !split && caps.has_equipped && nEquipped}
      <li class="sub">{group.kind === 'vehicle' ? 'Mounted' : 'Equipped'}</li>
      {@render equipped()}
      {#if nBucket || coins.length}<li class="sub">{caps.bucket_label}</li>{/if}
    {/if}

    {#each coins as c (c.denom)}
      <li class={coinClickable ? 'clickable' : undefined}
          data-modal={coinClickable ? `modal-coin-${group.kind}-${group.id || ''}-${c.denom}` : undefined}>
        <span class="nm">{c.count.toLocaleString('en-GB')} {c.denom}</span> <em>coin</em>
        <span class="w">{group.kind === 'stashed' || group.kind === 'party' ? '—' : cn(c.count)}</span>
      </li>
    {/each}

    {#each group.loose as row, i (row.instance_id || row.id || i)}
      <li class={['clickable', row.destroyed && 'destroyed']} data-modal="modal-item-{prefix}-{row.instance_id || row.id}">
        {@render gi(glyph(row.id))}<span class="nm">{itemName(row)}</span>{@render qty(row.count)}{@render wrecked(row)}
        <span class="w">{stowed ? '—' : cn((row.weight_cn || 0) * row.count)}</span>
      </li>
    {/each}

    {#each group.containers as c (c.instance_id)}
      {@const inside = c.contents.length + c.stowed_coins.length + c.stowed_gems.length + c.stowed_jewellery.length
        + c.stowed_magic.length + c.stowed_enchanted.length + c.stowed_ammo.length + c.stowed_spell_sources.length}
      <li class="clickable" data-modal="modal-container-{c.instance_id}">
        {@render gi(glyph(c.catalog_id))}<span class="nm">{c.name}</span>
        <em>{inside} inside · {#if c.slot_fill}<span class={['capacity-badge', c.slot_fill.capacity != null && c.slot_fill.used >= c.slot_fill.capacity && 'capacity-full']} data-testid="slot-fill">{slotFill(c.slot_fill, app.game.terms)}</span>{:else}<span class={['capacity-badge', c.capacity_cn && c.used_cn >= c.capacity_cn && 'capacity-full']}>{c.used_cn}/{c.capacity_cn ? c.capacity_cn : '∞'} cn</span>{/if}</em>
        <span class="w">{stowed ? '—' : cn(c.effective_weight_cn)}</span>
      </li>
      {#each c.contents as row, i (row.instance_id || row.id || i)}
        <li class={['in', 'clickable', row.destroyed && 'destroyed']} data-modal="modal-item-container-{c.instance_id}-{row.instance_id || row.id}">
          {@render gi(glyph(row.id))}<span class="nm">{itemName(row)}</span>{@render qty(row.count)}{@render wrecked(row)}
          <span class="w">{cn((row.weight_cn || 0) * row.count)}</span>
        </li>
      {/each}
      {#each c.stowed_coins as row (row.denom)}
        <li class="in clickable" data-modal="modal-coin-container-{c.instance_id}-{row.denom}">
          <span class="nm">{row.count} {row.denom}</span> <em>coin</em><span class="w">{cn(row.count)}</span>
        </li>
      {/each}
      {#each c.stowed_gems as row (row.instance_id)}
        <li class="in clickable" data-modal="modal-gem-{row.instance_id}">
          <span class="nm">{row.label || 'Gem'}</span>{@render qty(row.count)} <em>gem · {row.stack_value} gp</em><span class="w">{cn(row.count)}</span>
        </li>
      {/each}
      {#each c.stowed_jewellery as row (row.instance_id)}
        <li class="in clickable" data-modal="modal-jewel-{row.instance_id}">
          <span class="nm">{row.label || 'Jewellery'}</span> <em>jewel · {row.effective_value} gp</em><span class="w">10</span>
        </li>
      {/each}
      {#each c.stowed_magic as mi (mi.instance_id)}
        <li class="in clickable" data-modal="modal-magic-{mi.instance_id}">
          {@render gi(glyph(mi.catalog_id))}<span class="nm">{mi.name}</span> <span class="tag stamp">magic</span><span class="w"></span>
        </li>
      {/each}
      {#each c.stowed_enchanted as mi (mi.instance_id)}
        <li class="in clickable" data-modal="modal-magic-{mi.instance_id}">
          <span class="nm">{mi.name}</span> <span class="tag stamp">enchanted</span><span class="w"></span>
        </li>
      {/each}
      {#each c.stowed_ammo as a (a.instance_id)}
        <li class="in clickable" data-modal="modal-ammo-{a.instance_id}">
          <span class="nm">{a.name}</span>{@render qty(a.count)}<span class="w">—</span>
        </li>
      {/each}
      {#each c.stowed_spell_sources as src (src.instance_id)}
        <li class="in clickable" data-modal="modal-source-{src.instance_id}">
          {@render gi(src.kind === 'scroll' ? 'scroll-unfurled' : 'evil-book')}<span class="nm"><i>{src.name}</i></span> <em>{src.grimoire ? 'grimoire' : src.kind}</em>
          <span class="w">{src.kind === 'scroll' ? '1' : '—'}</span>
        </li>
      {/each}
    {/each}

    {#each group.magic_items as mi (mi.instance_id)}
      <li class="clickable" data-modal="modal-magic-{mi.instance_id}">
        {@render gi(glyph(mi.catalog_id))}<span class="nm">{mi.name}</span> <span class="tag stamp">magic</span>
        <em>{mi.modifier_summary.join(', ')}</em><span class="w"></span>
      </li>
    {/each}
    {#each group.enchanted as mi (mi.instance_id)}
      <li class="clickable" data-modal="modal-magic-{mi.instance_id}">
        <span class="nm">{mi.name}</span> <span class="tag stamp">enchanted</span>
        <em>{mi.modifier_summary.join(', ')}</em><span class="w"></span>
      </li>
    {/each}
    {#each group.spell_sources as src (src.instance_id)}
      <li class="clickable" data-modal="modal-source-{src.instance_id}">
        {@render gi(src.kind === 'scroll' ? 'scroll-unfurled' : 'evil-book')}<span class="nm"><i>{src.name}</i></span> <em>{src.grimoire ? 'grimoire' : src.kind}</em>
        <span class="w">{src.kind === 'scroll' && !stowed ? '1' : '—'}</span>
      </li>
    {/each}
    {#each group.ammo as a (a.instance_id)}
      <li class="clickable" data-modal="modal-ammo-{a.instance_id}">
        <span class="nm">{a.name}</span>{@render qty(a.count)}{#if a.magic} <span class="tag stamp">magic</span>{/if}
        <span class="w">—</span>
      </li>
    {/each}
    {#each group.treasure_gems as g (g.instance_id)}
      <li class={manageTreasure ? 'clickable' : undefined}
          data-modal={manageTreasure ? `modal-gem-${g.instance_id}` : undefined}>
        <span class="nm">{g.label ? g.label : `${g.value} gp gem`}</span>{@render qty(g.count)} <em>gem · {g.stack_value} gp</em>
        <span class="w">{stowed ? '—' : cn(g.count)}</span>
      </li>
    {/each}
    {#each group.treasure_jewellery as j (j.instance_id)}
      <li class={manageTreasure ? 'clickable' : undefined}
          data-modal={manageTreasure ? `modal-jewel-${j.instance_id}` : undefined}>
        <span class="nm">{j.label ? j.label : 'jewellery'}</span> <em>jewel · {j.effective_value} gp</em>
        <span class="w">{stowed ? '—' : '10'}</span>
      </li>
    {/each}

    {#if split && nBucket === 0 && coins.length === 0}<li class="empty">nothing else carried</li>{/if}
    </ul>
  </div>
</details>
{/if}
