<script>
  // Active effects under the HP box (aose/engine/effects.py): one lit chip per
  // spell, condition or custom effect on the character, with its time left,
  // and "Effect" to add one or let time pass. The chips open EffectModals.
  // idp: overlay-id prefix (a retainer's own).
  let { effects, idp = '' } = $props();
  const tip = (e) => [e.lines.map((l) => l.text).join(', '), e.time_left, e.note].filter(Boolean).join(' · ');
</script>

{#each effects.active as e (e.id)}
  <button type="button" class={['mini', 'state', 'on', 'effect-chip']} data-modal="{idp}modal-effect-{e.id}"
          title={tip(e)}><span class="gem"></span>{e.name}{#if e.rounds_left !== null} <small class="eff-time">{e.time_left}</small>{/if}</button>
{/each}
<button type="button" class={['mini', 'state', 'effect-add']} data-modal="{idp}modal-effects"
        title="Add a condition or effect, or let time pass"><span class="gem"></span>{effects.active.length ? '+' : 'Effects'}</button>
