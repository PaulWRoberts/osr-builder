<script>
  // A drawer / modal / popover panel. Open state is global (lib/overlay.svelte.js);
  // triggers anywhere use data-drawer / data-modal / data-pop="<id>".
  import { overlay } from '../lib/overlay.svelte.js';
  import { seedFrom, tornPolygon } from '../lib/sheaf.js';

  let {
    id,
    kind = 'modal',
    label = '',
    tag = 'div',
    class: extra = '',
    children,
    ...rest
  } = $props();

  const kindClass = $derived(kind === 'pop' ? 'popover' : kind);
  const open = $derived(overlay.id === id);
  // Each card is torn its own way, the same way every time it opens.
  const tear = $derived(tornPolygon(seedFrom(id), { points: 60, depth: 5 }));
</script>

<!-- A closed panel is only faded out (opacity, pointer-events), so it is made
     inert: off the Tab order and out of the accessibility tree. Otherwise a
     keyboard user could focus and press a control nobody can see (the
     wizard's Discard draft). -->
<svelte:element
  this={tag}
  class={['overlay', kindClass, 'lay', extra, open && 'on']}
  {id}
  role="dialog"
  aria-label={label}
  aria-modal={open && kind !== 'pop' ? 'true' : undefined}
  inert={!open}
  {...rest}
>
  <div class="ov-card parch" style="clip-path:{tear}">{@render children?.()}</div>
</svelte:element>
