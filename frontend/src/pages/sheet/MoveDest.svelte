<script>
  // Destination <select> for a Move form (was _move_dest.html + inventory.js).
  // Excludes the current location and, when moving a container, every
  // container target. Picking a destination auto-submits unless the form has a
  // visible count field (coins/gems/ammo carry an explicit Move button).
  import { flushSync, getContext } from 'svelte';
  import { app } from '../../lib/state.svelte.js';

  let { ref, curKind, curId = '', autoSubmit = true } = $props();
  const inv = getContext('inv');

  const targets = $derived(
    (inv.move_targets ?? []).filter((t) => {
      const same = t.kind === curKind && (t.id || '') === (curId || '');
      const containerIntoContainer = ref.category === 'container' && t.kind === 'container';
      // The party stash takes only the PC's own things, and nothing moves
      // within it: withdraw first.
      const partyNotHere = t.kind === 'party' && (curKind === 'party' || curKind === 'retainer');
      return !same && !containerIntoContainer && !partyNotHere;
    }),
  );

  // Back to the placeholder whenever fresh data arrives (as a reload did).
  let choice = $derived.by(() => { void app.dataVersion; void targets; return ''; });
  const chosen = $derived(choice === '' ? null : targets[Number(choice)]);

  function onchange(event) {
    const select = event.currentTarget;
    flushSync(() => { choice = select.value; });
    if (autoSubmit && chosen) select.form?.requestSubmit();
  }
</script>

<select class="move-dest" value={choice} {onchange}>
  <option value="" disabled selected>Move to…</option>
  {#each targets as t, i (`${t.kind}:${t.id || ''}`)}
    <option value={String(i)} data-kind={t.kind} data-id={t.id || ''}>{t.label}</option>
  {/each}
</select>
<input type="hidden" class="dest-kind" name="dest_kind" value={chosen?.kind ?? ''}>
<input type="hidden" class="dest-id" name="dest_id" value={chosen?.id ?? ''}>
