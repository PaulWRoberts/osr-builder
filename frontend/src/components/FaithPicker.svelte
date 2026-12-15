<script>
  // Choose the cult a clerical caster worships (CC4 p10, CC6 p10, DG p15).
  // Used by the wizard's HP & Skills page and the sheet's Faith modal. Each
  // card shows who may worship on its face; one the character's class can
  // never worship is shown disabled with the reason. Picking a card posts
  // `cult_id` to `action` at once; "No cult" posts a blank.
  import { md } from '../lib/format.js';
  import DetailCard from './DetailCard.svelte';

  let { groups = [], selected = null, action, locked = false } = $props();

  const submit = (event) => event.currentTarget.form?.requestSubmit();
</script>

<form method="post" {action} class="faith-picker">
  <div class="card-grid faith-grid">
    <label class={['card', 'faith-card', 'faith-none', !selected && 'selected', locked && 'disabled']}>
      <input type="radio" name="cult_id" value="" checked={!selected} disabled={locked} onchange={submit}>
      <div class="card-name">No cult</div>
      <div class="card-detail">Cast the standard cleric spell list and keep the cleric&rsquo;s weapons.</div>
    </label>
  </div>

  {#each groups as g (g.source)}
    <h4 class="faith-source">{g.source_name}</h4>
    <div class="card-grid faith-grid">
      {#each g.cults as c (c.id)}
        {@const on = selected === c.id}
        {@const off = !!c.blocked || (locked && !on)}
        <div class={['card', 'faith-card', on && 'selected', off && 'disabled']} data-cult={c.id}>
          <label class="faith-pick">
            <input type="radio" name="cult_id" value={c.id} checked={on} disabled={off} onchange={submit}>
            <div class="card-name">{c.name}</div>
            <div class="card-detail faith-epithet">{c.epithet}</div>
            <div class="card-detail faith-align"><strong>Worshippers:</strong> {c.alignments_label}</div>
            {#if c.domain}<div class="card-detail">{c.domain}</div>{/if}
            {#if c.blocked}<div class="card-detail warn">{c.blocked}.</div>{/if}
          </label>
          <details class="faith-more">
            <summary>Details</summary>
            <div class="faith-body">
              <p class="muted small">{c.page} · the deity is {c.deity_alignment_label}{#if c.deity_alignment_note} ({c.deity_alignment_note}){/if}</p>
              {#if c.description}<div class="prose">{@html md(c.description)}</div>{/if}
              <dl class="faith-facts">
                {#if c.depiction}<div><dt>Depiction</dt><dd>{c.depiction}</dd></div>{/if}
                {#if c.holy_symbol}<div><dt>Holy symbol</dt><dd>{c.holy_symbol}</dd></div>{/if}
                {#if c.worshippers}<div><dt>Worshippers</dt><dd>{c.worshippers}</dd></div>{/if}
                {#if c.holy_garb}<div><dt>Holy garb</dt><dd>{c.holy_garb}</dd></div>{/if}
                {#if c.prayer}<div><dt>Prayer</dt><dd>{c.prayer}</dd></div>{/if}
                {#if c.strictures}<div><dt>Strictures</dt><dd>{c.strictures}</dd></div>{/if}
                {#if c.cleric_weapons_label}<div><dt>Cleric weapons</dt><dd>{c.cleric_weapons_label} (replaces blunt weapons only)</dd></div>{/if}
              </dl>
              {#if c.spells.length}
                <h5>Alternative spells</h5>
                <ul class="faith-spells">
                  {#each c.spells as s (s.id)}
                    <li>
                      <details>
                        <summary><span class="num">{s.level}</span>. <strong>{s.name}</strong> <span class="muted small">replaces {s.replaces_name}</span></summary>
                        <DetailCard card={s.detail} />
                      </details>
                    </li>
                  {/each}
                </ul>
              {/if}
              {#if c.marks.length}
                <h5>Marks of servitude</h5>
                <ul class="faith-marks">
                  {#each c.marks as m (m.level)}<li><strong>{m.ordinal}-level spells:</strong> {m.text}</li>{/each}
                </ul>
              {/if}
            </div>
          </details>
        </div>
      {/each}
    </div>
  {/each}
</form>
