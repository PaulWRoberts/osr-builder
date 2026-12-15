<script>
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  import RulesetFields from '../../components/RulesetFields.svelte';
  import CampaignRestrictions from '../../components/CampaignRestrictions.svelte';
  let { data } = $props();
</script>

<Shell title="Campaigns">
  <header class="campaign-heading"><h1>Campaigns</h1><p>Your parties, their adventures, and the referee's ledger.</p></header>
  <div class="campaign-columns">
    <section class="group"><div class="bar">Your campaigns</div><div class="gbody">
      {#if data.campaigns.length}
        <ul class="campaign-list">{#each data.campaigns as campaign (campaign.id)}<li>{#if campaign.loaded === false}<span>{campaign.name}</span>{:else}<a href="/campaigns/{campaign.id}">{campaign.name}</a>{/if}<span class="tag">{campaign.status === 'archived' ? 'Archived' : campaign.is_referee ? 'Referee' : 'Player'}</span>
          {#if campaign.available === false}<!-- Its game is off here: the way out (the referee archives an active one; then anyone may leave). Its page still opens while the pack is loaded (A89), so the name links there; with no pack it has no page. -->
            <span class="tag">Game not available here</span>
            {#if campaign.status === 'active' && campaign.is_referee}
              <form method="post" action="/campaigns/{campaign.id}/archive" class="campaign-inline"><Token csrf={data.csrf} /><button class="btn danger">Archive</button></form>
            {:else}
              <form method="post" action="/campaigns/{campaign.id}/leave" class="campaign-inline"><Token csrf={data.csrf} /><input type="hidden" name="confirm_exit" value="yes"><button class="btn danger">Leave</button></form>
            {/if}
          {/if}</li>{/each}</ul>
      {:else}<p>Create a campaign to referee a party, or open an invitation from your referee to request membership.</p>{/if}
    </div></section>
    <section class="group"><div class="bar">Start a campaign</div><div class="gbody">
      <form method="post" action={data.create_action} class="campaign-form"><Token csrf={data.csrf} />
        <label>Campaign name<input name="name" maxlength="80" required autocomplete="off"></label>
        <CampaignRestrictions magicItemXpOffered={data.magic_item_xp_offered ?? true} editable />
        <input type="hidden" name="ruleset_form" value="1"><details><summary>Optional rules and available content</summary><RulesetFields {data} /></details>
        <p class="campaign-meta">You become its referee. Players join after you approve their requests.</p><button class="btn dark">Create campaign</button>
      </form></div></section>
  </div>
</Shell>
