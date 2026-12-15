<script>
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  import RulesetFields from '../../components/RulesetFields.svelte';
  import RulesSummary from '../../components/RulesSummary.svelte';
  import CampaignRestrictions from '../../components/CampaignRestrictions.svelte';
  import { capitalize } from '../../lib/format.js';
  let { data } = $props();
  const campaign = $derived(data.campaign);
  const label = (name) => data.rule_names?.[name] ?? capitalize(name.replaceAll('_', ' '));
  const choice = (name, value) => data.choice_names?.[name]?.[value] ?? value;
  const overridden = $derived(data.assignments.filter((r) =>
    r.can_view && r.rules_overrides && Object.keys(r.rules_overrides).length));
</script>

<Shell title="Rules and content — {campaign.name}">
  <header class="campaign-heading"><h1>Rules and content</h1><p>{campaign.name}</p><a class="btn" href="/campaigns/{campaign.id}">Back to roster</a></header>
  <section class="group"><div class="bar">GM campaign policy</div><div class="gbody">
    <p>The GM sets optional rules and available content. Players cannot override these settings for campaign characters.</p>
    <p>New characters use the current policy. Existing choices that would become invalid are grandfathered; their character keeps the necessary compatibility settings. Other rule changes apply immediately. In-progress drafts must restart if the policy changes. Strict Mode and Strict shop are campaign restrictions, not rules: changing them applies live to every character and draft, with no restart.</p>
    {#if data.saved}<p role="status">Campaign rules saved.</p>{/if}
    {#if campaign.is_referee && campaign.status === 'active'}<form method="post" action="/campaigns/{campaign.id}/rules"><Token csrf={data.csrf} /><input type="hidden" name="rules_revision" value={campaign.rules_revision}><CampaignRestrictions strict={campaign.strict_mode} noMagicShop={campaign.no_magic_shop} magicItemXp={campaign.magic_item_xp} magicItemXpOffered={data.magic_item_xp_offered ?? true} playersHireOwn={campaign.players_hire_own} editable />
      <fieldset class="rule-group xp-settings" data-xp-settings><legend>Experience</legend>
        <div class="rule"><span class="rule-body"><span class="rule-name">Monster XP</span>
          <label class="campaign-check"><input type="radio" name="monster_xp_timing" value="town" checked={(campaign.monster_xp_timing ?? 'town') === 'town'}>Hold until back in town <span class="campaign-meta">by the book: it joins the treasure and goes to whoever makes it home</span></label>
          <label class="campaign-check"><input type="radio" name="monster_xp_timing" value="immediate" checked={campaign.monster_xp_timing === 'immediate'}>Award after each fight</label></span></div>
        <div class="rule"><span class="rule-body"><span class="rule-name">XP division</span>
          <label class="campaign-check"><input type="radio" name="xp_division" value="book" checked={(campaign.xp_division ?? 'book') === 'book'}>By the book <span class="campaign-meta">the survivors share everything evenly</span></label>
          <label class="campaign-check"><input type="radio" name="xp_division" value="per_fight" checked={campaign.xp_division === 'per_fight'}>Per fight <span class="campaign-meta">each fight and find is shared among those in it who survived</span></label></span></div>
      </fieldset><RulesetFields {data} /><button class="btn dark">Save campaign rules</button></form>
    {:else}<RulesSummary summary={data.rules_summary} open />{/if}
  </div></section>
  {#each overridden as row (row.id)}
    <section class="group"><div class="bar">{row.name} — grandfathered choices</div><div class="gbody"><p>These GM-controlled settings preserve this character's existing choices.</p><dl>
      {#each Object.entries(row.rules_overrides) as [name, value] (name)}<dt>{label(name)}</dt><dd>{#if value === true}Enabled{:else if value === false}Disabled{:else if name === 'content_sources'}{value.map((id) => data.source_names?.[id] ?? id).join(', ') || 'Core only'}{:else}{choice(name, value)}{/if}{#if row.grandfather_reasons?.[name]}<p>{row.grandfather_reasons[name]}</p>{/if}</dd>{/each}
    </dl></div></section>
  {/each}
</Shell>

<style>
  .xp-settings .rule-body{display:grid;gap:4px}
  .xp-settings .campaign-check{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
</style>
