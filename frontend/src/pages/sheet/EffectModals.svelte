<script>
  // The Effects strip's overlays (aose/web/effect_routes.py): one modal per
  // active effect (what it does, time left, Remove) and the Effects modal
  // (let time pass, add a catalogued condition or a custom effect).
  // base: the PC's or a retainer's action prefix; idp: overlay-id prefix.
  import Overlay from '../../components/Overlay.svelte';
  import { md } from '../../lib/format.js';

  let { effects, base, idp = '' } = $props();
  const UNITS = [['rounds', 'rounds'], ['turns', 'turns'], ['hours', 'hours'], ['days', 'days']];
  const timed = $derived(effects.active.some((e) => e.rounds_left !== null));
</script>

{#each effects.active as e (e.id)}
  <Overlay id="{idp}modal-effect-{e.id}" label={e.name}>
    <div class="ov-head"><h3>{e.name}</h3><button class="x" data-close>×</button></div>
    <div class="ov-body">
      {#if e.lines.length}
        <ul class="eff-lines">{#each e.lines as l, i (i)}<li>{l.text}</li>{/each}</ul>
      {:else}<p class="hint">No change to the sheet's numbers.</p>{/if}
      {#if e.bonus_hp_left}<p>{e.bonus_hp_left} bonus hit points left (lost first).</p>{/if}
      {#if e.note}<p class="hint">{e.note}</p>{/if}
      <p><strong>Time left:</strong> {e.time_left}</p>
      <div class="row-actions">
        <form method="post" action="{base}/effects/remove" style="display:inline">
          <input type="hidden" name="effect_id" value={e.id}>
          <button class="btn solid" type="submit" data-close>Remove</button>
        </form>
      </div>
    </div>
  </Overlay>
{/each}

<Overlay id="{idp}modal-effects" label="Effects">
  <div class="ov-head"><h3>Conditions &amp; effects</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    {#if timed}
      <h4>Time passes</h4>
      <form method="post" action="{base}/effects/advance">
        <div class="inline-form">
          <input type="number" name="amount" value="1" min="1" max="9999" aria-label="How much time passes">
          <select name="unit" aria-label="Unit of time">{#each UNITS as [v, l] (v)}<option value={v} selected={v === 'turns'}>{l}</option>{/each}</select>
          <button class="btn solid" type="submit">Pass time</button>
        </div>
      </form>
    {/if}

    {#if effects.catalog.length}
      <h4>Conditions</h4>
      <ul class="eff-catalog">
        {#each effects.catalog as c (c.id)}
          <li>
            <form method="post" action="{base}/effects/add" class="inline-form">
              <input type="hidden" name="condition_id" value={c.id}>
              <button class="btn" type="submit" aria-label="Add {c.name}">{c.name}</button>
              <span class="hint">{c.lines.map((l) => l.text).join(', ')}{#if c.duration}{c.lines.length ? ' · ' : ''}{c.duration}{/if}</span>
            </form>
            {#if c.description}<div class="hint small prose">{@html md(c.description)}</div>{/if}
          </li>
        {/each}
      </ul>
    {/if}

    <h4>Custom effect</h4>
    <form method="post" action="{base}/effects/add" data-reset>
      <div class="inline-form">
        <input type="text" name="name" maxlength="60" placeholder="Name" aria-label="Effect name" required>
        <input type="number" name="value" value="0" min="-20" max="20" aria-label="Bonus or penalty">
        <select name="target" aria-label="Applies to">
          <option value="">(no number)</option>
          {#each effects.targets as [v, l] (v)}<option value={v}>{l}</option>{/each}
        </select>
      </div>
      <div class="inline-form">
        <input type="number" name="amount" min="1" max="9999" placeholder="Lasts" aria-label="Duration">
        <select name="unit" aria-label="Duration unit">{#each UNITS as [v, l] (v)}<option value={v}>{l}</option>{/each}</select>
        <button class="btn solid" type="submit">Add</button>
      </div>
      <p class="hint" style="margin:4px 0 0">Leave the duration empty for an effect that lasts until removed.</p>
    </form>
  </div>
</Overlay>
