<script>
  // Campaign restrictions: the referee's live restrictions on a whole
  // campaign (not rules a character carries). Posted as `strict_mode` and
  // `no_magic_shop` beside the campaign rule form; read-only for players.
  // `magic_item_xp` (the optional XP for magic items rule) rides along: an
  // award setting for the referee's treasure XP, not a character rule; left
  // out for a game that doesn't offer it (`magicItemXpOffered`, Dolmenwood).
  // `players_hire_own`: players may hire their own for-hire characters into
  // their campaign characters (the referee's Retainers for hire are always open).
  let { strict = false, noMagicShop = false, magicItemXp = false, magicItemXpOffered = true,
        playersHireOwn = false,
        editable = false } = $props();
</script>

<fieldset class="rule-group strict-standalone">
  <legend>Campaign restrictions</legend>
  <label class={['rule', !editable && 'rule-disabled']}>
    <input type="checkbox" name="strict_mode" checked={strict} disabled={!editable}>
    <span class="rule-body">
      <span class="rule-name">Strict Mode</span>
      <span class="rule-desc">Ability scores, hit points, starting gold and other
        rolls are locked after a single roll (a hopeless ability set may always be
        re-rolled), including level-up hit points and rest healing. Applies at once
        to every character in this campaign, however it was made.</span>
    </span>
  </label>
  <label class={['rule', !editable && 'rule-disabled']}>
    <input type="checkbox" name="no_magic_shop" checked={noMagicShop} disabled={!editable}>
    <span class="rule-body">
      <span class="rule-name">Strict shop</span>
      <span class="rule-desc">Players cannot buy magic items, potions,
        enchanted items, spell books or scrolls from their character's shop, and
        cannot add items, treasure or coins for free: what they find comes only
        from your awards. They can still buy everyday gear and write notes.
        Characters outside this campaign keep full access.</span>
    </span>
  </label>
  {#if magicItemXpOffered}<label class={['rule', !editable && 'rule-disabled']}>
    <input type="checkbox" name="magic_item_xp" checked={magicItemXp} disabled={!editable}>
    <span class="rule-body">
      <span class="rule-name">XP for magic items</span>
      <span class="rule-desc">Optional rule (Referee's Tome p11): magic items
        recorded in found treasure grant XP when the treasure is brought back to
        safety, by type (a potion 250 XP, a sword 500 XP per plus, a wand
        3,000 XP…). Otherwise only coins and other valuables count, at 1 XP per
        1 gp.</span>
    </span>
  </label>{/if}
  <label class={['rule', !editable && 'rule-disabled']}>
    <input type="checkbox" name="players_hire_own" checked={playersHireOwn} disabled={!editable}>
    <span class="rule-body">
      <span class="rule-name">Players may hire their own retainers</span>
      <span class="rule-desc">Players can hire characters from their own list that
        are flagged for hire, as long as they are valid under this campaign's rules.
        Off: their characters hire only from your Retainers for hire, or roll a new
        retainer.</span>
    </span>
  </label>
</fieldset>
