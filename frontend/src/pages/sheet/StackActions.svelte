<script>
  // Unified stackable actions (was stack_actions + inventory.js). One quantity
  // box (default = stack size, clamped 1..count) drives every action form.
  // A whole stack (a power cell: its count is its charges) moves, sells and
  // drops whole; its quantity box (default 1) drives only "Use". An unlimited
  // stack (a void cell) is never used up.
  import { flushSync } from 'svelte';
  import MoveDest from './MoveDest.svelte';
  import { money } from '../../lib/format.js';
  import { app } from '../../lib/state.svelte.js';

  let {
    moveUrl, ref, curKind, curId = '', count,
    sellable = false, consumable = false, droppable = false, droppableCoin = false,
    sellUrl = '', consumeUrl = '', dropUrl = '',
    sellGp = 0,
    wholeStack = false, unlimited = false,
  } = $props();

  let qtyInput = $derived.by(() => { void app.dataVersion; return wholeStack ? 1 : count; });
  const qty = $derived.by(() => {
    let q = parseInt(qtyInput, 10);
    if (Number.isNaN(q)) q = wholeStack ? 1 : count;
    return Math.max(1, Math.min(q, count));
  });
  // What move/sell/drop take: the chosen quantity, or a whole stack.
  const takeQty = $derived(wholeStack ? count : qty);
  const canUse = $derived(consumable && !unlimited);

  let sellMode = $derived.by(() => { void app.dataVersion; return ''; });
  function onSell(event) {
    const select = event.currentTarget;
    if (!select.value) return;
    flushSync(() => { sellMode = select.value; });
    select.form?.requestSubmit();
  }
</script>

<div class="stack-actions" data-max={count}>
  {#if count > 1 && !(wholeStack && !canUse) && !unlimited}
    <label class="stack-qty-label">Qty
      <input type="number" class="stack-qty" bind:value={qtyInput} min="1" max={count} step="1">
    </label>
  {/if}

  <form method="post" action={moveUrl} class="inline-form move-form">
    <input type="hidden" name="category" value={ref.category}>
    {#if ref.category === 'coin'}<input type="hidden" name="denom" value={ref.id}>
    {:else}<input type="hidden" name="instance_id" value={ref.id}>{/if}
    <input type="hidden" name="src_kind" value={curKind}>
    <input type="hidden" name="src_id" value={curId || ''}>
    <input type="hidden" name="count" value={takeQty}>
    <MoveDest {ref} {curKind} {curId} />
  </form>

  {#if sellable}
    <form method="post" action={sellUrl} class="inline-form sell-form">
      <input type="hidden" name="category" value={ref.category}>
      <input type="hidden" name="instance_id" value={ref.id}>
      <input type="hidden" name="count" value={takeQty}>
      <input type="hidden" name="mode" value={sellMode}>
      <select class="sell-dest" value={sellMode} onchange={onSell}>
        <option value="" disabled selected>Sell…</option>
        {#if wholeStack}
          <option value="sell">+{money(sellGp * count)}&nbsp;gp (half price)</option>
        {:else}
          <option value="sell">+{money(sellGp)}&nbsp;gp&nbsp;ea (half price)</option>
        {/if}
      </select>
    </form>
  {/if}
  {#if sellable || droppable}
    <form method="post" action={sellUrl} class="inline-form drop-form">
      <input type="hidden" name="category" value={ref.category}>
      <input type="hidden" name="instance_id" value={ref.id}>
      <input type="hidden" name="count" value={takeQty}>
      <button type="submit" name="mode" value="drop" class="btn btn-inline danger" title="Throw away — no gold back">Drop</button>
    </form>
  {:else if droppableCoin}
    <form method="post" action={dropUrl} class="inline-form drop-form">
      <input type="hidden" name="denom" value={ref.id}>
      <input type="hidden" name="loc_kind" value={curKind}>
      <input type="hidden" name="loc_id" value={curId || ''}>
      <input type="hidden" name="count" value={-takeQty} class="stack-neg-count">
      <button type="submit" class="btn btn-inline danger">Drop</button>
    </form>
  {/if}

  {#if canUse}
    <form method="post" action={consumeUrl} class="inline-form">
      <input type="hidden" name="category" value={ref.category}>
      <input type="hidden" name="instance_id" value={ref.id}>
      {#if wholeStack}
        <input type="hidden" name="count" value={qty}>
        <button type="submit" class="btn btn-inline">Use {qty}</button>
      {:else}
        <button type="submit" class="btn btn-inline">Use one</button>
      {/if}
    </form>
  {/if}
</div>
