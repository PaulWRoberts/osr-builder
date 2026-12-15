<script>
  // Per-coin-stack modal (was coin_modal): Convert · Move / Drop.
  import Overlay from '../../components/Overlay.svelte';
  import StackActions from './StackActions.svelte';
  import { coinIds } from '../../lib/state.svelte.js';

  let { c, group, urlPrefix } = $props();
  const lk = $derived(group.kind);
  const lid = $derived(group.id || '');
</script>

<Overlay id="modal-coin-{lk}-{lid}-{c.denom}" label="{c.count} {c.denom}">
  <div class="ov-head"><h3>{c.count} {c.denom}</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    <div class="ov-section">
      <h4>Convert</h4>
      <form method="post" action="{urlPrefix}/coins/convert" class="inline-form">
        <input type="hidden" name="loc_kind" value={lk}>
        <input type="hidden" name="loc_id" value={lid}>
        <input type="hidden" name="frm" value={c.denom}>
        <input type="number" name="count" value={c.count} min="1" style="width:4rem"> {c.denom} →
        <select name="to">
          {#each coinIds().filter((d) => d !== c.denom) as d (d)}<option value={d}>{d}</option>{/each}
        </select>
        <button class="btn" type="submit">Convert</button>
      </form>
    </div>
    <div class="ov-section">
      <h4>Move / Drop</h4>
      <div class="row-actions">
        <StackActions moveUrl="{urlPrefix}/inventory/move" ref={{ category: 'coin', id: c.denom }}
                      curKind={lk} curId={lid} count={c.count}
                      droppableCoin dropUrl="{urlPrefix}/coins/add" />
      </div>
    </div>
  </div>
</Overlay>
