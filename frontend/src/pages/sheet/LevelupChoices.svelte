<script>
  // Pickers for unspent level-up capacity (was _levelup_choices.html).
  // ``base``: where the forms post (a retainer's twins); ``kinds``: only
  // these capacity kinds (a retainer has no proficiency or skill twins).
  let { sheet, characterId, base: baseProp = null, kinds = null } = $props();
  const base = $derived(baseProp ?? `/character/${characterId}`);
  const caps = $derived(kinds ? sheet.level_choices.filter((c) => kinds.includes(c.kind)) : sheet.level_choices);
  // The talent picked in each group's select: its param decides the field
  // shown beside it (a weapon select, or a text input named by its label).
  let picked = $state({});
  const talentOpts = (groupId) => sheet.talent_options?.[groupId] ?? [];
  const pickedOpt = (groupId) => {
    const opts = talentOpts(groupId);
    return opts.find((o) => o.id === picked[groupId]) ?? opts[0];
  };
  // A grant roll already made for every Level: its results stay in view
  // beside the picks they opened (a rune granted at Level 2, then its pick).
  const pendingRolls = $derived(new Set(sheet.level_choices.filter((c) => c.kind === 'grant_roll').map((c) => c.label)));
  const signed = (m) => (m > 0 ? `+${m}` : String(m));
  const doneRolls = $derived((sheet.grant_roll_results ?? []).filter((r) => !pendingRolls.has(r.name)));
</script>

{#each caps as cap, i (i)}
  {#if cap.kind === 'proficiency'}
    <div class="capacity-picker" data-kind="proficiency">
      <div class="subhead">New Weapon Proficiency ({cap.remaining} slot{cap.remaining !== 1 ? 's' : ''})</div>
      {#if sheet.proficiency_weapon_options?.length}
        <form method="post" action="{base}/proficiency/add" class="inline-form" data-reset>
          <select name="weapon_id" required>
            {#each sheet.proficiency_weapon_options as w (w.id)}<option value={w.id}>{w.name}</option>{/each}
          </select>
          {#if sheet.proficiency_can_specialise}<label class="small"><input type="checkbox" name="specialise" value="true"> specialise (+1 slot)</label>{/if}
          <button class="btn solid" type="submit">Add</button>
        </form>
      {:else}
        <p class="muted">All available weapons are already known. These slots remain unspent.</p>
      {/if}
    </div>
  {/if}
  {#if cap.kind === 'talent'}
    <div class="capacity-picker" data-kind="talent">
      <div class="subhead">{cap.label} ({cap.remaining} to choose)</div>
      <form method="post" action="{base}/talent/add" class="inline-form" data-reset>
        <input type="hidden" name="group_id" value={cap.group_id}>
        <select name="option_id" aria-label={cap.label} required
                value={pickedOpt(cap.group_id)?.id}
                onchange={(e) => { picked[cap.group_id] = e.currentTarget.value; }}>
          {#each talentOpts(cap.group_id) as o (o.id)}
            <option value={o.id} data-param={o.param ? o.param.kind : undefined}>{o.name}</option>
          {/each}
        </select>
        {#if pickedOpt(cap.group_id)?.param?.kind === 'weapon'}
          <select name="param" aria-label={pickedOpt(cap.group_id).param.label} required>
            {#each pickedOpt(cap.group_id).weapons ?? [] as w (w.id)}<option value={w.id}>{w.name}</option>{/each}
          </select>
        {:else if pickedOpt(cap.group_id)?.param}
          <input type="text" name="param" aria-label={pickedOpt(cap.group_id).param.label}
                 placeholder={pickedOpt(cap.group_id).param.label} required>
        {/if}
        <button class="btn solid" type="submit">Add</button>
      </form>
      {#if sheet.talent_rolls?.[cap.group_id]}
        <!-- A roll table (glamours, runes): roll instead of picking. -->
        <form method="post" action="{base}/talent/roll" class="inline-form">
          <input type="hidden" name="group_id" value={cap.group_id}>
          <button class="btn" type="submit">Roll {sheet.talent_rolls[cap.group_id]}</button>
        </form>
      {/if}
    </div>
  {/if}
  {#if cap.kind === 'grant_roll'}
    <!-- A roll at each Level gained (a rune granted): its result may add a pick. -->
    <div class="capacity-picker" data-kind="grant_roll">
      <div class="subhead">{cap.label} ({cap.remaining} to roll)</div>
      <form method="post" action="{base}/grant-roll" class="inline-form">
        <input type="hidden" name="roll_id" value={cap.group_id}>
        {#if sheet.strict_mode}
          <!-- Strict Mode: the referee sets the modifier (A83) and the roll uses it;
               a retainer rolls at 0, so its picker names none. -->
          <input type="hidden" name="modifier" value="0">
          {#if !baseProp}<span class="hint" data-testid="referee-modifier">Referee's modifier: {signed(sheet.grant_roll_modifier ?? 0)}</span>{/if}
        {:else}
          <select name="modifier" aria-label="Referee modifier" value="0">
            {#each [-2, -1, 0, 1, 2] as m (m)}<option value={String(m)}>{signed(m)}</option>{/each}
          </select>
        {/if}
        <button class="btn solid" type="submit">Roll</button>
      </form>
      {#if sheet.grant_roll_results?.some((r) => r.name === cap.label)}
        <ul class="lines">
          {#each sheet.grant_roll_results.filter((r) => r.name === cap.label) as r (r.level)}
            <li>Level {r.level}: {r.total} · {r.text}</li>
          {/each}
        </ul>
      {/if}
    </div>
  {/if}
  {#if cap.kind === 'skills'}
    <div class="capacity-picker" data-kind="skills">
      <div class="subhead">{cap.label} ({cap.remaining} point{cap.remaining !== 1 ? 's' : ''})</div>
      <form method="post" action="{base}/skills/spend" class="inline-form" data-reset>
        <input type="hidden" name="class_id" value={cap.group_id}>
        <select name="skill_id" aria-label="Skill" required>
          {#each (sheet.skills ?? []).filter((k) => k.class_id === cap.group_id && k.next_display) as k (k.id)}
            <option value={k.id}>{k.name} ({k.display} → {k.next_display}{k.next_note ? ` · ${k.next_note}` : ''})</option>
          {/each}
        </select>
        <button class="btn solid" type="submit">Spend</button>
      </form>
    </div>
  {/if}
{/each}

{#if doneRolls.length}
  <div class="capacity-picker" data-kind="grant_roll_results">
    {#each [...new Set(doneRolls.map((r) => r.name))] as name (name)}
      <div class="subhead">{name}</div>
      <ul class="lines">
        {#each doneRolls.filter((r) => r.name === name) as r (r.level)}
          <li>Level {r.level}: {r.total} · {r.text}</li>
        {/each}
      </ul>
    {/each}
  </div>
{/if}
