<script>
  // Character-creation wizard shell: breadcrumb + the current step + cancel.
  import { siteTitle } from '../lib/state.svelte.js';
  import Preset from './wizard/Preset.svelte';
  import Rules from './wizard/Rules.svelte';
  import Abilities from './wizard/Abilities.svelte';
  import Method from './wizard/Method.svelte';
  import Race from './wizard/Race.svelte';
  import Class from './wizard/Class.svelte';
  import Adjust from './wizard/Adjust.svelte';
  import ClassSetup from './wizard/ClassSetup.svelte';
  import Identity from './wizard/Identity.svelte';
  import Equipment from './wizard/Equipment.svelte';
  import Review from './wizard/Review.svelte';
  import Overlay from '../components/Overlay.svelte';

  const STEPS = {
    preset: Preset, rules: Rules, abilities: Abilities, method: Method, race: Race, class: Class, adjust: Adjust,
    class_setup: ClassSetup, identity: Identity, equipment: Equipment, review: Review,
  };

  let { data } = $props();
  const Step = $derived(STEPS[data.current_step]);
  const ROMAN = ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI', 'XII'];
  // The Rules tab (and Customise) come before the numbered steps: rolling
  // abilities is step I. They carry a small mark instead of a number.
  const SETUP = new Set(['preset', 'rules']);
  const firstNumbered = $derived(Math.max(0, data.step_states.findIndex((s) => !SETUP.has(s.id))));
  const stepNum = (s, i) => (SETUP.has(s.id) ? '§' : (ROMAN[i - firstNumbered] ?? i - firstNumbered + 1));
  // Where the player is, in words: the phone's one line under the tabs
  // ("Step III of VIII · Class · next: Adjustments").
  const here = $derived(data.step_states.findIndex((s) => s.state === 'current'));
  const numbered = $derived(data.step_states.filter((s) => !SETUP.has(s.id)).length);
  const upNext = $derived(data.step_states[here + 1] ?? null);
</script>

<svelte:head><title>{data.draft?.retainer ? 'New Retainer' : 'New Character'} - {siteTitle()}</title></svelte:head>

<div class="leafpage wizard-page">
  <header class="wiz-head">
    <div class="strip">
      <h1>{data.draft?.retainer ? 'New Retainer' : 'New Character'}</h1>
      <span class="of">a record being written</span>
      {#if data.campaign_name}
        <span class="r"><span class="seal" aria-hidden="true"></span><span><strong>{data.campaign_name}</strong> · {data.draft?.retainer ? 'A retainer you will offer for hire, under the campaign rules.' : 'Optional rules and content are controlled by the GM.'}</span></span>
      {/if}
    </div>
    <ol class="wizard-steps" aria-label="Steps">
      {#each data.step_states as s, i (s.id)}
        <li class={s.state}>
          {#if s.state === 'done'}
            <a href="/wizard/{data.draft_id}/{s.id}" class="step-link">
              <span class={["step-num", SETUP.has(s.id) && "step-setup"]} aria-hidden={SETUP.has(s.id) || undefined}>{stepNum(s, i)}</span>
              <span class="step-label">{s.label}</span>
            </a>
          {:else}
            <span class="tabface" aria-current={s.state === 'current' ? 'step' : undefined}>
              {#if s.state === 'locked'}<span class="seal" title="Locked by a roll"></span>{/if}
              <span class={["step-num", SETUP.has(s.id) && "step-setup"]} aria-hidden={SETUP.has(s.id) || undefined}>{stepNum(s, i)}</span>
              <span class="step-label">{s.label}</span>
            </span>
          {/if}
        </li>
      {/each}
    </ol>
    {#if here >= 0}
      {@const cur = data.step_states[here]}
      <p class="wiz-where">
        {#if !SETUP.has(cur.id)}Step <span class="num">{stepNum(cur, here)}</span> of <span class="num">{ROMAN[numbered - 1] ?? numbered}</span>{' · '}{/if}<strong>{cur.label}</strong>{#if upNext}{' · next: '}{upNext.label}{/if}
      </p>
    {/if}
  </header>
  <section class="wiz-body">
    {#key data.current_step}<Step {data} />{/key}
  </section>
  <footer class="wiz-foot">
    <button type="button" class="mini danger" data-modal="modal-discard-draft"><span class="gem"></span>Cancel and discard draft</button>
  </footer>
</div>

<Overlay id="modal-discard-draft" label="Discard this draft">
  <div class="ov-head"><h3>Discard This Draft?</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    <p>Everything chosen and rolled so far will be lost. This cannot be undone.</p>
    <form method="post" action="/wizard/{data.draft_id}/cancel" class="inline-form">
      <button type="button" class="gbtn" data-close><span class="gem"></span>Keep writing</button>
      <button type="submit" class="gbtn danger"><span class="gem"></span>Discard draft</button>
    </form>
  </div>
</Overlay>
