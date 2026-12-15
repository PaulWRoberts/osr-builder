<script>
  // "Plan a stronghold" (Company ☞): name the plan and its site; it then
  // appears under Strongholds in the Company list, where its sheet opens.
  import Overlay from '../../components/Overlay.svelte';

  let { characterId } = $props();
</script>

<Overlay id="modal-stronghold-new" label="Plan a stronghold">
  <div class="ov-head"><h3>Plan a Stronghold</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    <form method="post" action="/character/{characterId}/stronghold/new" data-reset>
      <label class="f"><span class="lab">Name</span><input name="name" maxlength="80" required placeholder="e.g. The Gates of Karghazad"></label>
      <label class="f"><span class="lab">Site</span>
        <select name="site"><option value="wilderness" selected>Wilderness</option><option value="town">Town (stone −60%, wood −80%)</option></select>
      </label>
      <button class="btn" type="submit">Start the plan</button>
    </form>
    <p class="hint">Price structures from the book's tables (p126–127), design towers and walls, and see the value, price, time to build and engineers needed. A plan costs nothing until it is built.</p>
  </div>
</Overlay>
