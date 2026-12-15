<script>
  // Per-ammo modal: properties, count, qty → Move / Drop / Use one.
  import Overlay from '../../components/Overlay.svelte';
  import DetailCard from '../../components/DetailCard.svelte';
  import StackActions from './StackActions.svelte';

  let { a, srcKind, srcId = '', charUrl } = $props();
</script>

<Overlay id="modal-ammo-{a.instance_id}" label={a.name}>
  <div class="ov-head"><h3>{a.name}</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    {#if a.detail}<DetailCard card={a.detail} />{/if}
    <div class="row-actions">
      <span class="muted small">{a.whole_stack ? 'Charges' : 'Count'} {a.unlimited ? '∞' : a.count}</span>
      <StackActions moveUrl="{charUrl}/inventory/move" ref={{ category: 'item', id: a.instance_id }}
                    curKind={srcKind} curId={srcId} count={a.count}
                    wholeStack={a.whole_stack} unlimited={a.unlimited}
                    consumable consumeUrl="{charUrl}/inventory/consume" />
    </div>
  </div>
</Overlay>
