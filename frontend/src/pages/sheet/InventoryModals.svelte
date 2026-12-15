<script>
  // Every per-thing inventory modal for the sheet (items, magic, containers,
  // coins, gems, jewellery, ammo, spell sources), per inventory group so each
  // knows its location for Move.
  import ItemModal from './ItemModal.svelte';
  import MagicModal from './MagicModal.svelte';
  import ContainerModal from './ContainerModal.svelte';
  import CoinModal from './CoinModal.svelte';
  import GemModal from './GemModal.svelte';
  import JewelleryModal from './JewelleryModal.svelte';
  import AmmoModal from './AmmoModal.svelte';
  import SourceModal from './SourceModal.svelte';

  let { data } = $props();
  const sheet = $derived(data.sheet);
  const cid = $derived(data.character_id);
  const charUrl = $derived(`/character/${cid}`);
  const inv = $derived(`${charUrl}/inventory`);
  const groups = $derived(sheet.inventory_groups);
  const carried = $derived(groups.find((g) => g.kind === 'carried') ?? null);
  const stashed = $derived(groups.find((g) => g.kind === 'stashed') ?? null);
  const key = (row) => row.instance_id || row.id;
  const attackFor = (row) => sheet.attacks.find((a) => a.manageable_item_id === row.instance_id) ?? null;
</script>

{#if carried}
  {#each carried.loose as row (key(row))}<ItemModal {row} state="carried" idPrefix="carried" urlPrefix={data.target_url_prefix} />{/each}
{/if}
{#if stashed}
  {#each stashed.loose as row (key(row))}<ItemModal {row} state="stashed" idPrefix="stashed" urlPrefix={data.target_url_prefix} />{/each}
{/if}
{#if carried}
  {#each carried.equipped as row (key(row))}
    <ItemModal {row} state="equipped" idPrefix="equipped" urlPrefix={data.target_url_prefix}
               loadOptions={data.ammo_load_options?.[row.instance_id] ?? null} attack={attackFor(row)} />
  {/each}
{/if}

{#each groups as group (`${group.kind}:${group.id ?? ''}`)}
  {#if group.kind === 'animal' || group.kind === 'vehicle'}
    {#each group.loose as row (key(row))}
      <ItemModal {row} state={group.kind} idPrefix="{group.kind}-{group.id}" urlPrefix={data.target_url_prefix} srcId={group.id} />
    {/each}
  {/if}
  {#if group.kind === 'retainer'}
    {#each group.loose as row (key(row))}
      <ItemModal {row} state="retainer" idPrefix="retainer-{group.id}" urlPrefix="{charUrl}/retainer/{group.id}" srcId={group.id} />
    {/each}
    {#each group.equipped as row (key(row))}
      <ItemModal {row} state="equipped" idPrefix="retainer-{group.id}-eq" urlPrefix="{charUrl}/retainer/{group.id}" srcId={group.id} />
    {/each}
  {/if}
  {#if group.kind === 'animal'}
    {#each group.equipped as row (key(row))}
      <!-- worn barding: Unequip returns it to the pack; it is not a free item to Move -->
      <ItemModal {row} state="equipped" idPrefix="animal-{group.id}-eq" urlPrefix="{charUrl}/animal/{group.id}" srcId={group.id} movable={false} />
    {/each}
  {/if}
  {#if group.kind === 'vehicle'}
    {#each group.equipped as row (key(row))}
      <!-- a mounted ship weapon: Unequip takes it off into the hold -->
      <ItemModal {row} state="equipped" idPrefix="vehicle-{group.id}-eq" urlPrefix="{charUrl}/vehicle/{group.id}" srcId={group.id} movable={false} />
    {/each}
  {/if}
  {#each group.containers as c (c.instance_id)}
    {#each c.contents as row (key(row))}
      <ItemModal {row} state="container" idPrefix="container-{c.instance_id}" urlPrefix={data.target_url_prefix} srcId={c.instance_id} />
    {/each}
  {/each}
{/each}

{#each groups as group (`${group.kind}:${group.id ?? ''}`)}
  {#each [...group.equipped_magic, ...group.magic_items, ...group.enchanted] as mi (mi.instance_id)}
    <MagicModal {mi} invPrefix={inv} srcKind={group.kind} srcId={group.id || ''} />
  {/each}
  {#each group.containers as c (c.instance_id)}
    {#each [...c.stowed_magic, ...c.stowed_enchanted] as mi (mi.instance_id)}
      <MagicModal {mi} invPrefix={inv} srcKind="container" srcId={c.instance_id} />
    {/each}
  {/each}
{/each}

{#each groups as group (`${group.kind}:${group.id ?? ''}`)}
  {#each group.containers as c (c.instance_id)}<ContainerModal {c} {group} urlPrefix={charUrl} />{/each}
{/each}

<!-- every location's treasure, a retainer's included (theirs: a sale pays them) -->
{#each groups as group (`${group.kind}:${group.id ?? ''}`)}
    {#each group.coins as c (c.denom)}<CoinModal {c} {group} urlPrefix={charUrl} />{/each}
    {#each group.treasure_gems as g (g.instance_id)}<GemModal {g} {group} urlPrefix={charUrl} />{/each}
    {#each group.treasure_jewellery as j (j.instance_id)}<JewelleryModal {j} {group} urlPrefix={charUrl} />{/each}
    {#each group.containers as cont (cont.instance_id)}
      {@const loc = { kind: 'container', id: cont.instance_id }}
      {#each cont.stowed_coins as coin (coin.denom)}<CoinModal c={coin} group={loc} urlPrefix={charUrl} />{/each}
      {#each cont.stowed_gems as g (g.instance_id)}<GemModal {g} group={loc} urlPrefix={charUrl} />{/each}
      {#each cont.stowed_jewellery as j (j.instance_id)}<JewelleryModal {j} group={loc} urlPrefix={charUrl} />{/each}
    {/each}
{/each}

{#each groups as group (`${group.kind}:${group.id ?? ''}`)}
  {#each group.ammo as a (a.instance_id)}<AmmoModal {a} srcKind={group.kind} srcId={group.id || ''} {charUrl} />{/each}
  {#each group.containers as c (c.instance_id)}
    {#each c.stowed_ammo as a (a.instance_id)}<AmmoModal {a} srcKind="container" srcId={c.instance_id} {charUrl} />{/each}
  {/each}
{/each}

{#each groups as group (`${group.kind}:${group.id ?? ''}`)}
  {@const owner = group.kind === 'retainer' ? group.id : ''}
  {#each group.spell_sources as src (src.instance_id)}<SourceModal {src} locKind={group.kind} locId={group.id || ''} characterId={cid} {owner} />{/each}
  {#each group.containers as c (c.instance_id)}
    {#each c.stowed_spell_sources as src (src.instance_id)}<SourceModal {src} locKind="container" locId={c.instance_id} characterId={cid} {owner} />{/each}
  {/each}
{/each}
