<script>
  // Per-magic/enchanted-item modal (was magic_modal); actions via InvRowActions.
  import Overlay from '../../components/Overlay.svelte';
  import InvRowActions from './InvRowActions.svelte';
  import DetailCard from '../../components/DetailCard.svelte';
  import { md } from '../../lib/format.js';

  let { mi, invPrefix, srcKind, srcId = '' } = $props();
</script>

<Overlay id="modal-magic-{mi.instance_id}" label={mi.name}>
  <div class="ov-head"><h3>{mi.name}</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    {#if mi.modifier_summary?.length}<p style="margin:0 0 8px">{#each mi.modifier_summary as chip, i (i)}<span class="tag stamp">{chip}</span> {/each}</p>{/if}
    {#if mi.detail}<DetailCard card={mi.detail} />{/if}
    {#if mi.description}<div class="prose">{@html md(mi.description)}</div>{/if}
    <div class="row-actions"><InvRowActions row={mi} {invPrefix} state={srcKind} equipped={mi.equipped}
      showRemove={!mi.equipped} {srcId} /></div>
  </div>
</Overlay>
