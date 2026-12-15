<script>
  // Per-jewellery modal (was jewellery_modal): damaged toggle · Sell · Move · Drop.
  import Overlay from '../../components/Overlay.svelte';
  import ActMove from './ActMove.svelte';

  let { j, group, urlPrefix } = $props();
</script>

<Overlay id="modal-jewel-{j.instance_id}" label={j.label || 'jewellery'}>
  <div class="ov-head"><h3>{j.label ? j.label : 'Jewellery'}</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    <p style="margin:0 0 8px"><span class="tag stamp">{j.effective_value} gp</span>{#if j.damaged} <span class="tag stamp">damaged</span>{/if}</p>
    <div class="row-actions">
      <form method="post" action="{urlPrefix}/jewellery/toggle-damaged" class="inline-form">
        <input type="hidden" name="instance_id" value={j.instance_id}>
        <input type="hidden" name="damaged" value={j.damaged ? 'false' : 'true'}>
        <button class="btn" type="submit">{j.damaged ? 'Mark intact' : 'Mark damaged'}</button>
      </form>
      <form method="post" action="{urlPrefix}/jewellery/sell" class="inline-form">
        <input type="hidden" name="instance_id" value={j.instance_id}>
        <button class="btn" type="submit">Sell</button>
      </form>
      <ActMove url="{urlPrefix}/inventory/move" ref={{ category: 'jewellery', id: j.instance_id }}
               curKind={group.kind} curId={group.id || ''} />
      <form method="post" action="{urlPrefix}/jewellery/remove" class="inline-form">
        <input type="hidden" name="instance_id" value={j.instance_id}>
        <button class="btn danger" type="submit">Drop</button>
      </form>
    </div>
  </div>
</Overlay>
