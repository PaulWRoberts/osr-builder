<script>
  // Spell / scroll / innate modal (was spell_modal). base: the PC's or a
  // retainer's action prefix; idp: overlay-id prefix (a retainer's own).
  import Overlay from '../../components/Overlay.svelte';
  import DetailCard from '../../components/DetailCard.svelte';
  import { md } from '../../lib/format.js';
  import { usesRemaining } from '../../lib/uses.js';
  import { rollClick } from '../../lib/rolls.svelte.js';

  // able: false while down or weakened (no casting or class abilities).
  // cid: the character whose roll route rolls the spell's dice (the PC's
  // sheet only; a retainer's spell shows its dice without rolling them).
  let { row, base, idp = '', able = true, cid = '', inCampaign = false } = $props();
</script>

<Overlay id={idp + row.modal_id} label={row.display_name}>
  <div class="ov-head">
    <h3>{row.display_name}{#if row.source_kind !== 'class'} <span style="font-weight:400;font-size:.75em;color:var(--faint)">{row.source_label}</span>{/if}</h3>
    <button class="x" data-close>×</button>
  </div>
  <div class="ov-body">
    {#if row.cult_name}<p class="muted small cult-note">{row.cult_name}&rsquo;s spell{#if row.replaces_name}, in place of {row.replaces_name}{/if}.</p>{/if}
    <div class="prose">{@html md(row.source_kind === 'innate' ? row.ability_text : row.description)}</div>

    {#if row.dice?.length || row.duration_text}
      <div class="spell-dice" aria-label="Spell dice">
        {#if row.caster_level}<span class="hint">At caster level {row.caster_level}{#if row.duration_text} · lasts {row.duration_text}{/if}</span>{/if}
        {#each row.dice ?? [] as d (d.key)}
          {#if cid}
            <button type="button" class="btn" title={d.note || d.label} aria-label="Roll {d.label} ({d.expr})"
                    onclick={rollClick(cid, 'spell', d.key, { inCampaign })}>{d.label} <strong>{d.expr}</strong></button>
          {:else}
            <span class="btn ghost" title={d.note}>{d.label} <strong>{d.expr}</strong></span>
          {/if}
        {/each}
      </div>
    {/if}
    {#if row.effects?.length}
      <div class="row-actions">
        {#each row.effects as ef (ef.effect + ef.name)}
          <form method="post" action="{base}/effects/add" style="display:inline">
            <input type="hidden" name="spell_id" value={row.spell_id}>
            <input type="hidden" name="reversed" value={ef.reversed ? 'true' : 'false'}>
            <input type="hidden" name="effect" value={ef.effect}>
            {#if row.class_id}<input type="hidden" name="class_id" value={row.class_id}>{/if}
            <button class="btn" type="submit" data-close title="Put {ef.name} on this character">Apply {ef.name}</button>
          </form>
        {/each}
      </div>
    {/if}

    {#if row.source_kind === 'class'}
      {#if row.ready_slots?.length || row.spent_slots?.length}
        <div class="row-actions">
          {#if row.ready_slots?.length}
            <form method="post" action="{base}/spells/cast" style="display:inline">
              <input type="hidden" name="class_id" value={row.class_id}>
              <input type="hidden" name="slot_index" value={row.ready_slots[0]}>
              <button class="btn solid" type="submit" data-close disabled={!able}>Cast</button>
            </form>
          {/if}
          {#if row.spent_slots?.length}
            <form method="post" action="{base}/spells/restore" style="display:inline">
              <input type="hidden" name="class_id" value={row.class_id}>
              <input type="hidden" name="slot_index" value={row.spent_slots[0]}>
              <button class="btn" type="submit" data-close>Restore</button>
            </form>
          {/if}
          <form method="post" action="{base}/spells/clear" style="display:inline">
            <input type="hidden" name="class_id" value={row.class_id}>
            <input type="hidden" name="slot_index" value={[...(row.ready_slots ?? []), ...(row.spent_slots ?? [])][0]}>
            <button class="btn" type="submit" data-close>Clear</button>
          </form>
        </div>
      {:else}
        <p class="hint" style="margin:0">Memorise this spell from the
          <button class="btn" data-drawer="{idp}drawer-spells" style="font-size:10px;padding:3px 7px;">Manage Spells</button> drawer.</p>
      {/if}
    {:else if row.source_kind === 'scroll'}
      {#if row.castable}
        <div class="row-actions">
          <form method="post" action="{base}/spell-sources/cast" style="display:inline">
            <input type="hidden" name="instance_id" value={row.scroll_instance_id}>
            <input type="hidden" name="spell_id" value={row.spell_id}>
            <button class="btn solid" type="submit" data-close>Cast (expends a charge)</button>
          </form>
        </div>
      {/if}
    {:else if row.source_kind === 'innate'}
      {#if row.spell_detail}
        <details style="margin-top:10px">
          <summary>Spell details</summary>
          <div style="margin-top:6px"><DetailCard card={row.spell_detail} /></div>
        </details>
      {/if}
      <p class="hint" style="margin:10px 0 0">{usesRemaining({ remaining: row.ready, max_uses: row.max_uses, period: row.period })}</p>
      <div class="row-actions">
        <form method="post" action="{base}/innate/spend" style="display:inline">
          <input type="hidden" name="ability_id" value={row.ability_id}>
          <button class="btn solid" type="submit" data-close disabled={row.ready === 0 || !able}>Use</button>
        </form>
        <form method="post" action="{base}/innate/restore" style="display:inline">
          <input type="hidden" name="ability_id" value={row.ability_id}>
          <button class="btn" type="submit" data-close disabled={row.used === 0}>Restore</button>
        </form>
      </div>
    {/if}
  </div>
</Overlay>
