<script>
  // Mental powers management drawer.
  import Overlay from '../../components/Overlay.svelte';
  import DetailCard from '../../components/DetailCard.svelte';

  let { sheet, base, idp = '' } = $props();
</script>

<Overlay id="{idp}drawer-powers" kind="drawer" tag="aside" label="Manage mental powers">
  <div class="ov-head"><h3>Mental Powers</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    {#each sheet.mental_powers as block (block.class_id)}
      <h4>{block.class_name} — known {block.known.length}/{block.cap}</h4>
      {#each block.known as p (p.power_id)}
        <div style="margin-bottom:8px">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px">
            <strong>{p.name}</strong>
            <form method="post" action="{base}/powers/forget">
              <input type="hidden" name="class_id" value={block.class_id}>
              <input type="hidden" name="power_id" value={p.power_id}>
              <button class="btn" style="font-size:10px;padding:3px 7px;">Forget</button>
            </form>
          </div>
          <DetailCard card={p.detail} />
        </div>
      {:else}
        <p class="hint">No powers known yet.</p>
      {/each}
      {#if block.can_add && block.addable?.length}
        <form method="post" action="{base}/powers/learn" style="margin-top:8px">
          <input type="hidden" name="class_id" value={block.class_id}>
          <label class="f"><span class="lab">Learn a power</span>
            <select name="power_id">
              {#each block.addable as p (p.power_id)}<option value={p.power_id}>{p.name}</option>{/each}
            </select>
          </label>
          <button class="btn solid" type="submit">Learn power</button>
        </form>
      {:else if !block.can_add}
        <p class="hint" style="margin-top:6px">All {block.cap} powers known at this level.</p>
      {/if}
    {/each}
  </div>
</Overlay>
