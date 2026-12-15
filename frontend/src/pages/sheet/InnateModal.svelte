<script>
  // An innate daily-use ability (not spell-routed): text, uses left, Use/Restore.
  // base: the PC's or a retainer's action prefix; idp: overlay-id prefix.
  import Overlay from '../../components/Overlay.svelte';
  import DetailCard from '../../components/DetailCard.svelte';
  import { md } from '../../lib/format.js';
  import { usesRemaining } from '../../lib/uses.js';

  // able: false while down or weakened (no class abilities).
  let { ab, base, idp = '', able = true } = $props();
</script>

<Overlay id="{idp}modal-innate-{ab.id}" label={ab.name}>
  <div class="ov-head"><h3>{ab.name}</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    <div class="prose">{@html md(ab.text)}</div>
    {#if ab.spell_detail}
      <details style="margin-top:10px">
        <summary>Spell details</summary>
        <div style="margin-top:6px"><DetailCard card={ab.spell_detail} /></div>
      </details>
    {/if}
    <p class="hint" style="margin:10px 0 0">{usesRemaining(ab)}</p>
    <div class="row-actions">
      <form method="post" action="{base}/innate/spend" style="display:inline">
        <input type="hidden" name="ability_id" value={ab.id}>
        <button class="btn solid" type="submit" data-close disabled={ab.remaining === 0 || !able}>Use</button>
      </form>
      <form method="post" action="{base}/innate/restore" style="display:inline">
        <input type="hidden" name="ability_id" value={ab.id}>
        <button class="btn" type="submit" data-close disabled={ab.used === 0}>Restore</button>
      </form>
    </div>
  </div>
</Overlay>
