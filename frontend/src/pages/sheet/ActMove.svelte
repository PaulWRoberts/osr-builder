<script>
  // Move form (was act_move). ref = {category, id}. Coin/gem/ammo with a count
  // get a count box and an explicit Move button; others auto-submit on pick.
  import MoveDest from './MoveDest.svelte';
  let { url, ref, curKind, curId = '', count = null } = $props();

  const stackable = $derived(['coin', 'gem', 'ammo'].includes(ref.category));
  const showCount = $derived(stackable && count !== null && count !== undefined);
</script>

<form method="post" action={url} class="inline-form move-form">
  <input type="hidden" name="category" value={ref.category}>
  {#if ref.category === 'coin'}<input type="hidden" name="denom" value={ref.id}>
  {:else}<input type="hidden" name="instance_id" value={ref.id}>{/if}
  <input type="hidden" name="src_kind" value={curKind}>
  <input type="hidden" name="src_id" value={curId || ''}>
  {#if showCount}
    <input type="number" name="count" value={count} min="1" class="act-num">
  {/if}
  <MoveDest {ref} {curKind} {curId} autoSubmit={!showCount} />
  {#if stackable}<button class="btn btn-inline" type="submit">Move</button>{/if}
</form>
