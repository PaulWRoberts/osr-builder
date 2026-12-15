<script>
  // The starting kit (Quick equipment): each part rolled or chosen, then applied.
  import { tornPolygon, seedFrom } from '../../lib/sheaf.js';

  let { kit, wizUrl } = $props();
  const url = (path) => `${wizUrl}/kit/${path}`;
  // A choose part's picks are its result; a roll part shows its grants, or
  // its row's label when the row grants nothing ("None").
  const hasPicks = (p) => p.kind === 'choose' || (p.kind === 'roll' && !p.lines.length);
  const picksLeft = (p) => p.kind === 'choose' && p.picks.length < (p.max_picks ?? 0);
  // A choose part's Roll adds one rolled pick (Call 6); other parts re-roll.
  const rollLabel = (p) => p.kind === 'choose' ? 'Roll a pick' : p.rolled ? 'Re-roll' : 'Roll';
  const rollName = (p) => p.kind === 'choose' ? `Roll a pick for ${p.name}` : `${rollLabel(p)} ${p.name}`;
  const source = $derived(kit.page ? `${kit.name}, ${kit.page}` : kit.name);
</script>

<div class="kit-panel">
  {#if kit.applied}
    <p class="muted">Your starting kit ({source}) is applied; spend its gold in the shop below.</p>
  {:else}
    <p class="muted">Roll each part of your starting kit ({source}), then apply it.
       Afterwards you can spend its gold in the shop.</p>
  {/if}

  <div class="parch kit-list" style="clip-path:{tornPolygon(seedFrom('wizard:kit'), { depth: 5 })}">
    {#each kit.parts as part (part.key)}
      <section class="kit-part" data-testid="kit-part-{part.key}">
        <div class="kit-head">
          <strong>{part.name}</strong>
          {#if part.page}<span class="kit-page">{part.page}</span>{/if}
          {#if part.locked}<span class="seal" title="Locked"></span>{/if}
        </div>

        {#if !part.rolled}
          <p class="muted small">{part.hint}</p>
        {:else if part.kind !== 'choose' && part.lines.length}
          <ul class="kit-lines">
            {#each part.lines as line}<li>{line}</li>{/each}
          </ul>
        {/if}

        {#if part.kind === 'gold' && part.rolled}
          <p><span class="num" data-testid="kit-gold">{part.gold}</span> gp</p>
        {/if}
        {#if part.kind === 'note' && part.rolled}
          <p>{#if part.number != null}<span class="num">{part.number}</span>{/if}
             {#if part.text}<span class="muted small"> {part.text}</span>{/if}</p>
        {/if}

        {#if hasPicks(part) && part.picks.length}
          <ul class="kit-picks">
            {#each part.picks as pick, i}
              <li>
                <span>{pick.label}</span>
                {#if part.kind === 'choose' && !kit.applied && !pick.locked}
                  <form method="post" action={url('unpick')} class="inline-form">
                    <input type="hidden" name="part" value={part.key}>
                    <input type="hidden" name="index" value={i}>
                    <button type="submit" class="mini" aria-label="Remove {pick.label}"><span class="gem"></span>Remove</button>
                  </form>
                {:else if pick.locked && !kit.applied}
                  <span class="seal" title="Locked"></span>
                {/if}
              </li>
            {/each}
          </ul>
        {/if}

        {#if !kit.applied}
          {#if part.can_roll}
            <form method="post" action={url('roll')} class="inline-form">
              <input type="hidden" name="part" value={part.key}>
              <button type="submit" class="gbtn" aria-label={rollName(part)}><span class="gem"></span>{rollLabel(part)}</button>
            </form>
          {/if}
          {#if picksLeft(part)}
            <form method="post" action={url('choose')} class="inline-form">
              <input type="hidden" name="part" value={part.key}>
              <select name="row" aria-label={part.name}>
                {#each part.options as o}<option value={o.row}>{o.label}</option>{/each}
              </select>
              <button type="submit" class="mini" aria-label="Take a pick for {part.name}"><span class="gem"></span>Take</button>
            </form>
          {/if}
          {#if part.kind === 'note' && part.rolled}
            <form method="post" action={url('note')} class="inline-form">
              <input type="hidden" name="part" value={part.key}>
              <input type="text" name="text" value={part.text} aria-label="{part.name} text">
              <button type="submit" class="mini" aria-label="Save {part.name}"><span class="gem"></span>Save</button>
            </form>
          {/if}
        {/if}
      </section>
    {/each}
  </div>

  {#if kit.ready}
    <form method="post" action={url('apply')} class="step-form">
      <button type="submit" class="primary">Apply kit</button>
    </form>
  {/if}
</div>

<style>
  :global(.leafpage) .kit-list { padding: 10px 16px; margin: 8px 0 14px; }
  :global(.leafpage) .kit-part { padding: 8px 0; border-bottom: 1px dotted var(--rule); }
  :global(.leafpage) .kit-part:last-child { border-bottom: 0; }
  :global(.leafpage) .kit-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  :global(.leafpage) .kit-page { font-family: var(--sc); color: var(--mute); }
  :global(.leafpage) .kit-lines, :global(.leafpage) .kit-picks { margin: 4px 0; padding-left: 18px; }
  :global(.leafpage) .kit-picks li { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  :global(.leafpage) .kit-part .inline-form { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 4px 0; }
  :global(.leafpage) .kit-part select, :global(.leafpage) .kit-part input[type='text'] { max-width: 100%; min-width: 0; }
</style>
