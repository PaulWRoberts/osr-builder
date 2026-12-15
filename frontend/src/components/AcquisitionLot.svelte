<script>
  // A lot: an ordered list of acquisition lines waiting to be handed over
  // (aose/models/acquisition.py). Each line carries a client-only `uid` for
  // keying; the host strips it before posting. The lot knows nothing of who
  // receives it — the award page hosts one per recipient, and a saved treasure
  // package would be the same list. `catalog` (an AcquisitionCatalog) supplies
  // names and tells stackable / identifiable rows apart. `moveTargets`
  // ([{id, label}]) lists the host's other lots; picking one calls
  // `onmove(line, id)` and the host moves the line. A line the host marks
  // `unavailable` (a saved package line the content rules have since
  // disabled) shows the reason; the host drops the key before posting.
  import { materialOption } from '../lib/acquire.js';
  import { money } from '../lib/format.js';

  let { lines = $bindable([]), catalog, editable = true, moveTargets = [], onmove = () => {} } = $props();

  const shopRows = $derived(new Map(catalog.shop.flatMap((c) => c.items.map((i) => [i.id, i]))));
  const enchantments = $derived(new Map(catalog.enchant.map((e) => [e.id, e])));
  const spellNames = $derived(new Map(catalog.scribe ? [
    ...catalog.scribe.arcane_lists.flatMap((g) => g.spells),
    ...catalog.scribe.arcane_spells, ...catalog.scribe.divine_spells,
  ].map((s) => [s.id, s.name]) : []));
  const reverseNames = $derived(new Map(catalog.scribe ? [
    ...catalog.scribe.arcane_lists.flatMap((g) => g.spells),
    ...catalog.scribe.arcane_spells, ...catalog.scribe.divine_spells,
  ].filter((s) => s.reverse_name).map((s) => [s.id, s.reverse_name]) : []));

  const gp = (n) => `${money(n)} gp`;
  // a line in another material names it ("Adamantine Sword"); steel says nothing
  const inMaterial = (name, row, line) => {
    const m = line.material_id && materialOption(row ?? {}, line.material_id);
    return m ? `${m.name} ${name}` : name;
  };
  function describe(line) {
    if (line.kind === 'catalog') {
      const row = shopRows.get(line.catalog_id);
      return { name: inMaterial(row?.name ?? line.catalog_id, row, line), counted: !!row?.stackable, identifiable: !!row?.identifiable };
    }
    if (line.kind === 'enchanted') {
      const ench = enchantments.get(line.enchantment_id);
      const base = ench?.bases.find((b) => b.id === line.catalog_id);
      return { name: ench && base ? ench.name_template.replace('{base}', inMaterial(base.name, base, line)) : line.enchantment_id,
        counted: ench?.kind === 'ammunition', identifiable: true };
    }
    if (line.kind === 'spell_source') {
      const kind = line.source_kind === 'spellbook' ? 'Spell book' : 'Scroll';
      const rev = line.reversed ?? [];
      const forms = line.spell_ids.map((id, i) => `${id}:${rev[i] ? 'r' : 'n'}`);
      const spells = [...new Set(forms)].map((form) => {
        const n = forms.filter((f) => f === form).length;
        const [id, r] = form.split(':');
        const name = r === 'r' ? (reverseNames.get(id) ?? spellNames.get(id) ?? id) : (spellNames.get(id) ?? id);
        return name + (n > 1 ? ` ×${n}` : '');
      }).join(', ');
      return { name: `${line.name || kind}: ${spells}`, counted: false, identifiable: false };
    }
    if (line.kind === 'gem') {
      return { name: `${line.label || 'Gem'} (${gp(line.value)} each)`, counted: true, identifiable: false };
    }
    if (line.kind === 'jewellery') {
      const value = line.value == null ? 'value rolled 3d6 × 100' : `${gp(line.value)} each`;
      return { name: `${line.label || 'Jewellery'} (${value}${line.damaged ? ', damaged' : ''})`,
        counted: true, identifiable: false };
    }
    return { name: line.text, counted: true, identifiable: false };
  }

  const remove = (uid) => { lines = lines.filter((l) => l.uid !== uid); };
  const setCount = (line, value) => { line.count = Math.min(1000, Math.max(1, parseInt(value, 10) || 1)); };
</script>

{#if lines.length}
  <ul class="acq-lot">
    {#each lines as line (line.uid)}
      {@const d = describe(line)}
      <li class="acq-line" data-lot-line={line.kind}>
        <span class="acq-name">{d.name}{!editable && line.count > 1 ? ` × ${line.count}` : ''}</span>
        {#if line.unavailable}<span class="acq-unavailable" data-unavailable>Unavailable: {line.unavailable}</span>{/if}
        {#if editable}
          {#if d.counted}
            <label class="acq-count">count
              <input type="number" min="1" max="1000" value={line.count} aria-label="Count of {d.name}"
                     onchange={(e) => { setCount(line, e.currentTarget.value); e.currentTarget.value = line.count; }}>
            </label>
          {/if}
          {#if d.identifiable}
            <label class="acq-check"><input type="checkbox" bind:checked={line.identified}> identified</label>
            {#if !line.identified}
              <input type="text" class="acq-appearance" maxlength="200" bind:value={line.appearance}
                     placeholder="appearance until identified" aria-label="Appearance of {d.name} until identified">
            {/if}
          {/if}
          {#if moveTargets.length}
            <select class="acq-move" aria-label="Move {d.name} to"
                    onchange={(e) => { const id = e.currentTarget.value; e.currentTarget.value = ''; if (id) onmove(line, id); }}>
              <option value="">Move to…</option>
              {#each moveTargets as moveTarget (moveTarget.id)}<option value={moveTarget.id}>{moveTarget.label}</option>{/each}
            </select>
          {/if}
          <button type="button" class="btn link acq-remove" aria-label="Remove {d.name}"
                  onclick={() => remove(line.uid)}>✕</button>
        {:else if d.identifiable && !line.identified}
          <span class="muted small">unidentified{#if line.appearance} · “{line.appearance}”{/if}</span>
        {/if}
      </li>
    {/each}
  </ul>
{:else}
  <p class="acq-empty muted small">No items yet.</p>
{/if}
