<script>
  // Overlays for every thing in the campaign Party stash pane, with the ids
  // InvPane's rows open (prefix "party" for top-level loose rows). Every one
  // offers Move only: src_kind "party" (+ the stash container's id) tells
  // /inventory/move to withdraw.
  import PartyThing from './PartyThing.svelte';

  let { data } = $props();
  const group = $derived(data.party_stash.group);
  const moveUrl = $derived(data.inv_move_url);
  const key = (row) => row.instance_id || row.id;
  const gemName = (g) => g.label || `${g.value} gp gem`;
</script>

{#snippet things(at, curId, loosePrefix, holder)}
  {#each holder.loose ?? holder.contents ?? [] as row (key(row))}
    <PartyThing id="modal-item-{loosePrefix}-{key(row)}" title={row.name} {moveUrl} {curId}
                ref={{ category: row.category ?? 'item', id: row.instance_id }}
                count={row.equippable ? 1 : (row.count ?? 1)} wholeStack={row.whole_stack ?? false}
                detail={row.detail} description={row.description} />
  {/each}
  {#each [...(holder.magic_items ?? holder.stowed_magic ?? []), ...(holder.enchanted ?? holder.stowed_enchanted ?? [])] as mi (mi.instance_id)}
    <PartyThing id="modal-magic-{mi.instance_id}" title={mi.name} {moveUrl} {curId}
                ref={{ category: mi.category ?? 'magic', id: mi.instance_id }}
                description={mi.description} tags={mi.modifier_summary ?? []} />
  {/each}
  {#each holder.ammo ?? holder.stowed_ammo ?? [] as a (a.instance_id)}
    <PartyThing id="modal-ammo-{a.instance_id}" title={a.name} {moveUrl} {curId}
                ref={{ category: 'item', id: a.instance_id }} count={a.count} wholeStack={a.whole_stack ?? false}
                detail={a.detail} />
  {/each}
  {#each holder.coins ?? holder.stowed_coins ?? [] as c (c.denom)}
    <PartyThing id="modal-coin-{at}-{c.denom}" title="{c.count} {c.denom}" {moveUrl} {curId}
                ref={{ category: 'coin', id: c.denom }} count={c.count} />
  {/each}
  {#each holder.treasure_gems ?? holder.stowed_gems ?? [] as g (g.instance_id)}
    <PartyThing id="modal-gem-{g.instance_id}" title={gemName(g)} {moveUrl} {curId}
                ref={{ category: 'gem', id: g.instance_id }} count={g.count}
                tags={[`${g.count} × ${g.value} gp`]} />
  {/each}
  {#each holder.treasure_jewellery ?? holder.stowed_jewellery ?? [] as j (j.instance_id)}
    <PartyThing id="modal-jewel-{j.instance_id}" title={j.label || 'Jewellery'} {moveUrl} {curId}
                ref={{ category: 'jewellery', id: j.instance_id }}
                tags={[`${j.effective_value} gp`, ...(j.damaged ? ['damaged'] : [])]} />
  {/each}
  {#each holder.spell_sources ?? holder.stowed_spell_sources ?? [] as src (src.instance_id)}
    <PartyThing id="modal-source-{src.instance_id}" title={src.name} {moveUrl} {curId}
                ref={{ category: 'source', id: src.instance_id }}
                tags={[src.grimoire ? 'grimoire' : src.kind, src.caster_type, `${src.entries.length} spell${src.entries.length === 1 ? '' : 's'}`, ...(src.author ? [`by ${src.author}`] : [])]} />
  {/each}
{/snippet}

{@render things('party-', '', 'party', group)}
{#each group.containers as c (c.instance_id)}
  <PartyThing id="modal-container-{c.instance_id}" title={c.name} {moveUrl}
              ref={{ category: 'container', id: c.instance_id }} detail={c.detail}
              tags={[`${c.used_cn} / ${c.capacity_cn ? c.capacity_cn : '∞'} cn`]} />
  {@render things(`container-${c.instance_id}`, c.instance_id, `container-${c.instance_id}`, c)}
{/each}
