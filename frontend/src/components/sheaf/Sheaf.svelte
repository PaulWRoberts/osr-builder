<script>
  // The sheaf: fixed-size sheets laid on the desk, each with its own divider tab.
  // Choosing a tab pulls that sheet out by its tab and lays it on top (C5 shuffle).
  // ←/→ and PgUp/PgDn step in reading order. Lower sheets are inert.
  import { onMount } from 'svelte';
  import { fitScale, pileOrder, ringStain, seedFrom, sheetFromHash, stepSheet, tornPolygon } from '../../lib/sheaf.js';
  import { overlay, closeOverlay } from '../../lib/overlay.svelte.js';
  import InkRail from './InkRail.svelte';

  /** leaves: [{ id, label, dot? }] in reading order; page(leaf, i) renders a sheet body.
   *  start: the leaf to lay on top when mounted (else #sheet-n, else the first). */
  let { leaves, page, key = 'sheaf', start: startLeaf = null } = $props();

  const ROMAN = ['I', 'II', 'III', 'IV', 'V', 'VI'];
  // each depth has its own lie on the desk: sheet.css keys it off data-depth
  // (0–4), so a phone can square the pile and keep its bottom tabs on one line
  const MAX_DEPTH = 4;
  const OUT_DESK = 'translate(54%,-12px) rotate(2.4deg)';
  const OUT_PHONE = 'translate(0,48%) rotate(1.2deg)';

  const ids = $derived(leaves.map((l) => l.id));
  // svelte-ignore state_referenced_locally
  let order = $state(leaves.map((l) => l.id));
  // keep the pile in step with the sheets on offer (the Grimoire comes and goes)
  $effect.pre(() => {
    const now = ids;
    if (now.length !== order.length || now.some((id) => !order.includes(id))) {
      order = [...order.filter((id) => now.includes(id)), ...now.filter((id) => !order.includes(id))];
    }
  });
  const depthOf = (id) => Math.max(0, order.indexOf(id));
  const top = $derived(order[0]);

  let k = $state(1);
  let ph = $state(60);
  const els = {};
  const folios = $state({});
  let busy = false;
  let reduce = false;
  let phone = null;

  function layNow(id) { order = pileOrder(order, id); }

  export function go(id, out) {
    if (busy || order[0] === id || !ids.includes(id)) return;
    if (overlay.id) closeOverlay({ restoreFocus: false, back: false });
    const el = els[id];
    if (reduce || !el?.animate) { layNow(id); return; }
    busy = true;
    const from = getComputedStyle(el).transform || 'none';
    const OUT = out || (phone?.matches ? OUT_PHONE : OUT_DESK);
    let a2 = null;
    const a1 = el.animate([{ transform: from }, { transform: OUT }],
      { duration: 240, easing: 'cubic-bezier(.5,0,.8,.5)', fill: 'forwards' });
    // A stalled timeline (a background tab) must never leave the sheaf stuck.
    const done = () => {
      clearTimeout(guard);
      a1.cancel(); a2?.cancel();
      if (order[0] !== id) layNow(id);
      busy = false;
    };
    const guard = setTimeout(done, 1200);
    a1.onfinish = () => {
      layNow(id);
      a2 = el.animate([{ transform: OUT }, { transform: 'none' }],
        { duration: 320, easing: 'cubic-bezier(.15,.75,.3,1)', fill: 'forwards' });
      a2.onfinish = done;
    };
  }
  function step(d, out) {
    const next = stepSheet(ids, top, d);
    if (next) go(next, out);
  }

  function onKey(e) {
    if (overlay.id || e.target?.closest?.('input,select,textarea,[contenteditable]')) return;
    if (e.key === 'ArrowRight' || e.key === 'PageDown') { e.preventDefault(); step(1); }
    if (e.key === 'ArrowLeft' || e.key === 'PageUp') { e.preventDefault(); step(-1); }
  }

  onMount(() => {
    reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
    phone = matchMedia('(max-width: 900px)');
    const start = (startLeaf && ids.includes(startLeaf) ? startLeaf : null)
      ?? sheetFromHash(window.location.hash, ids);
    if (start) layNow(start);
    const fit = () => {
      const plaque = document.querySelector('.plaque')?.getBoundingClientRect().bottom ?? 60;
      ph = Math.round(plaque);
      k = fitScale(window.innerWidth, window.innerHeight, plaque);
    };
    fit();
    addEventListener('resize', fit);
    // swipe between sheets on touch screens
    let sx = null, sy = 0, t0 = 0;
    const stage = els.stage;
    const ts = (e) => {
      if (e.target.closest('.qbar')) { sx = null; return; }
      const t = e.touches[0]; sx = t.clientX; sy = t.clientY; t0 = Date.now();
    };
    const te = (e) => {
      if (sx == null) return;
      const t = e.changedTouches[0], dx = t.clientX - sx, dy = t.clientY - sy;
      sx = null;
      if (Math.abs(dx) > 60 && Math.abs(dx) > 2 * Math.abs(dy) && Date.now() - t0 < 800) {
        step(dx < 0 ? 1 : -1, `translate(${dx < 0 ? 64 : -64}%,-6px) rotate(${dx < 0 ? 2 : -2}deg)`);
      }
    };
    stage.addEventListener('touchstart', ts, { passive: true });
    stage.addEventListener('touchend', te, { passive: true });
    return () => {
      removeEventListener('resize', fit);
      stage.removeEventListener('touchstart', ts);
      stage.removeEventListener('touchend', te);
    };
  });
