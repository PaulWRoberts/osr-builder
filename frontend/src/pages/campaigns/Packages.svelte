<script>
  // The referee's treasure packages: named lots (XP, coins, items) made ahead
  // of play. Ready packages can be awarded; one-off packages move to the
  // Awarded shelf once an award confirms, linked to its receipt.
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  let { data } = $props();
  const campaign = $derived(data.campaign);
  const csrf = $derived(data.csrf);
  const DENOMS = $derived(data.denoms);   // the campaign's game's coins

  function summary(p) {
    const parts = [];
    if (p.xp) parts.push(`${p.xp} XP`);
    for (const d of DENOMS) if (p.coins?.[d]) parts.push(`${p.coins[d]} ${d}`);
    const n = p.lines.length;
    if (n) parts.push(`${n} ${n === 1 ? 'item' : 'items'}`);
    return parts.join(' · ') || 'Empty';
  }
  const unavailable = (p) => p.lines.filter((l) => l.unavailable).length;
  // A delete cannot be undone: ask first, naming the package.
  const confirmDelete = (p) => (event) => {
    if (!confirm(`Delete ${p.name}? This cannot be undone.`)) event.preventDefault();
  };
</script>

{#snippet row(p, awarded)}
  <li data-package={p.id}>
    <span><strong>{p.name}</strong>{#if p.keep} <span class="tag">Kept</span>{/if}{#if unavailable(p)} <span class="tag">{unavailable(p)} unavailable</span>{/if}
      <span class="campaign-meta campaign-item-detail" data-package-summary>{summary(p)}</span>
      {#if p.note}<span class="campaign-meta campaign-item-detail">{p.note}</span>{/if}</span>
    <div class="campaign-actions">
      {#if awarded}{#if p.awarded_operation_id}<a class="btn" href="/campaigns/receipts/{p.awarded_operation_id}">Receipt</a>{/if}
      {:else}<a class="btn dark" href="/campaigns/{campaign.id}/awards/new?package={p.id}">Award</a>{/if}
      <a class="btn" href="/campaigns/{campaign.id}/packages/{p.id}">Edit</a>
      <form method="post" action="/campaigns/{campaign.id}/packages/{p.id}/duplicate"><Token {csrf} /><button class="btn">Duplicate</button></form>
      <form method="post" action="/campaigns/{campaign.id}/packages/{p.id}/delete" onsubmit={confirmDelete(p)}><Token {csrf} /><button class="btn danger" aria-label="Delete {p.name}">Delete</button></form>
    </div>
  </li>
{/snippet}

<Shell title="Treasure packages — {campaign.name}">
  <header class="campaign-heading"><h1>Treasure packages</h1><p>{campaign.name} · Hoards and purses prepared ahead of play. Only you can see them; players never see a package's name.</p>
    <div class="campaign-actions"><a class="btn dark" href="/campaigns/{campaign.id}/packages/new">New package</a><a class="btn" href="/campaigns/{campaign.id}">Back to roster</a></div></header>
  <section class="group" data-shelf="ready"><div class="bar">Ready<span class="meta">{data.ready.length}</span></div><div class="gbody">
    {#if data.ready.length}<ul class="campaign-list">{#each data.ready as p (p.id)}{@render row(p, false)}{/each}</ul>
    {:else}<p>No packages ready. Make one for the next hoard the party might find.</p>{/if}
  </div></section>
  <section class="group" data-shelf="awarded"><div class="bar">Awarded<span class="meta">{data.awarded.length}</span></div><div class="gbody">
    {#if data.awarded.length}<ul class="campaign-list">{#each data.awarded as p (p.id)}{@render row(p, true)}{/each}</ul>{/if}
    <p class="campaign-meta">A one-off package moves here when its award is confirmed; reversing that award puts it back on the Ready shelf. Kept packages stay ready.</p>
  </div></section>
</Shell>
