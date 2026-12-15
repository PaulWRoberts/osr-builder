<script>
  // Lost on the desk: a parchment card with a short in-fiction line and the way home.
  import { app } from '../lib/state.svelte.js';
  import { seedFrom, tornPolygon } from '../lib/sheaf.js';
  let { data } = $props();
</script>

<div class="leafpage lost-page">
  <div class="lost-wrap">
    <section class="parch lost" style="clip-path:{tornPolygon(seedFrom('lost'), { depth: 6 })}">
      <h1>Page unavailable</h1>
      <p>This leaf has gone missing from the sheaf — perhaps the wind took it.</p>
      <p class="muted">{data?.message ?? `The page "${app.page ?? ''}" could not be shown.`}</p>
      <a href="/" class="gbtn"><span class="gem"></span>Back to characters</a>
    </section>
  </div>
</div>
