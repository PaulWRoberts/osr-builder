<script>
  import Shell from './Shell.svelte';
  import { campaignTime, capitalize } from '../../lib/format.js';
  let { data } = $props();
</script>

<Shell title="{data.personal ? 'My receipts' : 'Campaign activity'}">
  <header class="campaign-heading"><h1>{data.personal ? 'My receipts' : 'Activity'}</h1>{#if data.campaign}<p>{data.campaign.name}</p><a class="btn" href="/campaigns/{data.campaign.id}">Back to roster</a>{/if}</header>
  <section class="group"><div class="bar">{data.personal ? 'Your character history' : 'Campaign ledger'}</div><div class="gbody"><ul class="campaign-list">
    {#each data.entries as entry (entry.id)}<li><a href="/campaigns/receipts/{entry.id}">{campaignTime(entry.created_at)} · {capitalize(entry.kind)}{#if entry.session_label} · {entry.session_label}{/if}</a><span>{entry.recipients.map((r) => r.name).join(', ')}</span></li>
    {:else}<li>No recorded actions yet.</li>{/each}
  </ul></div></section>
</Shell>
