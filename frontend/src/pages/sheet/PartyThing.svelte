<script>
  // One thing in the campaign Party stash: what it is, and Move (take it out
  // to one of your own locations). No sell / drop / use here — withdraw first.
  // `curId` is the stash container it sits in ('' at the top level).
  import Overlay from '../../components/Overlay.svelte';
  import DetailCard from '../../components/DetailCard.svelte';
  import StackActions from './StackActions.svelte';
  import { md } from '../../lib/format.js';

  let { id, title, ref, count = 1, curId = '', detail = null, description = '', tags = [], moveUrl,
        wholeStack = false } = $props();
</script>

<Overlay {id} label={title}>
  <div class="ov-head"><h3>{title}</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    {#if tags.length}<p style="margin:0 0 8px">{#each tags as tag, i (i)}<span class="tag stamp">{tag}</span> {/each}</p>{/if}
    {#if detail}<DetailCard card={detail} />{:else if description}<div class="prose">{@html md(description)}</div>{/if}
    <p class="hint" style="margin:8px 0">In the party stash — anyone in the party can take it.</p>
    <div class="row-actions">
      <StackActions {moveUrl} {ref} curKind="party" {curId} {count} {wholeStack} />
    </div>
  </div>
</Overlay>
