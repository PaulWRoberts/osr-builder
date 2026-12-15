<script>
  // On/off toggles for switchable feature states (drunk, mounted, in bright
  // light — aose/engine/states.py). A lit gem is on. Switching on applies the
  // feature's bonuses and penalties to the real numbers and rolls any bonus
  // hit points; switching off drops them. No timers: switch it off yourself.
  let { states = [], base } = $props();
  const tip = (s) => [
    s.sources.join(', '),
    s.on ? 'on — touch to switch off' : 'off — touch to switch on',
    s.bonus_hp_dice && (s.on ? `${s.bonus_hp_left} bonus hp left` : `rolls ${s.bonus_hp_dice} bonus hp`),
  ].filter(Boolean).join(' · ');
</script>

{#each states as s (s.id)}
  <form method="post" action="{base}/state" class="state-tog">
    <input type="hidden" name="state_id" value={s.id}>
    <input type="hidden" name="value" value={s.on ? 'false' : 'true'}>
    <button type="submit" class={['mini', 'state', s.on && 'on']} aria-pressed={s.on} title={tip(s)}><span class="gem"></span>{s.name}</button>
  </form>
{/each}
