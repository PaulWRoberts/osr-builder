<script>
  // Strike from the record: delete a character for good. The typed name must
  // match; cleared whenever the modal closes. Same route as ever.
  import Overlay from './Overlay.svelte';
  import { overlay } from '../lib/overlay.svelte.js';

  let { id, name } = $props();
  const modalId = $derived(`modal-delete-${id}`);
  let typed = $state('');
  let wrong = $state(false);
  $effect(() => {
    if (overlay.id !== modalId) { typed = ''; wrong = false; }
  });
  function confirm(event) {
    if (typed.trim().toLowerCase() !== name.toLowerCase()) {
      event.preventDefault();
      typed = '';
      wrong = true;
    }
  }
</script>

<Overlay id={modalId} label="Strike from the record" data-character-name={name.toLowerCase()}>
  <div class="ov-head"><h3>Strike From the Record</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    <p>Delete <b>{name}</b> for good? This cannot be undone. Type the character's name to confirm.</p>
    <p class="delete-name-error hint" style="color:var(--rubric)" style:display={wrong ? null : 'none'}>That name didn't match — try again.</p>
    <form class="delete-form" method="post" action="/character/{id}/delete" onsubmit={confirm}>
      <div class="inline-form">
        <input type="text" name="confirm_name" bind:value={typed} placeholder={name} autocomplete="off"
               aria-label="Type {name} to confirm" style="flex:1">
        <button class="gbtn danger" type="submit"><span class="gem"></span>Delete forever</button>
      </div>
    </form>
  </div>
</Overlay>
