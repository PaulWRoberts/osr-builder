<script>
  // Spell book / scroll modal: decipher, cast, copy, Move, Drop. ``owner``: the
  // retainer holding it, whose own routes decipher/cast/copy/drop; Move is the
  // PC's (world-aware) route either way.
  import Overlay from '../../components/Overlay.svelte';
  import ActMove from './ActMove.svelte';
  import { md, spellTerms } from '../../lib/format.js';
  import { app } from '../../lib/state.svelte.js';

  let { src, locKind, locId = '', characterId, owner = '' } = $props();
  const charBase = $derived(`/character/${characterId}`);
  const base = $derived(owner ? `${charBase}/retainer/${owner}` : charBase);
  // The game's words for studying a book: OSE's "Copy", Dolmenwood's "Study".
  const terms = $derived(app.game?.terms ?? {});
  // "L1" / "divine" (OSE), "R1" / "holy" (Dolmenwood).
  const st = $derived(spellTerms(app.game?.terms));
</script>

<Overlay id="modal-source-{src.instance_id}" label={src.name}>
  <div class="ov-head"><h3>{src.name}</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    <p class="hint" style="margin:0 0 10px">{src.grimoire ? 'grimoire' : src.kind} · {st.caster(src.caster_type).toLowerCase()}{#if src.language}{` · ${src.language}`}{/if} · {src.entries.length} spell{src.entries.length !== 1 ? 's' : ''}</p>
    {#if src.author}<p class="source-author" style="margin:0 0 8px"><span class="tag faint">Author</span> {src.author}</p>{/if}
    {#if src.description}<div class="source-description prose" style="margin:0 0 8px">{@html md(src.description)}</div>{/if}
    {#if src.grimoire}<p class="hint" style="margin:0 0 10px">A week's study unlocks its secrets; then its spells may be copied when you can learn new spells.</p>{/if}
    {#if src.can_read}
      <div class="row-actions" style="margin-bottom:8px">
        <form method="post" action="{base}/spell-sources/read" class="inline-form">
          <input type="hidden" name="instance_id" value={src.instance_id}>
          <button class="btn" type="submit">Decipher (Read Magic)</button>
        </form>
      </div>
    {/if}
    {#if src.entries.length}
      <ul style="list-style:none;padding:0;margin:0">
        {#each src.entries as e, i (i)}
          <li style="padding:6px 0;border-bottom:1px solid var(--hair)">
            <div>{e.name} <span class="tag faint">{st.short(e.level)}</span>
              {#if e.reversed}<span class="tag faint">reversed</span>{/if}
              {#if e.copy_failed}<span class="tag stamp">{terms.study_failed ?? 'copy failed'}</span>{/if}
            </div>
            {#if e.can_cast || e.can_copy}
              <div class="row-actions" style="margin-top:4px">
                {#if e.can_cast}
                  <form method="post" action="{base}/spell-sources/cast" class="inline-form">
                    <input type="hidden" name="instance_id" value={src.instance_id}>
                    <input type="hidden" name="spell_id" value={e.spell_id}>
                    <input type="hidden" name="reversed" value={e.reversed ? 'true' : 'false'}>
                    <button class="btn solid" type="submit" data-close>Cast</button>
                  </form>
                {/if}
                {#if e.can_copy}
                  <form method="post" action="{base}/spell-sources/copy" class="inline-form">
                    <input type="hidden" name="instance_id" value={src.instance_id}>
                    <input type="hidden" name="spell_id" value={e.spell_id}>
                    {#if src.arcane_class_id}<input type="hidden" name="class_id" value={src.arcane_class_id}>{/if}
                    <button class="btn" type="submit" data-close>{terms.study_spell ?? 'Copy'}</button>
                  </form>
                {/if}
              </div>
            {/if}
          </li>
        {/each}
      </ul>
      {#if terms.study_spell_hint && src.entries.some((e) => e.can_copy)}<p class="hint" style="margin:6px 0 0">{terms.study_spell_hint}</p>{/if}
    {/if}
    <div class="row-actions" style="margin-top:8px">
      <ActMove url="{charBase}/inventory/move" ref={{ category: 'source', id: src.instance_id }} curKind={locKind} curId={locId} />
      <form method="post" action="{base}/spell-sources/remove" class="inline-form">
        <input type="hidden" name="instance_id" value={src.instance_id}>
        <button type="submit" class="btn btn-inline danger">Drop</button>
      </form>
    </div>
  </div>
</Overlay>
