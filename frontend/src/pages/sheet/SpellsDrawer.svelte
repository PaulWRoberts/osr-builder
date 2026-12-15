<script>
  // Spells management drawer: memorised slots, known spells, learn.
  import { SvelteSet } from 'svelte/reactivity';
  import Overlay from '../../components/Overlay.svelte';
  import DetailCard from '../../components/DetailCard.svelte';
  import { spellTerms } from '../../lib/format.js';
  import { app } from '../../lib/state.svelte.js';

  let { sheet, base, idp = '' } = $props();
  // OSE's "Learn a spell", Dolmenwood's Mentor.
  const terms = $derived(app.game?.terms ?? {});
  // "Level 1" / "Divine" (OSE), "Rank 1" / "Holy" (Dolmenwood).
  const st = $derived(spellTerms(app.game?.terms));
  // Where the game caps its spell books, a learned spell is written into one
  // (DPB p78): a book with room on the character's person, or a blank book.
  const needsBook = (block) => app.game?.spell_book_capacity != null
    && block.caster_type === 'arcane' && !block.starting_left;
  let bookPick = $state({});

  const expanded = new SvelteSet();
  function toggle(event, uid) {
    if (event.target.closest('form, button, a, select')) return;
    if (expanded.has(uid)) expanded.delete(uid); else expanded.add(uid);
  }
</script>

