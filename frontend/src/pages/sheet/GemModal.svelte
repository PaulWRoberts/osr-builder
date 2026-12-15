<script>
  // Per-gem-stack modal (was gem_modal): qty + Move, Sell one/all, ±1, Drop.
  import Overlay from '../../components/Overlay.svelte';
  import StackActions from './StackActions.svelte';

  let { g, group, urlPrefix } = $props();
  const name = $derived(g.label ? g.label : `${g.value} gp gem`);
</script>

<Overlay id="modal-gem-{g.instance_id}" label={g.label || `${g.value} gp gem`}>
  <div class="ov-head"><h3>{name}</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    <p style="margin:0 0 8px"><span class="tag stamp">{g.count} × {g.value} gp</span> <span class="muted small">= {g.stack_value} gp</span></p>
    <StackActions moveUrl="{urlPrefix}/inventory/move" ref={{ category: 'gem', id: g.instance_id }}
                  curKind={group.kind} curId={group.id || ''} count={g.count} />
    <div class="row-actions">
      <form method="post" action="{urlPrefix}/gems/sell" class="inline-form">
        <input type="hidden" name="instance_id" value={g.instance_id}>
        <button class="btn" type="submit">Sell one</button>
      </form>
      <form method="post" action="{urlPrefix}/gems/sell-all" class="inline-form">
        <input type="hidden" name="instance_id" value={g.instance_id}>
        <button class="btn" type="submit">Sell all</button>
      </form>
      <form method="post" action="{urlPrefix}/gems/adjust" class="inline-form">
        <input type="hidden" name="instance_id" value={g.instance_id}>
        <input type="hidden" name="delta" value="1">
        <button class="btn tool dark" type="submit">+1</button>
      </form>
      <form method="post" action="{urlPrefix}/gems/adjust" class="inline-form">
        <input type="hidden" name="instance_id" value={g.instance_id}>
        <input type="hidden" name="delta" value="-1">
        <button class="btn tool dark" type="submit">−1</button>
      </form>
      <form method="post" action="{urlPrefix}/gems/remove" class="inline-form">
        <input type="hidden" name="instance_id" value={g.instance_id}>
        <button class="btn danger" type="submit">Drop</button>
      </form>
    </div>
  </div>
</Overlay>
