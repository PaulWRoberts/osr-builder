<script>
  // A refused campaign action. After a failed POST the address bar still shows
  // the form's URL, so "Back to the form" just reloads it.
  import Shell from './Shell.svelte';
  import { app, refresh } from '../../lib/state.svelte.js';
  let { data } = $props();
  function back() {
    if (app.fromPost) refresh(); else window.history.back();
  }
</script>

<Shell title="Campaign action unavailable">
  <section class="group"><div class="bar">Action unavailable</div><div class="gbody"><p role="alert">{data.message}</p><p>Refresh the campaign before trying again. An expired award needs a new preview.</p><a class="btn" href={app.game.urls?.campaigns ?? '/campaigns'}>Return to campaigns</a><button class="btn" type="button" data-go-back onclick={back}>Back to the form</button></div></section>
</Shell>
