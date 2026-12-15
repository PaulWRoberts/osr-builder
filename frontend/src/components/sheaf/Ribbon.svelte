<script>
  // A painted banderole heading with its hand-placed tilt, and tools beside it.
  import { lean } from '../../lib/sheaf.js';
  let { text, tools = undefined, style = '' } = $props();
</script>

<div class="rib-row" {style}>
  <h2 class="ribbon" style="rotate:{lean(text)}deg">{text}</h2>
  {#if tools}<span class="tools">{@render tools()}</span>{/if}
</div>
