<script>
  // The ink scroll rail for any scroller: barbed arrowheads, a double rule and
  // a lozenge knot that rides it. Arrows scroll three lines, clicking the rail
  // pages, the knot drags. `onstate` hears {on, above, below} for fade masks.
  import { onMount } from 'svelte';
  import { railState } from '../../lib/sheaf.js';

  let { target, class: cls = '', onstate = undefined } = $props();

  let track = $state();
  let rs = $state({ on: false, ratio: 0, above: false, below: false });
  const LINE = 31 * 3;

  function update() {
    if (!target) return;
    rs = railState(target.scrollTop, target.scrollHeight, target.clientHeight);
    onstate?.(rs);
  }
  const by = (d) => target?.scrollBy({ top: d, behavior: 'smooth' });

  function page(e) {
    if (e.target !== track) return;
    const knot = track.querySelector('.qk').getBoundingClientRect();
    by((e.clientY < knot.top ? -1 : 1) * target.clientHeight * 0.85);
  }
  function drag(e) {
    e.preventDefault();
    e.stopPropagation();
    const knot = e.currentTarget;
    knot.setPointerCapture(e.pointerId);
    knot.onpointermove = (ev) => {
      const tr = track.getBoundingClientRect();
      // the rail may sit under the sheet's scale: work in screen pixels
      const s = track.offsetHeight ? tr.height / track.offsetHeight : 1;
      const r = Math.min(1, Math.max(0, (ev.clientY - tr.top - 16 * s) / (tr.height - 32 * s)));
      target.scrollTop = r * (target.scrollHeight - target.clientHeight);
    };
    knot.onpointerup = () => { knot.onpointermove = null; };
  }

  onMount(() => {
    const ro = new ResizeObserver(update);
    ro.observe(target);
    for (const child of target.children) ro.observe(child);
    target.addEventListener('scroll', update, { passive: true });
    document.fonts?.ready.then(update);
    update();
    return () => { ro.disconnect(); target.removeEventListener('scroll', update); };
  });

  /** Re-measure (e.g. after the list it watches is expanded). */
  export function refresh() { update(); }
</script>

<div class={['qbar', cls, rs.on && 'on']} aria-hidden="true">
  <button class="qa up" type="button" tabindex="-1" aria-label="Scroll up" onclick={() => by(-LINE)}></button>
  <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
  <div class="qt" bind:this={track} onclick={page}>
    <span class="qk" style="top:calc({rs.ratio.toFixed(4)} * (100% - 32px))" onpointerdown={drag}></span>
  </div>
  <button class="qa dn" type="button" tabindex="-1" aria-label="Scroll down" onclick={() => by(LINE)}></button>
</div>
