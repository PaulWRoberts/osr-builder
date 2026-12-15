<script>
  import Shell from './Shell.svelte';
  import { campaignTime } from '../../lib/format.js';
  let { data } = $props();
</script>

<Shell title="Join {data.campaign.name}">
  <header class="campaign-heading"><h1>{data.campaign.name}</h1><p>Campaign invitation</p></header>
  <section class="group"><div class="bar">Request membership</div><div class="gbody">
    {#if data.already_member}<p>You already belong to this campaign.</p><a href="/campaigns/{data.campaign.id}" class="btn">Open campaign</a>
    {:else if data.closed_reason}<p>{data.closed_reason}</p>
    {:else if data.requested}<p>Your request is awaiting the referee's approval. Return to Campaigns after approval to assign your characters.</p>
    {:else}<p>The referee will review your request. Joining does not share any of your characters.</p><form method="post" action="/campaigns/join/{data.token}" class="campaign-form"><input type="hidden" name="csrf" value={data.csrf}><button class="btn dark">Request to join</button></form>{/if}
    <p class="campaign-meta">Invitation expires {campaignTime(data.expires_at)}.</p></div></section>
</Shell>
