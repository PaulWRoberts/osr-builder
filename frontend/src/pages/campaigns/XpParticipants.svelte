<script>
  // Who shares the XP: each player character, with its retainers indented
  // under it. Posts `participant` keys (a:<assignment> / r:<assignment>:<retainer>).
  // `checked` holds the ticked keys (bindable); `only` limits the list to those keys.
  // A retainer who gains no XP (Dolmenwood townsfolk, DPB p25) isn't listed.
  let { participants, checked = $bindable([]), only = null, name = 'participant' } = $props();
  const earners = $derived(participants.filter((p) => p.earns_xp !== false));
  const shown = $derived(only ? earners.filter((p) => only.includes(p.key)) : earners);
  function toggle(key, on) {
    checked = on ? [...checked, key] : checked.filter((k) => k !== key);
  }
</script>

<ul class="xp-participants" aria-label="Characters taking part">
  {#each shown as p (p.key)}
    <li class:xp-retainer={p.kind === 'retainer'}>
      <label class="campaign-check"><input type="checkbox" {name} value={p.key} disabled={p.present === false}
        checked={checked.includes(p.key)} onchange={(e) => toggle(p.key, e.currentTarget.checked)}>
        {p.name}
        <span class="campaign-meta">{#if p.kind === 'retainer'}retainer of {p.employer}{:else if p.kind === 'gone'}no longer in the campaign{:else}{p.player}{/if}{#if p.present !== false && !p.alive} · dead{/if}</span></label>
    </li>
  {:else}<li>No characters are assigned yet.</li>{/each}
</ul>
