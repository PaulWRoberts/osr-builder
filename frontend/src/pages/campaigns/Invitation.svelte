<script>
  import Shell from './Shell.svelte';
  import { campaignTime } from '../../lib/format.js';
  let { data } = $props();
  let input = $state(null);
  let copied = $state(false);
  async function copy() {
    input.value = window.location.origin + data.invitation_path;
    input.select();
    if (navigator.clipboard) { await navigator.clipboard.writeText(input.value); copied = true; }
  }
</script>

<Shell title="Invite players">
  <header class="campaign-heading"><h1>Invite players</h1></header><section class="group"><div class="bar">Invitation link</div><div class="gbody">
    <p>Send this link to players already admitted to the site. You will approve each request before they join.</p>
    <label class="campaign-form">Copy invitation<input readonly bind:this={input} data-invitation-path={data.invitation_path} value={data.invitation_url} aria-label="Campaign invitation link"></label>
    <button class="btn" type="button" data-copy-invitation onclick={copy}>{copied ? 'Copied' : 'Copy link'}</button><p class="campaign-meta">Expires {campaignTime(data.invitation.expires_at)}. You can revoke it on the roster.</p><a class="btn" href="/campaigns/{data.campaign_id}">Back to roster</a>
  </div></section>
</Shell>
