<script>
  // "Select one": race / class choices as a parchment list with gem markers,
  // beside a detail card for the highlighted option (after the 2e CD builder).
  // Highlight a row to read its entry; an available row is chosen by its radio
  // (or checkbox, multi). Phones have no room for the card: a row opens the
  // entry as a modal with a Select button instead.
  import { onMount } from 'svelte';
  import Overlay from '../../components/Overlay.svelte';
  import BookEntry from '../../components/BookEntry.svelte';
  import { closeOverlay, openOverlay } from '../../lib/overlay.svelte.js';

  /** items: [{id, name, enabled, reason, selected, entry}]; facts(item) renders the card's short lines.
   *  count (bindable) mirrors how many are picked, so the page can hold Next. */
  let { items, inputName, multi = false, cap = 0, required = false, facts, sub = undefined, label = 'Select one',
        count = $bindable(0) } = $props();

  // Picks reset to the server's view whenever the step data refreshes.
  let picked = $derived(items.filter((it) => it.selected).map((it) => it.id));
  let activeId = $derived(items.find((it) => it.selected)?.id ?? items.find((it) => it.enabled)?.id ?? items[0]?.id);
  const active = $derived(items.find((it) => it.id === activeId));
  const full = $derived(multi && cap > 0 && picked.length >= cap);
  $effect.pre(() => { count = picked.length; });

  let phone = null;
  onMount(() => { phone = matchMedia('(max-width: 900px)'); });

  function choose(item) {
    if (!item.enabled) return;
    if (multi) {
      if (picked.includes(item.id)) return;
      if (full) return;
      picked = [...picked, item.id];
    } else picked = [item.id];
  }
  function onRow(event, item) {
    activeId = item.id;
    if (phone?.matches && !event.target.closest('input')) {
      event.preventDefault();
      openOverlay('wizard-detail', 'modal', event.currentTarget);
    }
  }
  function onInput(event, item) {
    const on = event.currentTarget.checked;
    if (multi) picked = on ? [...picked, item.id] : picked.filter((id) => id !== item.id);
    else picked = on ? [item.id] : [];
  }
  const locked = (item) => !item.enabled || (full && !picked.includes(item.id));
</script>

<div class="select-one" data-multi={multi ? '' : undefined} data-cap={multi ? cap : undefined}>
  <p class="so-head">{label}{#if multi && cap} · up to {cap}{/if}</p>
  <ul class="so-list">
    {#each items as item (item.id)}
      <li>
        <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
        <label class={['so-opt', !item.enabled && 'disabled', picked.includes(item.id) && 'selected', activeId === item.id && 'active']}
               data-name={item.name} data-available={item.reason ? '0' : '1'} data-reason={item.reason || undefined}
               onclick={(e) => onRow(e, item)}>
          <input type={multi ? 'checkbox' : 'radio'} name={inputName} value={item.id}
                 required={required || undefined} disabled={locked(item)}
                 checked={picked.includes(item.id)} onchange={(e) => onInput(e, item)}
                 onfocus={() => (activeId = item.id)}>
          <span class="gem" aria-hidden="true"></span>
          <span class="so-name">{item.name}</span>
          <span class="so-sub">{#if item.reason}{item.reason}{:else if sub}{@render sub(item)}{/if}</span>
        </label>
      </li>
    {/each}
  </ul>
  <aside class="so-card" aria-live="polite">
    {#if active}
      <h3>{active.name}</h3>
      <div class="so-facts">{@render facts(active)}</div>
      {#if active.reason}<p class="so-reason">{active.reason}</p>{/if}
      <div class="detail-body"><BookEntry entry={active.entry} /></div>
      <div class="so-act">
        {#if picked.includes(active.id)}
          <span class="hint">✓ chosen</span>
          {#if multi}<button type="button" class="mini" onclick={() => (picked = picked.filter((id) => id !== active.id))}><span class="gem"></span>Clear</button>{/if}
        {:else}
          <button type="button" class="mini" disabled={locked(active)} onclick={() => choose(active)}><span class="gem"></span>Select {active.name}</button>
        {/if}
      </div>
    {/if}
  </aside>
</div>

<Overlay id="wizard-detail" label="Detail">
  <div class="ov-head"><h3 data-role="title">{active?.name || 'Detail'}</h3><button class="x" data-close>×</button></div>
  <div class="ov-body" data-role="body">{#if active}<BookEntry entry={active.entry} />{/if}</div>
  <div class="ov-foot">
    <button type="button" class="gbtn" data-role="select" disabled={!active || locked(active)}
            onclick={() => { if (active) choose(active); closeOverlay(); }}><span class="gem"></span>{active?.reason ? active.reason : 'Select'}</button>
  </div>
</Overlay>
