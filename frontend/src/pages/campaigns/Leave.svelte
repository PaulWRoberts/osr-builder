<script>
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  let { data } = $props();
  const character = $derived(data.character);
  const campaign = $derived(data.campaign);
</script>

<Shell title="Danger — Leave campaign">
  <header class="campaign-heading"><h1>Danger: {character ? `Withdraw ${character.name}` : 'leave campaign'}</h1><p>{campaign.name}</p></header>
  <section class="group"><div class="bar">Confirm campaign exit</div><div class="gbody">
    {#if character}<p>{character.name} will become an independent character. Their saved items, XP, health, and current effective rules remain.</p>{:else}<p>All your campaign characters will become independent characters. You will lose campaign access. Your personal award receipts remain available.</p>{/if}
    <p>A character that exits cannot be re-added. To play in a campaign again, create a new character for that campaign.</p>
    {#if !character && campaign.is_referee && campaign.status === 'active'}<p>Hand over the GM role or archive the campaign before leaving. You can withdraw your own character while remaining GM.</p>{:else}<form method="post" action={data.action} class="campaign-form"><Token csrf={data.csrf} /><label class="campaign-check"><input type="checkbox" name="confirm_exit" value="yes" required>I understand this character exit cannot be undone.</label><button class="btn danger">{character ? 'Withdraw character' : 'Leave campaign and withdraw my characters'}</button></form>{/if}
    <a href="/campaigns/{campaign.id}" class="btn">Keep campaign membership</a></div></section>
</Shell>