{#snippet hidden(name, value)}<input type="hidden" {name} {value}>{/snippet}

<Overlay id="{idp}drawer-spells" kind="drawer" tag="aside" label="Manage spells">
  <div class="ov-head"><h3>Spells</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    {#if sheet.spells.length}
      <p class="hint">{st.caster('arcane')}: memorise spells from the book below. Memorise the same spell more than once to cast it multiple times. {st.caster('divine')}: memorise from the accessible list.</p>
      {#each sheet.spells as block (block.class_id)}
        <div class="ov-section">
          <h4>{block.class_name} — {st.caster(block.caster_type)}</h4>
          {#each block.slot_groups as grp (grp.level)}
            {@const learnable = block.learnable.filter((s) => s.level === grp.level)}
            <div style="margin-bottom:14px">
              <div class="lvl-head"><span>{st.full(grp.level)}</span><span style="font-weight:400;text-transform:none;letter-spacing:0;">slots {grp.slots.length} / {grp.cap}</span></div>
              <table class="dtable">
                <tbody>
                  {#each grp.slots as sv (sv.index)}
                    {@const uid = `slot-${block.class_id}-${sv.index}`}
                    <tr data-detail-toggle={uid} aria-expanded={expanded.has(uid) ? 'true' : 'false'} onclick={(e) => toggle(e, uid)}>
                      <td>{sv.display_name}</td>
                      <td class="n">
                        <span class="pips" style="display:inline-flex">
                          {#if sv.spent}<i class="pip spent"></i>{:else}<i class="pip"></i>{/if}
                        </span>
                      </td>
                      <td class="n">
                        {#if !sv.spent}
                          <form method="post" action="{base}/spells/cast" style="display:inline">
                            {@render hidden('class_id', block.class_id)}{@render hidden('slot_index', sv.index)}
                            <button class="btn link" type="submit" disabled={!sheet.can_act}>cast</button>
                          </form>
                        {/if}
                        {#if sv.spent}
                          <form method="post" action="{base}/spells/restore" style="display:inline">
                            {@render hidden('class_id', block.class_id)}{@render hidden('slot_index', sv.index)}
                            <button class="btn link" type="submit">restore</button>
                          </form>
                        {/if}
                        <form method="post" action="{base}/spells/clear" style="display:inline">
                          {@render hidden('class_id', block.class_id)}{@render hidden('slot_index', sv.index)}
                          <button class="btn link" type="submit">clear</button>
                        </form>
                      </td>
                    </tr>
                    <tr class={['row-detail', !expanded.has(uid) && 'collapsed']} data-detail-for={uid}>
                      <td colspan="3"><DetailCard card={sv.detail} /></td>
                    </tr>
                  {/each}
                  {#each block.known.filter((s) => s.level === grp.level) as s (s.id)}
                    {@const uid = `known-${block.class_id}-${s.id}`}
                    <tr data-detail-toggle={uid} aria-expanded={expanded.has(uid) ? 'true' : 'false'} onclick={(e) => toggle(e, uid)}>
                      <td style={block.caster_type === 'arcane' ? 'color:var(--gray)' : ''}>{s.name}{#if s.cult_name} <em class="muted small" title="In place of {s.replaces_name}">{s.cult_name}</em>{/if}</td>
                      <td class="n">—</td>
                      <td class="n">
                        <form method="post" action="{base}/spells/assign" style="display:inline">
                          {@render hidden('class_id', block.class_id)}{@render hidden('level', s.level)}
                          {@render hidden('spell_id', s.id)}{@render hidden('reversed', 'false')}
                          <button class="btn link" type="submit">memorise</button>
                        </form>
                        {#if block.caster_type === 'arcane' && s.reversible}
                          <form method="post" action="{base}/spells/assign" style="display:inline">
                            {@render hidden('class_id', block.class_id)}{@render hidden('level', s.level)}
                            {@render hidden('spell_id', s.id)}{@render hidden('reversed', 'true')}
                            <button class="btn link" type="submit">memorise (rev.)</button>
                          </form>
                        {/if}
                        {#if block.can_forget}
                          <form method="post" action="{base}/spells/forget" style="display:inline">
                            {@render hidden('class_id', block.class_id)}{@render hidden('spell_id', s.id)}
                            <button class="btn link" type="submit">forget</button>
                          </form>
                        {/if}
                      </td>
                    </tr>
                    <tr class={['row-detail', !expanded.has(uid) && 'collapsed']} data-detail-for={uid}>
                      <td colspan="3"><DetailCard card={s.detail} /></td>
                    </tr>
                  {/each}
                </tbody>
              </table>
              {#if block.can_learn && learnable.length}
                {@const targets = block.book_targets ?? []}
                {@const book = bookPick[block.class_id] ?? targets[0]?.id ?? ''}
                <form method="post" action="{base}/spells/learn" style="margin-top:6px">
                  {@render hidden('class_id', block.class_id)}
                  <label class="f"><span class="lab">{block.starting_left ? `Starting spell · ${block.starting_left} left to choose` : (terms.learn_spell ?? 'Learn a spell')}</span>
                    <select name="spell_id">
                      {#each learnable as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
                    </select>
                  </label>
                  {#if needsBook(block)}
                    {#if sheet.learn_book_choice === false && targets.length && book !== 'new'}
                      <p class="hint">Written into {targets[0].name}, the character's spell book.</p>
                    {:else if targets.length}
                      <label class="f"><span class="lab">Write it into</span>
                        <select name="book" value={book}
                                onchange={(e) => { bookPick[block.class_id] = e.currentTarget.value; }}>
                          {#each targets as t (t.id)}<option value={t.id}>{t.name}</option>{/each}
                        </select>
                      </label>
                      {#if book === 'new'}
                        <label class="f"><span class="lab">New book's name</span>
                          <input type="text" name="book_name" placeholder="e.g. Folio of the Fen">
                        </label>
                        <label class="f"><span class="lab">Language</span>
                          <select name="language">
                            {#each block.book_languages ?? [] as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
                          </select>
                        </label>
                      {/if}
                    {:else}
                      <p class="hint">A learned spell must be written into a spell book: carry one with room, or a blank spell book.</p>
                    {/if}
                  {/if}
                  <button class="btn solid" type="submit" disabled={needsBook(block) && !targets.length}>{terms.learn_spell_action ?? 'Add to spell book'}</button>
                  {#if terms.learn_spell_hint && !block.starting_left}<p class="hint" style="margin:4px 0 0">{terms.learn_spell_hint}</p>{/if}
                </form>
              {/if}
            </div>
          {/each}
        </div>
      {/each}
    {:else}
      <p class="hint">This character is not a spellcaster.</p>
    {/if}
  </div>
</Overlay>
