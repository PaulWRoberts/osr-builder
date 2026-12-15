<script>
  // Plaque control for the 3D dice: dice + sound → dice, silent → off.
  import { cycleDiceMode, dice } from '../lib/dice.svelte.js';

  const LABEL = {
    sound: 'Dice: rolling with sound (click to mute)',
    silent: 'Dice: rolling silently (click to turn off)',
    off: 'Dice: off (click to turn on)',
  };
</script>

<button type="button" class="dice-toggle {dice.mode}" title={LABEL[dice.mode]}
  aria-label={LABEL[dice.mode]} onclick={cycleDiceMode}>
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <rect x="3.5" y="3.5" width="17" height="17" rx="4.5" class="body" />
    <circle cx="8.3" cy="8.3" r="1.6" /><circle cx="15.7" cy="8.3" r="1.6" />
    <circle cx="12" cy="12" r="1.6" />
    <circle cx="8.3" cy="15.7" r="1.6" /><circle cx="15.7" cy="15.7" r="1.6" />
    {#if dice.mode === 'off'}<line x1="2" y1="22" x2="22" y2="2" class="slash" />{/if}
  </svg>
  {#if dice.mode === 'silent'}<span class="hush" aria-hidden="true">×</span>{/if}
</button>
