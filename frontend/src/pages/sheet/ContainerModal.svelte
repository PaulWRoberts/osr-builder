<script>
  // Per-container modal (was container_modal): capacity, catalog card, Move,
  // and Sell/Drop once empty.
  import { flushSync, getContext } from 'svelte';
  import Overlay from '../../components/Overlay.svelte';
  import DetailCard from '../../components/DetailCard.svelte';
  import ActMove from './ActMove.svelte';
  import { app } from '../../lib/state.svelte.js';
  import { slotFill } from '../../lib/format.js';

  let { c, group, urlPrefix } = $props();
  const inv = getContext('inv');
  // The wizard with buying off (DW p19) has nothing to sell for.
  const sellable = $derived(inv?.sellable ?? true);

  let sellMode = $derived.by(() => { void app.dataVersion; return ''; });
  function onSell(event) {
    const select = event.currentTarget;
    if (!select.value) return;
    flushSync(() => { sellMode = select.value; });
    select.form?.requestSubmit();
  }
</script>

<Overlay id="modal-container-{c.instance_id}" label={c.name}>
  <div class="ov-head"><h3>{c.name}</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    <p style="margin:0 0 8px">
      {#if c.slot_fill}
        <span class={['capacity-badge', c.slot_fill.capacity != null && c.slot_fill.used >= c.slot_fill.capacity && 'capacity-full']}>{slotFill(c.slot_fill, app.game.terms)}</span>
      {:else}
        <span class={['capacity-badge', c.capacity_cn && c.used_cn >= c.capacity_cn && 'capacity-full']}>
          {c.used_cn} / {c.capacity_cn ? c.capacity_cn : '∞'} cn
        </span>
      {/if}
    </p>
    {#if c.detail}<DetailCard card={c.detail} />{/if}
    <div class="row-actions">
      <ActMove url="{urlPrefix}/inventory/move" ref={{ category: 'container', id: c.instance_id }}
               curKind={group.kind} curId={group.id || ''} />
      {#if !c.contents.length}
        {#if sellable}
          <form method="post" action="{urlPrefix}/equipment/remove-container" class="sell-form inline-form">
            <input type="hidden" name="instance_id" value={c.instance_id}>
            <input type="hidden" name="mode" value={sellMode}>
            <select class="sell-dest" value={sellMode} onchange={onSell}>
              <option value="" disabled selected>Sell…</option>
              <option value="sell">half price</option>
            </select>
          </form>
        {/if}
        <form method="post" action="{urlPrefix}/equipment/remove-container" class="remove-form inline-form">
          <input type="hidden" name="instance_id" value={c.instance_id}>
          <button type="submit" name="mode" value="drop" class="btn btn-inline danger">Drop</button>
        </form>
      {:else}
        <span class="muted small">Empty the container before selling or dropping.</span>
      {/if}
    </div>
  </div>
</Overlay>
