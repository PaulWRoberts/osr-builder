<script>
  // A fixed list area on a sheet: it scrolls inside, with the ink rail beside
  // it, and blank ruled lines fill whatever the list leaves empty.
  // On a phone the leaf itself scrolls, so the area never does: it shows its
  // first six rows and a "… n more ☞" row that lays the whole list over the
  // leaf as a full-screen slip with its own rail.
  import { onMount } from 'svelte';
  import InkRail from './InkRail.svelte';
  import { capState } from '../../lib/sheaf.js';

  let { children, class: cls = '', style = '', fill = true, label = undefined, scrollerClass = '', ...rest } = $props();

  let scroller = $state();
  let mask = $state({ above: false, below: false });
  let cap = $state({ capped: false, hidden: 0 });
  let open = $state(false);
  let phone = null;

  function measure() {
    if (!scroller || !phone?.matches || open) { cap = { capped: false, hidden: 0 }; return; }
    const limit = scroller.getBoundingClientRect().top + scroller.clientHeight;
    const rows = [...scroller.querySelectorAll('li')].map((li) => li.getBoundingClientRect().top);
    cap = capState(scroller.scrollHeight, scroller.clientHeight, rows, limit);
  }
  // While the slip is open the leaf's folio stops scrolling (sheet.css), which
  // drops its scroll position: put it back where the reader left it.
  let folioTop = 0;
  function show() {
    folioTop = scroller?.closest('.folio')?.scrollTop ?? 0;
    open = true;
  }
  function close() {
    open = false;
    const folio = scroller?.closest('.folio');
    requestAnimationFrame(() => { if (folio) folio.scrollTop = folioTop; measure(); });
  }
  function onKey(e) { if (open && e.key === 'Escape') { e.stopPropagation(); close(); } }

  onMount(() => {
    phone = matchMedia('(max-width: 900px)');
    const ro = new ResizeObserver(measure);
    ro.observe(scroller);
    if (scroller.firstElementChild) ro.observe(scroller.firstElementChild);
    phone.addEventListener('change', measure);
    measure();
    return () => { ro.disconnect(); phone.removeEventListener('change', measure); };
  });
</script>

<svelte:window onkeydown={onKey} />

<div class={['sa', cls, mask.above && 'above', mask.below && 'below', cap.capped && 'capped', open && 'open']}
     {style} {...rest} role={open ? 'dialog' : undefined} aria-label={open ? label : undefined}>
  {#if open}
    <div class="sa-head"><span class="cap">{label}</span>
      <button type="button" class="x seal-x" aria-label="Close" onclick={close}>×</button></div>
  {/if}
  <div class={['scroller', scrollerClass]} bind:this={scroller} tabindex="-1" aria-label={label}>
    {@render children()}
    {#if fill}<div class="fill" aria-hidden="true"></div>{/if}
  </div>
  {#if scroller}<InkRail target={scroller} onstate={(s) => (mask = s)} />{/if}
  {#if cap.capped}
    <button type="button" class="more" onclick={show}>… {cap.hidden ? `${cap.hidden} more` : 'more'} ☞</button>
  {/if}
</div>
