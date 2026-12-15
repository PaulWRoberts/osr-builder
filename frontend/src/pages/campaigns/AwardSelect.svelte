<script>
  // Award recipients: the ticked characters and/or the party stash. Nothing
  // starts ticked; "Allocate award" waits for at least one box. An award made
  // from a treasure package carries it as a hidden `package` field.
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  let { data } = $props();
  const pkg = $derived(data.package ?? null);
  // "Divide this treasure" (Treasure XP) carries the haul to the allocation page.
  const divide = $derived(data.divide_haul ?? null);
  let ticked = $state(0);
  const count = (form) => { ticked = form.querySelectorAll('input[type=checkbox]:checked').length; };
</script>

<Shell title="Select award recipients — {data.campaign.name}">
  <header class="campaign-heading"><h1>Award party</h1><p>{data.campaign.name} · Choose recipients</p>{#if pkg}<p data-awarding-package>Awarding: {pkg.name}</p>{/if}{#if divide}<p data-dividing>Dividing {divide.name}</p>{/if}</header><section class="group"><div class="bar">Who receives this award?</div><div class="gbody"><form method="post" action="/campaigns/{data.campaign.id}/awards/allocate" class="campaign-form" onchange={(e) => count(e.currentTarget)}><Token csrf={data.csrf} />{#if pkg}<input type="hidden" name="package" value={pkg.id}>{/if}{#if divide}<input type="hidden" name="haul" value={divide.id}>{/if}{#each data.recipients as recipient (recipient.id)}<label class="campaign-check"><input type="checkbox" name="recipient" value={recipient.id}>{recipient.name} <span class="campaign-meta">{recipient.display_name}</span></label>{:else}<p>No characters are assigned yet: only the party stash can receive treasure.</p>{/each}<label class="campaign-check"><input type="checkbox" name="stash" value="1">Party stash <span class="campaign-meta">shared treasure, no XP</span></label><p class="campaign-meta">Select only the characters taking part. A member's other characters receive nothing.{#if pkg} The package's items start with the party stash if it is ticked, otherwise with the first character; you can move them before previewing.{/if}</p><button class="btn dark" disabled={!ticked}>Allocate award</button><a class="btn" href="/campaigns/{data.campaign.id}{pkg ? '/packages' : ''}">Cancel</a></form></div></section>
</Shell>