</script>

<svelte:window onkeydown={onKey} />

<div class="sheaf" style="--k:{k};--n:{leaves.length};--ph:{ph}px">
  <div class="fit">
    <div class="stage" role="tablist" aria-label="Record sheets" bind:this={els.stage}>
      {#each leaves as leaf, i (leaf.id)}
        {@const depth = depthOf(leaf.id)}
        <section class={['leaf', 'lay', depth === 0 && 'top']} id={leaf.id} bind:this={els[leaf.id]}
                 data-sheet-index={i + 1} data-depth={Math.min(depth, MAX_DEPTH)}
                 style="z-index:{10 - depth}">
          <button class="ltab" type="button" role="tab" id="{leaf.id}-tab" aria-controls="{leaf.id}-panel"
                  aria-selected={depth === 0} tabindex={depth === 0 ? -1 : 0}
                  style="--t:{70 + 168 * i}px;--x:{(i * 100) / leaves.length}%;--f:{i / leaves.length}"
                  onclick={() => go(leaf.id)}>
            <b>{ROMAN[i]}</b>{leaf.label}{#if leaf.dot}<span class="dot" title={leaf.dot}></span>{/if}
          </button>
          <div class="parch folio" role="tabpanel" id="{leaf.id}-panel" aria-labelledby="{leaf.id}-tab"
               inert={depth !== 0} style="clip-path:{tornPolygon(seedFrom(`${key}:${leaf.id}`))};{ringStain(seedFrom(`ring:${key}:${leaf.id}`))}"
               bind:this={folios[leaf.id]}>
            <div class="rail l"></div><div class="rail t"></div><div class="rail b"></div>
            {@render page(leaf, i)}
            <div class="foot">
              {#if i > 0}
                <button class="mini" type="button" data-prev onclick={() => step(-1)}><span class="gem"></span>☜ {leaves[i - 1].label}</button>
              {:else}<span></span>{/if}
              <span class="mid">❦ Sheet {ROMAN[i]} of {ROMAN[leaves.length - 1]} ❦</span>
              {#if i < leaves.length - 1}
                <button class="mini" type="button" data-next onclick={() => step(1)}>{leaves[i + 1].label} ☞ <span class="gem"></span></button>
              {:else}<span></span>{/if}
            </div>
          </div>
          <!-- on a phone the leaf itself scrolls: its rail runs down the right edge -->
          {#if folios[leaf.id]}<InkRail target={folios[leaf.id]} class="leafbar" />{/if}
        </section>
      {/each}
    </div>
  </div>
</div>
