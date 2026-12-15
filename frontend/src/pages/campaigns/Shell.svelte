<script>
  // Shared campaign page frame (was campaigns/base.html).
  import { app, siteTitle } from '../../lib/state.svelte.js';
  let { title = 'Campaigns', children } = $props();
</script>

<svelte:head><title>{title} — {siteTitle()}</title></svelte:head>

<article class="campaign-shell leafpage ledger">
  <nav class="campaign-nav" aria-label="Campaign navigation"><a href={app.game.urls?.campaigns ?? '/campaigns'}>Campaigns</a><a href="/">My characters</a><a href="/campaigns/receipts">My receipts</a></nav>
  {@render children()}
</article>
