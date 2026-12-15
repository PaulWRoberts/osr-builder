<script>
  // The game's portrait library as radio thumbnails beside a preview of the
  // one picked: the character's own race first, the rest behind "More
  // portraits". Used by the sheet's portrait modal and the wizard's identity
  // step; the radios post as `name` with the form around it.
  // choices: [{id, url, thumb, race, label, own}] (aose/web/portrait_routes.py)
  // actions(picked): a snippet under the preview (the sheet modal's submit button),
  // which stays in reach however long the list below runs
  // open: false while a modal around it is closed; opening it again forgets a
  // pick that was never saved (the overlay keeps its children mounted)
  let { choices = [], selected = null, name = 'portrait', onpick = null, actions = null,
        open = true } = $props();

  // nothing picked (a race with no portrait) stays nothing: never another race's art
  let picked = $derived(selected ?? null);
  $effect.pre(() => { if (open) picked = selected ?? null; });
  const own = $derived(choices.filter((c) => c.own));
  const others = $derived(choices.filter((c) => !c.own));
  const current = $derived(choices.find((c) => c.id === picked) ?? null);
  const caption = (c) => (c.label ? `${c.race}, ${c.label.toLowerCase()}` : c.race);

  function pick(c) {
    picked = c.id;
    onpick?.(c.id);
  }
</script>

{#snippet grid(list, label)}
  <div class="pp-grid" role="radiogroup" aria-label={label}>
    {#each list as c (c.id)}
      <label class={['pp-opt', picked === c.id && 'on']}>
        <input type="radio" {name} value={c.id} checked={picked === c.id} onchange={() => pick(c)}>
        <img src={c.thumb} alt="" width="200" height="300" loading="lazy" decoding="async">
        <span class="pp-cap">{caption(c)}</span>
      </label>
    {/each}
  </div>
{/snippet}

<div class="portrait-picker">
  <div class="pp-side">
    <!-- the caption names the pick, so the picture itself is alt="" -->
    <figure class="pp-preview" data-testid="portrait-preview">
      {#if current}
        <img src={current.url} alt="" width="600" height="900">
        <figcaption>{caption(current)}</figcaption>
      {:else}
        <div class="pp-none">No portrait chosen</div>
      {/if}
    </figure>
    {#if actions}<div class="pp-actions">{@render actions(picked)}</div>{/if}
  </div>
  <div class="pp-choices">
    {#if own.length}
      {@render grid(own, `${own[0].race} portraits`)}
      {#if others.length}
        <details class="pp-more" open={others.some((c) => c.id === picked)}>
          <summary>More portraits</summary>
          {@render grid(others, 'More portraits')}
        </details>
      {/if}
    {:else}
      {@render grid(others, 'Portraits')}
    {/if}
  </div>
</div>
