# AOSE Character Builder — architecture reference

The living design of each subsystem: where it lives, the key models, and the
hard-won invariants. This is the deep reference; [AGENTS.md](../AGENTS.md) is the
quick orientation and [CHANGELOG.md](CHANGELOG.md) is the dated landing ledger.
Full per-feature designs live in `docs/superpowers/{specs,plans}/`.

The engine modules are **pure derivations** and deliberately **cycle-free**. The
import DAG is roughly: `models → loader → magic → features → {armor_class,
saves, attacks}`, with `currency`, `valuables`, `encumbrance`, `ammo`,
`enchant`, `spells`, `spell_sources`, `secondary_skills`, `sources` hanging off
models/loader only. `slots` sits after `magic` and `ability_mods`; `storage`,
`equip`, `shop`, `companions` and `encumbrance` import it.

---

## The modifier pipeline (the core abstraction)

Almost every numeric bonus in the app — magic items, class/race features, WIS
saves — flows through one shared pipeline.

- **`Modifier`** (`aose/models/modifier.py`) — `target` / `op`
  (`add`|`set`|`set_min`|`set_max`) / `value`, plus `condition: str | None` and
  `source: str` (feature/item name, for hover). Target families seen so far:
  `ac`, `thac0`, `attack`, `damage`, `save:<cat>`, `save:vs:<thing>`, `initiative`
  (inert — consumed only by `engine/initiative.py`), `skill:<id>` (consumed only
  by `engine/skills.py`; lower is better, so `add` is negated and a +1 bonus lowers
  the target, and the profile floor is applied last; see "Skills (d6)"), and
  ability targets.
- **`apply_modifiers`** (`aose/engine/magic.py`) applies ops in the fixed order
  `set → add → set_min → set_max`. This is the literal evaluation core.
- **`active_modifiers`** (magic.py) collects modifiers from equipped magic items;
  **`feature_modifiers`** (`aose/engine/features.py`) collects them from class
  features and race features, each gated by its `gained_at_level` — **except for a
  race-as-class character** (`is_race_as_class`: single class whose `race_locked`
  equals `race_id`), whose linked race is skipped entirely. Their union is
  **`all_modifiers`**, the single thing every consumer reads.
- **Consumers** (`armor_class`, `saves`, `attacks`) read `all_modifiers`. Saves
  apply `save:*` with a floor of 2; THAC0 applies `thac0` mods.
- **Conditions are inert-but-carried**: a modifier with a condition a consumer
  can't evaluate is *kept* in the data but *excluded* from the headline number,
  never inflating it. Known conditions are evaluated; unknown ones surface as
  breakdown lines (see next section). Active effects (spells, conditions,
  custom buffs; see "Active effects & spell dice") join `active_modifiers`
  through `magic.effect_modifiers`, and `effective_abilities` skips any
  conditioned `ability:*` modifier. `unarmored` AC bonuses drop when armour is
  worn, and `unarmored_or_light` ones (breggle fur, DPB p33) when armour heavier
  than Light is worn; `ranged`/`melee` attack/damage mods filter per weapon.

### `GrantedModifier` + `Scaling` (data-driven feature bonuses)

`GrantedModifier` (modifier.py) declares a modifier a class/race feature grants:
same `target`/`op`/`condition` grammar, plus exactly one of `value` (flat) or
`scale` (a `Scaling` with `by: level | ability:X` and a banded
`table: dict[int, int]`). `ClassFeature` and `RaceFeature` each carry
`granted_modifiers: list[GrantedModifier]`. `features.py` resolves them
(`_band_lookup` = greatest key ≤ input, 0 below the lowest band). **No engine code references any class or race id** — all of it is
data. Examples encoded: barbarian Agile Fighting (`ac add unarmored`, level-
scaled), halfling Missile Attack Bonus (`attack +1 ranged`), dwarf/halfling/
duergar/gnome CON-scaled save resilience, Kineticist level-AC (a level-scaled
`ac set` granted modifier — the old `ClassLevelData.armor_class` column was
retired onto this path).

**Race features see the character's Level.** `features.character_level(spec)` is
the highest class level (None with no class, or for a monster), and
`race_level(spec)` is that or 1 for a classless draft. A race feature or race
option is reached once `RaceFeature.gained_at_level` (default 1) is reached
(`race_feature_reached`), so a kindred trait can arrive later (the breggle's
gaze from Level 4, DPB p33), and level scaling works on race grants. The sheet's
race feature list shows a later trait only once it is reached. No OSE race
feature scales or waits, so OSE is unchanged. The other kindred fields (size,
creature type, barred languages, immortality) are under "Identity", and the
weapon bars under "Attacks & ammunition".

**`mechanical.requires_rule` — per-feature rule gating:** a feature (or chosen
option) whose `mechanical` dict carries `requires_rule: <flag>` applies only
while that rule is in play for the character: `features.feature_applies` asks
`sources.rule_applies(spec, flag)`, which needs the `RuleSet` flag on and, for a
race-and-class-only rule (`RACE_AND_CLASS_RULES`: lifting restrictions, human
racial abilities, multiclassing), `separate_race(spec)`. `iter_reached` filters
on it, so modifiers, innate uses, retainer loyalty (`retainers._features_with`)
and the sheet's feature lists (`_feature_visible` in view.py) all agree. Used
for halfling's "Initiative Bonus (Optional Rule)" (`individual_initiative`),
the four human racial abilities (`human_racial_abilities`, PB p38: ability
modifiers, Blessed, Decisiveness, Leadership) and the fighter's Combat Dominance
(`fighter_combat_dominance`, PB p54, from 2nd level). The wizard's class book
(`book.class_entry(cls, ruleset)`) hides a gated class feature whose rule is off.

**`ClassFeature.rule_text` — rule-gated copy:** for an optional rule that only
changes what an ability *says*, a class feature maps `RuleSet` flag -> markdown
(validated to name a bool flag). `ClassFeature.text_under(applies)` appends each
entry whose rule is on; the sheet uses `features.feature_text(feat, spec)`
(`rule_applies`), and the wizard's class book `book.class_entry(cls, ruleset)`
uses the draft's ruleset. Used by Increasing back-stab damage
(`increasing_backstab_damage`, PB p44/p66/p84, DG p120) on the thief, half-orc,
cultist and changeling Back-stab and the assassin's Assassination.

**`engine/initiative.py` — display-only breakdown:** `initiative_detail(spec,
data)` assembles `InitiativeDetail{base, total, lines, has_conditional}` from
the DEX initiative modifier (`ability_mods.initiative_modifier`) plus any
`initiative`-target grants in `all_modifiers`. It is only rendered when
`RuleSet.individual_initiative` is set; none of the core derivations (AC, saves,
attacks) import it. The `CharacterSheet` carries `initiative_modifier`,
`initiative_lines`, and `initiative_has_conditional` for the Combat box INIT
field and its breakdown modal.

**Generic `mechanical` keys beyond `granted_modifiers`:** `features.py` also
exposes collectors that read arbitrary `mechanical` dict keys off reached
features via `iter_reached`, the canonical "which features apply" generator:
class features gated by `gained_at_level`, chosen options, and race features
and chosen race options (none for race-as-class), each subject to its
`requires_rule`. `feature_weapons` reads
`mechanical["weapon"]` descriptors to produce synthetic always-on
`AttackProfile`s (the gargantua's thrown rock, Mutoid claws, Mycelian fists —
declared as `name`/`damage`/`melee`/`ranged`/etc. in the feature YAML; a
`damage_per_level_die` key resolves to `"{level}{die}"` at render time; a
`damage_by_level` band table, `{1: 1d4, 3: 1d4+1, …}`, resolves by the
character's Level, as the breggle's horns do, DPB p33; the loader's
`_validate_race_weapons` requires it to start at 1 and hold `NdS(+N)` dice);
`open_doors_category_bonus` sums `mechanical["str_category_bonus"]` for the STR
ability table bump (gargantua Open Doors). Both follow the same race-as-class
guard, so a character who is race *and* class never double-counts.

**Feature choices (`FeatureChoice` / `ChoiceOption`):** A Race or CharClass can
declare `feature_choices: list[FeatureChoice]`, each being a "pick N (or roll)"
group. Selections live on `CharacterSpec.feature_choices: dict[str, list[str]]`
(group id → chosen option ids). Chosen `ChoiceOption`s are feature-shaped
(`mechanical`, `granted_modifiers`, `daily_uses`, `spell_id`), so they flow
through `iter_reached` / `feature_modifiers` / `feature_weapons` with no
per-option engine code. Engine: `aose/engine/feature_choices.py`
`roll_choice`/`validate_choice`/`effective_pick`. Selected features render on the sheet alongside
normal class/race features.

`ChoiceOption.roll_weight` defaults to 1. Unequal-weight tables sample without
replacement using these weights, equivalent to rerolling duplicate percentile
results. The Demonic Grimoire heritage tables use weights 1 and 2; each totals
100. Uniform existing tables retain their original sampling behavior.

*Level-banded pick count:* `FeatureChoice.pick_by_level: dict[int, int]` gives
the number of picks at each level band (e.g. `{1:1, 5:2, 10:3}`). `effective_pick(group,
level)` returns the right count; at creation (wizard) level is always 1, and
the wizard's `_active_choice_groups` drops a group with 0 picks at Level 1
(Dolmenwood's combat talents start at Level 2), so it never blocks Class Setup.
Groups with `pick_by_level` feed the **unspent-capacity** mechanism below.

*Rule gating:* `FeatureChoice.requires_rule: str` hides a group unless
`spec.ruleset.<field>` is True. `ChoiceOption.excluded_when_rule: str` hides a
single option (Weapon specialist hides when `weapon_proficiency` is on).
All gating flows through the single chokepoint `_active_choice_groups` (wizard)
and the equivalent filter in `_level_choice_extras` (sheet).

*Parameterised options:* `ChoiceOption.param: OptionParam` declares a player-chosen
free value. `kind="text"` stores the value in `CharacterSpec.choice_params: dict[str,str]`
keyed by option id; `feature_modifiers` substitutes it into any `{param}` in a
modifier's `condition` (Slayer: `"vs {param}"` → `"vs dragons"`). The wizard
keeps it in the draft's `choice_params`, and finalize (`_draft_to_spec`, via
`_draft_choice_params`) carries the texts of the options still picked into the
spec.
`kind="weapon"` writes the value directly into `spec.weapon_specialisations`
(Weapon specialist).

*Repeatable options:* `ChoiceOption.repeatable` lets one option be picked again
(the Dolmenwood fighter's Slayer and Weapon specialist, DPB p64, "chosen
multiple times"). `validate_choice` allows a repeated id only for a repeatable
option, and `roll_choice` leaves a repeatable option on the table (an
equal-weight table with none keeps `rng.sample`, so seeded OSE rolls hold). The
first pick keeps its param under the plain option id; pick n ≥ 2 uses
`"{id}#{n}"` (`features.param_key`, read by `option_param`), and
`feature_modifiers` counts occurrences so each pick reads its own param.
`/talent/add` refuses a repeat of a non-repeatable option, a text param already
taken (case-insensitively) and a weapon already specialised. The sheet's
`talent_options` keeps a repeatable option listed. The wizard still takes each
option once at creation (no Dolmenwood class picks at Level 1), and campaign
content checks treat picks as a set.

*Shared choice tables:* a `ChoiceTable` (`aose/models/choice.py`: `id`, `name`,
`page`, `option_uses`, `options`) is one file under `data/<game>/choice_tables/`
(`GameData.choice_tables`; import type `choice-table`). A group names one with
`FeatureChoice.options_from` instead of inline `options`; the loader
(`_fill_choice_tables`, before every validator that reads options) fills the
group with the table's options, each without `daily_uses` taking the table's
`option_uses`. Dolmenwood's glamours feed the elf and grimalkin
`kindred_glamour` groups and the enchanter's and kindred-classes' `glamours`;
the three rune tables feed the enchanter's and the elf kindred-class's rune
groups. Groups drawing on one table draw without repeats across the character
(kindred and classes): `feature_choices.taken_options(group, owners,
selections)` is what the other groups took, and `roll_choice`,
`validate_choice`, the wizard's roll and hand pick and `/talent/add` all keep
it off (a `repeatable` option is exempt: a rune taken again doubles its uses
each time, DPB p92). An exhausted table refuses to roll ("No … left to roll"). The loader
refuses a table option or tier id equal to a race or class feature id, since
innate counters key by id (the Moon Sight glamour is `moon_sight_glamour`).

*Rolled or picked (A67):* glamours, runes, knacks and Symbiotic Flesh follow
the OSE tiefling convention: a group with `roll_dice` shows a Roll button, and
after the roll the player may change the pick by hand. There is no roll-only
mode; Strict Mode locks a rolled group (the wizard's roll, and `/talent/add`
answers 400 for a group with `roll_dice` under Strict, so the player rolls with
`POST /character/{id}/talent/roll`).

*Option tiers:* `ChoiceOption.tiers: list[OptionTier]` (`id`, `name`, `text`,
`gained_at_level`, `mechanical`, `granted_modifiers`, `daily_uses`,
`spell_id`). `features.reached_tiers(option, level, spec)` gives the tiers
reached; `iter_reached` yields them right after their option, at the class's
Level (class options) or the character's (kindred options), and the sheet lists
one feature row per reached tier. A mossling knack grants a talent at Levels 1,
3, 5 and 7 (DPB p112), some once a day.

*Kindred level-up picks:* a kindred group with `pick_by_level` earns
level-up capacity at the character's Level, as a class group does
(`level_choices.choice_owners(spec, data)`: the classes, then the kindred,
unless race-as-class or a monster; `choice_group(spec, data, group_id)` finds a
group among them). Symbiotic Flesh (`cosmetic`, d20, one trait a Level, p49) is
such a group; duplicates re-roll.

*Grant rolls:* `CharClass.grant_rolls: list[GrantRoll]` (`id`, `name`, `page`,
`dice`, `from_level` ≥ 2, `level_bonus` banded by the new Level, and `results`,
each a `max` band with `text` and an optional `group`). One roll is due for
each Level from `from_level` up to the class's Level; its total (dice + Level
bonus + the referee's −2..+2 modifier) is stored in
`CharacterSpec.grant_rolls[roll_id][level]`, "nothing" results included
(`aose/engine/grant_rolls.py`: `pending`, `roll_grant`, `results`,
`granted_picks`). Each result naming a group adds one pick to it
(`talent_capacities` counts a group named by a grant roll even with `pick: 0`).
Rolls above the current Level (energy drain) stay stored but stop counting,
and count again, with no new roll, once the Level is regained. Energy drain
keeps every glamour and rune picked at a lost Level (A81: no trim, as combat
talents; the DPB has no level-loss rule); only spells are trimmed. The
loader checks each roll (`_validate_grant_rolls`: a known group with
`pick_by_level` or `pick: 0`, ascending `max`, only the last row open). The
enchanter's and elf kindred-class's Rune Granted (2d6, DPB p92) is the one user.
`POST /character/{id}/grant-roll` (`roll_id`, `modifier`) rolls the next one;
the sheet's `grant_roll_results` lists every result. Retainers don't roll.

**Wizard feature-choices flow:** `class_setup` step shows a picker (roll-first
for groups with `roll_dice`; manual checkbox grid for groups without, like Combat
Talents). `POST /{id}/feature-choices/roll?group_id=X` rolls one table; Strict Mode
locks after the first roll; non-strict allows re-roll and manual override via
`POST /{id}/feature-choices` which calls `_apply_feature_overrides` (reads
`param_<option_id>` fields for parameterised options). Strict Mode only locks
*rolls*: pick-only groups (no `roll_dice`, e.g. Combat Talents) are a deliberate
selection and stay editable in every mode — `_apply_feature_overrides` skips only
rolled groups under Strict, and the picker always renders their checkbox grid
(submitted via the consolidated `POST /{id}/hp` `section=features`). Cascading clear in
`_apply_rule_changes` removes `feature_choices["combat_talents"]`,
`choice_params`, and any talent-granted `weapon_specialisations` when
`combat_talents` is toggled off.

**Unspent-capacity mechanism (`aose/engine/level_choices.py`):** A subsystem-agnostic
`Capacity(kind, group_id, label, earned, spent)` model tracks how many selections
a character has earned vs. spent for any pick-granting subsystem. Four providers:
`proficiency_capacity(spec, data)` (weapon-proficiency slots from THAC0 progression),
`grant_roll_capacities(spec, data)` (kind `grant_roll`: one entry per class grant
roll, `group_id` the roll id), `talent_capacities(spec, data)` (one entry per
level-banded group whose rule is active, a kindred's included, plus picks a grant
roll added) and `skill_capacities(spec, data)` (kind `skills`: one entry per class whose
skills block and expertise are in force, `group_id` the class id; see "Skills (d6)").
`all_capacities` aggregates all four and returns only those with `remaining > 0`.
The sheet exposes these as `level_choices`, with matching pickers rendered by
`pages/sheet/LevelupChoices.svelte` (proficiency: `POST /character/{id}/proficiency/add`;
talent: `POST /character/{id}/talent/add`, or `/talent/roll` for a group in
`talent_rolls`; grant roll: `POST /character/{id}/grant-roll` with a "Referee
modifier" select, its results listed beneath while the Level has choices
pending; skills: `POST /character/{id}/skills/spend`). The level-up modal shows a reminder
note when any capacity is outstanding. `CharacterSheet.proficiency_weapon_options`
and `talent_options` carry the selectable choices for the pickers.
Every grant roll made stays on the sheet as `grant_roll_results` ("Level N:
total · result", "no rune" included); Particulars lists them under a banderole
named for the roll (`ParticularsSheet.svelte`), whether or not a choice is pending,
and the print and share sheets list them too.

**Weapon proficiency is three rules (PB p25):** `weapon_proficiency` (pick weapon
types, slots by combat aptitude) plus two children that mean nothing while it is
off — `non_proficient_attacks` (the −2/−3/−5 to-hit penalty) and
`weapon_specialisation` (martial classes spend a 2nd slot for +1/+1, in one
weapon only: `MAX_SPECIALISATIONS`, enforced by the wizard, the sheet's
`/proficiency/add`, the level-up picker and campaign admission). Read them
through `proficiency.penalty_in_force` / `specialisation_in_force` /
`specialisation_allowed(classes, ruleset)`, never the raw child flag. A ruleset
dict with `weapon_proficiency` on that names neither child predates the split, so
`RuleSet`'s before-validator turns both on (every load path: local files, hosted
rows, drafts, presets, policies). `ProficiencyView.penalty` is `None` and attack
profiles stay `proficient` while the penalty is off; the level-up picker offers
"specialise" only via `CharacterSheet.proficiency_can_specialise` (also cut to
the GM's canonical policy). The campaign projection's `RULE_FIELDS` must list
every `RuleSet` field (a test guards it), or campaign views silently revert that
rule to its default. Campaigns refuse new specialisations without the rule
and grandfather `weapon_specialisation` for a character that already has one.

**Weapon specialisation gate:** `attacks.py:_profile_for` checks `specialisation_in_force(ruleset) OR ruleset.combat_talents OR level_choices.talent_specialisation_in_force(spec, data)` for `is_specialised`. The last is true when a class has a `pick_by_level` group in force with a weapon-param option and no rule gate (the Dolmenwood fighter's talents are core class content). Under proficiency the weapon must also appear in `weapon_proficiencies`; under combat talents (Weapon specialist) it need not — the two subsystems are mutually exclusive via the `excluded_when_rule` gate (Weapon specialist hides whenever `weapon_proficiency` is on, as its source text says).

**Race vs race-as-class are distinct stat blocks that share only a name.** A
race-as-class character is defined wholly by its `race_locked` `CharClass`; the
linked `Race` contributes *nothing* (no features, no feature-grants, no ability
modifiers — see `is_race_as_class` in features.py / `_race_features` in view.py).
The `Race` is read only under the `race_and_class` method. Consequently a grant a demihuman has in
*both* methods (Light Sensitivity, Defensive Bonus, Missile Bonus, …) is authored
on **both** the race file (`race_and_class` method) *and* the race-locked class file
(race-as-class) — duplication is intentional, and the class's own `features:`
list is the source of truth for which grants a race-as-class receives. A feature
the class omits (e.g. Resilience / Magic Resistance, which are race-only Advanced
abilities) therefore does **not** apply to the race-as-class.

### Switchable feature states (`aose/engine/states.py`)

A `ClassFeature` / `RaceFeature` / `ChoiceOption` may carry `state: FeatureState`
(`id`, `name`, optional `bonus_hp: {level band: dice}`, `clears_on_rest`). The
sheet offers one on/off toggle per state id among the character's reached
features (`offered_states`, via `iter_reached`; several features may share an
id — every Light Sensitivity drives one `bright_light` toggle). There are no
timers: the player switches it off. Storage: `CharacterSpec.active_states`
(ids) and `state_hp` (id → temporary hp left); both are in the campaign
projection allowlist.

- **Modifiers** — `feature_modifiers` emits a stated feature's grants as
  authored while its state is on (they fold into AC / attacks / saves; a grant's
  own `condition`, e.g. `melee`, still applies) and with `condition=<state id>`
  while off (the usual situational breakdown line, e.g. "while drunk").
- **Bonus hp** — switching on rolls the band's dice (dice-tray labelled) into
  `state_hp`. `hp.current_hp` adds them above max (alive, not weakened);
  `death.take_damage` — the single damage chokepoint, so campaign HP awards
  too — spends them first (`states.absorb_damage`); switching off drops what is
  left (damage already soaked stays soaked).
- **Rest** — `_rest_spells` ends `clears_on_rest` states for the PC and
  retainers. Route: `POST /character/{id}[/retainer/{rid}]/state`
  (`state_id`, `value`); UI: `pages/sheet/StateToggles.svelte` (dim/lit gem
  `.mini`) under the HP box on the record and retainer sheets.

Data using it: Dwarf Brewmaster Drunken Fighting (`drunk`: −1 attack, −1 all
saves, +1/+2/+3 melee damage, 1d4/2d4/3d4 bonus hp, clears on rest), knight
Mounted Combat (`mounted`: +1 attack), Light Sensitivity on drow / duergar /
svirfneblin / mycelian races and classes (`bright_light`: −2 attack, −1 AC).

### Active effects & spell dice (`aose/engine/effects.py`)

Spec: `docs/superpowers/specs/2026-12-13-spell-dice-and-effects-design.md`.

- **Spell dice.** `Spell.rolls: list[SpellRoll]` (`aose/models/effect.py`:
  `label`, `kind` damage|healing|count|duration, `dice` NdX[+K], `per_levels`,
  `count_by_level`, `max_dice`, `bonus_per_level`, `unit` for durations,
  `note`, `reversed` for the reversed form's roll), authored from the spell
  text. `roll_expr(roll, level)` resolves them ("1d6 per level" at 5 → `5d6`).
  A spell's `duration` text is parsed, not authored (`parse_duration`: first
  timed clause, "1d6 turns +1 per level", "1 Round per 2 Levels",
  "Concentration (up to 6 rounds)"; instant/permanent/special → None). The
  sheet's `SpellRow` carries `caster_level`, `dice` (`SpellDiceView`, key
  `<modal_id>:<index>`, `:d` for a dice duration), `duration_text` and
  `effects` (choices), all omitted when empty. Caster level: the class
  entry's level; scrolls and innate spells use the character's Level. The
  roll route's kind `spell` finds the key on the rebuilt sheet and rolls
  `checks.spell_roll` (any die size; the queued situational modifier is not
  spent). The UI offers them on the PC's sheet only (the retainer roll route
  accepts `spell` too, since its kinds follow `sheet.rolls.KINDS`).
- **Active effects.** `Spell.effects: list[SpellEffect]` (`name` for a
  separately applicable effect such as Emotion's Hate/Rage, `reversed`,
  `modifiers` as `GrantedModifier`s resolved at apply time, `bonus_hp` as a
  `SpellRoll`, `note`), `data/<game>/conditions.yaml` → `GameData.conditions`
  (`Condition`: modifiers, optional default `duration`, `source`/`page`), and
  custom effects (one `add` on a `CUSTOM_TARGETS` target). Applying any of them
  appends `ActiveEffect{id, name, source "spell:<id>"|"condition:<id>"|"custom",
  modifiers, rounds_left (None = until removed), note, bonus_hp_left}` to
  `CharacterSpec.active_effects` (omitted when empty; in the campaign
  projection allowlist). The same spell or condition replaces itself.
  `magic.effect_modifiers` folds the modifiers into `active_modifiers`, so AC,
  THAC0, attacks, saves, skills and ability scores all move, sourced to the
  effect's name; an effect modifier's own `condition` is situational as
  usual. `ac set_max N` is a flat AC the character has at least, after DEX
  and shields (the Shield spells). Temporary hp: `hp.current_hp` adds
  `bonus_hp_left`, and `states.absorb_damage` spends them after the state pools.
- **Time.** Kept in rounds (`ROUNDS`: round 1, minute 6, turn 60, hour 360,
  day 8640; PB p228, DPB p150). `advance(spec, rounds)` runs every timed effect
  down and returns the names that ended: the hook the turn clock calls (`TurnClockService.advance` runs it on every campaign character). `_rest_spells`
  advances 8 hours (a full day's rest 24) for the PC and living retainers.
- **Routes** (`aose/web/effect_routes.py`, PC and `/retainer/{rid}`):
  `…/effects/add` (spell | condition | custom), `…/effects/remove`,
  `…/effects/advance` (`amount` + `unit`; the ended names come back as the
  notice). **UI:** `EffectsStrip.svelte` (lit chips with time left under the HP
  box; hidden for monster retainers), `EffectModals.svelte` (per-effect modal
  with Remove; the Effects modal: pass time, conditions, custom), and the spell
  modal's dice buttons and Apply buttons. `CharacterSheet.effects`
  (`EffectsBlock`: active, catalog, targets; the goldens keep catalog and
  targets under `__catalogues__`).
- No engine code names a spell or condition id. The safe view keeps rolls and
  modifiers and replaces long notes and descriptions with book pointers.

### Conditional / situational breakdowns

When a conditioned modifier can't fold into a headline, it surfaces as a
breakdown line. Three parallel implementations, all the same shape (registry of
condition → display note, with underscore fallback):

- **AC** — `armor_class.py`: shared `_compute_ac` helper feeds both
  `armor_class()` and `armor_class_detail() -> ACBreakdown` (`ACModLine`s).
  Headline excludes anything not `unarmored` or `unarmored_or_light`
  (`_HEADLINE_AC_CONDITIONS`; the latter shows as an applied line). `_AC_CONDITION_NOTES`
  (`bright_light`, `large_attacker`). Sheet: `ac_lines` + `ac_has_conditional`,
  `★` opens `modal-ac`. Data: Light Sensitivity (`ac -1`, gated by the
  `bright_light` state — situational while off), Defensive Bonus (`ac +2 large_attacker`, gnome/
  svirfneblin/halfling).
- **Attack** — `attacks.py`: `attack_modifiers_detail() -> AttackBreakdown`
  (`AttackModLine`s; unconditional global mods first, then situational;
  `ranged`/`melee` excluded as those are per-weapon). `_ATTACK_CONDITION_NOTES`
  (`bright_light`, `mounted`, `drunk`). Sheet: `attack_lines` + `attack_has_conditional`,
  `★` opens the retitled `modal-matrix` ("Attack"), to-hit matrix gated to
  descending AC. `ac_system` `descending_matrix` extends the row to AC 9..-3 via
  `attack_matrix_row(thac0)` (aose/engine/attack_bonus.py; PB p245, roll clamped
  2..20), sent as `CharacterSheet.attack_matrix`. Each `AttackProfile.matrix`
  holds that weapon's natural roll per AC from `weapon_matrix_row(thac0,
  to_hit_thac0)`: the modifier comes off the row's entry after the lookup
  (PB p239), so +2 on the THAC0 19 row needs 18 against AC -3. Python is the one
  source: the live and retainer sheets read both through `attackCells(sheet,
  atk)` in `frontend/src/lib/sheaf.js` (only the matrix draws the per-AC grid; see
  "The Record's layout"), and the print/share/campaign render (`sheet_print.html`,
  `campaigns/_sheet_gameplay.html`) prints the row and per-attack cells.
  Companion cards keep the book's monster-style "THAC0 n [+AB]". Data: Light Sensitivity (`attack -2`, `bright_light` state, on **both** the
  race file and the race-locked class file — race and race-as-class are separate
  self-contained stat blocks; see the `GrantedModifier` section), Knight Mounted
  Combat
  (`attack +1`, `mounted` state), Drunken Fighting (`drunk` state). Per-weapon conditional bonuses (Sword +1, Giant Slayer)
  are separate: `Weapon.conditional_bonus` → `ConditionalAttack`, own row.
- **Saves** — `saves.py`: `saving_throws_detail() -> dict[str, SaveBreakdown]`
  (each carries `base` from class progression, `modified` headline = unconditional
  mods only floored at 2, and `lines: list[SaveModLine]`). `saving_throws()`
  delegates to it. The sheet's rows, their names and their letters come from
  `data.game.saves`, and the WIS save modifiers from `data.game.magic_resistance`
  (see Games). Condition notes: `magical` → "magical effects only", `poison`
  → "poison only (not death magic)", `drunk` → "while drunk", `paralysis` → "paralysis only (not
  petrification)". Sheet `SheetSave` carries `base`/`modified`/`lines`; rows are
  clickable per-save modals.

### Situational "vs X" save bonuses (`save:vs:*`)

A distinct target family `save:vs:<thing>` (e.g. `save:vs:fire`). Collected via
the same `all_modifiers` pipeline but handled separately:
`situational_save_bonuses() -> list[SituationalSaveBonus]` (groups by
source+value, collects `things`; display registry `_VS_DISPLAY` with underscore
fallback). **Never** folded into a headline or a per-category modal — shown only
as smaller-font footnotes under the saving throws (`SheetSituationalSave`,
`.save-note`), also on the print sheet. Data: druid Energy Resistance
(`fire`/`lightning` +2), svirfneblin Illusion Resistance (`illusion` +2),
kineticist Mental Defence (`mental_powers` +2), knight Strength of Will
(`charm`/`hold` +4, `illusion` +2, at level 3).

---

## Abilities, magic items & charges

- **Magic items are data-driven.** `MagicItem` is an `Item` union variant
  (`item_type: magic`, `equippable`, `modifiers`, `max_charges`/`charge_dice`);
  `ItemBase` carries `description` + a cross-cutting `magic` flag. Per-instance
  state on `CharacterSpec.magic_items` (mirrors `ContainerInstance`); modifiers
  apply only when `equipped`.
- **`aose/engine/magic.py`** is the cycle-free core (imports only models + loader
  + dice): `apply_modifiers`, `active_modifiers`, `effective_abilities`,
  `carry_capacity_bonus`, `needs_instance`, plus instance/charge helpers
  (`new_magic_instance`, `add_free_magic_item`, `equip_magic`/`unequip_magic`,
  `use_charge`/`reset_charges`, `remove_magic`, `set_magic_note`).
- **Effective abilities** flow everywhere: AC over effective DEX, attacks use
  effective abilities, HP recomputes from effective CON. A `*` marks modified
  abilities on the sheet.
- **`RolledModifier`** (modifier.py) + `MagicItem.rolled_modifiers`: dice rolled
  at acquisition time and baked into `extra_modifiers` — e.g. Bracers of Armour
  (AC `8 − 1d4`).
- **Native magic weapons/armour** stay `Weapon`/`Armor` with a `magic_bonus`
  field (Armor also `weight_multiplier` for half-weight enchanted armour). A
  synthetic always-first **Unarmed** profile (1d2, STR) leads the attack list.
- Acquisition is **Add-only** (GM grant, no Buy/gold). Escape hatch: free-text
  `note` + homebrew `extra_modifiers`. No magic-item drag-and-drop.
- Seed: `data/<game>/equipment/magic_items.yaml` (auto-loaded by the equipment glob —
  there is no `ITEM_FILES` list). `demonic_grimoire_magic_items.yaml` adds 48
  source-gated entries alongside 27 Demonic Grimoire enchantments. Supported
  modifiers/counters are automated; timed effects, triggers, curse consequences
  and item spell execution remain descriptive. The per-item coverage and missing
  rules are tracked in [the automation audit](superpowers/specs/2026-10-20-demonic-grimoire-magic-items-automation.md).
  Nonwearable charged items expose use controls while carried; wearable powers
  expose them while equipped. Manual `Reset uses (GM)` restores the stored
  ceiling; it does not imply daily rest recovery or finite-item recharging.
- **Unidentified magic** (`aose/engine/identify.py`). `ItemInstance` and
  `MagicItemInstance` carry `identified` (default True) + `appearance`. The spec
  always keeps the truth and every derivation uses it, so bonuses apply while
  unidentified. Presentation is disguised at one chokepoint:
  `build_sheet(spec, data, reveal=False)` calls `disguise()`, which swaps each
  unidentified instance onto a synthetic per-instance overlay entry
  (`unid:<instance_id>` item or enchantment) with the same modifiers/bonuses, a
  disguised name ("Unidentified ring", "Unidentified Sword", or
  "<appearance> (unidentified)"), a generic description and no charges. Only the
  referee's campaign view passes `reveal=True`. Charge use/reset is refused while
  unidentified; unidentified stacks never merge with identified ones
  (`storage._merge_target` keys on both fields); JSON export goes through
  `export_spec` (enchanted → plain base, other magic → a possession line).
  `identify()` clears the appearance and folds an identified stackable into a
  matching known stack at the same location (equippables never merge).

### Enchantment composition

Magic weapons/armour/ammo are **composed**, not hand-authored. An `Enchantment`
registry (`data/<game>/enchantments.yaml` → `GameData.enchantments`) is independent of
any base; a per-character `EnchantedInstance` pairs `base_id` + `enchantment_id`.
`aose/engine/enchant.py` resolves the pair to a synthetic `Weapon`/`Armor` on the
fly. Tag-based matching (`groups`, `Armor.ac_bonus`, kind wildcards
`any_weapon`/`any_armour`/`any_shield`/`any_ammunition`) means a new base is
adopted by every compatible enchantment with no YAML changes. Shield `ac_bonus`
is a data field, not a constant.

Ammunition participates in the same Enchant picker and grant path (one unit per
grant), resolves to a synthetic `Ammunition` for its special-rule detail card,
and appears only in ammunition inventory rows, including inside containers and
on print sheets. Loading and additive launcher/ammo bonuses remain in `ammo.py`.

Equipping an enchanted item enforces the **same class weapon/armour allowances**
as mundane gear: the `equip-enchanted` route resolves the synthetic
`Weapon`/`Armor` and checks its `base_weapon_id`/`base_armor_id` against the
class's allowed sets. Weapons/shields go through `equip()` (slot-resident);
body armour is flag-resident (`EnchantedInstance.equipped`) so the route applies
the `allowed_armor_ids` gate itself before flipping the flag.

The **UI** equip-eligibility decision has a single source of truth so the two
rendering paths can't diverge: `shop.class_allows(item, allowed_weapons,
allowed_armor, allow_shields)` is consumed by both `_build_row` (mundane
`InventoryRow.class_allowed`) and `enchanted_items_view`
(`MagicItemView.class_allowed`). The enchanted/magic modal hides the Equip
button (→ "Not usable") whenever `class_allowed` is false, mirroring the mundane
row and preventing a server error on submit. `equip()` remains the server-side
backstop. (Retainer gear is DM-controlled, so its enchanted view keeps the
`"all"` default — unrestricted, matching `OwnerCaps.class_filter_equip=False`.)

### Item front door (`aose/engine/items.py`)

Every read of an owned item's stats goes through `items.py`: `catalog_item`
(raw catalog lookup), `effective_item(instance, data, ruleset)` (the resolved
item), `stack_key`, `item_weight_cn`, `unit_price_cp` / `instance_price_cp`.
Layers compose in a fixed order: **material -> condition -> enchantment**, with
the condition suffix (Bent/Broken) last in the name. Item-level switches read
here too: `no_variants` (an energy weapon or firearm) takes no material or enchantment
(`item_match.admits` refuses it); `built_in_bonus` is a flat attack/damage
bonus that is not a `magic_bonus` (so it never stacks as magic); `rule_text`
holds copy shown on the item card only while a `RuleSet` bool is on
(`text_under(ruleset)` — set to stun); `availability` names a choose-one
`RuleSet` field (`items.availability(item, ruleset)`): `exceptional` prices
×10 in `unit_price_cp`, `artefacts` refuses buying (`acquire.validate`,
`ShopItem.buyable`). No other module reads
`data.items` for an owned instance's stats; `tests/test_item_front_door_guard.py`
fails if one does. Encumbrance and storage load use `item_weight_cn`.

### Materials (`aose/engine/materials.py`, `data/<game>/materials.yaml`)

CC5 Special Materials are data on `ItemInstance.material_id` (`None` = steel).
`aose/models/material.py` defines the registry entries (fit rules, weight and
price multipliers, stat changes). Availability follows the ruleset: silver is
core (always on dagger/arrow; widened under Enhanced materials);
bone/bronze/stone appear under **Weaker materials**, with a **Dominant material**
choice (compact select on the rules form) that sets the local standard;
adamantine/mithral appear under **Enhanced materials**. Quick-equipment kits use
the hiring ruleset's dominant material.

The CC5 book gates its rules in the engine, not the form: a material is
`enabled` only when its rule is on *and* its source is in play;
`dominant(ruleset, data)` is steel unless the chosen dominant material is
enabled; and an `extended_by` widening (silver under Enhanced) carries the
`source` of the book that defines its rule, so it applies only when that rule
and that book are both on (loader-checked against the materials gated by the
rule). Ticking Weaker/Enhanced with CC5 off therefore changes no price, default
or option. An ammunition effect's `damage_adjust` adds to the launcher's
damage while that ammunition is loaded (`Ammunition.damage_adjust`, through
`attacks._ammo_args`); `halve_damage` is a weapon condition and is
loader-rejected on ammunition. OSE's ammunition effects set neither.

Which items a material (or an enchantment) fits is one matcher,
`aose/engine/item_match.py`: `nature(item)` (weapon/armor/shield/ammunition),
`matches(item, token)` (kind wildcard, item id or group) and
`admits(item, applies_to)` (an include, no exclude; exclude wins).
`materials.fits`, `enchant.is_compatible` and the loader's unit-price check all
use it; it imports only models.

Prices are computed in copper, rounded up. Weaker materials: catalog price x
`table[dominant][material]`. Enhanced: the *local plain price* x multiplier (the
`table[dominant][steel]` factor applies only when the item is material-capable,
i.e. some weaker material fits it). Ammo uses per-unit `unit_prices`, not
table-scaled. Sells and refunds are copper-exact (`_payment_plan` makes change
in gp/sp/cp), which shifted sell values for all items.

Condition: weapons carry a bend/break track (`breakage_track`, `next_condition`,
`damage_weapon`, `repair_weapon`); the owner has Bend/Break/Destroy and Repair
(1/3 / 1/2 of intact price) buttons. A destroyed weapon stays in inventory,
cannot be equipped, gives no attack profile, and is worth 0. How a weapon
breaks comes from one place, `items.breakage_for(inst, data) -> Breakage | None`:
its weaker material's breakage, else the catalog weapon's own `breakage`
(track, `destroyable`, fixed `repair_gp` or unpriced `repair_by` specialist,
`broken_effect`, `tip`), else none. An energy gun breaks (not destroyable,
20 gp repair); a firearm the same but repaired free "by a gunsmith"
(`InventoryRow.repair_by`, button "Repair (gunsmith)"). Broken, both
`cannot_fire`: the missile row reads "broken — cannot fire" and the club row
still works. Materials only supply a track; the UI is the same either way. The
item card shows a catalog breakage's `tip` as its Breakage line.

Campaigns gate materials additions-only (grandfathered), keyed on
`(catalog_id, material_id)` (`aose/campaigns/content.py::_material`). The
`silver_dagger` / `silver_arrow` catalog ids are retired (silver is a material
now), with no migration.

Dolmenwood's `materials.yaml` (DPB p119, hand-written: there is no materials
import type) has cold iron (×2 price; −1 damage with an attack-line note of +1
against fairies and demi-fey) and silver (×10, a note), both always on
(`rule: null`). It has no table and no `dominant_table` material, so the loader
builds a steel-only table. The two don't fit wooden weapons, launchers or the
thrown flasks, which are gear (a builder call; the book says "weapons"). They
do fit arrows, quarrels and sling stones (Ruling A64), priced per piece by
`unit_prices` from the book's singles (p118: 25cp an arrow, 5sp a quarrel) times
the multiplier; sling stones are free, so a metal one is too.

---

## Attacks & ammunition

- **Weapon qualities are the source of truth for weapon mechanics.** `Weapon.qualities: list[QualityRef]` — authored in YAML as bare ids (`melee`, `two_handed`) or one-key parametric dicts (`{missile: [s,m,l]}`, `{versatile: "die"}`). Computed properties (`melee`, `ranged`, `hands`, `versatile`, `range_*`, `two_handed_damage`, `deals_damage`) are derived from qualities; nothing is stored. The loader validates every quality ref against the `WeaponQuality` registry (`_validate_weapon_qualities`). No-damage weapons (`net`, `blowgun`) have `damage.default == ""`. Under the variable-damage rule, a `{versatile: "die"}` weapon emits a second `(Two-handed)` attack profile in `attacks.py`.
- **`aose/engine/attacks.py`** uses effective abilities, `magic_bonus`, global
  `attack`/`damage` mods, the conditional variant, and the synthetic Unarmed
  profile. A second synthetic profile category — **feature weapons** — is emitted
  by `_feature_weapon_profile` for each descriptor in `feature_weapons(spec,
  data)`: always proficient, no manage link, no catalog entry; ranged ⇒ DEX to
  hit + flat damage, melee ⇒ STR to hit and damage. The gargantua's thrown rock
  is the first example (range 50/100/150 ft, 1d6, ranged/blunt). A descriptor's
  `requires_items` (catalogue ids, checked by the loader) shows the row only while
  one is on the character's person (the woodgrue's musical instrument).
- **Melee-and-missile weapons** (the dagger, spear, hand axe): one row, the melee
  use (STR to hit and damage, melee modifiers), plus `AttackProfile.thrown`
  (`ThrownAttack`: DEX to hit, missile modifiers, no STR damage, the range bands;
  left out of dumps while None). A pure missile weapon keeps its range on the row.
- **Damage strings fold constants** (`detail.format_damage`): "1d4+1" plus 1 reads
  "1d4+2", a zero total reads as the bare die.
- **Situational notes are data**: `GrantedModifier.note` (and `Modifier.note`,
  omitted while None) words the line ("from behind, unaware target"); without one
  the line shows its `condition` with underscores as spaces. Conditional
  `ability:*` grants show as lines on the ability row and never change the score.
  A feature's `mechanical.wins_tied_initiative` adds a note to the initiative line
  (`CharacterSheet.initiative_notes`).
- **Ammo is *not* a weapon.** `Ammunition` item variant (`item_type:
  ammunition`, `groups`, `bundle_count`, `weight_cn`). OSE ammo is `weight_cn: 0`
  (the missile weapon's listed weight already includes it); Dolmenwood's has its
  own (arrows and quarrels 1 cn each, DPB p118), counted like any carried item. Buyable table in `data/<game>/equipment/ammunition.yaml`.
- Launchers carry `Weapon.accepts_ammo` (non-empty ⇔ needs ammo; bows `[arrow]`,
  crossbow `[crossbow_bolt]`, sling `[sling_stone]`, blowgun `[blowgun_dart]`;
  thrown weapons stay empty).
- Ammo is an `ItemInstance` in `spec.items` (`catalog_id` the ammo base id,
  `count` the units); a launcher's instance names its loaded stack in
  `loaded_ammo_id`. The attack row carries `loaded_ammo_name` and
  `loaded_ammo_count` (omitted when nothing is loaded or it never runs out).
- **Attack rolls spend ammo.** An on-sheet attack roll (`roll_routes.post_roll`,
  the PC's or a retainer's) calls `ammo.fire(world, row, data)` before rolling:
  one roll is one shot, taken from the loaded stack (the last unit drops the
  stack and unloads the weapon), and the roll's label says what is left
  ("Short Bow attack (11 arrows left)"). A row that can't fire (`unloaded`:
  nothing loaded, an energy blade with no cell, a broken gun) is refused with
  why (`OutOfAmmo` → 400). Melee rows (energy blades spend charges by the
  encounter), thrown uses and `unlimited` ammo spend nothing. The permissive
  way, where rolls neither need nor spend ammo, is the character's
  `CharacterSpec.ammo_untracked` (it covers its retainers), switched on a
  weapon's card (`POST /character/{id}/ammo/tracking`); Strict Mode always
  tracks. The sheet payload's `ammo_tracking` (`tracked`, `strict`) drives the
  card's switch and greys an empty row's Hit figure. The referee's encounter
  tracker rolls a PC's attack without spending.
- Magic ammo is enchantment composition (`arrows_plus_1/2`, `arrow_slaying`,
  etc.). `aose/engine/ammo.py` owns stacks/loading/bonus and spending a shot. Loaded ammo's
  `magic_bonus` adds **additively** with the weapon's own bonus (+1 arrow in +1
  bow = +2); an empty launcher is flagged `unloaded`.
- **Energy guns and firearms** (`clubbing` quality) add a second, melee **club row**
  (`_club_variant`: STR, the club die, none of the gun's bonuses or notes), usable
  loaded, unloaded or broken. `AttackProfile.unloaded_label` says why a row
  can't fire ("unloaded", "broken — cannot fire").
- **Data-declared row notes** — `weapon_notes(weapon, ruleset)` adds to a slot
  weapon's own row the `misfire` quality's range (param `[normal, damp]`, e.g.
  "Misfire 1–3 (damp 1–6)"; nothing rolls it) and each `Weapon.rule_notes`
  entry whose `RuleSet` bool is on (a firearm's armour penetration). They are
  also its `card_notes`, which the item pop-up skips (the card already says it).
- **Power cells** are ammunition with two generic switches:
  `Ammunition.separate_stacks` (each cell its own stack — never merged on buy,
  add, move or identify; moves/sells take the whole stack; `add_item` splits
  into bundle-sized cells) and `unlimited` (never consumed — the void cell).
  `storage.consume_item(spec, iid, count=1, *, data=None)` takes a quantity;
  the sheet's qty box for a whole-stack row defaults to 1 and drives only
  "Use N" (`AmmoRow`/`InventoryRow.whole_stack`, `unlimited`).
- **Weapon allowance** — `allowed_weapon_ids(classes, data, ruleset)` returns a
  `WeaponAllowance` asked one question, `allows(weapon)`; "any weapon" stays
  any (never expanded to ids), so new catalog weapons need no data change.
  Each class becomes a `ProfileAllowance` (its resolved list, combat category,
  `missile_weapons`, religious `doctrine`). A weapon with `min_combat_category`
  (energy weapons) is an exception to the list: the class needs that combat
  category (a monster stat block has none — normal humans can't), a gun
  ignores the list but is refused by `missile_weapons: false` (knight) and by
  a doctrine (clerics, cult clerics) unless the gun's own `doctrine_rule` is on
  (`energy_guns_for_clerics`, `firearms_for_clerics`; `WeaponAllowance.doctrine_rules`
  holds the bools that are on); an energy blade also needs its base weapon on the list. Class lists may name
  `melee weapons`, `missile weapons`, `one-handed melee weapons` (expanded
  over ordinary weapons only). `CharClass.weapons_barred` (catalogue ids,
  `ProfileAllowance.barred`) removes weapons from the class's list whatever it
  resolves to, "any" included: the OSE race-as-class classes' "cannot use
  longbows or two-handed swords" beside a prose list that reads as any. It is
  the class's own data (race-as-class is self-contained); a race's bar is the
  separate `KindredBar` (`features.kindred_bar`). Every check is by base
  weapon, so an enchanted or material weapon is barred like its base. `.listed`
  gives the union list for quick equipment, less every bar. Campaign policy grandfathers weapons equipped/trained under
  `optional_staves`, `energy_guns_for_clerics` or `firearms_for_clerics` when the
  GM turns one off, judging each permission alone (a musket keeps only the
  firearms one when both go off together) and with the character's real
  weapon rules (`equipment_profiles`: cult weapon lists, a normal human's stat
  block), as every equip, shop and campaign content check does.
- **Quality-based weapon allowance** — `CharClass.weapon_qualities_allowed: list[str]`
  grants a class permission to use any weapon that carries a matching quality id.
  `aose/engine/proficiency.py` expands `allowed_weapon_ids` to include every
  catalog weapon whose qualities include any listed id. Cleric and Acolyte carry
  `weapon_qualities_allowed: [blunt]`, which automatically covers all current and
  future blunt weapons (club, mace, flail, blackjack, etc.) without enumerating
  individual ids.
- **Size and bulk allowances** (Dolmenwood class headers, DPB p116–119).
  `Weapon.size` is `small | medium | large | None` (a catalogue variant inherits
  its base's). Class weapon lists may name `Small weapons`, `Medium weapons` and
  `Large weapons` beside `Melee weapons`; armour lists may name `Light armour`,
  `Medium armour` and `Heavy armour` (or `armor`), matched on `Armor.weight_class`
  in `_resolve_armor_entries` before the fail-open path. Bulk reuses
  `weight_class`: `movement_impact` leather, medium and metal give Light, Medium
  and Heavy, so Basic weight encumbrance by bulk works through the existing
  mapping. The loader's `_validate_class_allowances` refuses an entry shaped
  like a token (`… armour`, `… weapon(s)`) that isn't one, and a
  `weapons_barred` id that isn't a catalogue weapon; true prose such as "any
  appropriate to size" still reads as any, because OSE classes rely on it.
- **The kindred bar** (`features.kindred_bar(spec, data) -> KindredBar`,
  `proficiency.py`). A race feature's `mechanical.prohibited_weapon_sizes`
  (`[large]` on the three Small kindreds, DPB p41, p49, p53) and
  `mechanical.prohibited_weapons` (the six OSE races whose text reads "cannot
  use longbows or two-handed swords", PB p32–39, CC1 p22) bar weapons. Only the
  race's reached features count (`_iter_race_reached`), so a race-as-class
  character or a monster has none; `kindred_bar_before_class` serves a draft with
  a race and no class yet. `allowed_weapon_ids(..., bar=)` carries it as
  `WeaponAllowance.bar`, which refuses before any class profile (`barred_sizes`,
  `refusal()`, and `.listed` drops barred ids); `weapon_refusal` words equip's
  400 ("Grimalkins can't use Large weapons.", "Halflings can't use the Long
  Bow."). Every caller with a character passes the bar: sheet equip and
  loadouts (`equip_gates`), the sheet and wizard shops (a barred weapon is
  hidden; a class-disallowed one is only flagged), proficiency add and its
  picker, feature-choice weapon options, the kit heuristic and `apply_kit`,
  retainer generation and campaign `_not_usable`. Campaign content and policy
  comparisons have no character and pass none. Buying a barred weapon by a
  forged POST still succeeds (owning is allowed, wielding isn't), and a stored
  character's already-equipped barred weapon stays equipped until put down. A
  race or class change in the wizard unequips a barred weapon with a notice
  (`draft["equipment_notices"]`, shown on the Equipment step).
- **Using disallowed weapons and armour** (`RuleSet.disallowed_gear`, DPB p119;
  `GameProfile.disallowed_gear: DisallowedGearRules | None`, OSE `null` and pinned
  off). `proficiency.gear_gates(classes, data, ruleset, bar)` is the one place that
  answers "may this character use it": `equip_gates`, `retainer_equip_gates`, the
  sheet's Equip button (`view._owner_allowances`), the sheet and wizard shops
  (`acquire._allowance`) and campaign `_not_usable` all read it. While the rule is in
  play (`disallowed_gear_in_play`: the rule on and the game's block present) it lifts
  the class lists and the kindred bar together: any weapon (a martial "any" profile,
  so guns and energy blades pass too), any armour, a shield. The penalties come from
  `disallowed_gear(spec, data) -> DisallowedGear(weapons, armour, shield)`, judged by
  the character's real allowance (classes and kindred bar; nothing for a spec with no
  equipment profile): each equipped disallowed weapon gets a "Disallowed weapon −4"
  attack note and line; disallowed armour and a disallowed shield each cost −2 AC
  (A88: per piece, no profile switch). While either is worn, `gear_blocks_magic`
  refuses spell casting (memorised slots and casting from a scroll,
  `/spell-sources/cast`) and every use of a `magical` capability
  (`innate.is_magical`: a `magical: true` choice table — glamours, runes, mossling
  knacks — copies the flag onto its options and their tiers (`OptionTier.magical`);
  `ClassFeature.magical` and `RaceFeature.magical` mark Mad Revelry, the bard's
  Enchantment, the breggle's Gaze and the grimalkin's Wilder form). Stealth, reaction and
  agility capabilities get the sheet's `gear_warning` line above the weapon table,
  because the data doesn't mark which skills rely on agility. The line also names
  each reached `magical` capability with no `daily_uses` (nothing to refuse), such
  as the bard's Counter Charm (A95). The loader's
  `_validate_rule_blocks` refuses a catalogue that binds `disallowed_gear` with no
  profile block. Turning the rule off never frees gear it let a character put on
  (4b review I2): `keeps_disallowed_gear(spec, old_rules, new_rules, data)` keeps it
  in force for a character wearing barred gear, as two weapons is kept, so the
  penalties and the magic block stay until the gear comes off. Campaign policy
  (`_derive`) retains it when the referee turns it off; `grandfather_equipment_ids`
  grandfathers the worn instances (`barred_instance_ids`), and campaign content
  refuses putting on any other barred gear. A hire keeps it on the retainer's working
  copy (`retainers._retainer_rules`) when the employer's rules lack it. An existing
  character can't join a campaign, so a hire is the only other way in.
- **Attack rows.** A class progression row may give `attack: N` instead of
  `thac0` (input only, `Field(exclude=True)`); a before-validator stores
  `thac0 = 19 − attack`, so the engine reads `thac0` as ever, and a row giving
  both is refused. Dolmenwood's classes all use it (DPB p64–75).

---

## Spells, spell books & mental powers

- **`SpellList` registry** (`aose/models/spell_list.py`, `data/<game>/spell_lists.yaml`:
  id → `caster_type` arcane|divine|mental) is the single home for the
  known-vs-prepared distinction. A class derives behaviour from the list(s) in
  `CharClass.spell_lists` — no per-class flag.
- **`ClassEntry`** carries `spellbook` (known; arcane *and* mental reuse it as the
  "chosen subset"), `slots: list[SpellSlot]` (prepared daily — spell + reversed +
  spent), and `powers_used` (mental daily-use counter; pool = `2 × level`).
- **`aose/engine/spells.py`** (cycle-free): `caster_type_of` (raises on mixed/
  unknown lists), `accessible_levels`, `memorizable_slots`, `known_spells`
  (arcane=spellbook, divine=full accessible list, mental=all on-list not yet
  known), `learnable_spells`, `beginning_spell_count`, the `learn`/`forget`/
  `prepare`/`unprepare` mutators, slot ops (`assign_slot`/`cast_slot`/etc.), and
  the power-pool ops (`power_pool`/`spend_power`/`restore_power`/`reset_powers`).
- **Standard vs advanced books** = the `advanced_spell_books` rule. Off: book
  capped at memorizable, free learn-on-level-up. On: INT beginning spells,
  uncapped book, copy-only — except that `learn(..., int_score=)` fills a book
  still short of its beginning spells/cantrips (`starting_spells_left`; the
  wizard fills a PC's exactly and a hire rolls a retainer's, so in practice this
  is a retainer hired before random books). `SpellClassView.starting_left` drives
  the drawer's "Starting spell" pick.
- `ClassLevelData.allowed_spell_ids` optionally narrows learning, copying and
  memorisation at a class level, without narrowing scroll use. Demon Hunter
  levels 4–7 allow only Detect Magic or Read Magic; level 8 restores the normal
  magic-user pool. `CharClass.magic_item_min_level` gates the caster-type lookup
  used by scroll access (Demon Hunter: level 4; other classes default to 1).
- **Cantrips (CC5, `cantrips` rule)** are level-0 arcane spells for *dedicated
  arcane casters* (`spells.is_dedicated_arcane`: arcane caster type + a L1 spell
  slot at level 1). They ride the normal spellbook/slots — `memorizable_slots` /
  `accessible_levels` inject `{0: cantrip_count(level)}` (2/3/4 by level) when
  passed `data`+`ruleset`, so the sheet renders a "Cantrips" group and
  prepare/cast reuse the spell path. Cantrips obey the active book rule: standard
  = free learn, book cap = memorise cap = the cantrip table; advanced = copy-only
  from books/scrolls, uncapped book; the memorise cap stays 2/3/4 in both. The
  dependent `read_magic_cantrip` rule hides the L1 read magic
  (`DEMOTED_READ_MAGIC_IDS`) and auto-grants a level-0 `read_magic_cantrip`
  (beyond the cap) to dedicated arcane casters. Cantrip spells:
  `data/<game>/spells/carcass_crawler_5_cantrips.yaml`, each tagged `rule:` (the
  `RuleSet` flag that brings it, loader-validated): a rule-bundled spell is in
  play with its rule, never with the issue's content switch, and is not counted
  in the book's "what it adds" hint (`source_adds`). Additional magic-user spells
  from *Carcass Crawler* issue 4 are in `data/<game>/spells/carcass_crawler_4_magic_user_spells.yaml`.
  Source rules wired in `SOURCE_RULES["carcass_crawler_5"]` and `["carcass_crawler_4"]`.
- **Spell-book rules per game** (`GameProfile.spell_books: SpellBookRules`,
  `aose/models/game.py`; OSE's values are the defaults, spelled out in each
  `game.yaml`):
  - `capacity`: the most spells one spell book holds (None: unlimited, OSE;
    Dolmenwood 3, DPB p78). `spell_sources.book_capacity(data, ruleset=None)`
    reads it, None under `RuleSet.simple_spell_books`, and
    `check_book_room(have, adding, data, ruleset=None)` raises
    `SpellSourceError` past it. Every path that writes spells into a book calls
    `check_book_room` (`new_spell_source(..., ruleset=)`, so Scribe, grimoires
    and starting books; research's rewrite passes the ruleset too). Switching
    Simple Spell Books off keeps an over-capacity book readable, but
    `check_book_room` refuses any addition to it.
  - `known_capped`: under the standard (non-Advanced) rules, `learn` caps a
    level's known spells at its memorisable count (OSE PB p132). Dolmenwood
    sets it False (a magician learns from a mentor, books or research, DPB
    p78), so its Learn is uncapped. Energy drain's trim
    (`energy_drain._trim_to_accessible`) honours the same flag: it trims
    memorised slots to the new caps and forgets learned spells of Ranks the
    new Level can't cast, but doesn't cap how many spells of a castable Rank
    the character knows; the book keeps every spell written in it.
  - `study` (`StudyRules`: `check` int_table|ability_check, `failure_scope`
    source|level, `requires_rule`, `language_gate`, `from_scrolls`): how a
    caster learns from a held book. OSE is the Advanced INT copy table, a
    failure marking that one book; Dolmenwood is the `ability_check` (d6 + INT
    modifier ≥ 4, DPB p144), a failure barring the spell until the next Level
    (`ClassEntry.study_failed`, DPB p78). That bar covers every way of
    learning it (A79): `spells.add_refusal` refuses a Mentor lesson, research's
    start and its final week while `study_failed[spell] >= level` under
    `failure_scope: level`, in the `terms.study_failed` wording, and the sheet's
    lesson list leaves the spell out. The loader checks that
    `requires_rule` is a bool `RuleSet` field and that an `ability_check`
    study has a profile `ability_check`. `copy_spell` is the one parametric
    flow for both: `study_available(ruleset, data)` gates it,
    `ability_mods.ability_check` rolls Dolmenwood's check, `study_barred`
    reads the Level bar, the language gate uses `reads_language` over
    `character_languages`, and `to_hand` admits a book carried or in a carried
    container (a backpack under Slots). The sheet's free Learn is Dolmenwood's
    Mentor (`terms.learn_spell`; OSE keeps "Learn a spell", A76), and Copy
    reads `terms.study_spell` ("Study").
  - **Writing learned spells into a book (A74, DPB p78).** Where the game caps
    its books (`capacity`) and the caster is arcane,
    `spell_sources.learning_writes_book` holds: a Mentor lesson or a research
    success names a target, checked before anything changes (or any coin
    moves). `book_target(spec, data, book, spell_id, language=)` accepts a
    to-hand book with room or `NEW_BOOK` ("new": a carried blank book, which
    becomes a book of that name and language), and `write_into_book` writes
    it. `SpellClassView.book_targets` / `book_languages` feed the drawer's
    "Write it into" select. OSE has no capacity, so nothing changes there.
    `learning_writes_book` tests the game's `capacity`, not the ruleset, so
    Simple Spell Books still writes into a book.
  - **Simple Spell Books** (`RuleSet.simple_spell_books`, DPB p78; pinned off in
    OSE): one book holds every spell the caster has learned, and all new
    spells are copied into it. `spell_sources.the_book(spec, data)` is the
    earliest-added to-hand arcane spell book that is the character's own (it
    holds a spell the character knows) and, under the language gate, readable,
    else None: a found book never silently becomes it. `_book_targets` offers it
    alone (or the blank-book option when there is none), `book_target` refuses
    any other `book` (a forged id or `new` while the book exists) and returns
    None when the book already holds the spell (a forgotten spell learned
    again, nothing written), and the sheet's
    `learn_book_choice: false` (and `ResearchProjectView.book_choice`) make the
    drawers name it ("Written into …, the character's spell book.") with no
    picker; a blank book still asks for a name and language. Studying a held
    book goes through `spell_sources.study_spell(spec, data, class_index,
    instance_id, spell_id, rng=None) -> bool` (wrapping `copy_spell`), which
    under the rule also copies a studied spell into `the_book`.
  - `weight_cn`: what one spell book (a `spellbook` source) weighs under
    weight encumbrance (Dolmenwood 50, the blank book's weight, DPB p116; OSE
    0). `storage.spell_source_weight_cn` (a scroll 1, a book `weight_cn`)
    weighs a source wherever it is stored (`location_load_cn`, so a carried
    container's weight and capacity checks count it), and
    `encumbrance.equipment_weight_cn` adds the books carried loose. Slot mode
    is unchanged (a book is 1 slot). Research and a mentor write into a blank
    book item, which a book of the same weight replaces.
- **Spell words per game** (`Terms.spell_level`, `Terms.caster_types`): every
  spell screen labels a spell level and a kind of magic in the game's words.
  `spell_level` "level" (OSE) reads as ordinal circles ("1st", "1st circle",
  "Level 1", "L1"); any other word labels a level "<Word> N" (Dolmenwood "Rank
  1", "R1", DPB p78). `caster_types` names arcane and divine magic (OSE
  Arcane/Divine; Dolmenwood Holy, DPB p100). The front end reads both through
  `spellTerms(app.game.terms)` (`frontend/src/lib/format.js`); spell cards take
  the terms (`detail.spell_card(..., terms=)`, `book.spell_entry(spell,
  terms)`) and the print and share sheet reads `game.terms`.
- **Premade starting books** (`CharClass.starting_spell_books:
  StartingSpellBooks`, `aose/models/character_class.py`: `page`, `language`,
  `books: [{name, spell_ids}]`). The Dolmenwood magician rolls or chooses one
  of six three-spell books (DPB p72). `spell_sources.roll_starting_book(cls)`
  rolls 1d(number of books) and returns the 0-based index;
  `starting_book_source(cls, index, data)` builds the carried arcane spell
  book (its name, spells and language). The wizard's spells step uses both
  (see "Premade starting spell books" under "Wizard flow"); the magician knows
  exactly the book's spells.
- **Dolmenwood's lists** (`data/dolmenwood/spell_lists.yaml`): `arcane` (the
  magician) and `holy` (divine: the cleric from Level 2, the friar from Level
  1); the bard casts no spells (DPB p58). The spells are one file per list and
  Rank, `data/dolmenwood/spells/dpb_{arcane,holy}_rank_N.yaml`: 72 arcane (12 a
  Rank, Ranks 1–6, p79) and 34 holy (8/8/6/6/6, Ranks 1–5, p101).
- **Arcane reversed** is fixed at memorize time; **divine reversed** is a cast-
  time button only (not stored).
- **Spell books & scrolls** — owned documents as a per-instance `SpellSource`
  (`kind` spellbook|scroll, `caster_type`, `language`, `unlocked`, `entries` each
  with a `copy_failed` flag, `location: StorageLocation` default Carried) on
  `CharacterSpec.spell_sources`. `aose/engine/spell_sources.py`: create/add/remove,
  `cast_from_scroll` (expends one charge; empties → dropped; gated by
  `scroll_cast_block_reason`), `copy_spell` (Advanced rule; rolls 1d100 vs
  `copy_chance_for_int(effective INT)`; **failure is recorded on the source entry,
  never the character** — same spell stays copyable from another source).
  **Copying requires the arcane source to be deciphered** (`unlocked`) — both an
  arcane scroll's magical script and a captured spell book are unreadable until
  Read Magic is used (`copyable_spell_ids` returns ∅ for a sealed source).
  **Cast/decipher/copy are all gated on the document being Carried** by the PC
  (`location.kind == "carried"`; study also takes a book in a carried container,
  `spell_sources.to_hand`); a stashed or carrier-stored scroll shows the
  block reason and cannot be used. Movement uses `move_thing(spec, "source", ...)`.
  Spell sources bucket by location in `inventory_groups` (`group.spell_sources`);
  container-stowed sources appear in `ContainerView.stowed_spell_sources`. Modals
  show Move ▾ + Drop for every source. Sheet-only, Add-only. Protection scrolls live
  as `MagicItem` catalog data in `data/<game>/equipment/scrolls.yaml`. A source may carry
  an optional `author` (Scribe form field, `AcquisitionLine.author`). Each entry may
  be written **reversed** (`SpellSourceEntry.reversed`, reversible spells only; the
  line carries a `reversed` list parallel to `spell_ids`): it shows by its reverse
  name, a scroll may hold both forms as separate charges and Cast expends the form
  clicked (`cast_from_scroll(..., reversed)`), and a book still records each spell
  once. Copying learns the spell itself (the form is picked at memorization).
  - **Premade grimoires** — `Grimoire` catalog items (`item_type: grimoire`,
    `author`, `language` id, `spell_ids`, `reversed_spell_ids`; loader checks spells,
    reversibility and language) sit in
    shop category `scrolls`, headed **Scrolls and Grimoires** (`shop._CATEGORY_LABELS`).
    They are magic (Add-only, never unidentified, never stacked) and never inventory:
    a catalog line lands `spell_sources.new_grimoire_source` — an arcane spell book
    with the grimoire's name/author/language/spells and `catalog_id` pointing back,
    so the view shows its description and magical property (`SpellSourceView.grimoire`,
    `description`). A grimoire is unlocked by a week's study, not Read Magic (no
    Decipher offer). Campaign admission gates it by its catalog entry (`_facts`).
  - **Scribe Add form** — `spell_source_add_options(data, ruleset)` is
    ruleset-filtered: only spell lists whose source content is enabled appear,
    level-0 cantrips show only under the Cantrips rule, and the `advanced` flag
    (`study_available`: OSE's Advanced Spell Book rule, always in Dolmenwood)
    gates the Spell Book document type (hidden in the template otherwise, since
    books are useless without copying). Where `study.language_gate` is set
    (`book_language`), a spell book takes a Language too (Woldish first). The JS
    hides the per-charge quantity stepper for books.
  - **Arcane documents** (scrolls and spell books) carry `unlocked: bool`
    (default False). Must be deciphered by casting Read Magic —
    `ready_read_magic_slot` finds a memorized unspent slot, `decipher_source`
    burns it and sets `unlocked=True` (works on any arcane source, not just
    scrolls). Casting from a sealed arcane scroll is blocked
    (`scroll_cast_block_reason` → "needs Read Magic"); copying from a sealed
    arcane scroll *or* spell book is blocked too.
  - **Divine scrolls** carry `language: str` (default "Common"). Casting requires
    the character to know the scroll's language (case-insensitive, via
    `known_languages`). `scroll_cast_block_reason` returns "unknown language: X".
  - **Duplicate charges** — scrolls may list the same `spell_id` more than once
    (each entry = one charge); spellbooks still reject duplicates.
  - **Scroll rows in the unified spell list** — `spell_lists_view` folds scrolls
    via `_scroll_spell_rows` into the same `SpellRow` model used for class spells
    and innate abilities. `ready` = charge count, `castable`/`block_reason` from
    `scroll_cast_block_reason`. Locked pips + block reason render for non-castable rows.
- **Rest** (`/rest/night`, `/rest/full-day`) calls `reset_powers` + slot restore
  + innate reset (`_rest_spells`) for the PC **and every living retainer**;
  full-day adds 1d3 healing (the PC's only); rest blocked when dead.
- **Retainer twins** — every spell, power, innate and spell-source action route
  (not Scribe, which is an `/acquire` line) is also mounted at
  `/character/{id}/retainer/{rid}/…` (stacked decorators, `_RET` + `_caster` in
  `routes.py`): the same engine call on the retainer's embedded spec, saved with
  the PC. A retainer-held book/scroll's modal (`SourceModal owner=`) uses them;
  Move stays the PC's world-aware route.

### Magical research (`research.py`, `custom_spells.py`)

One shared research system (spec §6d) for both games: researching a listed
spell, inventing a spell of one's own, and rewriting a lost spell book. OSE PB
p133–134, DPB p78.

- **Rules are data.** `GameProfile.research: ResearchRules` (`page`,
  `weeks_per_level`, `gp_per_level`, `failure: {die, fail_at_or_below}`,
  `rewrite: RewriteRules {weeks_per_level, gp_per_level, blank_book_item,
  fails, page}`). OSE: 2 weeks and 1,000gp a level, 15% on d100 (PB p134);
  a rewrite is 1 week and 1,000gp a level, no blank book. Dolmenwood: 2 weeks
  and 1,000gp a Rank, 1-in-6 (DPB p78); a rewrite consumes a blank spell
  book. `rewrite.fails` is False in both (A73: no failure roll). A class
  researches only with a `CharClass.research: {from_level, page}` grant
  (YAML; the nine OSE casters and the Dolmenwood magician, and the breggle
  from Level 4, DPB p180).
- **Stored shapes** (`aose/models/research.py`; both lists omitted when
  empty): `CharacterSpec.custom_spells: [CustomSpell]` (`custom_` + 12 hex,
  `class_id`, name, level, range, duration, description, reversibility,
  `status` proposed|approved|declined, `approved_by`, `fail_at_or_below`,
  `referee_note`) and `CharacterSpec.research: [ResearchProject]` (`kind`
  spell|rewrite, `spell_ids`, the fixed terms `weeks`/`gp`/`die`/
  `fail_at_or_below`, progress `weeks_done`/`gp_paid`, a new book's
  `book_name`/`language`, `outcome` and `roll`). Pack spell ids may not start
  `custom_` (`tools/validate_import.py`).
- **The overlay.** `custom_spells.with_custom_spells(data, spec)` returns the
  game data with the character's own spells added as `Spell`s on no list
  (`as_spell`); `build_sheet` and `routes._resolve_spec` apply it, so every
  spell path (learn, memorise, cast, books) sees them. Player text goes
  through `markdown_inert` (no live Markdown or HTML); the Jinja campaign
  sheet undoes it with the `inert_text` filter and autoescapes. `write`,
  `edit`, `delete`, `approve`, `decline` are the mutators: outside a campaign
  a new spell is approved at once; in one it is proposed and waits for the
  referee. Editing clears the ruling. A spell learned, under research, or
  still written in a book (`written`: forgetting leaves the book as it is) is
  locked against edit, approval and deletion. `forget` also drops a forgotten
  custom spell's slots. `markdown_inert` HTML-escapes `<`, `>` and `&` (not
  quotes: an entity's `#` would be backslash-escaped into visible junk) and
  backslash-escapes Markdown punctuation, `=` included. Field limits refuse by
  name ("Range is at most 80 characters").
- **Projects** (`aose/engine/research.py`). `spell_options` lists the spells
  a class may research (`spells.add_refusal` is the one learnability check,
  shared with `learn`). `start_spell` / `start_rewrite` fix the terms; one
  project at a time. `pay_weeks(spec, data, id, weeks, ...)` pays
  `week_gp` per week from the stash, then carried coin, then carried
  containers (`shop.spend_cp_stash_then_person`), with an `expected_done`
  replay guard. On the final week, before any coin moves, it re-checks the
  spell (and a custom spell's approval, by the start's own `research_ready`
  test) and the A74 book target; then it rolls
  `roll(f"1d{die}")` (`roll <= fail_at_or_below` fails: the time and gold are
  lost). Success learns the spell and writes it into the book; a rewrite
  consumes the blank book and lands the new one. A rewrite takes any spell the
  class knows, its own inventions included (A80). `abandon` refunds nothing;
  `dismiss` clears a finished project.
- **View and routes.** `aose/sheet/research_view.py` `research_panel(spec,
  data, *, in_campaign)` is the payload's `research` key (None for a
  character without a grant, or a retainer on offer): an own spell is `ready`
  only at a castable level ("Castable from a higher level"), the final week's
  `book_targets` leave out a book already holding the spell or one the caster
  can't read (`books_with_room(spec, data, spell_id)`), and `rewrites` holds a
  rewrite form per arcane class. `aose/web/research_routes.py`
  mounts `/character/{id}/custom-spells[/{cid}[/delete]]` and
  `/research/{start,rewrite}`, `/research/{pid}/{pay,abandon,dismiss}`, each
  303 or 400. The Grimoire's Research tool opens `ResearchDrawer.svelte`.
- **Deferred.** Magic-item creation and other research (PB p134) is a later
  slice on the same engine (A75).

### Mental powers caster type

`mental` is a third caster type. No slot levels — a daily-use pool counter.
`spells_view`/`spell_lists_view` skip mental; a separate `mental_powers_view` →
`MentalPowersBlock` drives the Mental Powers section (pool pips, Use/Restore/
Reset, known-power list). Routes `/powers/{learn,forget,spend,restore,reset}`.
Kineticist is the only mental class (`data/<game>/classes/kineticist.yaml`, source
`carcass_crawler_1`, all on `data/<game>/spells/carcass_crawler_kineticist_powers.yaml`).

### Innate daily-use abilities (`aose/engine/innate.py`)

Non-caster analogue of the mental-power pool. A `ClassFeature` or `RaceFeature`
(or chosen `ChoiceOption`) carries `daily_uses: DailyUses` (`per_day: int`,
`scales_with_level: bool`, or `per_day_by_level: dict[int,int]` thresholds).
The banded count takes precedence and keeps a single counter across level-ups
(Chaos Knight's Hellish Strike: 1/day, 2/day at L5, 3/day at L10).
`innate_abilities(spec, data)` iterates `iter_reached`
and collects every feature with `daily_uses`, resolving the max against the
granting class's level. `CharacterSpec.innate_uses: dict[str, int]` tracks
uses-spent; `spend_innate`/`restore_innate`/`reset_innate` mutate it.
Routes `/character/{id}/innate/{spend,restore,reset}` mirror the powers routes.
`rest_night` and `rest_full_day` call `reset_innate`. Innate abilities that carry
a `spell_id` pointing to an arcane or divine spell are **routed into the unified
spell list** (`_routed_innate` → `spell_lists_view`) as `SpellRow` entries with
`source_kind="innate"`, labelled by their source (class/race). Non-spell innate
and mental-only spells remain in the "Innate Abilities" block. The sheet renders
each innate row as a pip row (ready/spent) that opens a `modal-innate-{id}`
overlay carrying Use/Restore forms. The actions **must** live in that standalone
modal, not inline in the row — the global overlay click handler intercepts any
click inside a `[data-modal]` trigger with `preventDefault`, so an inline Use
button would never submit.

**Use periods** (DPB p93). `DailyUses.period_by_level: dict[int, UsePeriod]`
(`UsePeriod(uses, per)`, `per` ∈ `day | week | level | year | ever`) is banded
by Level and wins over the older fields; `innate.use_limit(daily_uses, level)`
returns `(uses, period)`, and `InnateAbility.period` carries it. A rest
(`reset_innate(spec, data, periods=("day",))`) clears only `day` counters and
the ids no longer reached. A Level gain clears the counters of abilities that
were per Level before it and whose Level rose (`level_counters_renewed`, from
`confirm_level_up`). `week`, `year` and `ever` uses come back only by hand with
the restore control (A71: the app keeps no calendar); an `ever` use stays spent
when its band changes. Abilities sharing an id (a rune taken again) are merged
in the innate list, their uses doubled on each duplicate (2 copies 2x, 3 copies
4x: DPB p92, A82); the features list still shows each pick. The payload carries `period` (omitted at `day`) on `InnateAbilityRow`
and on a spell-routed `SpellRow`; the front end words it from the data alone
(`frontend/src/lib/uses.js`): `usesPer` for the list ("2/day", "1 per week"),
`usesRemaining` for the innate and spell modals ("… remaining this week ·
restore by hand when the week is out."), and `usesPeriod` for a feature's
ability card when the feature is also an innate ability, matched by the feature's `innate_id`
("Once a day · restored by a night's rest.").

### Carcass Crawler 2 / 4 / 5 content (`source: carcass_crawler_{2,4,5}`)

Pure-data import (no new mechanics — same shape as the CC1 duals). **Classes:**
Wood Elf (CC2, 10-level race-as-class, `spell_lists: [druid]` from L1, missile
`attack +1 ranged`, detect-secret-doors / ghoul-immunity / hiding text), Halfling
Hearthsinger (CC4, 8-level, `race_locked: halfling`, no caster, Foster-Friendship /
Lore / Read-Languages skill tables as feature text, Defensive Bonus `ac +2
large_attacker`), Halfling Reeve (CC4, 8-level, `race_locked: halfling`,
`allowed_alignments: [law]`, `spell_lists: [druid]` from L4, Goblin Slayer /
Wolf Hunter as conditional `attack`/`damage +1` grants — surfaced in the
conditional-attack breakdown), Arcane Bard (CC4, 14-level, **not** race-locked,
`spell_lists: [magic_user]` from L2, CS/HN/PP/RL skill tables), Ratling (CC5,
8-level race-as-class, semi-martial, skill tables, Prehensile Tail / Rat Affinity
text), Changeling (CC5, 10-level race-as-class, Back-Stab + Shape-Stealing text,
BE/HN/HS/MS skill tables). **Races:** Wood Elf (–1 CHA +1 WIS), Ratling (–1 CHA
+1 DEX), Changeling (–1 CON +1 CHA) — the `race_and_class`-method counterparts of
those classes, carrying their own grants.
New language: `dryad` (Wood Elf). The bard's, hearthsinger's, ratling's and
changeling's skill tables are `skill_table` data (see "Printed skill tables" under
"Skills (d6)"); their X-in-6 chances are granted skills (see "Granted chances"),
and the Wood Elf's 90% hiding stays feature text.
**Poisons (CC5 Expanded Poisons, pp18–19):** 20 `Poison` items
(`data/<game>/equipment/carcass_crawler_5_poisons.yaml`, shop category `poisons`), 10
bloodstream + 10 ingested, each with `delivery`, `save_modifier` (None = "–"),
`detection_chance`, `onset`, `effect_on_fail`/`effect_on_save`, and `core_type`
where it names a Player's Book type (PB p100–101). The PB types themselves
(bloodstream I–IV, ingested I–V) are core items in `data/<game>/equipment/poisons.yaml`,
listed in `bx_content.yaml` `equipment_excluded` (PB p254: no poisons in B/X); a
named CC5 poison must match its type's stats (tested). Per-vial, 0 cn,
stackable; reference data only (no poison-application or save engine).
**Grimoires (CC4 p21):** 5 premade spell books
(`data/<game>/equipment/carcass_crawler_4_grimoires.yaml`, see Premade grimoires above);
"Darkness" is `magic_user_light` listed in `reversed_spell_ids`.
**Energy weapons (CC2 pp24–27)** (`data/<game>/equipment/energy_weapons.yaml`) are
*not* part of "use this issue's content": each item carries `rule:
energy_weapons`, and `content_available` reads that rule instead of the
source switch (the shelf's "adds" line skips rule-gated items). The CC2 rule
tree nests an `energy_weapon_availability` choice, `energy_guns_for_clerics`
and `set_to_stun`. Ion/plasma/laser share a type (`type_name`, `base_weapon`
for proficiency) and differ by `built_in_bonus`.
**Quick equipment (CC2 pp16-17)** is the last node of Issue 2's tree
(`RuleSet.quick_equipment`). Its kit is the steps and tables of
`data/ose/quick_equipment.yaml` (basic gear, 3d6 gp, the class's armour and weapon
rolls, then 1d12 twice on the adventuring-gear table), with a row per CC2 class
and the retainer heuristic for the rest. Bard and Drow have their own CC2 rows (the
Bard's armour roll excludes shields and its weapons come from the bard table; the
Drow's is armour 1d6, two weapon rolls and a holy symbol); the CC4
`arcane_bard` isn't in CC2 and borrows the Bard row, so it is offered the choice
too (the comment above it in the YAML says so). See "Starting kits".

### Carcass Crawler 6 content (`source: carcass_crawler_6`)

**Class:** Dwarf Brewmaster (pp4–5; 10-level, `race_locked: dwarf`, CON/STR
primes with 5% at one ≥13 / 10% at both ≥16, leather/chain + shields, battle
axe/dagger/hand axe/mace/short sword/war hammer). Brewing, specialty brews and
breweries are feature text (no crafting engine); Drunken Fighting is a
switchable `drunk` state (see above); Ingested Poison Resistance is a
`save:vs:ingested_poisons +2` footnote. The book's brew table says "Blue
Salamander" where its effects say "Blue Newt"; both are kept verbatim.
Cults: see Deities & cults.

### Carcass Crawler 3 content (`source: carcass_crawler_3`)

**Classes:** Beast Master (14-level, no race-lock, animal companion / speak-with-
animals), Dragonborn (10-level, breath weapon ×3/day, Scales +1 AC, `feature_choices:
draconic_bloodline` — pick/roll 1 from 5 colour options, each granting a
`save:vs:<type>` bonus), Mutoid (8-level race-as-class, `feature_choices: mutations`
— pick/roll 2 from 8, some granting synthetic weapons, one granting +2 AC),
Mycelian (6-level race-as-class, no armour, natural AC table via level-scaled `ac
set`, `fists` with `damage_per_level_die: d4`, `fungal_spores` with
`scales_with_level: true`), Tiefling (10-level race-as-class, `feature_choices:
fiendish_gifts` — pick/roll 2 from 10 innate spell-grants with `daily_uses`,
`feature_choices: fiendish_appearance` — 2 cosmetic-only flavour traits). **Races:**
Dragonborn, Mutoid, Mycelian, Tiefling — mirrors of the race-as-class content for
the `race_and_class` demihuman method; no new languages beyond `deepcommon` (already present).

### Carcass Crawler 1 content (`source: carcass_crawler_1`)

**Classes:** Acolyte (scroll-only divine, `spell_lists: [cleric]`, no slots),
Mage (scroll-only arcane, `spell_lists: [magic_user]`, no slots, +2 AC
`granted_modifier`), Gargantua / Goblin / Hephaestan (race-as-class via
`race_locked`). **Races (Advanced):** Gargantua (–1 INT +1 STR, Resilience,
classes Assassin/Barbarian/Cleric*/Fighter/Thief), Goblin (+1 DEX –1 STR,
infravision 60', Resilience, Defensive Bonus, classes Acrobat/Assassin/
Cleric*/Fighter/Magic-user/Thief), Hephaestan (–1 STR +1 CHA, Listening /
Neuropressure only per races.md, classes Acrobat/Assassin/Cleric*/Fighter/
Illusionist/Magic-user/Thief). New languages: `hephaestan`, `language_of_wolves`.
**Black powder firearms (pp24–27)** (`data/<game>/equipment/black_powder_firearms.yaml`)
are, like energy weapons, gated by their own rule (`black_powder_firearms`,
children `firearms_for_clerics`, `firearm_armour_penetration`), not the issue's
content. 12 guns (matchlock/wheellock/flintlock × pistol/blunderbuss/musket/heavy
musket): a mechanism changes only price and `misfire`; each type shares the
matchlock as `base_weapon`. Combat category gates use (`class_list: false`);
the ammunition pouch is plain ammo (20 shots). Gunsmiths are not hireable.
**D6 thief skills (p29)** are an optional rule of their own (`d6_thief_skills`, last
in CC1's supplement tree): a thief rolls its eight skills (Read languages is now a
1st-level skill) on a d6, from 1-in-6, spending 4 expertise points at 1st level and 2
per level up to 5-in-6. The thief's `skills` block (`requires_rule:
d6_thief_skills`) and its `thief_skills`, `read_languages` and `rolling_skill_checks`
features (`excluded_when_rule: d6_thief_skills`, so they hide while the rule applies)
are in `data/ose/classes/thief.yaml`; a new `d6_thief_skills` feature carries the
material the hidden ones held (the unchanged skill descriptions, CC1's changed pick
pockets and read languages, the expertise rule). Hear noise is worse at 1st level
under CC1 (1-in-6; the percentile thief has 2-in-6). Every other class,
including those with thief skills of their own, keeps its percentile table as
feature text. See "Skills (d6)".

---

## Deities & cults

Source: CC4 p10–17 (Austerus, Black Alderman, Klath-Karnath, Moumb), CC6 p10–15
(Assedh, Barg, Ghredga), DG p15 rules box + the eight demon lords' pages. Design:
`docs/superpowers/specs/2026-12-08-deities-and-cults-design.md`.

- **Data.** `data/<game>/cults/<book>.yaml` → `Cult` (`aose/models/cult.py`): flavour
  (description, depiction, domain, holy symbol, worshippers, garb, prayer,
  strictures), worshipper `alignments`, `alternative_spells` (`spell` replaces
  `replaces`), `marks` keyed 1–5 (spell level) and, for demon lords only,
  `cleric_weapons`. Cult spells live in `data/<game>/spells/*_cult_spells.yaml` with
  `cult: <id>` and `spell_lists: []`, so every list-driven picker (wizard,
  scrolls, spell books, campaign admission) ignores them. The loader
  (`_validate_cults`) insists on that tag, on the replaced spell being on the
  cleric list at the same level, and on real weapon ids.
- **Rules.** One bool per book — `cults_carcass_crawler_4`, `cults_carcass_crawler_6`,
  `cults_demonic_grimoire` — bound under that book in `SUPPLEMENT_RULES`;
  `CULT_RULE_BY_SOURCE` maps source → field. A cult is available when its rule
  is on — cults (and their spells) are bundled with the rule, like CC5 cantrips,
  not with the book's content switch, and are not counted in `source_adds`.
- **Engine** (`aose/engine/cults.py`). A *clerical caster* has the cleric list
  **and** spell slots (the acolyte carries the list but never casts).
  `active_cult(spec, data)` is the one gate: the stored `spec.cult` counts only
  while available, the character casts clerical spells and their alignment is
  admitted. Everything downstream asks it, so switching a rule off hides the
  faith without forgetting `spec.cult`. `known_spells(..., cult=)` drops each
  replaced spell and adds the cult's at accessible levels; a prepared slot whose
  spell is no longer known still renders. `marks_earned` = marks for every
  spell level a clerical class can cast. `apply_weapon_doctrine` swaps
  `weapons_allowed` for the cult's `cleric_weapons` on classes flagged
  `cult_weapon_restrictions` (the cleric only — DG p15 says clerics), reached
  through `proficiency.equipment_profiles` and `acquire._allowance`.
- **UI.** `aose/sheet/faith.py` builds the cult card (shared). Wizard: an
  optional Faith section on HP & Skills (`FaithPicker.svelte`, `POST
  /wizard/{id}/cult`); each card shows its Worshippers line and is disabled with
  the class's reason when no alignment fits. A pick clears an incompatible
  alignment and narrows Identity's radios; a class change or the rule going off
  drops it. Sheet: Particulars "Faith" ribbon (deity + earned marks) opening
  `modal-faith`, with a change/join form (`POST /character/{id}/cult`; Strict
  Mode keeps a faith once taken). Cult spells name their cult and the spell
  they replace. The print sheet lists faith and marks.
- **Campaigns.** `policy._derive` retains the cult rule for a character who
  already worships; `content._spell` admits a cult spell by its cult's rule; `content._validate` refuses a newly joined
  cult the canonical rules don't allow.

## Inventory, containers & encumbrance

- **Inventory shapes** — `CharacterSpec.items: list[ItemInstance]` is the single
  flat list for all owned gear (plain, enchanted, and ammo). Each `ItemInstance`
  carries: `instance_id: str` (uuid4 hex), `catalog_id: str`, `location:
  StorageLocation` (default `carried`), `equip: str | None` (`"armor"`,
  `"main_hand"`, `"off_hand"`), `count: int`, `enchantment_id: str | None` (non-None
  → enchanted item), `loaded_ammo_id: str | None` (ranged weapon with loaded ammo), `material_id: str | None` (`None` = steel), `condition` (bent/broken/destroyed; see Materials).
  The old `inventory: list[str]` / `stashed: list[str]` / `equipped: dict[str, str]`
  / `loaded_ammo: dict` / `armor_tailored: bool` / `spec.enchanted` / `spec.ammo`
  side-tables are gone — equip-state, stack count, and location are fields on the
  instance. `armor_tailored` is now `ItemInstance.tailored: bool = True` on the
  body-armour instance. A weapon is equippable into `main_hand` when an instance with
  that `catalog_id` exists at `carried` and the slot is empty (or into `off_hand` with
  the `two_weapon_fighting` rule + `two_weapon_eligible` + `off_hand_eligible`: ≤30cn,
  melee, and Small when the weapon has a `size` — Dolmenwood's "the secondary weapon
  must be of Small size", DPB p168; OSE's unsized weapons go by weight alone). Hand
  budget: each item costs 1 or 2 hands (`hand_cost`); total cannot exceed 2. Gargantua's
  `one_handed_two_handed_melee` feature flag reduces two-handed melee weapons to 1 hand.
  Equip/unequip/validation go through `aose/engine/equip.py` (`equip()`, `unequip()`,
  `validate_wield()`). Slot accessors: `equipped_instance(spec, slot)`, `slot_item(spec,
  slot, data)`, `equipped_ref(spec)`. Sheet renders Equipped / Carried / Stashed by location.
  A player character equipping its own gear passes `proficiency.equip_gates(spec, data)`
  (class weapons/armour/shields, two-weapon flags, gargantua exception) — the sheet's
  equip route and weapon loadouts share it. A retainer equipping its own gear passes
  `proficiency.retainer_equip_gates(retainer.spec, data)`: the same gates read from the
  retainer's own class (or monster stat block) and kindred, so its class allowance,
  `weapons_barred`, kindred bar, armour and shields all apply. A retainer with nothing to
  decide its gear (no class and no stat block in the pack) fails open: any weapon its
  kindred bar allows, any armour, shields. The wizard's draft equip and campaign policy
  keep their own gates on purpose (the wizard omits the gargantua exception: a known
  divergence, left for a separate reconciliation).
- **Weapon loadouts** — `CharacterSpec.loadouts: list[Loadout]`, always exactly two (sets
  I and II), each `Loadout(main_hand, off_hand)` holding item **instance ids only**: hands
  only, unnamed, no armour/magic items/ammo/storage. `aose/engine/loadouts.py`:
  `snapshot`, `matches` (lit when the hands hold exactly a non-empty set; derived, never
  stored), `save(spec, n)` (empty hands empty the set) and `apply(spec, data, n)` — on a
  copy, unequip both hands then `equip_thing` main hand before off hand with
  `equip_gates`; the copy's items replace the character's only if every step succeeds,
  else the step's (disguised) error is raised and nothing changes. An empty set applies
  as a no-op. Loaded ammo stays on the weapon (`unequip` keeps `loaded_ammo_id`). Routes
  `POST /character/{id}/loadout/{1|2}/{apply|save}` (303). UI: an `I | II …` switch in
  the attacks table's "Weapon in hand" head (`RecordSheet.svelte`, measured to fit from
  350px up; under 360px a copy under the table shows instead) and `pop-weapon-sets` for
  saving; on screen it is a "weapon set" ("Spell loadout" already exists). Retainers
  carry the field at its default (no UI); campaign projection and print leave it off.
- **StorageLocation** — `aose/models/storage.py` defines `StorageLocation(kind, id)`
  (`LocationKind = Literal["carried","stashed","animal","vehicle","container"]`) as a
  frozen pointer to where a value-stack (coins/gems/jewellery) or a container lives.
  `id` is the carrier/container `instance_id`; None for person-level buckets. Moving
  the container moves its contents for free — no per-item bookkeeping.
- **Containers** — `Container` catalog variant (`item_type: container`,
  `capacity_cn`, `weight_multiplier`) + per-instance `ContainerInstance`
  (`instance_id`, `catalog_id`, `location: StorageLocation`) on
  `CharacterSpec.containers`. Container's location may be carried/stashed/animal/vehicle —
  never "container" (no nesting). Carried containers contribute `own_weight +
  int(multiplier × raw_contents)` — a Bag of Holding (×0.06) at 10 000 cn weighs
  600 cn. Container contents now include coins/gems/jewellery stowed inside (counted
  via container, not as top-level treasure). Capacity uses raw item weight.
  `move_container(spec, id, dest)` in `storage.py`. UI: inline collapsible rows,
  button/dropdown-only.
- **Movement engine** — `aose/engine/storage.py` is the single movement vocabulary
  and the single front door for all owned-thing movement. Public API:
  `move_thing(spec, category, ref_id, dest, *, count=None, src=None, data=None)` —
  dispatches on `category` (`item`, `container`, `coin`, `gem`, `jewellery`, `magic`,
  `enchanted`, `ammo`, `source`). Also: `add_item` (the single stackable-aware add
  front door — `add_item(spec, catalog_id, count, loc, data)` appends or merges into
  an existing same-`catalog_id` stack at `loc`, used by buy/grant/kit so the merge rule
  lives in one place), `consume_item(spec, instance_id)` (removes exactly one unit from
  a stacking item and prunes the stack at zero, clearing any weapon's `loaded_ammo_id`
  when its last ammo is spent — searches the PC world then every retainer world),
  `move_container`, `move_coins`, `add_coins`, `convert_coins`, `move_valuable`. All
  mutate `spec` in place. `StorageError(ValueError)` routes to HTTP 400.
- **World-aware container resolution** — a container's contents and capacity are read
  in the *world that owns the container*, not always the PC's. `_container_owner(spec,
  container_id, data)` finds whether a `StorageLocation(kind="container")` target lives
  in `spec` or in some `retainer.spec`, and returns that owning spec; capacity checks
  and content listing run against it, and a cross-world move (PC item → a
  retainer-owned backpack, or back) lands the item in the destination's owning world.
  A whole item keeps its `instance_id` across worlds (a new one only if the PC or a
  retainer already uses it; a split-off part always gets one), so weapon loadouts
  survive lending gear to a retainer; whole ammo leaving a world unloads its weapons.
  This is what fixed bug 3 (`no container with id` / over-fill counted against the wrong
  world). The container itself obeys the same invariant: `move_container` between the
  PC's and a retainer's spec takes its contents across with it
  (`take_container_contents` + `_land_contents`, merging stacks, unloading weapons left
  behind), `sell_container` checks emptiness with `holdings_count` in the owning spec
  (coins included) and pays the owner, and its `drop` discards the contents with the container — nothing
  is ever left pointing at a container its spec no longer holds. `_check_capacity(spec, dest, added_cn, data)` is the single
  capacity gate: validates container/animal/vehicle load against the resolved owner;
  skips when `dest.kind` is `carried`/`stashed`/`retainer` or when `data is None`.
  `location_load_cn(spec, loc, data)` is the shared carrier-load helper used by both
  `_check_capacity` and the encumbrance container loop. The old per-category helpers in `shop.py`
  (`stash`/`unstash`/`stow`/`take_out`/`stash_container`/`unstash_container`) and
  the companions load/unload helpers (`load_onto_animal` etc.) are deleted; every
  move goes through `move_thing`. HTTP front door: `POST /inventory/move` (character
  sheet) and `POST /wizard/{id}/inventory/move` (wizard). Imports only models +
  currency — no cycle risk. `encumbrance` ↔ `storage` cross-imports stay
  function-local to avoid cycles.
- **Stackable gear** — `AdventuringGear.bundle_count: int = 1`. `buy_item()` grants
  `bundle_count` units for one price (auto-merges into an existing carried stack);
  `add_free_item()` grants one bundle free. Sell removes 1 unit, returns
  `int((cost_gp / bundle_count) / 2)`; refund removes a full bundle, returns
  `cost_gp`. Gear data is book-faithful. How gear weighs is the profile's
  `GameProfile.misc_gear_cn`: OSE's is a flat **80 cn** (PB p221) for any loose
  `AdventuringGear` carried, so OSE's per-item gear `weight_cn` is dead data and
  is not fabricated. `misc_gear_cn: null` (Dolmenwood, DPB p148's standard; user
  decision D4) counts each item's weight × count instead, so Dolmenwood gear has
  per-unit weights with `bundle_count` (candles 2 cn × 10, torches 10 cn × 3).
  The detailed encumbrance description names the pack's rule: "miscellaneous gear as
  a flat 80 cn" under a number, "gear weighed item by item" under null.
- **Gear that is also a weapon** — `AdventuringGear.weapon_profile: GearWeapon | None`
  (`{name, damage, size, qualities}`, qualities as a weapon's). `as_weapon()` builds
  the `Weapon` it can be used as; the loader validates its qualities like a weapon's.
  `attacks.py` gives one row per kind while one is on the character's person (carried
  loose or in a carried container; gear has no hand slot), unless the kindred bar
  refuses its size; its item card adds an "As a weapon" line. Dolmenwood's flaming
  torch, holy water and burning oil use it (DPB p116, p118); OSE's are plain gear.
- **Encumbrance** (`aose/engine/encumbrance.py`) — two AOSE-faithful cn modes, plus
  the slot mode below.
  **Basic** = `_BASIC_TABLE{(armour_cls, carrying_treasure)} → move` (over-1600
  treasure → immobile; `CharacterSpec.carrying_treasure` toggle). **Detailed** =
  single-axis by total weight (bands 400/600/800/1600 → 120/90/60/30/0'); total =
  `treasure_weight_cn` + `equipment_weight_cn`. Encumbrance counts only **Carried**
  coins and valuables (not stashed, not on carriers). Container weight calculated via
  `location_load_cn(spec, carried_loc, data)` from `storage.py` — same helper used
  by `_check_capacity`, so container load is a single definition. Magic items band on
  `banding_weight_cn` (raw − `carry_capacity_bonus`) while displaying raw carried
  weight; enchanted armour weighs half. `EncumbranceTable` reshaped accordingly.
  Basic mode reads `medium` armour as heavy (`armor_movement_class` keeps its
  three values).
- **Encumbrance (Slots)** (CC2 pp28-29; `aose/engine/slots.py`) — the third
  `RuleSet.encumbrance` value, `"slots"`, offered as an optional rule. The pure
  maths lives in `slots.py` (imports `models`, `items`, `magic`, `ability_mods`;
  `storage`, `equip`, `shop`, `companions`, `encumbrance` and `sheet/view.py`
  import it; it holds no number and no game id, every figure is
  `data.game.slot_encumbrance`). Invariants:
  - **Counting.** `unit_slots` gives an item's cost: its own `slots`, else `tiny`
    (0), else the profile's `bulky` cost for a `bulky` item (when the profile
    sets one), else the profile's category cost (ammunition 0, magic rings 0), else
    armour by weight class (`Armor.weight_class` from `movement_impact`, which
    gains `medium`), shield, two-handed weapon, `default`. `slot_bundle` or the
    profile's `bundle_size` makes a stack count per bundle (`stack_slots`:
    1 torch is 1, 4 are 2; stacks split across containers count per stack).
    Coins and gems pool per place as `ceil((coins + gems) / coins_per_slot)`;
    jewellery is `jewellery` a piece.
  - **Equipped and packed.** Equipped is everything carried outside a container
    in use (worn, held, loose, an unused pack); packed is the contents of carried
    containers in use, which count 0 themselves unless bulky (a chest in use
    costs `bulky`). A container whose catalogue `contents_equipped` is on
    (Dolmenwood's belt pouch, DPB p149) adds its contents to equipped instead
    of packed (`carried_load`). Stashed, animal, vehicle and retainer places
    never count for the PC.
  - **Bag of holding (Call 25).** Inside a container whose catalogue
    `weight_multiplier` is below 1, contents count `ceil(slots x multiplier)`;
    `container_slots` is the one function for a container's fill and is used by
    the load, capacity checks, placement and the sheet.
  - **Movement.** `slot_movement` is `movement[max(equipped band, packed band)]`,
    0 past either last band. The optional `slot_str_modifier` rule adds the STR
    modifier (negatives too) to every packed band's upper limit. Race base
    movement and `carry_capacity` are ignored; `weakened` still halves it.
    `encumbrance_table` returns None in slot mode (no cn bar).
  - **Placement.** `storage.landing_location` (called by `acquire._apply` and by
    the wizard's `quick_equipment.place_kit`, which adds unheld containers first so
    the kit's backpack takes the stack) puts new gear in the first carried
    container with a `stow_priority` and room (lowest priority, then acquisition
    order), else loose. Room is judged by a trial `add_item` on a copy, so a stack
    tops up a partial bundle before a container is skipped.
    `landing_location_for(spec, collection, thing, data)` does the same for a
    thing that is not a catalogue stack: spell books, scrolls and grimoires
    (`spell_sources`) are stowed like other gear. Weapons, armour, shields,
    barding (`AnimalArmor`), ammunition and enchanted or equippable magic items
    land at carried. Nothing is swept into a container bought later and no stack
    is split. Containers already go into use when acquired (the one exception is
    a `held` container with no free hand).
  - **Capacity.** In slot mode a container is capped by `slot_capacity` alone,
    by a trial on a copy (`storage._check_slot_capacity(spec, dest, data,
    mutate)`, shared by `move_thing` and `party_stash.withdraw`); `capacity_cn` is
    not enforced (`location_policy` returns None for it). A move is refused only
    when the container is over capacity after the trial and its fill went up, so
    a container already over (filled before the character switched to Slots)
    still takes what adds nothing, such as a tiny item or a torch that tops up a
    partial bundle. OSE containers leave
    `slot_capacity` unset (the referee judges).
  - **Bulky items.** When the profile's `bulky_stowable` is off (Dolmenwood),
    the same trial in `_check_slot_capacity` refuses any move that adds a
    `bulky` item to a container ("A {item} is bulky: it can't be stowed in a
    container."), and `landing_location` never stows one. Only in slot mode:
    under weight they stow as before. OSE leaves `bulky` unset and stowable.
  - **Dolmenwood's table** (DPB p149): equipped bands to 10, armour light 1 /
    medium 2 / heavy 3, bundles as bought, no free category (ammunition is
    `slot_bundle: 20`, missile weapons `slots: 1`), sacks fill a hand, bulky 2.
    Weight stays its standard (`dw_standard`); slots is an option.
  - **Hands.** When the profile's `held_containers_fill_hand` is on (OSE off),
    a `held` container in use fills a hand: `equip.hands_in_use` and `free_hands`
    count it, `validate_wield`, `use_as_container`, `move_container`,
    `party_stash.withdraw` and acquisition refuse or land it loose when no hand
    is free (`storage.check_free_hand`; `storage.held_container_lands_loose` is the
    yes/no, which `place_kit` asks last, after the weapons and shield have taken
    their hands). The check runs against the world the
    container goes to, whenever it goes to that world's carried place: PC to
    retainer and retainer to PC alike, each by its own spec and mode.
  - **Barding.** Barding stays carried when bought, and `assign_armor` and the
    card's armour options take it from anywhere in the PC's own world that is
    not on another carrier (carried, stashed, inside the PC's containers, or
    already on this animal), one off a stack.
  - **Carriers.** Animals and vehicles keep their cn thresholds: load is worn
    barding (or mounted ship weapons) in cn plus `carrier_slots x
    carrier_cn_per_slot`; the item figures ride on `AnimalStatus.slots` and
    `VehicleStatus.slots` (`CarrierSlots`). Move-target "over" labels read in
    items; the `over_by_cn` key is unchanged.
  - **Item data.** `ItemBase` gains `slots`, `tiny` (not with `slots`) and
    `slot_bundle` and `bulky` (not with `tiny`); `Container` gains `slot_capacity`,
    `held`, `stow_priority` and `contents_equipped`. The loader refuses a bulky
    item in a pack whose slot table has no `bulky` cost.
    These are plain fields, always dumped; shop, detail and acquisition payloads
    list their fields explicitly, so none leaks. CC3 bulky gear counts by analogy
    with CC2's 10' pole (Call 24): `ladder_10ft` 2, `barrel` and `tent` 3.
  - **Not covered.** Award previews stay in cn. A retainer card is a full
    sheet under the retainer's own ruleset, so it counts slots, and its kit is
    placed as a player's (`apply_kit`, Ruling A66).
    DPB p149's "cannot be stowed" is bulky items only (barrel, casket, chest,
    10′ pole): a two-handed weapon costs 2 slots and stows like any other item.
    "One backpack worn" and "up to two sacks" aren't enforced (only free hands
    limit the sacks), nor is "bulky items require two hands to carry": a carried
    chest fills no hand. A held container with no free hand is packed away
    unused (`storage.loose_container_location`, the stowing containers first,
    else carried), in the kit and in acquire. Gear with `slots: 0` (DW clothing,
    worn) is never auto-stowed.

---

## Currency, treasure & valuables

- **Located coin stacks** — `CharacterSpec.coins: list[CoinStack]`. Each
  `CoinStack(denom, count, location: StorageLocation)` is at most one stack per
  `(denom, location)` — empty stacks are pruned by the movement engine.
  `aose/engine/currency.py`: `DENOMINATIONS`/`RATES`,
  `carried_coins`, `total_value_cp`, `total_value_gp` (all locations, for wealth
  readout), `coin_count(carried_only=True)` (encumbrance weight — Carried bucket
  only), `convert_amount` (pure: raises `CurrencyError` on non-whole result). Routes:
  `/coins/add` (grants into a location), `/coins/convert` (per-stack conversion),
  `/inventory/move-coins` (transfer between locations). A coin outside the game's
  currency (`data.game.currency`) can't be made: `/coins/add` with a positive
  count and `/coins/convert` to such a coin answer 400 (`_require_coin_of`) and
  write nothing. Dropping one or converting one away stays allowed, so a stray
  stack can be cleared.
- **Shop spend** — `shop.spend(spec, cost_gp)` debits **Carried** coins only,
  lowest-denomination-first. Tries exact payment first; if unavailable, pays the
  smallest whole-gp overshoot and returns change in gp. Raises `InsufficientFunds`
  (HTTP 400) when total carried value < cost. `buy_item`/`add_free_item`/`sell_instance`/
  `sell_container` are spec-mutating helpers that operate on `spec.items` (and
  `spec.containers` for containers). `sell_instance` is instance-keyed; the old
  catalog-keyed `sell_item`/`sell_from_stash` have been deleted.
- **Treasure weight** — gems 1 cn, jewellery 10 cn (**Carried only** — stashed /
  on-carrier treasure adds zero to PC encumbrance). Carried treasure magic items:
  potions 10 / wands 10 / rods 20 / staves 40 / scrolls 1, derived by category +
  id-prefix in `treasure_item_weight`. Magic items, enchanted gear, and ammo are also
  **Carried-only** for encumbrance: only instances at `StorageLocation(kind="carried")`
  or stowed inside a carried container count toward PC load.
- **Gems & jewellery** — `GemStack` + `JewelleryPiece` each carry a
  `location: StorageLocation` (default Carried). `add_gem`/`add_jewellery` accept an
  optional `location` param. `valuables_weight_cn` counts only Carried gems/jewellery.
  `total_value` sums all locations (for the wealth readout). `total_wealth_gp` (in
  `valuables.py`) = `total_value_gp(spec)` + `total_value(spec)`, excluding retainers
  (they own their own purse). Route `/inventory/move` re-homes gem stacks
  (merging same-value/label stacks at destination) or jewellery pieces via `move_thing`.
- **Top-level inventory groups** — `sheet.inventory_groups: list[TopLevelGroup]`
  (Carried, Stashed, one per animal, one per vehicle, one per retainer) with
  `loose`, `coins`, `treasure_gems`, `treasure_jewellery`, `containers`, `magic_items`,
  `enchanted`, `spell_sources`, `ammo` sub-lists, plus rich display lists
  `equipped_attacks` (AttackProfile), `equipped_worn` (EquippedRow), `equipped_magic`
  (MagicItemView). `magic_items`/`enchanted`/`ammo` are **location-bucketed**: each
  group contains only the instances whose `StorageLocation` matches that group's owner.
  Container views (`ContainerView`) additionally carry `stowed_magic`, `stowed_enchanted`,
  `stowed_ammo`, `stowed_coins`, `stowed_gems`, `stowed_jewellery`, `stowed_spell_sources`
  sub-lists for pointer types stored inside that container. Each group carries an `OwnerCaps` descriptor
  (`has_equipped`, `can_wield`, `can_stash`, `class_filter_equip`, `bucket_label`) that
  drives the three-section pane layout (Equipped · Coins · Carried/Stowed) without any
  per-owner template branches. `build_inventory_groups(spec, data)` in
  `aose/sheet/view.py` builds this. `sheet.total_wealth_gp: int` for the wealth
  readout. The inventory box is the single interaction hub: every owned-item action
  (equip/unequip, stash/unstash, move, use-as-container) is performed from here;
  `use_as_container(spec, owner, item_id, data)` in `aose/engine/storage.py` promotes
  a loose Container string to a `ContainerInstance`. The box renders as a collapsible
  accordion (one `<details class="inv-pane">` per group, Carried open by default).
  Spells / Mental Powers / Innate Abilities in a full-width `.spells-fullwidth` grid
  below. The Possessions accordion lists the PC's own locations only (Carried,
  Stashed, each animal/vehicle — carriers always, even empty, with a `card ☞`
  header link); a retainer's group renders on their own sheet instead (see
  Companions & Holdings). All container/item/pointer-type moves go through the
  single route `POST /inventory/move`. Retainer containers are handled via
  `_find_container_anywhere` (searches `spec.containers` then all
  `retainer.spec.containers`). Per-item modals (`pages/sheet/ItemModal.svelte`)
  expose **Sell ▾ + Drop** for the person buckets (carried/stashed) on top of the
  gated equip/move actions; carrier & retainer loose rows keep Move + their gated
  equip only.
- **Coin / gem / jewellery modals** — coin stacks, gem stacks, and jewellery pieces
  in the box are **clickable → per-stack modals** (`CoinModal` / `GemModal` /
  `JewelleryModal` in `pages/sheet/`), rendered for every group (a retainer's too) by
  `InventoryModals.svelte`. Coin modal: Convert ▾ (`/coins/convert`), Move ▾ (`/inventory/move`),
  Adjust / Drop-all (`/coins/add`, signed). Gem modal: Sell one / Sell all
  (`/gems/sell`, `/gems/sell-all`), ±1 (`/gems/adjust`), Move ▾ (`/inventory/move`),
  Drop (`/gems/remove`). Jewellery modal: Mark damaged/intact
  (`/jewellery/toggle-damaged`), Sell (`/jewellery/sell`), Move ▾, Drop
  (`/jewellery/remove`). All Move controls use the unified `ActMove.svelte`; destination list comes from `move_targets(spec, data)` (a flat
  `[{kind, id, label}]` covering all carriers + containers + stash). Magic item modals
  also gain Move ▾ for unequipped/stowed items. Coin weight still appears only for
  Carried; the pane summary bar shows a `count denom` inline tally. The wizard box
  passes `manageTreasure={false}` to `InvPane.svelte` (no draft-scoped treasure routes), so
  its treasure rows stay non-clickable. A retainer's treasure (in `retainer.spec`)
  uses the same routes: `loc_kind="retainer"` / the gem's own id resolve to their
  world (see Retainers engine).
- **Action dispatcher** — `aose/engine/inventory_actions.py` is the single code path
  for equip/unequip/sell/charge/note across all three item substrates (`item` plain,
  `enchanted`, `magic`). The five POST routes `/inventory/{equip,unequip,sell,charge,note}`
  (plus `/inventory/move`) are registered on both the character-sheet router and the
  wizard router; the old `/equipment/equip|unequip|equip-magic|…|equip-enchanted|…`
  routes have been deleted. Forms post `category` + `instance_id` (+ `mode`/`op`/`note`);
  the dispatcher branches on `category`. `consume_item` has its own `POST
  /inventory/consume` route (remove one unit of a stacking item). A contract test
  (`tests/test_inventory_box_contract.py`) guards the rendered-form↔route field contract so
  the silent-404 class of bug cannot recur; it also asserts that every per-instance
  action form rendered for container/animal/retainer contents carries a **non-empty**
  `instance_id`/`item_id`/`denom` (the regression guard for the bug where a contents row
  submitted `no item instance ''`).
- **Single per-instance row + `StackActions` component** — `_instance_row(inst, data, …)`
  in `aose/sheet/view.py` is the *one* function that builds a per-instance row view; the
  same source feeds loose rows, carrier/retainer rows, and container contents, so equip
  eligibility and action wiring are defined once. On the client side, `pages/sheet/StackActions.svelte`
  is the canonical stackable UI: one qty number-box bound into the hidden `count` of
  the chosen action, then a Move dropdown (auto-submits) plus
  optional Sell / Drop / Consume forms. Items, ammo, coins, and gems all render through
  it — there is no per-substrate stack UI. **Known boundary:** gems support move-by-count
  through `StackActions`, but `/gems/sell` still sells the whole stack (the route takes
  no `count`), so gem sell-by-count is not yet wired.
- **Party stash (hosted campaigns)** — one shared stash per campaign, open to
  every character assigned to it while the campaign is active; the personal
  Stashed bucket is unchanged. Row `party_stashes(campaign_id, contents,
  revision)` holds a `PartyStash` (`aose/models/party_stash.py`: the seven
  owned-thing lists; top level at `kind="stashed"`, contents keep their
  container pointer); `party_stash_log` is the party's who-moved-what ledger.
  `aose/engine/party_stash.py` `deposit`/`withdraw` move things whole between a
  `CharacterSpec` (the PC's own world only — never a retainer's) and the stash:
  identification/appearance/charges travel with the thing, stacks split/merge
  on the movement engine's key, a container carries everything pointing at it,
  withdrawals pass the usual capacity checks, and every check runs before
  either side mutates. `aose/campaigns/party_stash.py` (`PartyStashService`)
  resolves the character's own active assignment (the client never names a
  campaign), then reads character + stash under one write transaction and saves
  both or neither; the stash row updates only at the revision it was read at.
  Dupe safety rests on that plus the hosted middleware's `BEGIN IMMEDIATE` and
  stale-revision 409 (double-submits), and a thing someone else already took is
  a 409 (`GoneError`). Withdrawals save through `save_character`, so campaign
  content policy applies as for awards. UI: "Party stash" joins `move_targets`
  (`POST /inventory/move` with `dest_kind=party` deposits, `src_kind=party`
  withdraws; `src_id` names a stash container); `sheet.party_stash` renders via
  `party_stash_group(stash, data, ruleset=)` (`view.py`, disguised, notes
  dropped; `stash_world(stash, ruleset=)` builds the stand-in character under
  the campaign's own ruleset, so another game's sheet builders read its rules;
  GM identify and stash awards do the same) in `InvPane` with
  Move-only overlays (`PartyStashModals`/`PartyThing`). The campaign roster
  lists it (true names for the referee) with the ledger; only the referee can
  identify there (`POST /campaigns/{cid}/party-stash/identify`). Every deposit,
  withdrawal, identify and stash award (or its reversal) notifies every member
  live (`kind: stash`; see Front end — Live campaign events); a page that missed
  the event catches up (see Front end — catch-up). The stash holds possessions
  too (`other_possessions: list[str]`, free-text; only companions are refused), and
  the referee can award *to* it (see Campaign management — Play actions): coins land
  at the top level, lines apply through `acquire.apply`, and `log_stash` writes the
  party-ledger line as "The referee" (disguised, like any member-visible text).
- **Move-route robustness** — `_loc(kind, id)` in `routes.py` builds the
  `StorageLocation` for `POST /inventory/move` (and `/coins/add`, `/coins/convert`),
  mapping a bad/empty kind to HTTP 400 (Pydantic `ValidationError` would otherwise
  surface as 500). The single `move_thing(spec, category, …)` dispatcher in
  `aose/engine/storage.py` handles all owned-thing categories (`item`, `container`,
  `coin`, `gem`, `jewellery`, `magic`, `enchanted`, `ammo`).
- **Shared action controls** — `pages/sheet/ActMove.svelte` (move form over the flat
  `move_targets` list from the sheet's `inv` context; auto-submits on pick, or a count
  box + Move for stackables) and `MoveDest.svelte` (the destination picker). One-shot
  buttons and ±1 steppers are plain inline forms. Button sizes follow a CSS scale: `.btn` (modal default 10px), `.btn-inline`
  (row/inline-form 9px), `.btn-tool` (toolbar 9px, light-on-dark), `.btn-cta` (wizard
  CTA 11px); `.btn.tool` is aliased to `.btn-tool` for call-site compatibility.

---

## Identity: languages, literacy, secondary skills, age

- **Language registry** — `LanguageData.names: dict[str, str]` maps every id to
  its book-authoritative display name; `display_name(id, lang_data)` does registry
  lookup with a title-case fallback. `data/<game>/languages.yaml` `additional:` is a list
  of ids.
- **Granted languages** — `granted_languages(spec, data)` walks race features (all)
  and class features (level-gated) collecting `feature.mechanical["languages"]`
  ids (gnome burrowing-mammals tongue, druid's `druidic`). Granted tongues appear
  in the known list but never in the INT-pick learnable list; the wizard shows them
  under "Granted:".
- **Barred languages** — `Race.barred_languages` (elf, grimalkin and woodgrue
  bar `liturgic`, DPB p27). `available_additional(..., barred=)` leaves them out
  of the Identity step's picker, and `validate_languages` refuses one first
  ("Elf can't learn Liturgic."). Data, not a check on creature type.
- **Kindred size and type** — `Race.size` (`small | medium | large | None`) and
  `Race.creature_type` (display text: "Mortal", "Fairy", "Demi-fey"; DPB p16).
  The sheet carries `race_size` ("Small") and `race_creature_type`, omitted at
  None, and the record sheet shows "· Small Fairy" after the kindred name. Size
  also drives the weapon bar (see "Attacks & ammunition"). Height and weight
  stay in each kindred's text in Phase 2 (user decision D7; the engine has no
  height or weight).
- **Alignment tongue** — derived, never stored: `known_languages` /
  `validate_languages` take an alignment whose tongue is known, or `None` for
  none. Callers pass `tongue_alignment(alignment, ruleset)`, which is `None` under
  `RuleSet.no_alignment_languages` (PB p23) — sheet, divine-scroll reading and the
  wizard's Identity step all drop the tongue; alignment itself is unaffected.
- **Literacy** — `literacy(spec, data)` reads the profile's bands
  (`GameProfile.literacy`, sorted INT thresholds; `literacy_at(int)`): OSE's are
  `illiterate` (INT ≤ 5) / `basic` (6–8) / `literate` (≥ 9), Dolmenwood's
  `basic` below 6 and `literate` from 6 (DPB p23). `mechanical.illiterate_below_level`
  forces illiterate until that level (barbarian: `2` → illiterate at level 1
  only). Broken speech likewise reads `GameProfile.broken_speech_at` (OSE: INT 3;
  Dolmenwood: none) through `broken_speech(int, profile)`.
- **WIS magic-save modifiers** — `wisdom_save_modifiers(spec, data)` builds
  synthetic `Modifier`s from effective WIS: unconditional on `save:spells`/
  `save:wands`; conditional (`magical`) on `save:death`/`save:paralysis`; never on
  `save:breath`.
- **Secondary skills** — `SecondarySkillEntry` (`{name, weight≥1, roll_twice}`),
  `data/<game>/secondary_skills.yaml` is the exact d100 table (loader validates the sum =
  100 and exactly one roll-twice). `aose/engine/secondary_skills.py`:
  `selectable_names` (excludes roll-twice), `roll(entries, rng)` (weighted; roll-
  twice expands to two distinct trades, never nests), and the press-at-a-time
  `roll_step(entries, history)` / `resolved(history)` the wizard uses (the d100 is
  a real recorded die). `CharacterSpec.secondary_skills: list[str]`. Roll-first:
  `GET /identity` never auto-rolls; each `POST /identity/skill-roll` rolls once
  into `draft["skill_rolls"]` (`{value, name, status: kept|roll_twice|reroll}`);
  "roll for two skills" asks for two more presses, and a repeat trade or a further
  roll-twice is shown struck and rolled again. `draft["secondary_skill"]` appears
  only once settled (strict locks it then; non-strict re-roll starts over). `POST /identity` requires the skill to be present before
  advancing; non-strict accepts a manual dropdown override.
- **Kindred backgrounds** (Dolmenwood, DPB p17, p19, p34–54) ride the same engine and
  the same `CharacterSpec.secondary_skills` (one entry). `Race.backgrounds:
  BackgroundTable | None` (`page`, `die` 20 or 100, `label` "Background", `entries`;
  its validator checks the weights fill the die, no roll-twice row and unique names)
  holds each kindred's table: d20 for breggle, elf, grimalkin, mossling and woodgrue,
  d100 for human (the phase-1 note's "d20" was wrong). `secondary_skills.table_for(race,
  data, ruleset) -> SkillTable(entries, die, label, optional)` picks the kindred's table
  (`optional=True`, shown whatever `RuleSet.secondary_skills` says), else the pack's d100
  table when the rule is on (`optional=False`), else None; a kindred-class uses its
  kindred's table. The rolls press 1d(sum of the weights). The identity step shows the
  table's label ("Background", "Roll background", "Choose a background"; OSE keeps
  "Secondary Skill" and "Roll skill"); an optional table may be rolled, chosen or left
  blank (`_identity_complete` waits only for a required one), and a hand pick is allowed
  under Strict until a roll, which then locks it. `draft["skill_table"]` (the owning race
  id, or `""` for the pack table; draft-only) lets `_drop_stale_skill` drop a background
  when the kindred changes, names shared between tables (Angler, Gambler) included. The
  sheet's `secondary_skills_label` (omitted at "Secondary skill") names it under
  Particulars. In a campaign with `secondary_skills` off, `content._kindred_background`
  admits a name from the character's own kindred table. Backgrounds are non-mechanical
  (DPB p17); names use the ASCII apostrophe.
- **Age and lifespan** (`aose/engine/age.py`, PB p30, DPB p32–55) — `CharacterSpec.age`
  (any character, editable on the sheet via `POST /character/{id}/age`; blank
  clears) and `lifespan` (never edited). The table is data: `Race.age_lifespan`
  (`{starting, lifespan}: {base, dice, times}`, years = `base + dice × times`, so
  an elf starts at 1d100 × 10 and a mossling's lifespan is 200 + 5d8 × 10) on
  the listed races; others never roll. A `lifespan: null` row is an immortal
  kindred (`is_immortal`; the Dolmenwood elf and grimalkin): `roll_lifespan`
  returns None, the Identity step shows "Lifespan: Immortal" with no roll
  button (the payload's `immortal`, `age_roll.lifespan_formula` None), the
  lifespan-roll route answers 400, and `post_identity` doesn't wait for one.
  Under `RuleSet.age_lifespan` a listed race's Identity step rolls the starting age
  (`POST /identity/age-roll`, recorded dice; strict: one roll, then locked;
  non-strict: re-roll or type over it) and `draft["age_race"]` ties the roll to its
  race (a race change, `_clear_after_race` or a race-as-class pick, drops it);
  otherwise the age is an optional typed number. `_age_rolls` checks completeness
  against the draft's game data (`data.races`, passed down from `game_data(request, draft)`). The
  lifespan is a separate roll (`POST /identity/lifespan-roll`, in the open, re-rollable,
  never typed) into `draft["lifespan"]`, tied to its race by `draft["lifespan_race"]`;
  both buttons show their dice formula. Under Strict Mode the lifespan roll is not
  offered (the endpoint refuses) — the whole draft reaches the browser — it is rolled at finalize, unrecorded (no tray dice). `lifespan_shown` gates the sheet's
  `lifespan`: rule on, listed race, a stored roll, and not Strict Mode unless
  `reveal` (the referee's campaign view). Export drops it under Strict Mode.
  Reaching it only marks `lifespan_reached`; nothing dies.

---

## Skills (d6)

A skill succeeds on a d6 roll at or above its *target*, so lower is better.
Carcass Crawler 1 p29 (D6 thief skills) and Dolmenwood p75 are the same system:
every skill starts at 1-in-6 (target 6), a character spends expertise points, each
lowering a target by one, and none goes past 5-in-6 (target 2). The engine is
`aose/engine/skills.py` (pure; imports models, the loader, `features` and
`sources` only; `level_choices` imports it, never the reverse). OSE ships it as the
CC1 optional rule `d6_thief_skills`, and uses it for every X-in-6 chance: everyone
hears noise and finds secret doors and room traps at 1-in-6 (PB p228–229, the
profile's `general`), and a race, class feature or choice that improves one or gives
one nobody else has (a dwarf's construction tricks, a bard's lore, a duergar's
stealth underground) grants it as a `skill:<id>` `set_max` (see "Granted chances"). Dolmenwood's skills are core: every
adventurer has Listen, Search and Survival (the profile's `general`), the hunter
and thief carry printed tables (DPB p69, p75), and the optional "Customising …
Skills" rules spend expertise instead (`skill_expertise`, below).

- **Data shapes** (`aose/models/skill.py`, pydantic only, so `game.py` and
  `character_class.py` can both use it).
  - **The profile block**, `GameProfile.skills: SkillRules`: `page`, `general` (the
    skills every character has; OSE's three chances of PB p228–229; a `granted: true`
    entry is a chance nobody has unless a modifier grants it), `base_target` (an unimproved skill, 6),
    `floor` (the best a target reaches, 2) and `display` (`chance` or `target`).
  - **The class block**, `CharClass.skills: ClassSkills`: `requires_rule`, `skills`
    (inline `{id, name}`; an id that is also general must carry the same name),
    `targets` (a printed table, level to skill id to target, with a level 1 row
    naming exactly the block's ids) and `expertise` (`SkillExpertise`: `start`,
    `per_level`, `floor`, `requires_rule`). A block needs a table or expertise. The
    rule names must be `RuleSet` bool flags (a `CharClass` validator), and
    `loader._validate_skills` keeps every target and expertise floor inside the
    profile's `floor..base_target`, gives one skill id one name across the general
    list and every class block, and refuses a `skill:<id>` modifier target (on a
    class or race feature, a feature-choice option or an item) that names no skill
    of the pack. Other modifier targets stay unchecked; skill ids are the pack's own.
- **Which blocks apply.** `blocks_in_force(spec, data)` is each of the character's
  classes whose block is present and whose `requires_rule` is None or applies
  (`sources.rule_applies`); `expertise_in_force` is the same test on the
  expertise's own `requires_rule`. `RuleSet.skill_expertise` (omitted at False)
  is one rule for every class that customises its skills (user decision D3):
  Dolmenwood offers it ("Customising class skills", DPB p58/p69/p75) and the
  thief's (4, +2 a Level) and hunter's (2, +1 a Level) expertise name it; OSE,
  the twin and the fixture pack pin it false. The fixture class `fx_prowler`
  still gates its expertise on `variable_weapon_damage`.
- **Targets.** `skills_detail(spec, data)` returns one `SkillRow` per skill, in
  first-seen order (class blocks in class order, then the profile's general skills),
  or None when the character has none. A general skill whose id is a column of a
  printed skills table in force (a percentile thief's Hear noise "1–2") gives way to
  that column.
  - **Granted chances.** A `granted` general skill starts one past `base_target`
    ("0-in-6") and has a row only when some modifier names it. When only conditional
    grants give it, the headline is the best of them and the row's `when` carries
    that condition ("3-in-6 underground"); Particulars prints it after the name. Race
    features, race-as-class features (which skip their linked race, so they carry
    their own), class features (by `gained_at_level`) and feature-choice options
    grant them. OSE's granted ids: `detect_construction`, `hiding`, `stealth`,
    `forage`, `hunt`, `lore`, `stone_murmurs`, `detect_magic_by_taste`. Dolmenwood's: `wayfinding` (the hunter's 3-in-6, DPB p69, Target 4). Chances
    printed as percentages (a halfling's 90% in woods) stay feature text.
  - A class skill's base target is `base_target − points` while its block's
    expertise is in force (the printed table is ignored), else the table row for the
    class level (the greatest key at or below it), else `base_target`.
  - A skill from several sources (two classes, or a class and the general list)
    takes the **lowest**, so best-of is built in.
  - Then the `skill:<id>` modifiers shape the headline in the saves order: the last
    unconditional `set`, then `add` (negated, so +1 lowers the target), then
    `set_min`/`set_max` in list order, and last the profile floor. A kindred's
    `set_max` is therefore "best of kindred or class". A conditional modifier is a
    breakdown line only; its note is the condition with `_` read as a space.
  - **Breakdown lines.** Every relevant modifier, of any op, is a `SkillLine`
    `{source, effect, conditional, note}`. `effect` is formatted on the server in
    the pack's display (`line_effect`): `add` "+1-in-6" or "Target −1", `set`
    "Target 5", `set_max` "Target 4 or better", `set_min` "Target 3 at best". So a
    kindred's best-of and Dolmenwood's "Survival 5 when foraging" (a conditional
    `set_max`) both show, with no engine change for Phase 2.
  - A row whose class spends expertise on it carries `start_display` (the
    unimproved `base_target`, "1-in-6"), so the overlay reads "Base 1-in-6 · +2
    expertise points → 3-in-6"; `base_display` already counts the points.
  - `next_display` is the headline with one more point; None when none can go in.
- **Display** (`format_target`). `chance`: `max(0, 7 − target)`-in-6, so a target 4
  is "3-in-6" and a penalised 7 reads "0-in-6" (only the floor bounds the
  headline). `target`: "Target 4". The same number either way; the engine holds
  only the `7 − target` conversion, and every figure is pack data.
- **Expertise earned** is `start + per_level × (level − 1)`, capped at
  `len(skills) × (base_target − expertise.floor)` (`expertise_earned`), so a
  character with nothing left to raise is owed nothing. A thief under CC1 has 4 at
  1st level and 2 more per level.
- **Spending.** `spend_point(spec, data, class_id, skill_id)` puts one point in
  `spec.expertise_points`, and raises `ValueError` (changing nothing) with "No skill
  points to spend for that class.", "Unknown skill." or "That skill is already at
  its best.", checked in that order. The route is `POST /character/{id}/skills/spend`
  (400 with the message), one point per POST from the Choices picker; there is no
  wizard step, so a new CC1 thief spends its first 4 points from the Choices seal.
  `level_choices.skill_capacities` is the capacity provider (see "Unspent-capacity
  mechanism"). In a campaign both the sheet's skills picker and the spend route
  follow the GM's canonical policy (`routes._skills_allowed`: the block's and the
  expertise's rule must both be on there), as the proficiency and talent pickers
  and repository do (Ruling A54); the route answers 400 "The campaign's rules don't
  allow new skill points." otherwise. Points already spent stay: the
  `d6_thief_skills` feature's `requires_rule` makes `derive_effective_rules` keep
  the rule for a thief who has reached it, so the GM turning it off grandfathers
  the thief (the override diff compares full dumps, as `RuleSet` leaves the rule
  out while off). Retainers have no picker:
  `spread_unspent(spec, data)` spends every remaining point, each on the raisable
  skill with the fewest points (ties in block order), at hire, at promotion and at
  retainer level-up.
- **`ClassFeature.excluded_when_rule`** hides a feature while that rule applies. It
  is read in `features.feature_applies` (ClassFeature instances only;
  `ChoiceOption.excluded_when_rule` keeps its offer-time meaning) and in
  `book.class_entry`, whose rule-less reference book still shows every feature. The
  field is validated against the `RuleSet` flags. Turning the rule on applies to
  existing thieves at once: their percentile features hide and their points are
  unspent, and nothing stored is invalidated.
- **Invariants.**
  - **No ids in the engine.** `tests/test_no_game_ids_in_engine.py` also forbids,
    in `aose/engine/` or `aose/sheet/`, every skill id in the OSE and fixture packs
    and the rule name `d6_thief_skills`, spelled as a string constant (or the last
    part of one, so `"skill:<id>"` counts), an attribute, a keyword argument, a
    parameter or a bare name. A pack skill id must not equal an engine attribute name;
    rename the data id if one trips it.
  - **Rows omitted while None.** `CharacterSheet.skills` and a spec's
    `expertise_points` leave every dump while None or empty (`OmitWhen`), so
    stored JSON is unchanged until the rule is used; see `docs/DEPLOYMENT.md` for
    the rollback. (Every OSE sheet now has the general chances.)
  - **Points are never taken back.** Energy drain leaves them (remaining is simply 0
    while earned is below spent), switching the rule off leaves them dormant, and
    there is no un-spend route.
- **The fixture pack** proves the Dolmenwood shape with invented `fx_` ids: the
  general skills `fx_listen`, `fx_search` and `fx_survival`, shown as targets;
  `fx_prowler`, with a 3-level table plus the gated expertise; and on `fx_kin` a
  `set_max` on `fx_listen`, a conditional `add` on `fx_search` and a conditional
  `set_max` on `fx_survival` (the foraging shape). The pack's
  `fx_standard` preset turns the stand-in on, so a table-only prowler needs
  `variable_weapon_damage=False`.
- **Hear noise and race (Ruling A57).** A demihuman's "Listening at Doors" feature carries a
  `set_max` on `skill:hear_noise` (value 5, 2-in-6), so a thief with the d6 rule shows the better
  of the skill and the racial chance (spending points only helps past 2-in-6). Data only; a
  race-as-class skips its linked race, so the grant never leaks.
- **Printed skill tables** (OSE's percentile class skills, PB p66 "Chance of
  Success"). `CharacterClass.skill_table: SkillTable | None` (`aose/models/skill.py`)
  holds the book's table as data: `name` (the ribbon), `page`, `feature` (the class
  feature that explains the skills; its header opens that feature's card),
  `excluded_when_rule` (a `RuleSet` flag, checked by the class validator: the
  thief's table yields to `d6_thief_skills`), `skills` (`TableSkill`: `id`, `name`,
  `short` as the book's column head, `roll` `percent`|`in_six`|`none`, `cap`) and
  `levels` (`{level: {skill_id: value}}`, a level-1 row required, every row naming
  exactly the skills; a later row holds until the next, as the book's "14+" does).
  `percent` is d% at or under the value, `in_six` 1d6 within 1..N (Hear noise's
  "1–2"), `none` a column read but not rolled (Assassination, a save penalty). `cap`
  is the most a roll may reach (pick pockets' 125% still fails on 100, so `cap: 99`),
  while the cell shows the printed value. `engine/skills.skill_tables(spec, data)`
  gives a `SkillTableView` per class at its Level, each cell formatted by
  `table_display` (`87`, `1–2`, `−2`); the sheet's `skill_tables` is left out of dumps
  when empty. Particulars draws each as a ribbon plus the book's two-row table
  (`table.sktab`, a Lvl column then one column per skill), each value a roll button
  (`kind=table`, see "On-sheet dice"). Classes with tables: thief, acrobat, assassin,
  barbarian, half-orc, mage, acolyte, ranger (Tracking), tiefling (grimoire), arcane
  bard, halfling hearthsinger, ratling, changeling. The feature text keeps the book's
  table too, for reading.

---

## Games (packs, profile, registry)

The app serves more than one game from one engine. Phase 0 built the seam, and
Phase 2a added the second pack, `data/dolmenwood/`: its profile, catalogue and
preset, the six kindreds, the fighter, hunter, knight and thief, and its weapons,
armour and gear. Phase 3a added the magician, bard, cleric and friar and the
arcane and holy spell lists (see "Spells, spell books & mental powers").
The hosted site serves each game on its own host (`AOSE_SITES`, see "Hosting & auth"). The
design is [the spec](superpowers/specs/2026-12-10-two-games-one-engine-design.md);
its errata blocks (after Phases 0, 1a–1c, 2a and 3a) list what each phase
settled, where it differs from the book, and what is parked.

- **Classes a kindred may take.** `Race.allowed_classes` (empty: any class) is
  enforced by `sources.class_allowed_for_race(class_id, race, ruleset)`, which
  the wizard's class step and the retainer layer share;
  `lift_demihuman_restrictions` lifts it. In Dolmenwood the elf, grimalkin and
  woodgrue list every class but the cleric and friar (fairies and demi-fey have
  no spiritual connection with mortal deities, DPB p37, p41, p53); their
  `no_clerics_or_friars` trait is the sheet's wording of the same bar.
  The class step's whole pairing gate is `sources.class_open_to_race(cls, race,
  ruleset, race_method, default_race_id)`: race and class chosen separately,
  no race-locked class and the race's list; race-as-class, the race the class
  gives (`race_for_class`), so a kindred-class (DPB p180) is its own kindred's
  only. Dolmenwood's five kindred-classes (`breggle`, `elf`, `grimalkin`,
  `mossling`, `woodgrue`, DPB pp180–189) are race-locked classes with their own
  stat blocks: none of the kindred's traits applies (the elf kindred-class's
  saves stand in for Magic Resistance), and each class carries its own grants,
  glamours and runes. A non-race-locked class taken as a kindred-class is a
  human (the default race). The enchanter is open to every kindred (A77: DPB
  p62's "occasionally a mortal" is flavour, not a bar).

- **Packs.** A game is a folder, `data/<game>/`, holding its YAML game data and
  a `game.yaml` (the `GameProfile`): `data/ose/` and `data/dolmenwood/`.
  `aose/data/loader.py` `GameData.load(data_dir)` loads one pack; `GameData.game`
  is its profile. No engine module reads another pack: everything that differs by
  game is data in the pack. A pack's starting kits are `quick_equipment.yaml`
  (`GameData.quick_equipment: KitData`), validated at load against the pack's
  items, classes and races (see "Starting kits"); an absent file means no kits.
  Its hiring tables are `retainers.yaml` (`GameData.hiring`, see "Phase B —
  Retainers"); an absent file means the uniform random hire.
- **Portraits.** A pack's portrait library is `data/<game>/portraits/`:
  `portraits.yaml`, an ordered list of `Portrait` (`aose/models/portrait.py`: `id`,
  `races`, optional `label` and `source`), and two WebP files per id, `<id>.webp`
  (600 × 900, the sheet) and `<id>.thumb.webp` (200 × 300, the picker).
  `GameData.portraits` keeps the manifest's order and `GameData.portrait_dir` the
  folder; the loader checks both files exist and every race is the pack's, and gives
  each a `version` (a hash of both its files). `tools/portraits.py --game <g>` builds
  the library from `import/portraits/<g>/*.png` (gitignored): centre-cropped to 2:3,
  the white paper made transparent (`white_to_alpha`, colour-to-alpha) so a picture
  reads as ink on the sheet's parchment with no CSS blend mode, and new ids appended
  with races read from the filename (`half-elf-female` is `half_elf`; a stem also
  covers ids that extend it, so `tiefling` is both tieflings). A portrait whose races
  all come from one non-core source carries that `source`, so the public view drops
  it; one left with no race in the view is dropped too, and the sanitizer copies only
  the kept entries' files. Portraits are cosmetic (`COSMETIC_FIELDS` in
  `aose/data/public.py`): a character whose pick the view lacks is not refused
  (`view_lacks`), it shows the race's default. To add portraits, drop
  PNGs in and rerun the tool; to change a race's default, reorder the manifest.
  `aose/engine/portraits.py` decides which one a character shows:
  `CharacterSpec.portrait`, else (unset, or no longer in the pack) the race's first
  portrait; a race with none shows "Choose a portrait", never another race's art.
  `aose/web/portrait_routes.py` serves `GET /portraits/{game}/{file}`, only a file
  the manifest names, of a game the request's registry reaches (the site's game and
  the user's packs, or the public view), with `Cache-Control: private,
  max-age=31536000, immutable` (URLs carry `?v=<version>`; signed in, the auth
  middleware keeps a route's own `private` cache header and marks everything else
  `private, no-store`), and stores a pick
  (`POST /character/{id}/portrait`). There is no upload and no gender field: the
  labels say who is shown.
- **The profile** (`aose/models/game.py`, `GameProfile`). Every field defaults to
  OSE's value. `payload()` is the block every page payload carries.
  What the profile drives:
  - `terms` (race, races, `a_race` "a kindred", prime requisite and
    `prime_short`, movement, `xp_adjustment` "XP" or "prime req.", and the
    demihuman method's `demihumans`, `race_class` and `race_class_summary`:
    "Non-human kindreds", "Kindred-class"): Svelte and Jinja wording.
  - `short_name` (`brand_name`): the plaque and page titles ("Dolmenwood
    Character Builder").
  - `movement_display` (`feet | speed`): "120′ (40′)" or "Speed 40".
  - `misc_gear_cn`: OSE's flat 80 cn for loose gear, or None to weigh each item
    (Dolmenwood; see "Inventory, containers & encumbrance").
  - `overland` (`miles | travel_points`): the sheet's overland figure, miles a day
    (movement ÷ 5) or Travel Points (Speed ÷ 5, DPB p147).
  - `basic_encumbrance_rows` (3) and `basic_encumbrance_columns` (2): the Basic
    encumbrance table's labels. OSE's `game.yaml` sets every one of these.
  - `literacy` (INT bands, `literacy_at`) and `broken_speech_at` (see
    "Identity").
  - `saves`: the sheet's save rows and their letters.
  - `magic_resistance`: the WIS save modifiers (which saves, conditional or not).
  - `ability_columns` and `adjustment`: the ability table and the adjust step.
    Each column has an `id` the front end keys on and an optional `short`
    caption.
  - `currency`: coin pickers, purse rows, campaign `denoms`, and the coin routes'
    400 refusal for a coin the game lacks (`_require_coin_of`).
  - `pinned_rules`: the rules the game fixes (see "Offered or pinned" below).
  - `core_source`: the id of the pack's own core book. Required in every
    `game.yaml` and a `core: true` entry of its `sources.yaml`; the loader stamps it
    on content that names no source and records it on each content object
    (`CoreTagged.core_source`), and the engine asks the object (`obj.is_core`),
    never the profile (see Content sources & optional rules).
  - `slot_encumbrance` (`SlotRules`): the slot table (equipped and packed bands,
    movement per band, item costs by kind and armour weight class, bundle size,
    coins per slot, `carrier_cn_per_slot`, `held_containers_fill_hand`, `bulky`,
    `bulky_stowable`). OSE's CC2
    values are the defaults, spelled out in `data/ose/game.yaml`. The loader's
    `_validate_slot_rules` checks it only when a pack writes the block. A pack
    without the rule carries an unused table.
  - Four slot terms on `terms` (`equipped`, `packed`, `slot`, `slots`): the
    labels the sheet and the slot modal use.
  - `skills` (`SkillRules`, `aose/models/skill.py`): the d6 skills block,
    `{page, general, base_target, floor, display}`. The defaults are OSE's (CC1
    p29), spelled out in `data/ose/game.yaml`. `_validate_skills` checks the class
    blocks against it. See "Skills (d6)".
  - `retainer_terms` (`RetainerTerms`): the shares a retainer may take, the
    party share unit, and any wage offers with their default (Dolmenwood's five,
    DPB p135). OSE's `game.yaml` spells out its half, full and no share. In the
    payload as `retainer_terms`. See "Phase B — Retainers", Pay.
  - The optional rules' parameters (Phase 4b, A85): `deaths_door`
    (`DeathsDoorRules`), `subdual` (`SubdualRules`), `training` (`TrainingRules`,
    copper) and `disallowed_gear` (`DisallowedGearRules | None`). One engine rule
    reads them, so a game's version of a shared optional rule is a block of values,
    not a new `RuleSet` field. The defaults are OSE's (PB p224, p241, p91), spelled
    out in `data/ose/game.yaml` with `disallowed_gear: null`
    (`test_ose_pack_profile_is_explicit`); Dolmenwood's are DPB p168, p25 and p119.
    See "Characters, leveling & play state" and "Attacks & ammunition".
  - `first_preset`: the built-in preset a game defaults to when the user has
    chosen none.
  - `xp_awards` (`XpAwardRules{monster_table, magic_item_xp}`, both true, spelled
    out in `data/ose/game.yaml`): whether campaign monster XP is priced from the
    Referee's Tome HD table or typed per foe, and whether the magic-item XP rule
    is offered. Dolmenwood sets both false (DPB p25; see "Campaign management").
  - `order`: with `AOSE_GAMES` unset, packs are ordered by `GameProfile.order`
    (then id), and the first is the default game.
  - `id`, `name`: the game's folder name and its display name.
- **`RuleSet.game`** records a ruleset's game (`"ose"` by default, so old files
  load as OSE). It is immutable: `ensure_same_game` raises `GameChangeError` on a
  change. Every character, draft, preset and campaign names its game through its
  ruleset (`campaigns.game` for campaigns).
- **Offered or pinned.** Each pack either offers a `RuleSet` field (its
  `optional_rules.yaml` catalogue binds it) or pins it (`game.yaml`
  `pinned_rules` fixes the value). Load fails unless every field other than
  `game` and the content fields is exactly one of the two, so a new OSE rule
  can't land without saying what it is in the other game. `training` and
  `high_level_play` are OSE-offered fields (PB p91, p93): any new pack must offer
  or pin both. `apply_pins(ruleset, data)` (`aose/data/games.py`) is the one
  function that puts pins in place (and switches off any catalogue rule a pin
  rules out); it runs at every entry point (draft snapshot, preset load and
  save, rules form parse, campaign policy, character load and import).
  `pinned_spec` does the same for a whole spec and its retainers, and
  `load_pinned(spec_json, data)` parses stored JSON (text or a mapping) and pins
  it. **Pins are written to storage** (user decision D5): every write saves the
  pinned spec. The character routes always did; the campaign `AwardsService`
  (awards, HP, training, identify, reversal: both sides of the comparison),
  `XpService` and `PartyStashService` now load through `load_pinned` or
  `pinned_spec` and save what they loaded, so a later lifted pin keeps the
  character's effective rule, and the hosted save guard no longer refuses a
  stash move on a pinned character. OSE pins only `skill_expertise`,
  `disallowed_gear` and `simple_spell_books`, each `false`, its default, so stored
  OSE data is unchanged. Neither moves
  a ruleset between games: a ruleset (or a retainer's) whose `game` isn't the
  pack's raises `GameChangeError` (a 409 at the routes), so code that builds a
  ruleset for a pack names its game (`RuleSet(game=data.game.id, ...)`).
  Because a pack never offers a pinned field, a rule's `requires` is judged with
  every pin seeded first, not only the offered choices: the rules form parser
  (`parse_ruleset_from_form`) and the built-in presets (`engine/presets.py`) do
  this, and the rule form's payload ruleset is pinned (`_ruleset_view_context`),
  so `RulesetFields.svelte` greys rules on the pinned values too.
- **Dolmenwood's catalogue** (`data/dolmenwood/optional_rules.yaml`) offers ten
  `RuleSet` fields, its groups in book order: Creating a Character (re-rolling 1s
  and 2s, buying equipment, Training, DPB p25; sub-par characters unbound), Classes
  (customising class skills, Simple spell books, p78; Quests in Fairy unbound),
  Equipment (Using disallowed weapons and armour, p119), Encumbrance (weight, basic
  weight, slots), Adventuring (referee procedures, unbound) and `dw_combat` "Other
  Combat Matters" (p168: Attacking with two weapons, Charging into melee, Death's
  door, Fighting in water, Invisible opponents, Missile fire into melee, Non-lethal
  attacks, as the book prints them; only the three with a `setting` are bound). Death's door, non-lethal attacks (`subduing`), two
  weapons and training reuse OSE's `RuleSet` fields (A85) with the game's profile
  blocks; `disallowed_gear` and `simple_spell_books` are new fields, omitted while
  false and pinned off in OSE and the fixture pack.
- **Values a pack doesn't offer.** `RuleCatalogue.unoffered: {field: [values]}`
  names the choose-one values a pack deliberately leaves out (Dolmenwood:
  `encumbrance: [none]`; DPB p148 has no "none"). `validate_catalogue`
  accepts a missing option only when it is listed, and refuses a listed value
  that an option offers, one outside the field's `Literal`, and a key that isn't
  a choose-one rule. `unoffered_values(ruleset)` finds them in a ruleset, and
  the rules form parser (wizard `/rules`, settings presets, campaign forms) and
  `/import` (character and retainers) refuse with 400 "This character uses rules
  Dolmenwood doesn't offer: encumbrance=none." (`unoffered_message`).
- **Content a pack lacks.** `GameData.has_bx_content` (from `bx_content.yaml`)
  hides the "Core content" choice in the rules form and its summaries when the
  pack has no B/X split.
- **The registry.** `Games` (`aose/data/games.py`) holds every loaded pack;
  `Games.get(game_id)` is the only way in and raises `UnknownGameError` for a
  game with no pack. `AOSE_GAMES` (comma-separated) says which packs are
  *available*, meaning new drafts, presets and campaigns may use them; the first
  is the default. Unset, every pack is available. `docker-compose.yml` sets it
  to `ose` on the hosted site; tests ignore it (`conftest` removes it).
  `app.state.games` is the registry; there is no global game data.
  `Games.names()` gives `{id: name}` without loading a pack through `get`.
- **Hosted availability and examples.** Example characters seed once per user
  and game (`seeded_games`, see "Hosting & auth"): a user is given the examples
  of every *available* game not yet recorded for them, so switching a game on
  later seeds its examples (Dolmenwood's is `examples/ysolde_fennick.json`) for
  users seeded before, once. Auth off, only available games' examples seed.
- **The game picker.** `game_choices(request)` (`game_context.py`) returns
  `[{id, name, new_url, settings_url}]` with several games available, else None.
  The index payload carries it as `games`, and New Character becomes a button
  opening an inline list of `/wizard/new?game=<id>` links; settings shows a
  "Game:" row of `game_url` links with `aria-current` on its own game. With one
  game neither appears, so OSE-only sites look as before. The app root carries
  `data-game-id`.
- **Reaching a pack from a route** (`aose/web/game_context.py`):
  - `game_data(request, subject)`: the one way to game data, with one
    exception: the character index reads the registry directly per card
    (`games.for_ruleset`), because a list of characters from several games would
    raise `MixedGamesError`. The payload and `render()` read the recorded game
    back through `request_game_id`. `subject` is a
    character, draft, ruleset or game id; its game decides the pack. The first
    call records the game on the request.
  - `MixedGamesError`: a request is about one game; a lookup for a second
    raises this (a 500, a programming error).
  - `query_game(request)`: the `?game=` of a URL, 404 "No such game." if the
    site doesn't offer it.
  - `game_url(request, path, game_id, **params)`: adds `?game=` only off the
    default game, so OSE's URLs are unchanged.
  - `listed_game_id(request, game_id)`: the game itself if the site offers it,
    else the default game; what a link to a game's settings or campaigns pages
    names, since an unavailable game's pages 404.
  - `NO_GAME_MESSAGE`: what a character or wizard draft of a game with no pack
    here answers (a 404).
  - `request_game_id(request)`: the game the request recorded, else the default;
    the payload and `render()` read it back and never raise.
- **Three refusal cases.**

  | Case | What happens |
  |---|---|
  | **Unavailable** (loaded, not in `AOSE_GAMES`) | No new drafts, presets or campaigns. Existing characters and campaigns still work (a campaign's pages keep opening, Ruling A89), but an import naming it answers 400, writing nothing. The campaigns list links the campaign (its page opens), tagged "Game not available here", with its exit button (see "Campaign management"). It takes no new players: a join request or an approval answers 409 with the reason (Ruling A100). |
  | **Unloaded** (no pack) | Characters 404 with `NO_GAME_MESSAGE`, and the list card says "Game not available on this site". Wizard drafts 404 with `NO_GAME_MESSAGE` on every step, finalize included (`wizard._load`); cancel never loads the draft, so it stays open. Presets 404 with `PRESET_NO_GAME_MESSAGE`. Campaigns 404 with `UNLOADED_GAME_MESSAGE`, except the exits (leave, withdraw, archive, remove a member), which stay open; the campaigns list shows the campaign unlinked and tagged, with Archive or Leave. |
  | **Unknown** (not a game at all) | An import naming a game outside the registry answers 400. |

- **The payload `game` block** (`spa.py`): `{id, name, short_name,
  movement_display, ability_columns, terms, saves, currency, skills}` from the
  request's game (`GameProfile.payload()`; `ability_columns` is `{STR: [{id,
  label, short}]}`; `skills` is `{display, general}`, and no component reads it
  yet), plus `urls`: `settings`
  and `campaigns`, that game's pages built with `game_url` (through
  `listed_game_id`, so the default game's when the game isn't offered). The
  client keeps it as `app.game`. Svelte components read `app.game.terms` and
  `app.game.currency` (through `coinIds()`); links to game pages (the plaque's
  Settings and Campaigns, the wizard's preset and rules steps, the campaign
  pages' Campaigns link) read `app.game.urls`, never a hard-coded game. Save
  labels reach Svelte through `sheet.saves`, built from `data.game.saves` in
  `sheet/view.py`; only the Jinja print/share sheets read `game.saves`
  directly. See "Front end".
- **Guards.** `tests/test_no_game_ids_in_engine.py` parses `aose/engine/` and
  `aose/sheet/` and fails on any game id string constant: behaviour differs by
  data, not by id. It also forbids every kindred and class id of a non-OSE
  pack (plus a seed list of Dolmenwood ids). `tests/test_golden_sheets.py` holds
  golden OSE sheet snapshots (`tests/golden/`): every OSE sheet is byte-for-byte
  what it was before the seam, apart from deliberate, reviewed changes.
  `tests/test_golden_dolmenwood_sheets.py` does the same for Dolmenwood
  (`golden_dolmenwood_specs`: each kindred × class at Levels 1 and 5, a Level 15
  fighter, a human thief with expertise spent, and a Level 3 fighter's company of
  three retainers rolled with `random.Random(key)`: townsfolk on Mean, a magician
  with its premade book, an elf enchanter on Decent; fixed rolls), with book values
  spot-checked beside it. The generator skips every pair the wizard's class
  step refuses (`dw_pair_allowed`: `class_available` and `class_open_to_race`,
  so an elf cleric or a human grimalkin), plays a kindred-class as
  race-as-class, and the coverage test
  asserts exactly the allowed pairs are present, so a barred pair can't creep in. Blocks that are the same on every sheet (the
  stronghold catalogue, the specialist types and the hire name lists,
  `CATALOGUE_PATHS`) are pinned once under `__catalogues__` rather than per
  sheet; `split_catalogues` fails if any sheet's copy differs. Regenerate either
  deliberately with `AOSE_UPDATE_GOLDEN=1` and review the diff.
- **The twin harness.** `tests/twin.py` builds a second pack, "the twin": OSE's
  data under the id `dolmenwood` with changed labels (Kindred, Doom, no
  electrum). Because it shares OSE's catalogues, every OSE fixture works on it.
  It is a valid pack: `twin_games(pinned_rules=...)` takes the pinned fields
  out of its catalogue copy (`offered_only`) and runs `validate_catalogue`, as
  `GameData.load` does. `spy()` records every game the registry is asked for, so
  a route test can assert a twin character resolved only the twin pack.
  `twin_client`, `twin_hosted_app` build local and hosted apps with both games;
  `dev_client` signs a `TestClient` in on an existing dev-sign-in app. The
  campaign helpers live in `tests/test_campaign_game.py`, imported by other test
  modules (this repo's convention).
- **The fixture pack.** Because the twin shares OSE's ids, a route that reads the
  wrong pack still finds them. `tests/fixtures/packs/dolmenwood/` is a test
  fixture (not Dolmenwood content) filed under the only other `GameId`: the
  smallest pack the loader accepts, with its own race, class, weapon, armour and
  gear (`fx_` ids no OSE file uses), the twin's profile values, and a catalogue
  that offers two rules and pins the rest, `quick_equipment` among them
  (pinned on, with its own DW-shaped `quick_equipment.yaml`, a `kit` on
  `fx_warden` and a `kit` on `fx_kin`). Its core source is its own
  `fx_core` (`core_source` in its `game.yaml`). `fixture_games(root)` copies it
  and `data/ose` under a temp root and loads both with `Games.load`;
  `tests/test_fixture_pack.py` drives the real app with it, so a leak between
  packs shows up as a foreign id. It never goes under `data/`.
- **Parked after Phase 2a:** main's OSE-only tables in code (XP awards and
  treasure XP, training, high-level play: each unreachable from Dolmenwood,
  whose campaigns, `training` and `high_level_play` wait for Phase 4), the
  Phase 4 exit UI, and the items in the spec's "Errata after Phase 2a"
  ([spec](superpowers/specs/2026-12-10-two-games-one-engine-design.md)). The
  Phase 0 parked labels and write-back pins are settled.

---

## Character spec, wizard & settings

The shape of a stored character, the creation wizard's step order, and how
rules presets reach a character. Moved here from `AGENTS.md`.

### Wizard flow

Per-character ruleset gates which steps run:
`preset → [rules] → abilities → [method] → [race] → class → adjust → class_setup → identity → equipment → review`

A new character starts with the default preset already snapshotted and opens on
`abilities` (numbered I). `GET /wizard/new?game=<id>` picks the game (default:
the site's default game; 404 for a game the site doesn't offer), and the draft
snapshots that game's default preset; `preset` and `rules` are unnumbered set-up tabs (§).
`preset` picks another rules preset; `rules` appears only after Customise there. `[method]` appears only when `demihumans == "both"`
(the player picks race and class or a demihuman class). `[race]` is gated by the
race method (race-as-class folds it into `class`). `_wizard_steps(draft)` builds the list per-draft
from the snapshot ruleset. The breadcrumb shows completed steps as
back-navigation links (or a 🔒 when a roll has locked an earlier step).

Hosted campaign characters start from a CSRF-protected campaign action. Their
draft stores campaign ID + policy revision, takes the campaign's game, inherits GM
rules, and skips the preset and rules steps. `/wizard/new` refuses a campaign whose
game isn't available (404). Each load rechecks membership/policy; finalization creates
the character and private assignment atomically. Existing/imported characters
cannot join. Policy changes grandfather necessary existing choices via
server-owned assignment overrides and original equipment IDs; canonical policy
still gates new choices/acquisitions. Withdrawal is a confirmed danger action.

**The equipment step: kit or buy.** With the `quick_equipment` rule on (CC2 p16)
and a defined kit for the character's first class (`quick_equipment.class_kit`
isn't None: the class's own `kit`, or a row in the pack's `quick_equipment.yaml`;
the retainer heuristic doesn't count), the step opens with a "Starting
equipment" choice of two cards (submit buttons named `method`, the current one
`aria-pressed`): "Buy equipment" or the pack's kit. Otherwise the step is the
plain buy flow, with no choice shown. The choice is `draft["gear_method"]`
(`wizard_kit.gear_method`; absent reads as buy, so outside Strict a draft with
the rule on and nothing chosen behaves as buy). `POST /wizard/{id}/gear-method`
stores it, and a switch clears `EQUIPMENT_KEYS` (gold and its lock, change,
items, containers, magic items, animals, vehicles, other possessions and the
kit). Turning the rule off mid-wizard clears them too when the method was kit,
and drops `gear_method`; turning it on clears nothing. A class change to a class
with no kit falls back to buy, and an applied kit stays, as bought gear does,
showing the class and race it was applied for. Rolling 3d6 × 10 gp drops a kit
choice left from an earlier class (`gear_method` and the unapplied `kit`), so a
change back to a kitted class can't add the kit on top of bought gear.
Under Strict Mode (read live through `wizard._draft_strict`, never stored)
rolling gold is refused until the player has chosen, and the choice locks once
`gold` or any kit part is on the draft. Under kit the buy flow stays hidden until
Apply; "Starting kits" below covers the panel, its routes and refusals. The buy
flow keeps the shared shop footer (`components/ShopFoot.svelte`: purse, amount spent,
the receipt toggle and Next) pinned to the foot of the window (`.equip-foot`). Each
purchase is a receipt line on the draft (`shop_receipt`, `ShopReceiptLine`s from
`acquire.buy_with_receipt`), listed as "Bought so far" with a full-price Return
(`POST /wizard/{draft}/acquire/return`, `acquire.return_purchase`). Applied kit gear
was never bought, so it is never on the receipt: a kit then buying returns only what
was bought. The purse is the draft's gold, labelled "Belt pouch" when the kit's
gold sits there (DPB p19).
A weapon, armour or shield bought goes in hand or on when its slot is free and the
class may use it (`wizard._ready_new_gear`, through the same `equip_thing` gates as
the inventory's Equip), so the sheet's Weapon in hand isn't left Unarmed.
The rule stays off in OSE's built-in presets: the kit tables are Carcass Crawler 2
content, which the public view removes and built-in presets never switch on.

**Buying as a rule.** `RuleSet.buy_equipment` (default True, omitted from dumps
at True) says whether buying is a method at all. OSE, the twin and the fixture
pack pin it on; Dolmenwood offers it as "Buying equipment (optional)" (DPB p19)
and `dw_standard` leaves it off. `wizard_kit.gear_methods(ruleset, data,
class_ids)` gives `["buy"]`, `["buy", "kit"]` or `["kit"]`, and `method_under`
reads the method: the only one offered, else the stored choice, else the pack's
`KitData.default_method` (`buy`, or Dolmenwood's `kit`). `gear_view["options"]`
lists only what is offered; with one option `Equipment.svelte` shows its name
and page and no select, and `POST gear-method` with an unoffered method answers
400 ("Buying equipment isn't used for this character."). A class with no kit
always buys, whatever the rule says (2b Call 6). Under Strict `must_choose` is
set only when both are offered and the pack's default is buy, so a pack that
preselects its kit asks nothing. `_apply_rule_changes` turning buying off on a
draft that bought (and applied no kit) clears `EQUIPMENT_KEYS` and the stored
`gear_method: buy`, so no unlawful purchase survives; turning Quick equipment
off clears a kit in force, stored or by the pack's `default_method`.
With the kit in force and buying off (`wizard._buying_off`), there is no shop at
creation: `acquire`, the inventory sell route and `remove-container` answer 400
with the same message, `gear_view["buying"]` is False, and `Equipment.svelte`
hides the shop and the sell controls (the `inv` context's `sellable`) and shows
`purse_note` ("Your 12 gp is in your belt pouch."). With buying on, the
wizard's `acquire` pays through `shop.spend_cp_on_person` (carried coins, then
the coins in carried containers), and the payload's `gold` counts them.
A race change (or an abilities change, which clears the race) drops stored kit
parts, and an applied kit's `EQUIPMENT_KEYS`, since `by_size` and `kit_swaps`
follow the race (`wizard._clear_kit`); bought gear stays.

**Premade starting spell books.** A class with `starting_spell_books` (the
Dolmenwood magician, DPB p72) picks no spells: its spells-step row carries
`books` (index, name, spells, selected), `book_die`, `book_page`, empty
`candidates` and `required: 0`. `book_<class_id>` on `POST …/spells` (or `…/hp`)
chooses a book (400 when missing or out of range); `POST …/spells/roll-book`
(`class_id`) rolls one (`spell_sources.roll_starting_book`), refused under Strict
Mode once a book is set, while choosing stays open ("roll or choose").
`_set_starting_book` sets `spellbooks[class_id]` to the book's spells,
`starting_books[class_id]` to its index and `draft["spell_sources"]` to the book
(`starting_book_source`), replacing an earlier starting book; an unchanged book
keeps its source. `_draft_to_spec` reads `spell_sources` (a source whose
container or companion is gone reads as carried). Kit apply and finalize land a
carried book as acquired gear lands (`_land_carried_books`,
`storage.landing_location_for`: a backpack in slot mode), except a book the
player moved: the inventory move route records a moved source's id in
`draft["placed_sources"]`, which landing skips and a new starting book clears.
The three `_clear_after_*` drop `starting_books`, `spell_sources` and
`placed_sources` with `spellbooks`.

A **retainer draft** (`draft["retainer"]`) is the campaign referee building an
NPC for *Retainers for hire*: its own one-use start
(`campaign_retainer_wizard_start`, from `POST /campaigns/{id}/retainers/build`),
referee-only on every load, never under Strict Mode, single-class whatever the
multiclassing rule. Its abilities step adds `POST …/abilities/set` (six scores,
3–18, `draft["abilities_set"]`) beside the 3d6 rolls. Finalize saves it as the
referee's own character under `offer_rules` (Training off) and puts it on offer
through `RetainerPoolService.add_built` in the wizard's transaction (instead of
`complete_creation`), then goes to its sheet; Cancel returns to the campaign's
retainers page. It is saved for hire (`for_hire`). Outside a campaign the review
step offers *Create as a retainer for hire* (`for_hire` on the finalize POST),
refused for a multi-class character or one who bought animals or vehicles.

### Storage shapes (`CharacterSpec`)

- `portrait: str | None` — an id in the pack's portrait library (see "Games");
  None, left out of dumps, is the race's default. The wizard's identity step holds a
  pick as `draft["portrait"]` with `portrait_race` (saved as it is made, through the
  identity picks), so a race change brings back the new race's default.

- `items: list[ItemInstance]` — unified flat list replacing `inventory`/`stashed`/
  `equipped`/`ammo`/`enchanted`. Each `ItemInstance` carries:
  - `instance_id: str` (uuid4 hex, required — no default)
  - `catalog_id: str` — references `GameData.items`
  - `location: StorageLocation` (default `carried`); `kind ∈ {carried, stashed, animal, vehicle, container}`
  - `equip: str | None` — `"armor"`, `"main_hand"`, or `"off_hand"` when worn/wielded
  - `count: int` — stack size (stackable items auto-merge on buy/add)
  - `enchantment_id: str | None` — non-None makes it an enchanted item
  - `loaded_ammo_id: str | None` — ranged weapon with loaded ammo
  - `material_id: str | None` — `None` = steel; otherwise a `data/<game>/materials.yaml` id
  - `condition: Literal["intact", "bent", "broken", "destroyed"]` — weapon breakage state (default `"intact"`)
- Off-hand weapon requires `two_weapon_fighting` rule + `two_weapon_eligible` +
  `off_hand_eligible`; total hand cost (via `hand_cost`) ≤ 2
- Wizard drafts hold `animals`/`vehicles` lists alongside `items`/`containers`/`magic_items` (all written back via `_store_inventory`).
- Wizard drafts also hold the starting-kit keys: `gear_method` (`"kit"` | `"buy"`;
  absent = buy; never inside `draft["ruleset"]`, which a campaign draft must keep
  equal to the GM's), `kit` (`{"parts": {part key: PartResult}, "applied": bool}`,
  plus `class_id` and `race_id` once applied)
  and `other_possessions` (untracked text lines such as a trinket, carried from
  draft to spec on finalize and back). Coins held anywhere but carried (a kit's
  belt-pouch gold) ride in `stowed_coins`, written by `_store_inventory`, read by
  `_draft_to_spec` and listed in `EQUIPMENT_KEYS`; the draft's `gold` stays the
  carried gp, and the shop also spends the stowed coins in carried containers. Drafts are free JSON, so an older build
  ignores all of these and there is no migration.
- `magic_items: list[MagicItemInstance]` / `spell_sources: list[SpellSource]` — each
  carries `location: StorageLocation` (default Carried); movement goes through
  `storage.move_thing` + `POST /inventory/move`. Cast/decipher/copy on spell sources
  require `location.kind == "carried"`.
- `coins`: `list[CoinStack]` — each `CoinStack(denom, count, location: StorageLocation)`
  is at most one stack per `(denom, location)`; replaces five int fields
  `gold/platinum/electrum/silver/copper`. `StorageLocation(kind, id)` where
  `kind ∈ {"carried","stashed","animal","vehicle","container"}`. Shop spends only Carried coins (lowest-first).
- `gems: list[GemStack]` / `jewellery: list[JewelleryPiece]` — each carry a
  `location: StorageLocation` (default Carried). Encumbrance counts only Carried.
- `animals`: `list[AnimalInstance]` / `vehicles`: `list[VehicleInstance]` — per-instance
  roster entries; each is a storage carrier with its own load capacity (soft: past it the
  carrier cannot move), never counted toward PC encumbrance; `AnimalInstance.hitched_to` links a
  draft animal to the land vehicle it pulls; `ContainerInstance.location: StorageLocation` (carried/stashed/animal/vehicle,
  never container) puts a container at a location; old `state`+`location`+`location_id`
  shape is coerced on load
- `retainers`: `list[Retainer]` — each wraps a full `CharacterSpec` (the NPC) plus
  `id` (uuid4 hex), `loyalty: int`, `role: str`; `Retainer` is defined after `CharacterSpec`
  with `model_rebuild()` to resolve the forward reference; retainer spec's own `retainers`
  is always empty (no nesting). A normal-human retainer is a monster NPC: its spec has
  `classes: []` and `monster: MonsterEntry(monster_id, hp_roll, xp)` (exactly one of the two)
- `for_hire: bool`, `employment: Employment | None`, `hire_campaign_id: str | None` —
  retainers as hireable characters (see *Hireable characters* under Phase B):
  offered for hire; out on hire (`Employment(employer_id, employer_name,
  retainer_id, offer_id)`, which locks the record); the campaign a quick-made
  retainer was rolled for. `Retainer` gains `character_id` (its record, None for
  one hired before 2026-12-11) and `home_ruleset` (restored on dismissal)
- `race_method: "race_and_class" | "demihuman_classes"` — every character records how its identity
  was chosen (required when `RuleSet.demihumans == "both"`, else filled from the fixed method).
  `RuleSet.ac_system` (`descending_thac0` | `descending_matrix` | `ascending`) and `RuleSet.demihumans`
  (`race_and_class` | `demihuman_classes` | `both`) are choose-one rules; there is no `strict_mode` on
  `RuleSet` (it lives on `campaigns.strict_mode`). Each pack names its one core source in `game.yaml` (`core_source`; OSE's is `ose_core`).
- `feature_choices`: `dict[str, list[str]]` — group id → chosen option ids (CC3 pick/roll)
- `expertise_points`: `dict[class_id, dict[skill_id, int ≥ 1]]` — d6 skill expertise points spent
  (CC1 p29; see "Skills (d6)"). `CharacterSpec` is an `OmitWhen` that leaves the key out
  of every dump while it is empty, so a character that never spends a point is stored
  as before and stays readable by an older build. A retainer's spec omits it too.
- `cult: str | None` — the worshipped cult id (clerical casters only); kept when
  its rule goes off, but only `engine.cults.active_cult` decides whether it applies
- `innate_uses`: `dict[str, int]` — daily-use ability id → uses spent today (reset on rest)
- `loadouts`: `list[Loadout]` — exactly two weapon sets (I, II), each `Loadout(main_hand, off_hand)`
  item instance ids; player characters only (a retainer's stay empty); not in campaign projections
- `active_states: list[str]` / `state_hp: dict[str, int]` — switchable feature states the
  player has on (drunk, mounted, in bright light) and the temporary bonus hp they rolled
  (`aose/engine/states.py`)
- `RuleSet.game: GameId` (`Literal["ose", "dolmenwood"]`; that is why `/import` checks
  the raw dict first) — the ruleset's game; immutable, see Games. A missing key reads as
  OSE, and a dump leaves the key out when it is the default game, so an OSE ruleset is
  stored exactly as before games existed (an older build, whose `RuleSet` forbids extra
  keys, can still load it). `RuleSet`'s own wrap `model_serializer` drops the key, in
  every dump and nested ones, on every Pydantic 2.x (`Field(exclude_if=...)` would be
  ignored by older 2.x releases). Every spec, draft, preset and campaign names its game here.
- `RuleSet.core_content: "all" | "bx"` (B/X list in `data/<game>/bx_content.yaml`) and
  `RuleSet.content_sources: list[str]` — opt-in supplement/issue ids in play; the pack's core source
  is never listed. Old `disabled_content` dicts convert via `upgrade_ruleset_dict`
- Hosted characters (auth-on): `aose.sqlite3` `characters(id, owner_uid, spec, revision, shared)` — the uuid4-hex `id` is the permanent URL key (`/character/<id>`, no slug; local files are `<id>.json`); `shared` is the read-only-sharing flag (no tokens). A `usernames` table holds each user's immutable site-wide username, chosen at `/welcome` on first sign-in. `HostedCharacters(database, uid, games)` is the owner-scoped handle accepted by storage helpers (`games` is the registry; only `save_character` uses it, to validate a campaign character's acquisitions against its own pack. `load_character` applies no pins: routes pin, through `_resolve_spec` → `pinned_spec`, and save the pinned spec. A campaign character's save guard refuses a rules change (409) by comparing the spec with the stored rules pinned by the character's own pack, so a pin added after it was stored is not a change); hosted POSTs share a transaction and owner character forms carry id + revision. Campaign membership stays outside `CharacterSpec` and exports. Drafts/settings remain under `users/<uid>/`; examples seed once per user and game in SQLite (`seeded_games`). Auth off → global JSON dirs unchanged.
- `AOSE_STATE_DIR` (see `aose/paths.py`) relocates every mutable path —
  `characters/`, `drafts/`, `settings.json`, `users/`, `whitelist.txt`, `aose.sqlite3` — under a
  single root. Unset it defaults to the project root, so local dev is unchanged;
  the container sets it to `/data`. `data/` and `examples/` are read-only and
  stay in the source tree. See [`DEPLOYMENT.md`](DEPLOYMENT.md).

### Settings vs per-character ruleset

`/settings` (`settings.json` at project root, gitignored; `users/<uid>/` when
hosted) holds the user's own rules presets and a `default_presets` map (game id -> preset id). A new
character snapshots the default and opens on abilities; the unnumbered (§)
`/preset` tab picks another preset (built-in or own); Customise opens the
per-character `/rules` form. Changing either
mid-wizard applies targeted downstream clears (`_apply_rule_changes` in
`wizard.py`). Every flag in `RuleSet` is integrated
end-to-end; the settings page never renders a "pending" badge (a regression
test guards this).

Campaign-bound drafts use the GM's campaign policy instead of personal defaults
and do not expose the `/preset` or `/rules` steps. Only the GM can update that policy.

### Starting kits

What a new character carries, as pack data: CC2 Quick Equipment (p16) for OSE,
and Dolmenwood's Roll Equipment (DPB p19) with each class's and kindred's lists.
The wizard's choice between a kit and buying, and the `buy_equipment` rule, are
described under "Wizard flow" above.

- **The schema** (`aose/models/kit.py`, no game ids). A pack's
  `quick_equipment.yaml` is a `KitData`: ordered `steps`, named `tables`, a
  `classes` map of per-class `KitSpec`s, and an optional `heuristic`. A step is
  `items` (fixed grants), `gold` (dice), `roll` (rows from a table, with `rolls`,
  `die`, `modifier`, `ignore_shields`), `choose` (picks from a table, `picks` or
  `up_to`), `note` (a die or table, for a trinket), or a `{step: class}` /
  `{step: race}` placeholder where a class's or race's own steps slot in. A
  `KitTable` has an optional `die` and `page`, and rows with an optional `span`
  (a printed "1-2" is 2 faces) and `text`. A `KitGrant` names exactly one of
  `id`, `ammo`, `armor`, `shield`, with `n` (a count or dice) and an optional
  `material`. `loader._validate_kits` checks every item, table and placeholder.
  `KitData.default_method` (`buy` | `kit`) is the method preselected when both
  are offered.
- **Where gear lands (`into`).** An `items` step's `into` names a container the
  same step grants, and a `gold` step's `into` one an items step of the same
  list grants; neither may be `held` (loader-checked). `roll_part` carries it on
  the `PartResult`, `assemble` on each `KitEntry` and in `QuickKit.stowed_gold`,
  and `place_kit` puts that gear and gold inside the kit's own container
  instance in every encumbrance mode (DPB p19: rations and a tinder box in the
  backpack, 3d6 gp in the belt pouch). Weapons, armour, ammunition and
  containers never stow this way (`storage.auto_stows`). `into` is explicit
  rather than "the step's first container" because OSE's CC2 basic step also
  grants a backpack, and Dolmenwood's clothes aren't packed. `apply_kit`
  (retainers) places gear the same way but carries the stowed gold at carried.
- **Substitutions** (2b Call 7). `KitGrant.by_size: {small|medium|large: item}`
  swaps a grant's item for a kindred of that size (DPB p68: a Small hunter's
  longbow is a shortbow; p70: a Small knight's lance is a spear), and
  `Race.kit_swaps: {item: item | [items]}` swaps an item from any kit (DPB p49: a
  mossling's chainmail is bark armour, plate mail pinecone armour). A list names
  alternatives: `race_for_class(race, class_id, data)` (used by `kit_parts` and
  `roll_kit`) puts first the one the class can wear
  (`proficiency.can_use_kit_item`), so a mossling knight, Medium and Heavy only
  (p70), gets pinecone armour for chainmail (Ruling A65).
  `resolve_grant(grant, race)` applies `by_size` first, then the first swap, and the
  result never carries `by_size` (left out of dumps while empty). Grants are
  resolved when stored (`roll_part`, `choose_row`, `drop_pick`), so the panel's
  lines, pick labels and choose options show the substitute; `roll_kit(...,
  race=)` substitutes for retainers without adding the race's own steps. Swaps
  follow the draft's `race_id` whatever the race method. The loader
  (`_check_kit_substitutions`) refuses an unknown swap or `by_size` item, a swap
  across kinds, and, for every race with a size bar, any reachable grant that
  would still hand it a barred weapon (the heuristic is skipped: it rerolls
  barred weapons itself), so a pack that could give a Small kindred a Large
  weapon doesn't load. It also refuses a class's armour that a race swaps only
  for armour the class can't wear.
- **Precedence.** A class's kit is its own `CharClass.kit`, else the pack's
  `classes` row (`quick_equipment.class_kit` is the one read of both), else the
  heuristic. A race's kit is `Race.kit`. The heuristic (a roll among what the
  class may use, from `KitHeuristic` data) serves retainers only; the wizard
  never offers a kit for it.
- **Parts.** `kit_parts(data, class_id, race_id)` expands the steps into
  `KitPart`s keyed by scope and id (`pack.basic`, `class.<class id>.armour`,
  `race.<race id>.trinket`), so a class change orphans only the class parts. Each is
  rolled alone: `roll_part` (a `choose` part draws one more pick per call, honouring
  the prior picks; a `note` part rolls its number and text), `choose_row`,
  `drop_pick`, `set_note`, `part_complete`. A result is a `PartResult` (picks,
  resolved grants, gold, note number and text, possession lines).
- **`roll_kit` / `apply_kit` against `place_kit`.** `roll_kit(class_id, data)`
  rolls every part and `assemble`s a `QuickKit`. `place_kit` places it: unheld
  containers first, then each item stack into its `into` container, else through
  `landing_location` (so a kit backpack takes the loose gear in slot mode), then
  the equips, then held containers (into use, or packed away unused through
  `loose_container_location` when `held_container_lands_loose`), then the gold
  and the notes. The equips go through the sheet's gates
  (`retainer_equip_gates`): armour, a shield or a weapon the class or kindred
  can't use stays carried. `apply_kit` is `place_kit(..., carry_gold=True)`,
  which retainer generation uses (1a Call 23; Ruling A66: a retainer under slots
  packs its gear and can move); `tests/golden/ose_quick_kits.json` pins every
  class and hireable monster's kit under two non-slot rulesets and three seeds.
  A pool retainer's gear is placed under the ruleset it was built with.
- **The wizard layer** (`aose/web/wizard_kit.py`, engine and models only). It
  owns the choice (`gear_offered`, `gear_method`, `set_gear_method`,
  `EQUIPMENT_KEYS`), the draft's kit state, the panel payload (`gear_view`,
  `kit_view`) and the operations with their 400s (`kit_roll`, `kit_choose`,
  `kit_unpick`, `kit_note`, `kit_assemble`, `mark_applied`). `wizard.py` has the
  routes: `POST gear-method`, `kit/roll`, `kit/choose`, `kit/unpick`, `kit/note`,
  `kit/apply`. `frontend/src/pages/wizard/KitPanel.svelte` renders the panel, and
  `Equipment.svelte` gates the buy flow behind it.
- **Locks and refusals.**
  - Each part has its own Roll. A part that needs no roll (fixed items) has no
    Roll, and `kit/roll` refuses it. A choose part takes picks one at a time,
    chosen ("Take") or rolled ("Roll a pick", which adds one and never re-rolls);
    a note part is rolled, then takes text. Roll and note dice are checked at
    load (`_validate_kits`).
  - Under Strict a choose part locks pick by pick, not part by part: a rolled pick
    can't be dropped, but the part keeps taking picks until it is full, so the
    player can still fill an "up to 4" part. A roll or note part locks once rolled.
  - Apply locks the kit in every mode: `place_kit` runs on a draft-built spec, the
    gp go into `gold`, and `gold_locked` is set. After Apply a roll, a second Apply
    and any refund answer 400.
  - Before Apply, roll-gold, buying (`acquire`) and Next are refused, with
    "Starting gold comes from the kit." or "Apply the starting kit first."
  - A refund is refused, and not offered in `remove_modes`, for a draft under kit
    or with an applied kit (`wizard._kit_gear`, so a class change after Apply
    doesn't re-open it), at `remove-container` as well as at the inventory sell
    route, since the kit's backpack could otherwise be refunded for gold. With
    buying on the shop stays open for the kit's gp; with it off there is no shop
    (see "Buying as a rule").
- **The fixture pack** (`tests/fixtures/packs/dolmenwood/quick_equipment.yaml`)
  holds a DW-shaped kit in DW p19's order (general items, belt-pouch gold, the
  class's steps, up to 4 adventuring picks, the kindred's steps): `fx_warden`
  carries armour and weapon rolls plus a `choose` step, and `fx_kin` carries
  kindred items and a trinket `note`. It pins `quick_equipment: true`, as DW p19
  makes the kit the standard method. It has no
  CC2 source to offer the rule, so the pin is what turns it on.
- **Dolmenwood's kit** (`data/dolmenwood/quick_equipment.yaml`, DPB p19,
  `default_method: kit`): common clothes and a belt pouch; a backpack with 2
  preserved rations, a waterskin and a tinder box (`into: backpack`; vessels
  such as the waterskin, vial, bucket, barrel and scroll case are gear, since a
  container with no capacity would hold anything); 3d6 gp `into: belt_pouch`; the class's armour roll and two
  weapon rolls (fighter p64, hunter p68, knight p70, thief p74, the thief adding
  thieves' tools and 3 daggers); up to 4 adventuring items from the d20 table;
  the kindred's steps. Each kindred's trinket is a `note` step with `die:
  1d100` and the page, and the player types the entry (spec §9: the tables aren't
  imported). The trinket is a text line with no weight (DPB p34's "small
  trinkets weigh 10 coins" is a permanent deviation: the referee judges larger
  ones, and a generic 10-coin item would sit in the shop). The woodgrue also
  gets a wind instrument (p53). The pack pins `quick_equipment: true`. A kit
  line counts whole bundles where the item's name gives the bundle ("Iron Spikes
  (12)", `wizard_kit._grant_label`). Each horse's traits note the rider weight
  (p120), which the load doesn't model.

---

## Characters, leveling & play state

- **Multi-classing** — free-form (Multiple Classes optional rule; no combo
  allowlist). Wizard offers up to 3 classes when `multiclassing` is on and
  the character chose race and class separately, each gated by ability requirements +
  `demihuman_class_restrictions`. **XP is per class** (`ClassEntry.xp`, not a
  global). `grant_xp(spec, data, amount)` (`leveling.py`) splits evenly, scales
  each share by that class's prime-requisite multiplier, floors, clamps ≥ 0;
  clawbacks split evenly without the multiplier.
- **Prime-requisite XP bonus** — `prime_req_bonus_pct(cls, abilities)`
  (`leveling.py`) is the single source of the +5%/+10% prime-requisite
  adjustment. The whole experience adjustment is
  `xp_adjustment_pct(spec, data, cls)`: that plus every unconditional `add`
  modifier on the `xp_bonus` target (the human's Spirited, +10 %, DPB p45). It
  feeds `grant_xp` (`_xp_multiplier`), `class_advancement`
  (`ClassAdvancement.xp_bonus_pct`, the sheet's XP track, labelled
  `terms.xp_adjustment`) and energy drain. AOSE states this rule *per class*, and
  multi-prime classes vary (one ≥13 vs both ≥13 vs a specific ability ≥16, …),
  so it is **data-driven**: each multi-prime `CharClass` carries
  `xp_bonus_tiers: list[XpBonusTier]`, an ordered list of `{bonus_pct, any_of}`
  tiers where `any_of` is OR-of-AND requirement sets (`{AB: min, …}`). The
  highest satisfied tier wins; no match → no adjustment (tiered classes carry
  **no** low-score penalty — the book states only bonuses for them). Classes
  with no tiers (single-prime, or none) fall back to the standard single-ability
  XP table on the lowest prime score — the only path that still applies the
  −10%/−20% low-score penalty. The wizard's class step shows each row's figure
  before the Adjustments step: `best_prime_req_bonus_pct(cls, abilities, rules)`
  tries every split of the points the game's `adjustment` rules allow (2 down for
  1 up per lowerable score, none below the floor or the class's requirement,
  primes to the cap), and the class payload carries `prime_scores`, `xp_pct`
  and `xp_best_pct` (None when adjusting gains nothing), each with the race's
  flat `xp_bonus` added as the sheet adds it. A struck race or class row's
  `select_reason` names the score: "Needs CON 9 (you have 6)". **HP** recomputes from raw rolls + effective CON: per gain-event
  `max(1, event_roll_sum / N + CON_mod)` summed as exact `Fraction`s, floored once
  (order-independent; N=1 = the old single-class formula). `hp_remainder` exposes
  the leftover. Saves/THAC0 take the best across classes. Dice stop at the
  class's name level; flat HP (`hp_after_name_level`) runs from there to
  `max(STANDARD_MAX, cls.max_level)` (`hp._flat_hp`), so a Dolmenwood Level 15
  character has its Level 10 dice plus five flat steps (DPB p64), and any
  high-level rate applies only past that. No OSE class runs past 14, so OSE is
  unchanged.
- **High-level play** (`RuleSet.high_level_play`, PB p93; `aose/engine/high_level.py`)
  — classes whose standard maximum is 14 (never `race_locked`) advance to 36.
  `level_row(cls, level)` is the one lookup for a class's row at any level: the
  table row, or past 14 a row synthesised from the 14th (XP + `xp_per_level` per
  level; THAC0 continued by the attack table's 3/4/5-level bands to a floor of 2;
  saves, spell slots and powers frozen). Every per-level reader (saves/THAC0,
  spells, leveling, energy drain, retainers, proficiency slots) goes through it.
  Per-level XP/HP come from `CharClass.high_level` (the book's 13-row table) or are
  derived: last XP step (13→14) and `hp_after_name_level` (matches 12 of 13 rows;
  the druid is the exception the data overrides). `class_max_level` raises the
  class's own cap only; race caps still apply unless lifted (and lifting needs a
  separate race). Martial classes get 2/3/4 attacks per round at 20/25/30
  (`CharacterSheet.attacks_per_round`).
- **Training** (`RuleSet.training`, PB p91, DPB p25; `aose/engine/training.py`) — under the rule
  a class whose XP reaches its next threshold is *awaiting training*
  (`leveling.awaiting_training`); `grant_xp` caps each class's award at that threshold
  and, while any class awaits (`xp_frozen`), the whole character gains no XP (clawbacks
  still apply). `ClassEntry.training: TrainingState` (`mentor`, `mentor_name`, base
  `weeks`, `weeks_done`, `cp_paid`): mentor = base weeks at the game's price × current
  level a week; alone = twice the weeks at a quarter of it (half the total). The prices
  are `GameProfile.training` (`TrainingRules`, in copper: OSE `mentor_cp_per_level`
  40000 and `alone_cp_per_level` 10000, i.e. 400gp/100gp; Dolmenwood 25000/6250, i.e.
  250gp/62.5gp, D-4b-3); `training.week_cost_cp(entry, data)` and
  `week_rates_cp(level, data)` read them. `cp_paid` reads a legacy `gp_paid` (×100) and
  writes `gp_paid` back while the sum is whole gold, so old saves and OSE's stored shape
  are unchanged. The app keeps no calendar: `train_week` pays one week from carried
  coins (`shop.spend_cp`) and returns the copper paid. `ClassAdvancement.training_rates`
  (`{mentor, alone}` in gp, an `OmitWhen` field) is set only while the class awaits
  training, so the modal reads the game's prices and OSE goldens built under
  `adnd_hybrid` keep their shape.
  `class_advancement.can_level` waits for every week; confirming a level-up clears the
  training. Owner routes `/character/{id}/training/{class}/{start,week,weeks,abandon}`;
  under Strict Mode the player can only roll the 1d4 and train, while the referee
  starts/re-times/abandons from the campaign character page (`AwardsService.training`,
  operation kind `training`, receipt `details.training`). Retainers are hired with the
  rule off (`retainers._retainer_rules`): player characters only.
- **Current HP** — `CharacterSpec.damage_taken`; `hp.current_hp` = `max_hp −
  damage_taken` floored at `hp.hp_floor(spec, data)` (0; under `RuleSet.deaths_door` the
  game's `deaths_door.floor`: OSE −10, Dolmenwood 0) and pinned at 1 while `weakened`.
  Routes `/hp/{damage,heal,set}` (heal takes `magical`).
- **Death** (`aose/engine/death.py`, PB p224–225, DPB p168) — stored `death_state`
  (`alive|dying|dead|dead_final`); `death` imports `hp`, never the reverse. Every HP
  change goes through `take_damage`/`heal`/`set_hp`/`next_round`/`bind_wounds`/
  `undo_death`/`resurrect`/`finish_bed_rest` (sheet routes, retainers under `_RET`, the
  referee's campaign health action). Read side is `effective_state`: a living spec at
  ≤ 0 hp (old saves, max HP falling) reads dead/dying without a migration; each
  transition `normalise`s first. Death's door is one rule with the game's parameters
  (`GameProfile.deaths_door: DeathsDoorRules`; A85 reuses OSE's `RuleSet.deaths_door`
  field rather than a Dolmenwood one): a blow that leaves a living character at
  `dying_from` or above (OSE −3, Dolmenwood 0) is `dying`, lower kills; a dying
  character dies when real damage (`amount > 0`) leaves them at `floor` (OSE −10;
  Dolmenwood 0, so any further damage kills). `next_round(spec, data, rng)` is
  `each_round`: `bleed` (OSE, 1 hp a round) or `roll` (Dolmenwood: 1d`death_die`
  labelled "Death's door", dead at `death_chance` or below, 2-in-6; returns the roll).
  `revival` is what magical healing does for the dying: `weakened` (OSE: 1 hp,
  weakened) or `ability_loss` (Dolmenwood: 1 hp, not weakened, and a labelled 1d6
  "Ability point lost" adds 1 to `CharacterSpec.ability_losses[ability]`, omitted while
  `{}`; the point comes off before HP is set to 1, so a lost CON point that lowers
  max HP still leaves 1 HP). `ability_losses` lowers the base in `effective_abilities` (floor 3) and in
  `permanent_con`, and the ability breakdown shows "Back from death's door −N".
  `bind_wounds: false` (Dolmenwood) refuses Bind wounds in `bind_wounds` and `heal`
  ("Only magical healing saves a character at death's door.") and hides its button.
  The sheet's `dying_round`, `revival`, `can_bind_wounds` and `death_chance_text` (each
  omitted at its default, so only under the rule) pick `DeathPanel`'s copy.
  `damage_before_death` is Undo's restore point (none for old
  saves or drain deaths; cleared by any resurrection attempt, so a failed survival roll
  is final). Undo is referee-only in Strict Mode campaigns. `resurrections` lowers CON's
  base in `effective_abilities` (always); `resurrection_limits` adds the survival roll
  (`SURVIVAL_CHANCE` by permanent CON) and the cap of stored CON. `weakened` (revived or
  raised): 1 hp, half movement, no casting/powers/innate uses (`_require_able`), full-day
  rest heals nothing; Completed bed rest clears it. Down characters can't act or rest.
  Sheet: `DeathPanel.svelte` (HP popover; a modal for retainers) and the stamps.
- **Subdual damage** (`RuleSet.subduing`, PB p241; Dolmenwood's "Non-lethal attacks",
  DPB p168, on the same field, A85) — `CharacterSpec.subdual_taken`, a tally apart from
  `damage_taken`, capped at max HP. `death.take_subdual` (refused when the rule is off or
  the character is down) / `clear_subdual`; `is_subdued` = alive and `subdual_taken ≥
  current_hp`, a stamp with no mechanical effect. The game's `GameProfile.subdual:
  SubdualRules` sets the rest: OSE's healing never touches the tally; Dolmenwood's
  `magic_heals_first` makes magical healing heal it first, the excess restoring HP, and
  `recovery_per_level_per_hour: 1` adds a Recover action (`death.recover_subdual(spec,
  data, hours)`, 1–24 hours, Level × hours points; Level is the highest class Level, or
  a monster's HD, at least 1; `recovery_per_hour` feeds the sheet's
  `subdual_recovery`). The −2 Attack and half damage for a bladed weapon is hint text:
  the app doesn't track a blow's intent. Going dying/dead (`take_damage`, `normalise`)
  zeroes the tally. Routes: `/hp/damage` takes `subdual`, `/hp/subdual/clear` and
  `/hp/subdual/recover` (each with a `_RET` twin); referee health actions
  `damage_subdual`/`clear_subdual`, whose receipts carry `details.subdual`.

---

## Content sources & optional rules

- **Sources** — `Source` model + `data/<game>/sources.yaml` (one merged `ose_core`
  Old-School Essentials source — Classic and Advanced are no longer separate —
  plus Carcass Crawler 1–5, Demonic Grimoire, Necrotic Gnome). A
  `source` field on `ItemBase`/`Race`/`CharClass`/`SpellList`/`Enchantment`/
  `Spell` is stamped by the loader with the pack's `GameProfile.core_source` when
  the YAML omits it (a hand-built object defaults to `DEFAULT_CORE_SOURCE`,
  `models/game.py`); only supplement entries carry their own id. The loader also records
  the pack's core id on each of those objects (`CoreTagged.core_source`,
  `models/source.py`, never dumped), so `obj.is_core` is derived and
  `engine/sources.py` reads that: no engine or sheet
  module names a core source id. `core_source` is required in every `game.yaml` and
  must be a `core: true` entry of the pack's `sources.yaml`. `ItemBase.additional_sources` records identical reprints under the
  same catalog ID; the shop includes an item when any listed source is enabled,
  and category discovery counts every listed source. This keeps shared
  inventories, proficiencies and enchantments on one identity without duplicate
  shop rows. `CONTENT_CATEGORIES = ("classes", "equipment", "magic_items")` in
  `aose/models/ruleset.py` (now only describes what a book adds).
  `sources.yaml` gives each source a `group` (`core`, `supplement`,
  `carcass_crawler`, `adventure`) and a `short_name` ("Issue 3"); the rule form
  is built from the groups, so an adventure needs only a source entry.
- **Content in play** — opt-in, one switch per book. `RuleSet.core_content`
  (`all` | `bx`) narrows the core books; `RuleSet.content_sources` lists the
  supplement/issue ids switched on (core is never listed; a new book is off in
  every existing preset and campaign). `data/<game>/bx_content.yaml` is the closed B/X
  list (PB p254 classes/races and no dogs; RB p253–255 magic items and
  enchantments); the loader validates its ids and sets `bx=True` on
  `CharClass`/`Race`/`SpellList`/`ItemBase`/`Enchantment`. Ordinary equipment is
  B/X unless listed in `equipment_excluded`. `aose/engine/sources.py`:
  `source_enabled(source_id, ruleset)`, `content_available(obj, ruleset)` (any of
  the object's sources on; core under `bx` only when `obj.bx`), and
  `class_spell_list_enabled` (a class's own spell lists ignore the B/X narrowing:
  supplement classes cast from the core druid/illusionist lists). Gated in wizard
  race/class steps, spell candidates, `shop_categories`, `_enchant_choices`,
  acquisition and campaign admission; the CC5 Cantrips rule admits level-0
  spells whatever CC5's content switch says. Mid-wizard, changing either field
  clears orphaned race/class picks via `_apply_rule_changes`. The old opt-out
  `disabled_content` is converted by `upgrade_ruleset_dict` (hosted startup
  migration, imports, settings files): every book known at 2026-12-08 stays on
  unless its `:classes` key was disabled.
- **Demonic Grimoire** (`ose_demonic_grimoire`) adds Chaos Knight, Cultist,
  Demon Hunter and `tiefling_demonic_grimoire` as both race and race-as-class.
  The latter is labelled plain “Tiefling”; supplements sit closer to core than
  Carcass Crawler, so where a feature appears in both, the Carcass Crawler one
  carries the suffix (“Tiefling (Carcass Crawler)”, CC3). Class data includes complete XP/combat/save/spell progressions,
  commanding and skill tables, alignment restrictions and feature text. Demonic
  heritage grants two distinct weighted appearance traits and two gifts; daily
  gifts use innate counters and supported spell references. Hunter attack/damage
  bonuses remain conditional against demons; resistance is a situational save
  note. Standard HD apply; optional Advanced HD are documented in feature text.
  The supplied equipment excerpt adds brass brazier, ritual candle and weapon
  chain in `data/<game>/equipment/demonic_grimoire.yaml`; candles, chalk, parchment
  (`paper`), garotte and whip share their existing CC3 catalog IDs via
  `additional_sources`. Gear retains the flat encumbrance allowance and bundle
  purchases grant 10 candles, 10 chalk sticks or 2 sheets. The weapon chain is
  distinct from utility gear `chain_10ft`; its melee/blunt qualities supply STR
  modifiers and cleric access. Entangle's reference includes -2 AC, a save each
  round and no attacking while entangling; chain/whip descriptions require a
  choice of damage or entanglement. Cultist now permits dagger, garotte and
  staff throughout proficiency, shop and equip flows. Unprovided spells and
  ritual procedures remain book references. Creation
  proficiency requirements are capped at the choices the catalog can offer;
  any remaining earned slots stay unspent on the sheet. Once all available
  proficiencies/specialisations are known, the sheet explains the reserved
  capacity instead of showing an unusable picker.
- **Optional rules** — `data/<game>/optional_rules.yaml` is the book-shaped catalogue
  (`aose/models/optional_rules.py`, `GameData.optional_rules`): every core-book
  optional rule in the book's groups and order, with page ref, `bx`/`adnd` tag
  (never shown; `bx` marks an optional rule that suits B/X play, not one B/X
  switches on) and, once built, a `setting` binding a `RuleSet` field.
  Choose-one groups (`ac_system`, `demihumans`; Encumbrance nested in
  Adventuring) render as radios named by field; pick-any rules as checkboxes,
  `children` nested (off while the parent is off) and `requires` naming choice
  values (lifting restrictions and multiple classes need race + class or both).
  The Encumbrance group's `slots` option (page `CC2 p28`) is a fourth value of
  `RuleSet.encumbrance`; the pick-any row `slot_str_modifier` (page `CC2 p29`)
  follows it with `requires: {encumbrance: [slots]}`. `RuleSet` is an `OmitWhen`
  (see Sheet & UI) that leaves `slot_str_modifier`, `quick_equipment` and
  `d6_thief_skills` out of dumps while False, like `game`, so a ruleset that never
  chose Slots, Quick equipment or D6 thief skills stays readable by an older build,
  whose `RuleSet` forbids extra keys. D6 thief skills (CC1 p29) is the last node of
  Carcass Crawler Issue 1's supplement tree.
  Quick equipment (CC2 p16) is the last node of Carcass Crawler Issue 2's
  supplement tree, a plain bool; `GameData.load` runs
  `_validate_quick_equipment`, which fails a pack that offers the rule (its
  catalogue or one of its sources' supplement trees binds it) or pins it on
  without kit steps. Where a dump is merged or compared key by
  key (the rule form's presets, the campaign override diff in
  `campaigns/service.py`) it is made with `full_dump(...)` (a ContextVar switch, so any Pydantic 2.x), which keeps every
  field, so a preset with a rule off really turns it off. `RULE_FIELDS` in
  `aose/campaigns/projection.py` carries the field.
  `built_groups()` prunes unbuilt rows and groups, so the form never shows an
  unbuilt rule. Supplement rules (Carcass Crawler 1/5) stay as per-source trees
  (`SUPPLEMENT_RULES`, re-exported as `settings_routes.SOURCE_RULES`) under
  their book. `GameData.load` validates that every `RuleSet` field (bar `game` and
  the content fields) is offered or pinned, per pack: bound exactly once across
  that pack's catalogue + supplement trees, or fixed in its `game.yaml`
  `pinned_rules`, never both and never neither (see Games). A form filter
  (`FILTER_FIELDS`: `bx_rules_only`) is bound to no row: it counts as offered
  when the pack marks some built rule B/X (`RuleCatalogue.marks_bx`) and must be
  pinned otherwise (Dolmenwood and the fixture pack pin it off). Option ids match the
  field's `Literal`, and `covered_by` names a built rule (a book rule the app
  folds into another; none today). `parse_ruleset_from_form` enforces
  `children`/`requires` server-side. "B/X Options Only" (`RuleSet.bx_rules_only`,
  a checkbox in the core shelf's header, saved with the ruleset) is a filter,
  not a rule: while it is on, the core content is B/X (the "B/X content only"
  box and its Content group are hidden), a choose-one group with options
  tagged `bx` keeps only those (hidden when that leaves one: Demihuman
  Characters takes demihuman classes, Armour Class the attack matrix), and the form hides core pick-any rows that are not
  B/X (`is_bx`: tagged `bx`, or a nested choice with a `bx` option; each
  payload row and option carries `bx`) and groups left empty, switches them
  off, and the parser forces all of it. A core rule or option may name the
  non-core book it comes from (`source`, validated against the pack's
  sources; the sanitizer drops it from a public view): the form offers it on
  that book's shelf rather than the core one, and "B/X Options Only" leaves it
  alone like a supplement rule (Slots and its STR option, on Carcass Crawler
  Issue 2's shelf). A nested choice with a `none` option (Encumbrance) is
  offered as at most one ticked checkbox (`name=<field> value=<option>`); with
  none ticked a hidden field posts `none`. The payload carries
  `core_content_options` and `core_groups` for the core shelf and `shelves`
  (`shelves_payload`: per group, each book's `source_<id>` field, an "adds"
  line and its rules) for the rest; `RulesetFields.svelte` renders them as
  collapsible shelves whose summary lines say what is on, laying the core
  shelf's groups and a multi-book shelf's books in two columns where it is
  wide (`.shelf-cols`). Sheet rule names come from the catalogue.
- **Rules presets & the new-character flow** — built-in presets
  (`aose/engine/presets.py`, ids `beginner`, `pure_bx`, `adnd_hybrid`) are
  computed from the catalogue's `presets:` defs by tag and named rules, plus
  the def's `content` (`all` for Beginner/AD&D hybrid, `bx` for Pure B/X;
  built-ins carry no books). Pure B/X is descending AC with the attack matrix,
  demihuman classes only, B/X content and no optional rule at all (encumbrance
  none). `preset_summary(ruleset, data)` renders a card line
  led by content ("All core content + Demonic Grimoire"), then choose-one option
  names, a nested choice as "Encumbrance (basic)" (omitted when "none"), then "n
  more rules"; never tags. A built-in preset stores every pick-any rule it
  doesn't switch on as off, as an unticked box on the rules form would (so
  `dw_standard` stores `buy_equipment: False`, though the field defaults to
  True). A supplement rule the game pins on (Dolmenwood's `quick_equipment`) is
  neither counted in the summary nor listed among the sheet's enabled optional
  rules: in that game it isn't optional. The user's own presets and `default_presets` live in
  the settings JSON (`aose/characters/settings.py`, written atomically; an old
  file's `default_preset`/`last_used` reads as the OSE default; `all_presets`,
  `resolve_preset`, `default_preset` are per game: the chosen default for
  `data.game.id`, else the game's `first_preset`). Settings pages take `?game=<id>`
  (added to URLs only for a non-default game); `POST /settings/default/{id}?game=`
  sets that game's default; deleting a preset resets only its own game's default.
  A rule form posted to settings parses against its game's pack and its pins
  (`parse_ruleset_from_form(form, data)`); an edit keeps the preset's game.
  An independent draft snapshots the default preset (`preset_id`,
  `customised: False`) and `/wizard/new` opens on abilities; `_wizard_steps` is
  `preset → [rules] → abilities → …`, `rules` only while `customised`, and the
  breadcrumb marks those set-up steps "§" with Abilities as I.
  `POST /wizard/{id}/preset` with a preset id runs `_apply_rule_changes` against
  it (the default is unchanged); `custom` (seeded from the posted `seed` preset,
  else the current rules) opens `/rules`, which otherwise redirects to `/preset`. A posted rule
  form always marks the draft customised. Campaign drafts have neither step.
  Signed in, the Settings preset POSTs carry the session CSRF token
  (`aose/web/csrf.py`, shared with campaign routes); wizard POSTs have none.
- **Demihuman method** (PB p13, p18) — `RuleSet.demihumans` fixes the method
  (`race_and_class` / `demihuman_classes`) or leaves it to the player
  (`both`); `fixed_race_method(ruleset)` says which. Dolmenwood pins `both`
  (DPB p180, A68: kindred and class, or a kindred-class), and the method
  step's names and summary come from the game's `terms`. Every character records
  its identity in `CharacterSpec.race_method`; `sources.separate_race(spec)`
  (wizard: `_race_method` / `_separate_race(draft)`) is the one read. Under
  `both` a `method` step follows abilities (`GET/POST /wizard/{id}/method`,
  `draft["race_method"]`; changing it runs `_clear_after_abilities`); the
  `race` step stays listed as pending until the method is picked, then shows
  only for race and class. A demihuman-class character never gets lifted
  restrictions, human racial abilities (Blessed HP, optional +1 CHA/CON) or
  multiple classes even when the ruleset has them on: each read is guarded by
  `separate_race` (`leveling._effective_max_level`, wizard `_hp_plan` /
  `_post_racial_abilities` / class step, retainer generation and hire
  options, campaign `policy._derive`, and `sources.rule_applies` for the
  rule-gated human features and the sheet's rules list). Campaign policy: a policy fixing the
  other method keeps `demihumans: "both"` for an existing character
  (`RETAINABLE_CHOICES`, `retain(..., value="both")`); `content._identity`
  admits a PC's new race/class choice only when canonical policy is `both` or
  matches its method; a retainer's only when its method matches its PC's (the
  PC's is canonical or grandfathered), so grandfathered PCs can still hire.
  Every new class is also held to the one pairing gate,
  `sources.class_open_to_race` (a race-as-class character's race is its
  class's, `race_for_class`), so an imported elf cleric is refused in either
  game; `POST /retainer/add` likewise takes a race-as-class hireling's race from
  its class, never from the form.
- **Manual rolls + Strict Mode** — abilities, HP, starting gold, per-table feature
  choices, and the secondary skill each require a deliberate Roll press. Strict Mode
  locks each roll after one press; off = free re-rolls. A hopeless
  ability set (`subpar`: every score below 9, or two or more below 7) re-enables the Roll button under strict.
  Strict Mode is **not** a `RuleSet` field: it is the referee's live restriction on
  a whole campaign, stored on `campaigns.strict_mode` and applied immediately,
  existing characters included. Only the GM sets it (`CampaignService.set_strict`,
  posted beside the campaign rule form). The web layer reads it per request —
  `routes.character_strict` (active assignment) and `wizard._draft_strict`
  (campaign drafts) — and passes `strict` explicitly to `build_sheet`,
  `roll_pending_hp` / `cancel_pending_level_up` and the wizard gates; local mode
  and non-campaign characters are never strict. A rolled level-up hit die can be
  neither re-rolled nor cancelled (the sheet hides Cancel after a strict roll), and
  "forget spell" is refused server-side. Toggling it never bumps `rules_revision`, 409s a draft or
  touches `rules_overrides`; a rolled-but-unbought starting gold locks live.
  The kit-or-buy choice (CC2 quick equipment) is a deliberate pick under Strict,
  and Strict locks the rolls it makes: the choice itself once gold or any kit part
  is stored, each rolled kit part (a choose part pick by pick: a rolled pick
  stays, the part keeps taking picks), and rolling gold before choosing is
  refused. Apply locks the kit in every mode, strict or not
  (see "Starting kits").
  Back-nav gates: rolling abilities locks the preset and rules steps; rolling HP locks every
  step before HP (`class_setup`) — gates show a 🔒 breadcrumb state.
  Under race-as-class a class with no `race_locked` takes the race flagged
  `default: true` in `data/<game>/races/` (`GameData.default_race_id`, Human); a
  retainer hired with no race pick takes it too.
  HP is rolled a press at a time (`_roll_hp_step` in `wizard.py`): a set is one
  hit die per class; a race feature with `mechanical.hit_point_rolls: N` whose
  rule is in play (Human's Blessed; `features.hp_best_of`, never a race id) rolls
  N sets, one per press, and keeps the larger sum (ties keep the first). The same
  feature applies at level-up: `roll_pending_hp` rolls N hit dice, keeps the
  highest in `pending_level_up` and all of them in `pending_level_up_dice` (shown
  in the Level Up overlay; cleared on confirm/cancel). Under *re-roll 1s & 2s* each press first
  re-rolls only the latest set's dice still under 3, so the player sees every low
  die. `draft["hp_sets"]` (draft-only) keeps each die's result history (last value
  counts); `hp_roll` / `hp_rolls` appear only once every set is settled, and a
  partial roll already locks the earlier steps under Strict Mode. Non-strict
  *Re-roll HP* starts over from the first set.
- **Advanced Hit Dice** (PB p13) — a class may carry `advanced_hit_die` beside
  `hit_die` (PB and Demonic Grimoire classes; no Carcass Crawler class has one).
  `CharClass.rolled_hit_die(ruleset)` picks it while `RuleSet.advanced_hit_dice`
  is on; every HP roll (wizard sets, level-up, retainer hire/promote — retainers
  use the hirer's ruleset) and every die display goes through it. It is read live
  from the current ruleset, never stored: a rule change affects later rolls only,
  so it gets no campaign `retain`. Toggling it mid-wizard clears the draft's HP
  roll, like *re-roll 1s & 2s*. The class reference shows "1d8 (Advanced 1d10)".
- **Class Setup — consolidated advance** — `POST /{id}/hp` is the single "Next"
  handler. Sections present in the consolidated form declare themselves via hidden
  `<input name="section" value="...">` markers (values: `proficiencies`, `spells`,
  `features`); the handler runs `_apply_proficiencies` / `_apply_spells` /
  `_apply_feature_overrides` for each declared section, then saves and advances via
  `_next_incomplete_step`. The per-section routes (`/proficiencies`, `/spells`,
  `/feature-choices`) remain for backward-compat. Client-side `csValidate` enables
  the Next button only when all selection counts match their server-declared
  requirements (`data-required` attributes on `.prof-table` and `.card-grid`).
  `draft["_feature_choice_group_ids"]` (set at class-pick time) lets
  `_feature_choices_complete` determine completeness without threading `data` into
  `_next_incomplete_step`. `feature_choices_done` is retired.
- **Pending picks (remembered as made)** — on the multi-section steps every
  selection is posted as it is made (`savePicks` in `lib/state.svelte.js`, a queued
  JSON `POST /{id}/picks/{step}` → 204, no re-render), so a roll that refreshes the
  page, or leaving and returning, keeps it. Class Setup picks can't touch the
  canonical keys early (their presence marks a section done), so they wait in
  `draft["picks"]["class_setup"]`, keyed like the form fields (`weapon`,
  `specialise`, `spell_<cid>`, `cantrip_<cid>`, `choice_<gid>`, `param_<opt>`; a
  present key is authoritative, `[]` = none) and `_overlay_class_setup_picks` lays
  them over the page. Next validates and saves for real, then drops them; a feature
  roll drops its group's pick; downstream clears and any rules change drop all.
  Identity writes name/alignment/languages straight through (as the skill roll
  did) and holds only the skill dropdown pending. Rules is a single settings form
  and deliberately not auto-saved (each save can cascade-clear later steps).
- **Next gating** — every step's Next is disabled until the step is complete:
  Race/Class until a pick (`SelectOne`'s bindable `count`), Adjust until balanced,
  Class Setup until HP settles and every section is exactly spent (incl. option
  parameters), Identity until name + alignment (+ the skill roll when on).

---

## Sheet & UI

### Front end (Svelte, no page reloads)

- **Live campaign events** — `aose/web/live.py` + `lib/live.svelte.js`. A
  signed-in user in an active campaign (`session.live` on every payload) keeps
  one `EventSource` per tab on `GET /campaigns/events` (SSE; 204 otherwise,
  which stops EventSource retrying; `retry: 5000`, 20 s comment heartbeat). The
  in-process `EventHub` (uid → asyncio queues; thread-safe `publish`, drops on a
  full queue) hangs off `database.live_hub`; services publish via
  `publish_after_commit`, so rolled-back writes announce nothing. Events are
  `{kind, text, campaign, characters, mine}` written per recipient on the
  server (players get disguised names): referee award/HP/identify/reversal →
  the owner (`awards._announce` / `operation_text`, hooked in
  `_write_operation`; idempotent retries return before it), the referee gets a
  `mine` echo; party-stash move/identify and an award (or reversal) that
  reached the stash (`kind: stash`) → every member, once each. Not
  `mine` → a toast that stays until dismissed (nothing stored); an event naming
  a character on the sheet, the sheet's stash campaign, or the campaign page on
  screen → `refreshQuietly()` (one coalesced queued `reread`, deferred while
  typing until focus leaves the field). A reconnect re-reads once. Single
  process only — multiple workers would need a broker.
- **Catch-up fallbacks** — `lib/state.svelte.js`: events can be missed (sleep,
  network drop, no campaign), so a POST refused with 409 (stale revision, a
  party-stash thing already taken) toasts the reason and then quietly re-reads
  the current page (`reread`: same page only, no history entry, overlays stay
  unless their thing is gone, fresh `versions`). Shared pages (`sheet`,
  `campaigns/roster|character|activity`) also re-read on window `focus` /
  `visibilitychange` once older than 10 s, unless a text field has focus.
  `tests/test_browser_party_stash.py` drives the live push and both fallbacks
  in Chromium.
- **Toasts** — `toast(text, kind)`: `error` fades after 9 s, `info` after 4 s,
  `roll` (on-sheet dice, others' shared rolls) after 15 s; `event` and `dice` stay
  until dismissed (cap 50; "Dismiss all" past two), but only the latest `dice`
  toast stays: a new one replaces it, so a run of rolls (the wizard's six scores)
  never stacks over the page's buttons. On the sheet the stack sits above the dice
  dock.
- **Shape** — every page is a Svelte 5 component in `frontend/src/pages/`
  (`Sheet.svelte` + `pages/sheet/*`, `Wizard.svelte` + `pages/wizard/*`,
  `pages/campaigns/*`, `Index`, `Settings`), registered by name in
  `pages/registry.js`; shared pieces live in `frontend/src/components/`. Vite
  builds the browser bundle straight into `aose/web/static/app/` (`app.js`,
  `app.css`, fixed names — static is served `no-cache`) and a Node SSR module into
  `frontend/dist-ssr/`. Both are build output (gitignored); the Docker image builds
  them in a Node stage. Without a build the shell shows a "front end not built" notice.
- **Server contract** (`aose/web/spa.py`) — routes keep their URLs and contexts
  and call `page(request, name, context)` instead of a template. A request with
  `X-AOSE-SPA: 1` gets the JSON payload `{page, url, data, session, versions, game}`;
  `game` is the request's game's profile block (`id, name, short_name,
  movement_display, ability_columns, terms, saves, currency, skills`);
  anything else gets the HTML shell with that payload embedded
  (`<script id="aose-initial">`), so first paint needs no second request.
  Responses carry `Vary: X-AOSE-SPA` + `no-store` (Back must never resurrect JSON
  as a document). POST routes still mutate and 303; `SpaRedirectMiddleware` turns a
  3xx on an app request into `200 {"redirect": location}` so the client sees the
  target and its `#modal-…` fragment. Payloads go through `jsonable_encoder`, which
  drops plain `@property` values — expose derived model values as `computed_field`.
- **Client cycle** (`frontend/src/lib/state.svelte.js`) — `visit(url)` GETs a
  payload and pushes history; `submit(form)` POSTs `FormData`, follows the
  redirect, and renders the result. Requests run one at a time through a queue,
  and hosted forms are stamped with the character's `revision`/`identity` from
  `versions` (optimistic concurrency without the old HTML rewriter). Each payload
  also sets `app.game`, which Svelte components read for labels: `app.game.terms` and
  `app.game.currency` (and `coinIds()`), and for links to the game's settings and
  campaigns pages (`app.game.urls`, built by the server). Save labels reach Svelte through
  `sheet.saves` (built from `data.game.saves`); only Jinja reads `game.saves`. The character-list
  card appends the game's name only when more than one game is available.
  Components never key on an OSE label string: ability cells are told apart by
  column id (`lib/abilities.js` `cellIds`, matched by position against
  `app.game.ability_columns`; the engine's trailing XP cell has no column),
  captions use a column's `short` else its label (`cellCaps`), and movement
  follows `movement_display` (`speedText`: "Speed 40" and "120′ per turn" for
  Dolmenwood, feet for OSE). Wording comes from `terms` (`a_race`,
  `prime_short`, `xp_adjustment` among them), and the plaque and page titles
  read `brand()` ("{short_name} Character Builder"; "Character Builder" on a
  page with no game when several are available). With one game, every string is
  as before.
- **3D dice** — the server stays authoritative. `aose/engine/dice.py` keeps a
  request-scoped *tray* (`contextvars`): every physical die the engine draws
  (`roll`, `roll_die`, `roll_hp` — the kept die only, `roll_3d6_*`) is recorded
  as `{sides, value}` when sides ∈ {2,3,4,6,8,10,12,20,100}; odd table picks
  (`1d7` rows, weighted `random.choices`) are not dice and are not recorded.
  Roll code must draw through `dice._die`/`dice.record`, not bare `randint`, to be
  shown; `dice.unrecorded()` suspends the tray for rolls with no on-screen readout
  (retainer hire and promotion). Each roll call is also kept in `tray.rolls` as
  `{label, notation, dice, total}` (`dice.labelled("Hit points")` names it at
  the route). `SpaRedirectMiddleware` opens the tray per app request and adds
  `"dice"` plus `"rolled"` (`dice.describe`: "Hit points: 1d8 → 6; 3d6 → 12
  (4 · 2 · 6)"; a roll with an `outcome` ends "— saved (needs 12)") and any
  `"notice"` (`dice.notice`) to `{"redirect"}`; the client toasts `rolled` (kind `dice`)
  once the dice settle. On the client, `handle()` starts
  `rollDice(dice)` (`lib/dice.svelte.js`) in parallel with GETting the target and
  commits only once the dice settle. The library (`@3d-dice/dice-box-threejs`,
  three.js + cannon-es; predetermined `NdS@v,…` notation, d100 = tens die + d10)
  is a lazy chunk warmed on idle, never imported in SSR; any failure or a 9 s
  timeout just skips the show. Two library patches live there: the forced-d4
  result is cleared (0.0.12 bug) and d4 numerals are drawn larger. Mode
  (`sound`/`silent`/`off`, `localStorage aose.dice`, default off under
  `prefers-reduced-motion`) is the plaque's `DiceToggle`. Sounds are self-hosted
  in `aose/web/static/dice/sounds/`. So only 3d6 tumble at a time, the wizard
  rolls abilities one score per press (`POST …/abilities/roll` rolls the next of
  STR→CHA into `draft["ability_dice"]`; `draft["abilities"]` appears only with all
  six, so downstream code sees a full set or none). *Roll again*
  (`POST …/abilities/reset`) shows once all six are in, wipes them and restarts at
  STR; under Strict Mode only a hopeless set may start over, and the first roll
  already locks the rules step. HP and the secondary skill follow the same rule: any
  extra or re-rolled die (Blessed's second set, 1s & 2s, "roll for two skills")
  is a press of its own, so the player throws it.
  `lib/events.js` installs the document listeners: same-origin links and every
  form submit go through the cycle (a component vetoes with `preventDefault`,
  e.g. a confirm), Back/Forward re-fetch. Native URLs — `/static`, login/logout,
  `…/export`, `…/pdf`, `…/print`, `?print=1` — load normally.
- **Reload semantics** — the DOM persists across actions, so state the old full
  reload reset is reset explicitly: `app.dataVersion` bumps on every payload and
  pending picks (qty, move destination, sell mode, wizard card picks) are writable
  `$derived`s keyed on it; forms with static defaults opt into `data-reset`
  (`form.reset()` after success); a few forms remount under `{#key app.dataVersion}`.
  A different page (name + path) remounts the page component and scrolls to top.
- **Overlay controller** (`frontend/src/lib/overlay.svelte.js` +
  `components/Overlay.svelte`) — single-open drawer/modal/popover, triggered by
  `data-drawer`/`data-modal`/`data-pop`, dismissed by Esc/scrim/`data-close`.
  After a successful submit a modal/popover closes (as the reload did) but a
  **drawer stays open** at the same tab and scroll. Only the opening the action
  was sent from closes: `postForm` notes `overlayOpening()` when it sends, and an
  overlay opened or reopened while the answer was out stays open; a redirect fragment
  (`#modal-levelup-fighter` after a level-up roll) reopens that overlay.
  `Overlay.svelte` wraps its content in `<div class="ov-card parch">`, torn by a
  clip-path seeded from the overlay id; the outer element keeps every class/id the
  controller reads. Closed overlays are `pointer-events:none` and `inert` (`Overlay.svelte`),
  so neither Tab nor a screen reader reaches them; an open modal or drawer is `aria-modal`
  and keeps Tab inside itself (`keepTabInside` in `lib/events.js`); popovers stay non-modal.
- **Look: the Sheaf** (mid-transition, spec `2026-12-02-sheaf-ux-glowup-design`) —
  `aose/web/static/sheaf/{tokens,chrome,parts}.css` load after the old zine sheets in
  both shells (`spa._STYLESHEETS`, `base.html`). `tokens.css` re-points the old zine
  tokens (`--sheet`, `--stamp`, `--display`, …) to sheaf values, so pages not yet
  redesigned still read as parchment; stage 7 drops the aliases with the zine CSS.
  Both shells render the brass `.plaque` (phone ☰ `details.menu`; up to 900px the
  plaque shows only the current section's link beside ☰, and up to 480px not even
  that, with the nav `flex:none` and the title ellipsizing, so ☰ always stays on
  screen), a `.page-lay`
  holding a backing `.page-paper` parchment layer behind an unstyled `main.page`
  (never put filter/clip-path/z-index on main or its wrapper — overlays are fixed
  inside it), and the `.credits` footer. Deterministic helpers (`seedFrom`,
  `tornPolygon`, `lean`, `railState`) live in `frontend/src/lib/sheaf.js`, unit-tested
  by `node --test` via `tests/test_frontend_unit.py`. Fonts/icons/images are
  self-hosted; credits in `aose/web/static/CREDITS.md`.
- **Test-time SSR** (`aose/web/ssr.py`, `frontend/ssr-server.mjs`) — with
  `AOSE_SSR=1` (set by `tests/conftest.py`) one long-lived Node process renders
  each payload into the shell, so HTML assertions check the real components.
  Hydration anchors are stripped. `conftest` rebuilds the bundle when any
  front-end source is newer, so the suite needs Node/npm. Production never SSRs.
  Svelte escapes only `&`, `"` and `<` in attributes (assert `&lt;table`, not
  `&lt;table&gt;`).
- **Jinja that remains** — `sheet_print.html` (+ `campaigns/_sheet_gameplay.html`)
  for print/PDF, public shares and the read-only campaign sheet (embedded via
  `iframe srcdoc`), and `auth/login.html` (+ `base.html`).
  `render_print_sheet(sheet, *, game, …)` takes a required `game` profile, so a
  missed caller fails loudly; the templates read their labels from it.
  `sheet_print.html` groups its sections into `.pg` sheets (`data-sheet` I The Record,
  II Particulars, III Possessions, IV Grimoire when `spell_lists`/`mental_powers`, and
  `ledger` — the Campaign Ledger, from `_sheet_gameplay.html` — in campaign view). Its
  inlined `print.css` lays the sheets on the desk on screen (no tabs, no script) and
  prints one landscape Letter page per sheet, ink only. Still no form, no link.
- **Campaign ledger sheets** — `pages/campaigns/Shell.svelte` adds `.leafpage.ledger`;
  `aose/web/static/sheaf/ledger.css` re-skins the existing campaign markup (`.group`
  → banderole banner over ruled lines, `.btn` → gem action, ruled tables).

### Sheet

- **The sheaf** — `frontend/src/pages/Sheet.svelte` composes fixed 1100 × 850 sheets in
  `components/sheaf/Sheaf.svelte`: I The Record (`pages/sheet/RecordSheet.svelte`), II
  Particulars, III Possessions, IV Grimoire, only when something on it can be used now:
  `CharacterSheet.grimoire` (`view.casts_now`: a casting class with a slot at its level,
  a scroll it can cast, a spell-like innate ability or mental powers; a 1st-level cleric
  has none), or research with a spell to research, the player's own spells or a project.
  The stage (1180 × 890) is scaled by `fitScale` to the window; each sheet has its own
  divider tab (`role=tab`, staggered); choosing one plays the C5 pull-out/lay-down
  shuffle (WAAPI, with a timeout guard so a stalled timeline never locks the sheaf);
  ←/→ PgUp/PgDn step in reading order; lower sheets are `inert`; `#sheet-n` opens a
  sheet on load (read only, never written). Overlays stay outside the stage (it is
  transformed). Lists whose length depends on play sit in `components/sheaf/ScrollArea.svelte`
  (inked rail via `railState`; blank ruled lines fill the rest); banderole headings are
  `Ribbon.svelte` (`lean`). Styles: `aose/web/static/sheaf/sheet.css`, every rule scoped
  under `.sheaf`; the sheet page sets `.page-lay.bare` so the backing parchment hides.
  Possessions reuses `InvPane` per location (all overlay ids unchanged); the purse shows
  Carried coins only; the encumbrance bar marks `EncumbranceTable.thresholds`. Delete
  lives on the roster (`components/DeleteCharacter.svelte`, `modal-delete-{id}`), not the sheet.
  **Slot mode** (see Encumbrance (Slots)): `CharacterSheet.slot_encumbrance`
  (`SlotEncumbranceView`: equipped, packed, bands, current band, movement),
  `ContainerView.slot_fill` (`SlotFill`: used / capacity) and `status.slots` on
  animals and vehicles. Each is optional and left out of every dump while None by
  `OmitWhen` (`aose/models/omit.py`: a wrap serializer, because older Pydantic 2.x
  ignores `Field(exclude_if=...)`; `full_dump(model)` keeps every
  field), so the golden sheets are unchanged. `SlotEncumbranceView.encounter` holds
  each band's encounter speed, so the band table does no maths. The
  possessions sheet shows the slot box (`slot-box`, `slot-equipped`, `slot-packed`
  with band marks and an over line) in place of the cn bar; `modal-slot-encumbrance`
  holds the band table and the STR line; `InvPane` and `ContainerModal` show the
  fill badge (`slot-fill`), and `InvPane weighed={false}` hides its cn column; `RecordSheet` shows a movement hint; `CompanyList` and
  `CompanionSheets` show carrier items; `slotFill()` in `lib/format.js` formats
  them. The print sheet has a slot row, and its container lines show the slot fill.
  **Phones** (≤ 900px): the stage is untransformed, each folio scrolls itself with an
  `InkRail` (`class=leafbar`) down its right edge, divider tabs sit along the bottom, grids
  go single-column and list areas cap at six rows; `ScrollArea` measures the cap
  (`capState`) and offers "… n more ☞", which opens the list full-screen (`.sa.open`).
  **Company** (Possessions) is `pages/sheet/CompanyList.svelte`; each row lays a companion
  card (`pages/sheet/CompanionSheets.svelte`, `modal-companion-{id}`, `data-keep-open`
  so its own forms post without closing it). Hiring is `modal-hire` (`HireRetainer bare`).
  A retainer's full sheet replaces the PC's sheaf in place — see Companions & Holdings.
- **Portrait** — Particulars' right column opens with the portrait frame (2:3,
  `.likeness` / `.portrait` / `.pframe` in `sheet.css`) beside Tongues & Trade, then
  Arms (weapon proficiencies, when the rule is on), grant rolls and Notes; on phones
  the frame stacks above. Pressing it opens `modal-portrait`:
  `components/PortraitPicker.svelte`, a preview with its save button beside radio
  thumbnails (the race's own first, the rest behind "More portraits"; on phones the
  button is pinned to the modal's foot), which the wizard's identity step uses too.
  Nothing is picked for a race with no portrait (never another race's art, and the
  save button stays disabled), and reopening the modal forgets a pick never saved.
  The page payload's `portrait` (`{id, url, thumb, race, label}`) and `portraits`
  (each with `own`) come from the route, not `build_sheet`, so the golden sheets
  don't carry them.
- **Skills (d6)** — `CharacterSheet.skills: list[SkillRow] | None`
  (`engine/skills.skills_detail`, set by `build_sheet`), left out of dumps while
  None (a pack with no general skills and no class block). Each row's `display`, `base_display` and `next_display` are formatted on
  the server by `format_target`, one function for the live, print and SSR sheets.
  Particulars has a Skills ribbon and `ScrollArea` after Innate: a row per skill with
  its display (`.w`) and a dagger (`.dag`) when any breakdown line is conditional,
  each opening `modal-skill-{id}` (in `SheetModals.svelte`, beside the save
  overlays) with the start, the points, every breakdown line and the result; the
  dagger's title reads "Conditional — touch to read". The Choices picker in `LevelupChoices.svelte`
  has a `skills` branch that posts `class_id` and `skill_id` to
  `POST /character/{id}/skills/spend`, listing only the class's rows that have a
  `next_display`; the Choices seal and the level-up reminder count skill points too
  (the reminder reads "new proficiencies, talents or skill points"). The print sheet
  has a Skills section before Secondary Skill, one line per row, each dagger
  followed by its conditional lines ("† Search: Target −1 — in woods (Keen Ears)"),
  as the AC and attack blocks print theirs. On a phone the picker's form wraps
  inside its panel (`.capacity-picker .inline-form`), so the button stays on screen.
- **Design system** — one language, the sheaf: stylesheets under
  `aose/web/static/sheaf/` (`components.css`, `tokens.css`, `chrome.css`, `parts.css`,
  `sheet.css`, `pages.css`, `ledger.css`), fonts self-hosted under
  `aose/web/static/fonts/` (Uncial Antiqua, IM Fell English, Alegreya, Alegreya Sans SC).
  The zine sheet, `wizard_cards.css`, `campaigns.css` and the Oswald/Bitter fonts are
  gone. **Read `docs/STYLE-GUIDE.md` before any sheet/UI work.**
- **Acquisition (one shop for sheet, wizard and awards)** — every "get a thing" is an
  `AcquisitionLine` (`aose/models/acquisition.py`, `extra="forbid"`): `kind` catalog |
  enchanted | spell_source | gem | jewellery | possession, `count` = units the holder ends
  up with (default the catalog bundle: one arrow pick = 20 arrows), strict-bool
  `identified` + `appearance`, per-kind fields. `aose/engine/acquire.py` owns it:
  `AcquisitionContext` presets (`sheet_context` buy+add, all tabs; `wizard_context`
  buy-only Shop, no magic; `award_context` add-only, no companions, every category
  folded (`fold_all`)). The game's `GameProfile.shop_categories` orders and names the
  shop's categories and marks the rarely bought ones (`rarely`: vehicles, ship
  weaponry, poisons, mounts, tack), which every host opens folded (`catalog.folded`).
  `catalog.free_adds` says whether free additions are open, and `catalog.weight` which
  weight column the rows show ("cn" under detailed encumbrance, with gear the rules
  don't weigh shown blank and a category note giving the flat allowance; "slots"; or
  none). The rest of the catalog feed the one catalog
  builder `catalog(data, context)` (Shop rows carry `default_count`, `stackable`,
  `identifiable`, `class_allowed`; Enchant/Scribe/Treasure tabs); `validate` checks a
  line against a context; `apply(holder, line)` is the only code that turns a line into
  inventory and is holder-agnostic (a `CharacterSpec` or a `PartyStash`, which refuses
  companions only; possessions are accepted); `buy` charges one bundle from the coins on the person (`currency.on_person_coins`:
  loose carried coins, then those in carried containers such as a kit's belt pouch;
  the sheet's purse shows the same coins, `currency.purse`). Endpoints:
  `POST /character/{id}/acquire` and `POST /wizard/{draft}/acquire` (form `line` JSON +
  `mode`). **The receipt:** a sheet buy goes through `buy_with_receipt`, which records a
  `ShopReceiptLine` (what was bought, the units, the copper paid, the stacked or
  instance ids) on `CharacterSpec.shop_visit`. `POST /character/{id}/acquire/return`
  (`line_id`) undoes one line at full price (`return_purchase`: a stack loses the
  units, newest first; a container, animal or vehicle must be empty);
  `POST /character/{id}/acquire/done` clears the visit when the drawer closes. After
  that there are no refunds: the sheet's Refund mode is gone (`remove_modes`
  drop and sell; `_no_sheet_refund` refuses `refund` on the inventory, container,
  animal and vehicle routes), so selling is the only way to coin. Front end: `components/ShopPicker.svelte` renders a catalog and only calls
  `onpick(line, mode)` (two intents on the sheet, Market and Found or given, so a row has one button; a
  category index; it folds `catalog.folded`, sinks rows the owner can't use and gives
  the reason in words when such a row opens); the sheet drawer and the wizard post the
  line via `lib/acquire.js` and show `components/ShopFoot.svelte` (purse, spent, load,
  receipt with Return), the award page drops it into a lot. Owned-item management
  (equip/stash/move/sell) stays in the inventory box.
- **Strict shop (campaign restriction)** — like Strict Mode, a live GM
  restriction on a whole campaign, not a `RuleSet` field: `campaigns.no_magic_shop`
  (an older hosted DB gains the column at startup via
  `repository.add_campaign_columns`), set by `CampaignService.set_no_magic_shop`
  beside the rule form (`CampaignRestrictions.svelte`). `routes.character_magic_shop_open`
  reads it per request (active assignment only; local mode and non-campaign
  characters are always open) and passes `allow_magic` to `sheet_context`, which
  then drops magic catalog items (potions, scrolls, …) and the Enchant/Scribe tabs
  for buy and add alike, so `validate` refuses them on `POST /acquire` too. It also
  closes free additions (`sheet_context(strict_shop=True)` sets `free_adds` False:
  `validate` refuses `add` of anything but a note, `acquire.STRICT_SHOP`, and
  `coins/add` with a positive count answers 403), so what players find comes from
  GM awards; notes stay open. The column keeps its old name; the label is "Strict
  shop". The wizard shop never sells magic anyway.
  Toggling it never bumps `rules_revision`.
- **Print sheet** — `sheet_print.html` mirrors the live sheet; conditional AC/
  attack/save lines and situational `vs:*` bonuses appear as footnotes.
- **`build_sheet(spec, data) -> CharacterSheet`** (`aose/sheet/view.py`) assembles
  every derivation. Block models (`SpellListBlock`, `SpellListLevel`, `SpellRow`,
  `MentalPowersBlock`, `ACBreakdown`, `AttackBreakdown`, `SaveBreakdown`,
  `EncumbranceTable`, etc.) live alongside it / in their engine modules.
  `spell_lists_view` returns one `SpellListBlock` per caster type (arcane/divine),
  merging class spells, scrolls, and spell-backed innate abilities into a single
  `SpellRow` list per level. Source labels show only when a block has 2+ distinct
  sources (`show_labels`). `pages/sheet/SpellRow.svelte` / `SpellModal.svelte`
  render every row uniformly.
- **Per-item modals** — every clickable entry in the inventory section (carried/
  stashed/equipped gear, containers, ammo, worn magic items) opens a dedicated
  `overlay modal` (`pages/sheet/InventoryModals.svelte` → `ItemModal`,
  `ContainerModal`, `MagicModal`, `AmmoModal`, …) showing properties via
  `components/DetailCard.svelte` (`item_card()` stats + markdown description) and
  safe management actions (equip/unequip, stow, stash/unstash, load/unload ammo,
  use-charge). Destructive actions (drop/sell/refund) are **drawer-only** — never in
  a sheet modal. An owned item's card is its composed item (material, condition,
  enchantment; its own weight and price); `item_card(variable_damage=)` shows the
  die the attack row uses (the variable die, and a versatile weapon's two-handed
  die only under Variable Weapon Damage). Enchanted rows (`MagicItemView.detail`)
  carry the card too; an unidentified one shows only the mundane item.
- **`showRemove` boundary** — `pages/sheet/InvRowActions.svelte` accepts
  `showRemove` (default true). Sheet modals pass `false`; the management drawer uses
  the default. Move/sell/drop/consume all ride `StackActions.svelte`.
- **Launcher modals** — equipped weapons that accept ammo expose a Load
  `<select>` + Unload form in their modal, keyed by `manageable_item_id` /
  `ammo_load_options` (both use the plain catalog weapon id).
- **Shop expander** — `ShopItem.detail` (populated by `item_card(i)` in
  `shop_categories`) renders in a `row-detail` expander row toggled locally (same
  pattern as drawer inventory rows); the toggle ignores clicks inside
  forms/buttons. `shop_categories` accepts `include_magic`, `allowed_weapons`,
  `allowed_armor`, and `allow_shields`; each `ShopItem` carries `class_allowed`
  (via `class_allows()`).
- **Wizard "Select one" menus** — race/class choices (`pages/wizard/SelectOne.svelte`) are a
  parchment list of radio (or checkbox, multiclass) rows with gem markers beside a sticky
  detail card for the highlighted row; its body is built by `aose/web/book.py`
  (`class_entry`/`race_entry`/`spell_entry`) and rendered by `components/BookEntry.svelte`.
  Unavailable rows are struck through and carry their reason; a multiclass menu disables
  the rest at the cap. On phones the card is hidden and a row opens `#wizard-detail` (a
  modal with Select). The spells step renders the same entries inline as expanders with a
  Learn/Forget toggle and slot cap.
- **Other pages in the sheaf** — styles in `aose/web/static/sheaf/pages.css`, pages scoped
  under `.leafpage`. The roster (`pages/Index.svelte`) is small sheafs on the bare desk
  (`.page-lay.bare`) with New/Import on a slip; the wizard breadcrumb is divider tabs
  (done → link, current → `aria-current="step"`, todo → blank, locked → wax seal); Settings
  is "Rules of the Table" (shared `RulesetFields`, ink checkboxes); `NotFound.svelte` and
  `auth/login.html` are single torn cards on the desk (`base.html` takes a `lay_class`
  block). Login keeps Google's own white sign-in button.

### The Record's layout

The Record (`RecordSheet.svelte`) and a retainer's (`RetainerSheet.svelte`) keep
the folio's fixed 850 px in every AC system, rule combination and character: each
band has a fixed height, and anything that grows with play scrolls inside its band.
The design review behind it lives in the project docs ("Sheet layout review").

- **Identity block** — `.idrow` areas `"name meta" "fields meta" "xp meta"`: the
  meta column (Rules, Player, Campaign, a retainer offer) runs down beside the name,
  fields and XP row, and its Grant/Drain controls sit at its foot. Print / PDF / Share
  sit inside the name frame (`.namebox .corner`); the name's lettering shrinks with
  `100cqi - 190px` so it never wraps the frame taller. Long notes (a retainer offer,
  an employer) are one line with the full text in `title`; phones show them whole.
  The GM rules link lives in the Rules modal, not on the sheet face.
- **Weapon table** — `pages/sheet/WeaponTable.svelte`, shared by both Records,
  with its rules in `lib/weapons.js` (`orderAttacks`, `attackNotes`). An attack line
  above it gives the system's base figure (Attack ±n, THAC0 n, or Matrix row THAC0 n),
  Missile and Attacks per round, and opens the breakdown. The columns follow the AC
  system:
  - ascending AC and THAC0: Weapon · Dmg · Hit · [Range] · Notes. Hit already gives the
    roll, so there is no per-AC grid (the owner's call). Range shows only when some row
    has one;
  - the attack matrix: Weapon · Dmg · Hit · AC 9 … −3 (`attackCells`), with the notes
    as small capitals in the name cell, because the matrix holds at 20 and the grid
    carries information.

  Notes come from `attackNotes`: non-proficiency, specialisation, two-weapon
  penalties, loaded ammunition, then the weapon's qualities
  (`AttackProfile.qualities`, the authored ids, named from
  `weapon_qualities_reference`) less melee and missile, plus the thrown figure. The
  table holds three ruled rows and scrolls past them with an `InkRail`; Unarmed sits
  last, muted, beside a weapon. On phones the Range and Notes columns fold under the
  weapon name (`.pnotes`) and the matrix becomes a strip of rolls under each weapon
  (`tr.mxhead`, `tr.mxrow`).
- **Particulars** — a race feature with `sheet: false` (`RaceFeature.sheet`: height
  and weight, choosing a class, starting equipment) is for building a character and
  never reaches the sheet or print; referee options keep their own
  `mechanical.referee_option` (off the face, on print). Skills show up to nine rows,
  four when the left column also holds tables, turning, innate uses or faith; Tongues
  & Trade sits in the right column above Notes.

---

## Hosting & auth

All auth behaviour is **off by default**. When `AOSE_AUTH` is not set (or `0`)
the app is identical to the local-only single-user build — zero behaviour
change. Auth is enabled by setting `AOSE_AUTH=1`.

- **`AuthConfig.from_env()`** (`aose/web/auth/`) returns `None` (auth off) or an
  `AuthConfig` instance (auth on). The `create_app()` factory accepts an optional
  `auth_verifier` keyword for testing; production uses `GoogleIdTokenVerifier`.
- **`WorkspaceAuthMiddleware`** resolves `request.state.{characters_dir,
  drafts_dir, settings_path}` from the session. Local mode uses the existing
  JSON directories. Hosted `characters_dir` is an owner-scoped
  `HostedCharacters(database, uid, games)` handle; existing storage helpers dispatch
  through it for index, wizard, import/export, print/PDF and every owner edit.
  Hosted POSTs acquire `BEGIN IMMEDIATE` before reading mutable character state;
  nested service calls reuse that connection. Busy acquisition runs away from
  the event loop, has a bounded wait, and returns recoverable 503 on contention.
  Owner character forms carry immutable UUID and revision, captured with the
  rendered spec; missing/stale versions return 409. This also prevents an old
  form changing a replacement character that reused an address.
  Hosted wizard completion stores a durable draft-to-character UUID marker
  in the same transaction and removes the draft only after commit; failed
  commits preserve the draft and repeated completion returns the saved result.
- **Hosted state** — one `state_dir()/aose.sqlite3` holds
  `characters(id, owner_uid, spec, revision, shared)`: `id` is the permanent
  uuid4 hex that is also the URL key (`/character/<id>`; no slug, renaming
  never changes it), `spec` the validated `CharacterSpec` JSON. `_migrate_characters`
  (`aose/characters/database.py`) upgrades older DBs in place at startup —
  idempotent, re-checked under the write lock. Drafts/settings remain under
  `users/<uid>/`. `safe_uid` validates the session before path construction.
  Examples seed once per user and game: `seeded_games(uid, game)` records each
  game whose examples (`workspace.examples_by_game`, by each file's
  `ruleset.game`) the user was given, so a game switched on later seeds its own;
  `Database.__init__` backfills `ose` for users with a `hosted_users` row and no
  `seeded_games` row (seeded by an older build). Auth off, `_bootstrap_characters`
  seeds an empty characters folder with the available games' examples. Local JSON storage is
  `<id>.json`; the portable export format is unchanged.
- **Usernames** — `aose/web/auth/usernames.py`, table `usernames`: one
  site-wide, immutable, unique handle per user, chosen at `/welcome` on first
  sign-in. The auth gate redirects any signed-in user without one to
  `/welcome`. It is the Player shown on sheets and the plaque (never the
  email); campaign `members`/`join_requests.display_name` are a denormalized
  copy, and campaign create/join no longer ask for a name.
- **GCIP Google-only sign-in** — the `/login` page loads the Firebase JS SDK
  from CDN (the one exception to the server-rendered-only ethos) and triggers a
  Google OAuth pop-up. The resulting ID token is POSTed to `/login/session`,
  which calls the verifier → `resolve_access` (below) → sets a signed
  `SessionMiddleware` cookie (itsdangerous). After sign-in the page goes to
  the local `?next=` path the gate sent the user from.
- **Keyless token verification** — `GoogleIdTokenVerifier` checks the JWT
  against Google's public certificates via `google-auth`, then rejects it
  unless `aud` and `iss` both name this project. That binding is what does the
  security work: the signing key is shared across every Google project, so a
  valid signature alone says nothing about origin. **Not firebase-admin** —
  its `auth.verify_id_token` resolves Application Default Credentials while
  constructing its API client, before inspecting the token at all, so a
  keyless container rejects every sign-in with `DefaultCredentialsError`
  (valid and forged tokens fail identically). Verifying against public certs
  needs no credentials, which is what keeps a service-account key off the
  deployment entirely.
- **Access grants** — `aose/characters/access.py`, tables `access_grants(email,
  tier, packs, is_admin, granted_by, granted_at, note)`, `access_log`,
  `sign_ins(email, uid, first_at, last_at)` and `access_meta`, created by
  `Database.__init__`. `resolve_access(database, email, uid, admin_emails,
  signing_in)` runs on **every** request (in the thread pool), not only at
  sign-in, so a revoke takes effect on the next request; `None` clears the
  session and redirects to `/login`. An email is let in by its grant row, by
  `AOSE_ADMIN_EMAILS` (`AuthConfig.admin_emails`, every pack), or once by
  grandfathering. With `open_public` (`AOSE_PUBLIC_OPEN=1`, which needs
  `AOSE_PUBLIC_TIER=1`) an email with no grant is let in as
  `Access(tier="public", packs={"*"})`, which `registry_for(public=True)`
  narrows to the public packs' safe view; a grant still wins. The first sign-in pins email to uid in `sign_ins`; a later
  uid for the same email (a recycled address) is refused and logged until
  `aose.admin access confirm`. The result, `Access(packs, is_admin)`, is on
  `request.state.access`. Grants are managed with `python -m aose.admin`
  (`access list|grant|revoke|confirm|import-whitelist`, plus `health
  [--deep]`), which opens SQLite directly and runs no migrations.
  `whitelist.txt` is read **once**: `import_whitelist` grants each listed email
  the available games and writes a `whitelist_import` marker (only after the
  file was read). A `*` line becomes no grant; instead the uids in
  `hosted_users` at import time are recorded and each is grandfathered in (with
  the imported packs) at its next sign-in or request. No email is sent at any
  point.
- **Request limits** — `aose/web/ratelimit.py`, checked first in
  `WorkspaceAuthMiddleware` when sign-in is on: in-memory sliding windows
  (one process, so no shared store), per client IP for `signin`
  (`POST /login/session`) and `read` (every GET but `/static`), per uid for
  `write` (other POSTs). Over a limit answers 429 with `Retry-After`; a POST
  body over 2 MB answers 413. `AOSE_RATE_LIMIT=0` turns them off (the test
  suite does). Storage caps per account: `AOSE_MAX_CHARACTERS` (default 200,
  `StorageLimitReached` → 403, checked when a hosted save creates a
  character) and `AOSE_MAX_CAMPAIGNS` (default 20, refereed campaigns,
  `CampaignError(403)`).
- **Packs per request** — `registry_for(games, packs, site)`
  (`aose/web/sites.py`) builds the request's narrowed registry,
  `Games.subset(packs, available)` (`_Subset` delegates `get` to the parent and
  raises `UnknownGameError` outside its packs). Without a site it keeps every
  loaded pack (so switched-off games still get their "not available here"
  handling) minus those the grant doesn't name; the offered games are the
  available ones the grant names, and none answers the no-access page (403
  HTML, JSON for the SPA). The middleware puts it on `request.state.games`,
  and `game_context.request_games` and `resolve_workspace` read it first, so
  every route sees only the user's packs; a character of another pack answers
  404 (`UnknownGameError` handler) even when shared. Campaign SSE streams
  (`live.stream(still_allowed=, shows=)`) re-check access on a timer every
  heartbeat, whatever the traffic, and drop events for a game that isn't
  available.
- **The public view and the public tier** — `aose/data/public.py`
  `sanitize_pack(pack_dir, out_dir)` writes a pack's public view, driven by the
  pack's `public.yaml` (absent: private; Dolmenwood says `public: false`). OSE
  follows the OSE Third-Party License v1.8, which lets a product name the
  content of any official OSE book but copy none of its text: so OSE's
  `public_publishers: [Necrotic Gnome]` makes every source whose `publisher`
  (`sources.yaml`) is Necrotic Gnome public (the core books, the Demonic
  Grimoire, every Carcass Crawler issue; a new book of theirs is public once it
  is in `sources.yaml`), and any other source private (no publisher: private).
  It works on the YAML and fails closed: an entry whose `source` is private
  (listed in `private_sources`, or from another publisher), whose `page:`
  names a private book (`page_prefixes`), or that sits in a `blocks` entry
  (`file` or `file#key`, for blocks with no source of their own) is removed,
  with every reference to its id (list items, mapping keys, entries naming it;
  `prune_exempt` lists mappings whose keys only look like ids). Every other
  string is closed: only short strings survive (`keeps`: five words, 48
  characters; `MECHANIC_KEYS` such as `name`, `range`, `duration`, `movement`
  and a monster's stat line (`attacks_text`, `hd_text`, `number_appearing`...)
  keep twelve), never a sentence however short (`is_sentence`: "Unharmed by
  cold." is the book's own words), and the rest becomes a pointer to the
  entry's book and page. Every class, race, spell, item, enchantment and spell
  list of a public book has a `page:` ("PB p142", "CC1 p6": Carcass Crawler
  pages are the printed page numbers; a bare number, as specialists use, is a
  page of the entry's own source; checked by `tests/test_public_pack.py`;
  nested entries inherit it; an entry with no source points to the core book),
  and `page_books` in `public.yaml` turns the prefix into the title: "See
  Old-School Essentials Player's Book (2026 edition), p. 142." (the core books'
  pages are the 2026 edition's). `product` in `public.yaml` (title, subtitle,
  notices) is written into the view's `game.yaml` (`GameProfile.title`,
  `subtitle`, `notices`): the licence asks for a title without "OSE" and for
  the trademark notice and "Requires Old-School Essentials", so the public
  site's plaque, page titles and sign-in page read the view's title, and the
  footer shows its notices; full access keeps "OSE Character Builder" and no
  notices. The private-source machinery is tested on a copy of the data that
  keeps Carcass Crawler private (`tests/restricted.py`).
  Private optional rules are made unoffered (a removed option) or pinned to
  their default (a removed rule, and every field of a private source's
  `SUPPLEMENT_RULES` panel), so the result loads through `GameData.load`.
  Comments never survive. `public_pack` builds it once per process into a
  temporary folder; `Games.public_registry()` holds each public pack's view
  (`full` points back at the full registry; `removed[game]` is
  `lacked_ids(full, view)`, the catalogue keys the view lacks). A grant's
  `tier` is `full` or `public`; a public grant gets the public registry from
  `registry_for(..., public=True)`, only while `AuthConfig.public_tier`
  (`AOSE_PUBLIC_TIER=1`) is on, and is refused at sign-in and on every request
  otherwise (`aose.admin access grant --public`). Content the view lacks is
  refused whole, never shown in part or saved through the view:
  `games.view_lacks(spec, view)` (a lacked id anywhere outside the rulesets, or
  a ruleset value the view doesn't offer or whose pins it would change,
  `rules_beyond_view`) makes `storage.load_character` and the shared sheet
  raise `NotInView` (403 page or JSON), the index lists such a character as
  unavailable, `/import` refuses it, and the wizard refuses a draft started
  with full access. Campaigns: `aose/campaigns/footprint.py`
  `campaign_lacks` checks the game, the referee's rules with every override,
  every assigned character, every row of every table with a `campaign_id`
  (stash, retainers, previews, operations, treasure) and the operations'
  recipients; the auth middleware refuses any `/campaigns/<id>…`, join or
  receipt path whose campaign lacks something, on every read and write, and
  live events of such a campaign are dropped. What a public view's pages show
  is trimmed too: the rules form lists only shelves and rules of sources the
  view has (`shelves_payload(hidden=...)`, `ruleset_for_form`), and
  `spa._for_view` drops payload keys naming a private source. The leak check,
  `aose/data/leaks.py` `LeakCheck.from_packs`, flags six-word runs of text the
  view doesn't keep (`run`, at least four alphabetic words), names of private
  entries that no public entry shares (`name`), and private books' page
  references and titles or source ids (`ref`, read from the packs: the private
  packs' page prefixes and names, and each public pack's private sources); `tests/test_public_served_output.py` runs it over the public
  tier's pages, the wizard, a campaign page, `frontend/src/` and the built
  bundle, so front-end copy must be our own words, not the books'. The tier
  stays off on the hosted site until `AOSE_PUBLIC_TIER=1` is set there.
- **Sites (`AOSE_SITES`)** — `aose/web/sites.py` `parse_sites` reads
  `host=game,...` (a `*.` prefix matches subdomains, longest wins; unknown
  games, bad hosts and duplicates raise `SitesError`) into `app.state.sites`.
  With sites set, the middleware matches the `Host` header (never
  `X-Forwarded-Host`; port stripped): an unknown host answers 404 except
  `HOSTLESS_PATHS` (`/healthz`, `/robots.txt`), and a known one sets
  `request.state.site_game` and narrows the registry to that one game. The
  index lists only that game's characters, and a character or campaign of a
  game another site serves raises `CrossSiteRedirect` (303 to the same path on
  that host). Hosted mode refuses to start with neither `AOSE_SITES` nor
  `AOSE_GAMES` set. Seeding at sign-in uses the site's game. The dev server
  sets `localhost`, `127.0.0.1` and `*.localhost` to OSE and
  `dolmenwood.localhost` (and subdomains) to Dolmenwood.
  A host may end `:public` (`builder.example=ose:public`; `public_sites` reads
  them into `app.state.public_sites`): a public site serves the public view of
  its game to every signed-in account, full grants included, and lets
  public-tier accounts in without `AOSE_PUBLIC_TIER`. Once any site is public,
  every other site is full-only (`request.state.full_only`): a public-tier
  account is refused at sign-in ("not invited") and on any page (403), and the
  sign-in page shows no public product there. `view_for` makes that choice for
  the middleware and `/login/session`. Cross-site redirects (`host_for_game`)
  prefer a full site, since whoever is sent across is signed in to one. An environment-configured app with a public site (or `AOSE_PUBLIC_TIER`)
  builds the public registry in `create_app`, before it serves: building it
  takes seconds, longer than the deploy's smoke check waits on `/login`.
- **`FakeVerifier` test seam** — inject via `create_app(auth_verifier=FakeVerifier({email: uid, ...}))`.
  `google-auth` is imported lazily inside the decode helper, so tests never
  need it installed and the auth-off path stays import-free.
- **Firebase emulator for offline dev** — set
  `FIREBASE_AUTH_EMULATOR_HOST=localhost:9099`; the Firebase JS SDK (frontend)
  routes to the emulator and `build_verifier` selects `EmulatorTokenVerifier`,
  which reads the payload directly because emulator tokens are unsigned. The
  project `aud`/`iss` checks still apply.
- **Dev sign-in (`/dev/login`)** — `python -m aose.devserver` (launch config
  `aose-app-auth`, port 8139) runs auth-on against a throwaway `.devstate/` and
  seeds "Dev Campaign": `Referee` runs it, `Player` is a member with one
  character, `Player2` has a pending join request. The campaign plays the
  site's default game (`games.default_id`, the first in `AOSE_GAMES`) with that
  game's first example (OSE: Thorin; Dolmenwood: Ysolde); with no example for
  it the users are made and the campaign is skipped. `GET /dev/login?as=<Name>`
  signs in as uid `dev-<name>` with username `<Name>`, seeding the workspace
  like a real first sign-in; `ensure_dev_user` grants the dev email
  (`dev_email(uid)`) every pack if it has no grant. Three guards: the
  router mounts only with `AuthConfig.dev_login` (`AOSE_DEV_LOGIN=1`),
  `from_env` refuses that without `AOSE_COOKIE_INSECURE=1`, and the route 404s
  for non-loopback clients. Cookies are per host name, so two users side by
  side need two hosts (`referee.localhost:8139`, `player.localhost:8139`).
- **Export / import** — `GET /character/{id}/export` returns a JSON download of
  the full `CharacterSpec`; the export carries `ruleset.game`. `POST /import`
  accepts a JSON file upload, validates it as a `CharacterSpec`, saves it under a
  new id, and redirects to the sheet. An import naming a game the site can't serve
  (outside the registry, or not available) answers 400 and writes nothing.
  These routes work in both auth-on and auth-off modes and provide a self-serve
  backup / escape hatch.

### On-sheet dice (`aose/engine/checks.py`, `aose/web/roll_routes.py`)

- **What rolls.** On sheet I the ability score (an ability check), the save circle,
  each weapon row's Hit (attack) and Dmg (damage) figures and a thrown weapon's
  figures; on sheet II a d6 skill's chance. The labels beside them (`Str`, the save
  name) open the breakdowns the figures used to. Each is a `button.roll`/`.rollfig`
  calling `rollClick` (`frontend/src/lib/rolls.svelte.js`), which posts
  `POST /character/{id}/roll` (`kind` ability|save|skill|table|column|turn|attack|damage|dice|spell|initiative|surprise|reaction, `key`:
  the ability, save key, skill id, or attack row index with `:thrown`; `weapon`, the
  row's `weapon_id`; `modifier`; `expr` for dice, at most 200 characters;
  `visibility`). The route rebuilds the sheet (`build_sheet`) and rolls from the
  figure it shows, so the readout can't disagree with the sheet; an attack row
  whose weapon no longer matches `weapon` (the sheet changed in another tab) is
  found again by its weapon, or refused when that weapon is gone,
  then answers 303 to the sheet: the tray throws the dice and `rolled` is toasted
  (kind `roll`, fading after 15 s). Kind `table` rolls a printed skills table's
  value (`key` `class_id:skill_id`, from `sheet.skill_tables`) through
  `table_skill_check`: d% at or under a percentage, 1d6 within 1..N for an in-six
  column, a `none` column refused; no situational modifier. Kind `column` rolls an
  ability-table cell that reads "N-in-6" (`key` `STR:Open Doors`, PB p20), from the
  ability's breakdown, as 1d6 within 1..N; any other cell is refused. Kind `turn`
  turns the undead (`key` `class_id:column`, from `sheet.turning`; see "Turning
  the undead" below; the character's own, not a retainer's); no situational
  modifier. Kind
  `initiative` (the Combat box's ring) rolls the side's die (`checks.initiative_roll`,
  "Party initiative", no modifier) or, under `individual_initiative`, 1d6 plus the
  sheet's `initiative_modifier` and the situational modifier; either readout adds
  the sheet's `initiative_notes` ("Decisiveness: wins tied initiative", PB p38,
  DPB p45); kind `reaction` (the
  "reaction" link under it) rolls `checks.reaction_roll`: the game's reaction dice
  plus the CHA reaction modifier (`ability_mods.column_modifier` on the CHA column
  named `encounter_rolls.reaction_column`, at the effective CHA) and the situational
  modifier, read on the game's reaction table; kind `surprise` (the "surprise"
  link) is the party's one surprise die (`checks.surprise_roll`, "Party surprise",
  the game's chance): one die serves the whole side, and DPB p164 has one player
  roll it for the party (OSE's referee rolls it on the encounter page).
- **Encounter rolls are pack data too.** `GameProfile.encounter_rolls:
  EncounterRollRules` (`page`, `surprise_die`, `surprised_on`,
  `initiative_die`, `initiative_tie`, `reaction_dice`, `reaction_column`,
  `reaction_table` of `{max, result}` bands, the last open-ended). Defaults are OSE's
  (PB p234–235: "Attacks" … "Eager, friendly"; ties re-roll or act at once); each pack still writes all of it in `game.yaml`.
- **Rules are pack data.** `GameProfile.rolls: RollRules` (`page`, `ability_check`
  `roll_under`|`modifier`, `save_naturals`, `skill_naturals`, `attack_naturals`;
  defaults are OSE's). `checks.py` (pure; draws through `dice.draw` and groups with
  `dice.mark`/`dice.group`, so a roll is one readable tray group with an `outcome`):
  - `ability_check`: `roll_under` is 1d20 at or under the score, a natural 1 always
    succeeding and a 20 always failing (PB p222); a situational modifier is a bonus
    to the character (the roll may reach score + modifier). `modifier` rolls the
    profile's `ability_check` (DPB p144: 1d6 + modifier ≥ 4, natural 1/6); the
    loader refuses `modifier` without one.
  - `saving_throw` 1d20 + modifier ≥ the save (PB p223); Dolmenwood adds natural
    1 fails / 20 succeeds (DPB p145). `skill_check` 1d6 + modifier ≥ the target
    (CC1 p29; DPB p144 adds natural 1/6).
  - `attack_roll` 1d20 + the weapon's figure: ascending reads "hits AC total";
    THAC0 gives THAC0 − total; the matrix looks the total up in
    `attack_matrix_row(thac0)` (lowest AC whose entry it reaches, PB p245). A
    natural 20 hits and a 1 misses (PB p239, DPB p145).
  - `turning_roll` (PB p50): a numbered cell is 2d6 at or over it, `T`/`D` need
    no roll, `–` is refused; on a success the table's `affected` dice (2d6) give
    the Hit Dice turned or destroyed. The tray shows the turning roll and a
    "Hit Dice turned" group; the stored result is the turning roll (the HD roll
    for `T`/`D`), its outcome naming the HD ("turned 7 HD (needs 9; 2d6: 3 · 4)").
  - `damage_roll` parses the printed damage (`1d8+1`, `½·1d8`, `½(1d8+2)`), halves a
    broken weapon's and never goes below 1. `free_roll` takes the dice box's
    expression: d4–d12, d20, d100/d%, at most 30 dice and a flat ±100.
- **Turning the undead** (`aose/models/turning.py`, `aose/engine/turning.py`).
  `ClassDef.turning: TurningTable` is the printed table as pack data (OSE cleric
  PB p50, paladin PB p62): `columns` (`id`, printed `label` "2*", footnote
  `note`), `levels` (Level → one cell per column: 2–12, `T`, `D` or `–`; the row
  for a Level is the greatest printed Level at or below it, and below the first
  row the class can't turn yet, so a paladin's table starts at 3), `affected`
  (`2d6`), `feature` (the explaining class feature, opened from the `Lvl`
  heading). `turning_views(spec, data)` gives `sheet.turning` (omitted while
  empty), drawn on sheet II under the skills tables with each cell a roll
  button. Dolmenwood's turning (DPB p61, ±2 per Level, 2d4 undead) is a
  different mechanic and has no table yet (the limit rule is pinned off there).
  **Limits on turning the undead** (PB p135, `RuleSet.limits_on_turning_undead`,
  tag `adnd`, omitted from dumps while off; the turning features carry its
  wording as `rule_text`): `CharacterSpec.turning: TurningUse{class_id, last,
  outcome} | None` is the encounter's last attempt, one per character (in the
  campaign projection). After `turned` the same column and those to its right
  stay open (two undead types may share a column), after `failed` none;
  `hidden` (a roll for the referee alone, its result unknown to the roller;
  T and D record `turned`) closes the columns to its left and never reopens a
  `failed` encounter. The view marks closed
  cells (`blocked`, a reason) and a `state` line with **New encounter**
  (`POST /character/{id}/turning/reset`, which clears it even with the rule
  off); the roll route refuses a closed cell and, after logging the roll,
  saves the new state
  (`record_attempt`, None while the rule is off). Turned undead are affected
  "for 1 turn" in the outcome.
- **The dice box** (`components/DiceDock.svelte`, rendered by `Sheet.svelte` beside
  the sheaf): a fixed dock with the Dice button and, in a campaign, the Me /
  Everyone / Referee choice (`localStorage aose.rollVisibility`, default Me).
  The `pop-dicebox` popover picks dice and a bonus, sets the next sheet roll's
  situational modifier (sent once, then back to 0) and lists this tab's recent
  readouts (`app.recentRolls`); its own rolls keep it open and don't toast
  (`postForm` `brief`/`quiet`). On phones the dock is the die alone, at the right
  end of the divider-tab bar (the tabs narrow to make room), below the leaf, so
  it never covers a figure.
- **Who sees a roll** (`aose/campaigns/rolls.py`, hosted only). The sheet payload's
  `roll_campaign` is the owner's character's active campaign, resolved from owner
  and character (never named by the client); outside one every roll is `self`.
  `self` stores nothing. `public` and `referee` go into `campaign_rolls(id,
  campaign_id, roller_uid, roller_name, character_id, character_name, visibility,
  label, notation, dice, total, outcome, created_at)` (the newest 300 kept per
  campaign and visibility, so a referee's monster rolls never push the players'
  public rolls out) and are announced after commit as live events (kind `roll`; toasted as
  `roll`): every member for `public` (the roller's own tabs get a `mine` echo), only
  the referee for `referee`. A referee-only roll is made inside `dice.unrecorded()`,
  so the roller gets no dice and no `rolled`, only `notice` ("STR check: rolled for
  the referee's eyes only."; `dice.notice` → the redirect's `notice`, toasted as
  info). `GET /campaigns/{id}/rolls` (`Rolls.svelte`, linked from the roster) lists
  the latest 100: public rolls to members, plus referee-only ones to the referee;
  non-members get the campaign's 404. The page is a shared page (live re-read).

### Morale and loyalty checks (`aose/engine/morale.py`)

- **The roll.** `morale_check(score, modifier, label, passes)` and
  `loyalty_check(loyalty, modifier, label)` roll 2d6 + a situational modifier
  (±20, `MAX_MODIFIER`, as the dice box) through `dice`, as a `checks.CheckResult` (`success` =
  holds or stays). Over the score breaks (PB p242, RB p262). Morale rolls no dice
  at 2 (never fights), 12 (fights to the death) or after two passed checks
  (`never()`): the result has `dice == []`, `total` 0 and `extra["never"]`.
  Loyalty always rolls. `after_check` counts passes and `group_score` is the
  lowest score in a group. The module is pure: callers keep the count, so the
  encounter (and a combat tracker) can share it.
- **Retainers** (`roll_routes.post_roll`, twin `…/retainer/{rid}/roll`): every PC
  kind from the retainer's own `build_sheet(…, retainer=True)`, plus `loyalty`
  (2d6 against `Retainer.loyalty`, PB p117: a failure in peril flees, after an
  adventure leaves). Retainers make no morale checks in combat (PB p242), so
  there is no retainer `morale` kind. A dead retainer is refused. The campaign log names it "Sten (Boss's
  retainer)". Buttons: the retainer sheet's figures and its Record's *Loyalty
  check*; the retainer card's Loyalty figure. The encounter's morale modifier
  select offers the book's −2…+2.
- **Animals and bonded companions** (`…/animal/{aid}/roll`, kinds `attack`,
  `damage`, `save`, `morale`, `dice`): from the `AnimalCard` figures (THAC0 or
  attack bonus, saves, morale) and `AnimalCard.attack_rolls` (`{name, damage,
  text}` from the catalogue, every animal), `key` the attack's index. An animal at
  0 hp is refused.
- **Encounters.** `EncounterService.roll(kind="morale", modifier, score)` and
  `morale(mids, modifier, score)` (`POST …/encounters/{eid}/morale`, `mid`
  repeated) share `_morale`: the standing chosen monsters that still check roll
  once against `group_score`; a pass adds to each one's `morale_passes`, a failure
  sets `morale_broken` ("fled or surrendered"); a score of 2 breaks without dice.
  `score` (2–12) is saved as the instance's `morale` for any monster with none
  (typed ones, or a block printing none). `POST …/monsters/{mid}/rally` clears
  both. The view adds `morale_passes`, `morale_broken` and `fights_to_death`. The
  page's toolbar has the morale modifier and one *Morale: Goblin ×3* button per
  kind with more than one monster still checking.

### Character sharing

Read-only sharing lets an owner hand out a view of one character to anyone
signed in to the site. Hosted only.

- **State** — a `shared` flag on the `characters` row (`aose/characters/shares.py`:
  `set_shared`, `is_shared`, `load_shared`), outside `CharacterSpec` so exports
  never say whether a character is public. There is no token and no `/share/…`
  route; toggling sharing off and on keeps the same URL.
- **One address** — `GET /character/<id>` (`character_sheet` in `routes.py`):
  the owner gets the editable sheet; any other signed-in user whose grant covers the
  character's game gets the read-only print sheet (`_shared_sheet`, no forms,
  no links back into the app) while it is shared; anonymous viewers are sent
  to `/login?next=<path>` whether or not it is shared; signed-in non-owner + unshared
  gets the gone page (`share_routes.gone`) — one message for unshared, deleted
  and nonexistent, so probing ids confirms nothing.
- **Mutation** — `share_enable`/`share_disable` (`share_routes.py`, registered
  only with auth on) are ordinary owner-scoped POSTs; owner routes never accept
  a destination owner or UID. `safe_character_id()` (`storage.py`) validates
  every id used to build a storage path.
- **UI** — Share gem on the sheet (`pop-share`) shows the link and Stop sharing;
  the index badges shared characters; the shared view adds a read-only banner.

### Sheet identity

The sheet header carries Player (username, or "Local player" with auth off) and
Campaign rows, also shown on the print/shared view. Campaign is free text
`CharacterSpec.campaign`, or the active campaign's name when assigned. Inline
editing uses `frontend/src/components/sheaf/InlineEdit.svelte` against
`POST /character/<id>/name`, `POST /character/<id>/campaign` and the referee's
`POST /campaigns/<cid>/name` (its `next` is restricted to a local
`/character/<id>`).

### Campaign management

- **Hosted only.** `/campaigns` registers only with authentication enabled.
  `aose/campaigns/service.py` handles invitations (hashed tokens, seven-day
  expiry), referee-approved admission, opaque member/assignment IDs, one
  assignment per character, owner-controlled peer sharing, withdrawal,
  removal, archive and accepted referee handover. One referee UID on the
  campaign is the role's source of truth. Nominations expire after seven days;
  handover/archive revoke invitations and previews. Assignment deletion
  invalidates previews, including character deletion via foreign-key cascade.
- **One game per campaign.** `campaigns.game` (`TEXT NOT NULL DEFAULT 'ose'`,
  added idempotently at startup) is fixed when the campaign is created, through
  `GET`/`POST /campaigns?game=` (the form's `create_action` comes from
  `game_url`). `CampaignService.create`: a game/ruleset mismatch is
  400 with or without a registry; without a registry, `game=` stores an unpinned
  `RuleSet(game=<id>)` (field defaults); with one, an unavailable game is 404 "No such game." and the
  rules get the game's pins. `game_of(campaign_id, uid)` is the membership-checked
  game lookup; `campaign_data(request, campaign_id)` (`campaign_routes.py`) maps it
  to the pack and is memoised per request. Every campaign service, `XpService`
  included, is built from the campaign's own data, never a global one. A campaign
  whose pack isn't loaded 404s every route except the exits (leave, withdraw,
  archive, remove a member), which use a data-less service and stay open
  so a member is never trapped. An unavailable game only stops new
  characters: its campaigns' pages keep opening (Ruling A89), so the players
  keep the campaign's history. On the campaigns list (`list_for`) each row
  carries `available` (`games.is_available(game)`) and `loaded`
  (`games.is_loaded(game)`), both true without a registry. An unavailable
  campaign's row links to its page while the pack is loaded (that page still
  opens) and has no link once the pack is gone; either way it has the tag
  "Game not available here" and one exit, an Archive button for the referee of an active
  campaign and a Leave button (posting `confirm_exit=yes`) for everyone else,
  the referee of an archived campaign included. Archiving such a campaign
  redirects to `/campaigns`, not to its page. While a campaign's game is
  unavailable it takes no new players (Ruling A100): `request_join` and an
  approving `review_join` answer 409 with `GAME_CLOSED_TO_JOINS_MESSAGE` (a
  new member could make no character), the invitation page shows that reason
  (`closed_reason`) instead of the request button, and the roster shows it
  (`closed_to_joins`) and offers only Decline. A request already pending is
  kept; declining it still works. The campaign routes' read paths pin through `pinned_spec`, and the
  character routes save pinned specs; the hosted save guard pins the stored rules
  before comparing (see "Storage shapes"). The Awards, Xp and PartyStash services
  don't call `pinned_spec` at all (they load, compute and write unpinned specs).
  Deciding whether pins are written to storage, then pinning those services, is
  parked for Phase 2 (spec erratum).
- **GM policy and character origin.** Campaigns store a canonical `RuleSet`
  and separate `rules_revision`. A CSRF-protected campaign action grants a
  one-use wizard start; the bound draft inherits those rules and skips rule
  editing. Every draft load checks active membership and policy freshness;
  finalization creates the PC and private assignment in one transaction.
  Completed/imported characters cannot be attached. The GM can edit policy;
  `policy.py` applies changes to every assigned character atomically, preserving
  required existing race/class/spell/feature choices via server-managed
  `rules_overrides`. Original equipment IDs preserve removed optional wield
  permissions without allowing later purchases to gain those permissions.
  Character revisions and previews are invalidated together. `content.py`
  separately validates new choices/acquisition deltas against canonical policy,
  allowing old possessions to be moved, used or removed. Established
  grandfathered classes retain normal progression and their normal spell lists;
  new optional choices and physical acquisitions still follow canonical policy.
  A new feature choice that repeats a non-repeatable option across the groups
  sharing its table (`taken_options`) is refused, and so is a new grant-roll
  total outside the dice + Level bonus ± 2 (`grant_rolls.total_range`) or at a
  Level the class hasn't reached. A repeat pick's text is a fact too:
  `_facts(spec)["params"]` counts each `choice_params` entry per world (the PC
  and each retainer), and `_choice_param` admits a new or changed one only when
  its key is exactly `param_key(option_id, n)` for an occurrence the world holds,
  its text isn't blank, and it doesn't repeat (stripped, casefolded) that
  option's other texts, the talent route's own rule ("Slayer: already taken for
  Goblins."). Weapon params stay with the specialisation check. A newly taken
  pick whose option asks for text needs it (`_choice_text`, "Slayer: choose
  Enemy type."); one already held without it is kept. Under Strict Mode the
  hosted save guard passes the assignment's `grant_roll_modifier`, and a new
  grant-roll total must use exactly it (a retainer's, 0; Ruling A98) instead of
  ± 2. Owner saves cannot
  replace effective campaign rules; forged wizard source IDs are rejected.
- **Authorization and privacy.** Every service resolves membership/role again
  inside its transaction. Unrelated users receive 404; members lacking a
  capability receive 403. Minimal rosters show character and campaign display
  names, never account IDs/emails or private statistics. `projection.py`
  explicitly allowlists gameplay fields and recursively excludes personal and
  nested notes before sheet rendering. Peers can view only shared assignments;
  referees can view all assigned game sheets and change HP, while full owner
  controls remain owner-scoped. Campaign POSTs require session-bound CSRF;
  campaign responses, including errors, are private/no-store. The allowlist
  (`CHARACTER_FIELDS`) includes `monster`, the stat block of a monster retainer
  (townsfolk, an OSE normal human: `monster_id`, `hp_roll`, `xp`); without it the
  projected spec failed validation and every page of a campaign holding one
  answered 500.
- **The referee's grant-roll modifier (Ruling A83).** DPB p92 lets the referee
  add −2 to +2 to the Rune Granted roll. It is a ruling for one character in one
  campaign, so it lives on the assignment, not the spec:
  `assignments.grant_roll_modifier INTEGER NOT NULL DEFAULT 0 CHECK(BETWEEN -2
  AND 2)`, added idempotently at startup (`_ADDED_ASSIGNMENT_COLUMNS`).
  `CampaignService.set_grant_roll_modifier(campaign_id, uid, assignment_id,
  modifier)` is referee-only (403), refuses a value outside −2..+2 (400 "The
  modifier runs from −2 to +2.") and a character whose classes make no grant
  rolls (400 "… makes no grant rolls."), and bumps the campaign revision on a change;
  `POST /campaigns/{cid}/characters/{aid}/grant-roll-modifier` drives it from a
  "Rune Granted modifier" select on the referee's campaign character page
  (payload `grant_roll: {label, modifier}`, shown only when the character's
  classes have grant rolls; the label is their names from data).
  `grant_roll_modifier_for_character(character_id)` reads the active campaign's
  value (0 otherwise). Under Strict Mode the player's grant-roll route still
  refuses a posted non-zero modifier and rolls the PC with the stored one (a
  retainer rolls at 0); the sheet carries `grant_roll_modifier` (omitted at 0)
  and `LevelupChoices` shows "Referee's modifier: +1" in place of the select.
  Outside Strict Mode the stored value is ignored and the player's select works.
- **Play actions.** `awards.py` reuses the HP, XP, storage, enchantment, magic,
  spell-source and valuables engines. HP submissions carry revision and a
  single-use operation ID. Awards select explicit recipients, allocate XP
  (each/party total/individual) and coins (each/pool), assign remainders and
  give each recipient a lot of acquisition lines. Grants *are* `AcquisitionLine`s:
  `_validate_grant` runs `acquire.validate` against the campaign policy and the
  recipient's ruleset, `_apply_grant` calls `acquire.apply`, so an award lands exactly
  as a sheet add would. Source restrictions apply independently to each recipient;
  possession does not imply class eligibility to wield. Awards arrive Carried
  and unequipped, with no automatic level-up. An allocation may carry
  `retainer_xp: {retainer_id: base XP}` — a retainer's share, landing through
  `retainers.grant_retainer_xp` (-50%, then its own prime requisite); receipts list it
  under `details.retainers`. An allocation may also carry `retainer_coins: {retainer_id:
  {denom: n}}` — a retainer's share of the treasure, landing in the retainer's purse
  (`shares_paid_cp` grows by its copper value); its `details.retainers` entry gains `coins`,
  `coin_values` and `share` (`xp` is empty when it shared no XP), the haul pricing and
  package leftovers count it. On the allocation page every recipient's retainers are
  listed under Coins with each denomination filled from their share (pool: whole coins of
  amount ÷ total shares × share; per recipient: amount × share; dead retainers 0); the
  referee raises or lowers them (`coin_ret_<denom>_<assignment>_<retainer>`), and in a
  pool only what is left is divided between the characters and the stash
  (`campaign_routes._allocations`). XP allocation is unchanged. **Maximum XP in one session** (Player's Book p91):
  `leveling.cap_session_xp` clamps every class (PC and sharing retainers) to 1 XP
  below two levels above its level as the session began — the `before_spec` of the
  first unreversed award to that character under the same `session_label` (levels and
  thresholds via `high_level.level_row` and the effective max, so High-level play counts; no label:
  the award itself is the session); the loss is `details.xp_lost`. The **party stash** is
  a recipient too (`stash={coins, grants}` beside the character allocations): it takes
  no XP, a coin pool counts it as one share, and its lines are checked against campaign
  policy only (`_stash_award`; no class or personal rules). A stash-only award is valid.
- **Spell research approval (plan 3r).** In a campaign a player's own spell
  is `proposed` until the referee rules on it:
  `AwardsService.research(..., action, level, fail_at_or_below, note, reason)`
  (kind `"research"`, the stronghold pattern: revision, single-use operation
  id, a receipt whose details list `research: [{spell, action, level,
  failure}]`, never the note). `POST /campaigns/{cid}/characters/{aid}/research`;
  the referee's character page has a "Spell research" section (Approve with a
  level, in the game's `terms.spell_level`, and a Failure from the game's minimum to die − 1, or Decline with a
  note) and the project under way. The owner save guard (`content.py`)
  overlays the custom spells, refuses a new approval or changed research terms
  (`research.expected_terms`) saved by the player, admits a custom known spell
  only when referee-approved for that class, and a custom spell written into a
  book only when referee-approved on the player character (both checked before
  `_spell`), and
  refuses custom spells or research on a retainer. The projection carries
  `custom_spells` (without `referee_note`), `research` and each class's
  `study_failed`.
- **Atomic preview and history.** Thirty-minute previews persist exact resolved
  instances/random charges, campaign revision and recipient revisions. Confirm
  checks current authority, assignments, content and versions, then updates all
  characters and immutable operation/recipient receipts in one transaction.
  Operation IDs deduplicate retries across restart. Stale previews return 409.
  A stash award stores the stash's before/after contents, revision and details in
  `operation_stash`; confirm re-checks the stash revision/contents (409 if it moved)
  and the lines' policy, and writes the stash row, `party_stash_log` line and receipt
  with the characters in one transaction. Receipts show the stash block to every
  campaign member (disguised names for non-referees; the stash goes with campaign
  access, not recipient ownership). Reversal also restores the stash, but only while
  its revision and contents are still exactly the post-award ones (else 409).
  Live events name the stash to every member once (`stash_text`).
  Referees see campaign history; players see only their own entries, including
  personal receipts after departure. Mixed receipts never include other
  owners' entries or aggregate awards. Grant summaries are `{kind, name, count}`
  (receipts stored earlier keep `quantity`/`bundles`/`units`; `AwardDetails` renders
  both). Identifiable lines arrive unidentified unless the GM ticks `identified`,
  with an optional `appearance`; a preview whose stored lines no longer parse
  confirms as 409. Non-referee receipt
  readers get disguised names with catalog/enchantment ids and charges
  stripped. `AwardsService.identify` (referee-only, revision + single-use
  operation id per Identify form, optional reason, kind `identify`, not
  reversible) is driven from the campaign character page, which lists
  unidentified items for the referee and renders
  peers a disguised sheet. Conservative reversal requires all
  assignments active and every target still at its exact post-award revision;
  it restores stored pre-award state atomically and appends a linked reversal.
  Reads use coherent deferred snapshots, avoiding unnecessary writer locks.
- **Treasure packages (referee only).** Table `treasure_packages(id, campaign_id,
  name, note, xp, coins, lines, keep, status ready|awarded, awarded_operation_id,
  revision)`; `PackagesService` (`aose/campaigns/packages.py`) lists/gets/creates/
  updates (at a revision)/duplicates/deletes. A package is a saved lot: `lines` are the
  same `AcquisitionLine` dumps an award stores, validated on save against the
  campaign's `award_context`; on read they are re-checked and flagged `unavailable`
  (never rewritten; saving refuses them until removed). Awarding with `?package=`
  pre-fills the allocation page (package lines start in the stash when it is ticked,
  else the first character); the preview stores the package as it was plus its
  `package_leftovers` (XP not allocated to characters, unspent coins, unawarded lines
  by multiset), so a later edit changes neither. On confirm a one-off package
  (`keep` false) becomes `awarded` and links its receipt (409 if already awarded);
  a kept package stays ready; optional `save_leftovers` inserts "Rest of <name>" as a
  new ready package. Reversing the award puts the package back to ready. Package
  names appear only on the referee's receipt, never to players.
- **Monster and treasure XP (referee only).** `aose/engine/xp_awards.py` is the pure
  Referee's Tome pp10–11 arithmetic: `parse_hd` reads stat-block Hit Dice (`4+1`,
  `3*`, `½`, `1-1`), `monster_xp` prices the XP for Defeated Monsters row (asterisks =
  bonus per ability; extraordinary peril = one row higher; +250 base/bonus per HD
  above 21), `encounter_xp` totals with a partial-award %, `MAGIC_ITEM_XP` /
  `magic_item_xp` is the optional magic item table, `coins_gp`, `split_evenly`, and
  `divide_party_xp(hauls, survivors, division)` (RB p10: party XP divided evenly
  between the surviving characters, retainers included): `book` gives each survivor
  `total // n`; `per_fight` divides each haul among its participants who survived,
  sums each person's portions as exact `Fraction`s and floors once (a haul with no
  surviving participant is `lost`); `leftover` = total − shares.
  `aose/campaigns/treasure_xp.py` (`XpService`) turns both into ordinary award
  previews: participants are keys `a:<assignment>` / `r:<assignment>:<retainer>`, the
  total splits evenly (floor; leftover reported) across them, the preview's `source`
  records the pricing (shown on preview/receipt; the reason line spells it out and
  counts "3 characters and 1 retainer"). **When Monster XP is paid** is the campaign
  setting `campaigns.monster_xp_timing`: `town` (default, by the book) records the
  priced foes as a pending **monster haul** (`record_monster_haul`; one entry
  `{kind: "monsters", label, monsters: [priced lines], partial_pct, subtotal, xp}`,
  validated by `_entry` so the haul editor round-trips it), `immediate` makes the
  preview at once (the Monster XP form's `timing` field overrides). **Treasure hauls** — table `treasure_hauls(id,
  campaign_id, name, note, participants, entries, status pending|awarded,
  awarded_operation_id, found_operation_id, revision, adventure_id, encounter_id,
  marks, divided_operation_id)`, entries `coins` / `valuable` (gp) / `magic`
  (type, plus, count, spell levels) / `monsters` — stay pending until the party is
  back in town; `haul_xp` prices `treasure_xp + magic_xp + monster_xp`. `marks`
  (`{key: back|died}`) records who was held back for a fight or died in it.
  **Back in town** (`town_preview`, `GET/POST /campaigns/{id}/town`) takes every
  chosen pending haul plus optional Other XP (one more haul shared by every
  survivor), divides the sum once with `divide_party_xp` (division default:
  `campaigns.xp_division`, `book` or `per_fight`, on the Rules page) and makes one
  preview whose recipients each get their whole share as one figure, so a
  retainer's −50% and the prime requisite run once; its `source` is `{kind: "town",
  haul_ids, division, adventure_id, close_adventure, total, monster_xp, treasure_xp,
  magic_xp, other_xp, shares, leftover, lost, hauls, participants, haul_revisions,
  player_reason}`; a survivor whose share is 0 gets no receipt. Confirm refuses (409)
  when any haul is no longer pending or its revision differs from `haul_revisions`
  (edited, or a timeline cell changed, since it was priced; `return_preview` records
  them too), marks every haul awarded and closes the adventure if asked, ending its
  open session (`source.ended_sessions`); reversal puts them all back to pending
  (`awarded_operation_id`) and reopens an adventure it closed and that session
  (unless another has opened since). A player's receipt carries only `kind`,
  `division`, `total` and their own `shares` of the source, and `player_reason` as
  its reason: haul names, per-haul totals and treasure or magic item figures would
  reveal gem appraisals and unidentified magic items. Default
  survivors: everyone on the adventure (present or PC along in any of its sessions,
  plus every participant of the chosen hauls) who is alive now and earns XP. The
  per-haul "Return to base" (`return_preview`, source `treasure`) still splits one
  haul between its ticked participants. Magic items
  count only when `campaigns.magic_item_xp` (the optional rule, a campaign setting on
  the Rules page beside the restrictions) is on. **By game** (`GameProfile.xp_awards`):
  with `monster_table` false (Dolmenwood, Ruling A87: DPB p25 defers foe XP to the
  Campaign Book) `encounter_xp(..., table=False)` takes each foe as typed,
  `{name, xp, count}` (`xp` 0 to `MAX_TYPED_XP`), priced lines keeping the table
  path's shape (`hd: ""`, `row: ""`), and `MonsterXp.svelte` shows Foe / XP each /
  Number columns; with `magic_item_xp` false the campaign setting is hidden and
  refused (400 "Dolmenwood has no XP for magic items."), the haul has no magic
  types and `treasure_from_details` records none. A retainer whose stat block has
  `earns_xp: false` (Dolmenwood townsfolk, DPB p25: "not counted as party members
  for the purposes of XP division") is marked `earns_xp: false` on the roster with a
  `no_xp` reason; `XpParticipants.svelte` leaves it out of every XP form and
  `refuse_non_earners` answers 400 for a posted share, so the division counts only
  PCs and adventurer retainers (whose share is halved). Coin checks (retainer
  shares, lots, stash, packages, hauls) use the game's own currency ids. Pages: `/campaigns/{id}/xp/monsters`
  (`MonsterXp.svelte`), `/xp/treasure` (`TreasureXp.svelte`), `/xp/treasure/new|{hid}`
  (`TreasureHaul.svelte`); `frontend/src/lib/xp.js` mirrors the pricing for live totals
  (the server re-prices). **Awards make hauls:** the allocation page's Treasure XP
  section (on by default) posts `treasure_xp=1`, `treasure_name` and
  `treasure_participant` keys (who recovered it, defaulting to the character
  recipients; retainers may be ticked); `AwardsService.preview(pending_treasure=…)`
  prices what the award resolves to (`treasure_xp.treasure_from_details` over the
  recipients' and stash's details: coin deltas pooled, gems/jewellery at their
  resolved values, magic items via `magic_type` — enchantment kind/base for weapons,
  armour, shields and ammunition, catalog category or rod_/staff_/wand_ id for the
  rest, spell scrolls by total spell level; mundane gear and spell books none) and
  confirm inserts a pending haul with `found_operation_id`. Reversing that award
  deletes the haul while pending and is refused (409) once its XP was awarded.
  Finders default (`default_finders`) to the open session's XP-earning attendance,
  else every recipient and their XP-earning retainers. **Divide a recorded haul:**
  posting `haul=<id>` to the allocation page prefills its coins (`divide_haul: {id,
  name, coins, divided, found}`) and to the preview (`divide_haul=`) makes no second
  haul: the server refuses it together with `pending_treasure` (400), confirm sets
  the haul's `divided_operation_id` (409 if already divided) and reversal clears the
  link, never deleting the haul. **Odd coins** in a pool: `odd_coins=stash` puts the
  remainder of each denomination in the party stash (made a recipient if needed;
  stash coins count in the found-treasure haul), `assign` (the default when the form
  says nothing) refuses an unassigned remainder as before.
  Package `xp` is legacy: the editor shows it only when non-zero, with a
  double-counting warning. Under the Training rule `cap_session_xp` stands aside
  (training's own per-level cap wins).
- **Sessions and adventures (referee only).** `aose/campaigns/sessions.py`
  (`SessionService`, routes `aose/web/session_routes.py`). Tables `adventures(id,
  campaign_id, name, status open|closed, closed_operation_id, revision)` and
  `play_sessions(id, campaign_id, adventure_id, number, label, status open|ended,
  attendance, revision, started_at, ended_at)`; at most one open adventure and one
  open session. Starting a session (`POST /campaigns/{id}/session/start`,
  `adventure=continue|new`, `adventure_name`) continues the open adventure or opens
  a new one (closing the old, unpaid); its label "Session N" is the default award
  session label on every XP page, so the one-level-per-session cap keys on a real
  session. `attendance` is `{key: present|pc_along|away}`, defaulting to every PC
  and its XP-earning retainers present (`POST …/session/attendance`, fields
  `att_<key>`); `POST …/session/end`. Every new haul joins the open session's
  adventure, or between sessions the open adventure (`repository.open_adventure_id`);
  Back in town ticks those and any pending haul outside every adventure. The hub (`GET …/session`,
  `campaigns/session`) carries the session, adventure, attendance roster (retainers
  nested, death states), encounters by status, the pending tally (monster + treasure
  XP of pending hauls) and the adventure's timeline: rows are characters, columns its
  hauls in order, cells `in|back|died|-` from participants and `marks`; `POST
  …/session/timeline` (`haul_id`, `key`, `state`) edits a pending haul. **End fight**
  (`POST /campaigns/{id}/encounters/{eid}/end`: `outcome` defeated|partial|none,
  `partial_pct`, `participant` keys, optional `timing`) prices the beaten monsters
  through `EncounterService.xp_prefill` and records a monster haul (`encounter_id`;
  party in the encounter or attending but unticked marked `back`, fighters down now
  `died`) or makes an immediate preview; `encounters.status` (planned|running|ended;
  a round > 0 reads running) and `encounters.outcome` record it. One fight's XP is
  counted once (`sessions.claim_encounter`): End fight, Monster XP posted with
  `encounter` and an immediate award's confirm all refuse (409) an ended encounter or
  one with a monster haul, and holding Monster XP for an encounter ends it. An
  immediate award carries `encounter_id` and the outcome in its source and ends the
  fight only on confirm (an abandoned preview leaves it running; a second preview of
  the same fight is refused at confirm); reversing it sets the fight running again.
  `…/reopen` deletes a still-pending haul and sets it running, and is refused while
  the fight's XP is awarded (a haul awarded, or an unreversed immediate award).
  Sheet initiative never lands in an ended fight. `sessions.mark_running(conn, …)` is the
  hook for starting combat. Pending XP stays referee-only: the roster payload gains
  `pending_xp` and `open_session` for the referee alone (it would leak unidentified
  item values and gem appraisals).
  **Pages.** `Session.svelte` is the hub (start form and recent adventures, or
  attendance with one Save, encounters by status, the tally and the timeline grid,
  whose pending cells cycle in → back → died → - by POST); `Town.svelte` is Back in
  town, recalculating its share table in place with `lib/xp.js` `divideParty` (the
  JS mirror of `divide_party_xp`: BigInt fractions, floored once; unit tests in
  `frontend/tests/xp-division.test.js`) and `retainerHalf`; the preview and receipt
  of a `town` award add `TownBreakdown.svelte` (share, retainer −50%, gains, session
  cap lost, level: award XP lines carry `level` and `reaches`, the level the new XP
  qualifies for). The encounter page's End fight modal reads `fight`
  (`SessionService.fight_panel`: the encounter's characters and XP-earning
  retainers, downed ones ticked, then the session's other attendees unticked; the
  beaten monsters' full XP; the campaign's timing); an ended encounter shows "Ended ·
  <outcome>" and Reopen. The referee's roster groups its links by moment (Prep,
  Play, After, Settings; on phones a second copy folds behind one `<details>`,
  switched by CSS alone so nothing jumps after server rendering) under the pending
  banner; players keep their few links in view. The encounter page offers "Monster XP
  for this encounter" only when End fight can't price the fight. Treasure XP's "Divide this treasure" opens `/awards/new?haul=`, whose select
  step carries `haul` to the allocation page; that page posts `odd_coins` (stash by
  default) and ticks `default_finders`.
- **Encounters (referee only).** The game's monster catalogue is
  `data/<game>/bestiary/*.yaml` (one file per source book; OSE: the Referee's Book
  bestiary, the Demonic Grimoire and Carcass Crawler 2/4/5/6; Dolmenwood: the
  Monster Book's bestiary, adventurers and everyday mortals, and animals, source
  `dmb`), loaded as `GameData.bestiary` (`aose/models/bestiary.py`
  `BestiaryMonster`). Dolmenwood blocks print ascending AC, an attack bonus and
  D/R/H/B/S saves: the files keep `ac` as 19 − AAC and `thac0` as 19 − the best
  attack bonus (the rest in `attacks_text`), saves under the shared keys
  (`game.yaml`), `hd` as the Level and `hp_roll` only when the HP dice aren't Level
  d8; Behaviour, Speech and Possessions are abilities. Such a pack has no monster
  tables, so every entry must print THAC0 and saves (the loader checks). It is separate from `GameData.monsters` (hireable stat blocks): an entry
  keeps the block as printed (AC, Hit Dice, average hp, THAC0, saves and save-as,
  morale, XP, abilities) plus `attacks`, a list of routines (each "or" alternative,
  brackets included) of `{name, count, damage, effect}`. A monster whose Hit Dice vary
  lists `variants` (`hd`, `hp`, `xp`, optional `thac0`/`ac`/fixed `hp_roll`, and its
  own `attacks` when its damage differs: an elemental's blow 1d8/2d8/3d8); a block's
  printed THAC0 holds for every size that prints none of its own (a veteran is THAC0
  19 at 1 to 3 HD), and only where the block prints no THAC0 or saves do they come
  from the monster tables at the variant's HD (a game whose blocks print both needs
  no tables). A unique being's printed hit points are its own (`hp_roll` set to the
  number: the hydra's 8 per head, the eight demon lords). Damage may sum dice
  (`3d10+1d10`, the bronze golem's fist and its heat). `aose/engine/encounters.py` holds the numbers and rolls (pure apart
  from dice): `hit_dice` (Nd8 ± x, ½ HD 1d4, at least 1 hp, RB p28),
  `catalogue_stats` / `manual_stats` (a typed monster's THAC0 and saves from the
  tables; ½ HD and 1−1 HD save as NH, like the book's goblin; THAC0 from
  `monster_stats.hd_to_attack_band`, whose wide rows hold the plain HD at their top:
  HD 9 is "7+ to 9", 9+1 is "9+ to 11"), `attack_roll` (natural 20 hits, 1 misses,
  reports the AC hit or hit/miss against a target AC, read `ascending` or
  descending), `save_roll`, `morale_roll` (2d6 over the score
  flees; 2 and 12 never check, RB p262; it calls `aose/engine/morale.py`) and `roll_amount` (`1d6x10` too).
  `aose/campaigns/encounters.py` (`EncounterService`) stores encounters in table
  `encounters(id, campaign_id, name, note, monsters, log, revision)`: `monsters` is a
  JSON list of instances (`mid`, `monster_id` + `variant` or typed `name`/`hd`/`ac`/
  `damage`/`morale`/`attack_bonus`, `label` "Goblin 2", `hp`, `hp_max`, and the morale
  state `morale_passes` and `morale_broken`, missing until a check sets them); a catalogue
  instance reads its numbers from the pack each time, except a `morale` the referee
  gave a block that prints none. Damage, heal (to `hp_max`) and
  set change hit points (0 or less is defeated): the page sends one quick field,
  `change` ("-6" damage, "+3" heal, "=10" set, a bare number damage, parsed by
  `quick_hp`; the older `action` + `amount` still work; a bad entry is a 400
  toast), on a monster, a party member, or every ticked monster at once
  (`POST …/monsters/hp`, `mid` repeated: `hit_points_many`, one revision, one
  log line "8 damage to Goblin 1 7 → -1 defeated, Goblin 3 …"); every roll runs in the request's dice
  tray as one group with its outcome (`encounters.throw`, `attack_roll`, `save_roll`:
  `dice.mark`/`draw`/`group`, so the app throws and toasts it) and every change goes on
  `log` (newest first, last 60). Damage is at least 1 in the total, not just in words
  (PB p245). The campaign ruleset's `ac_system` decides how ACs are typed and read:
  `get()` carries `ascending`, a typed AC and the target AC are ascending in an
  ascending campaign (Dolmenwood, or OSE's option) and the typed one is stored
  descending (19 − AAC); the page then shows AAC and "Attack +N" instead of THAC0.
  A roll also goes to the campaign's dice log
  (`RollLogService.record_referee`, roller the referee, `character_name` the monster's
  label, no character id) as the page's "Rolls seen by" choice says: `referee` (kept on
  the Rolls page for the referee, the default), `public` (shown to everyone, live) or
  `self` (the encounter's log only); a hit point re-roll never goes `public`, so
  players never see a monster's hit points. Routes in `aose/web/encounter_routes.py` (prefix
  `/campaigns/{id}/encounters`, the referee of an active campaign only):
  `Encounters.svelte` (list, create) and `Encounter.svelte` (catalogue picker by book
  and search, typed monsters, one card per monster, log). Monster XP opened with
  `?encounter=<id>` is pre-filled with the encounter's defeated monsters by name and
  Hit Dice and ticks its living party (`participants`: `a:<assignment>` for each
  character and `r:<assignment>:<id>` for each XP-earning retainer not down or
  gone; never animals) (`xp_prefill`; "defeated" is slain or fled/surrendered on a failed morale
  check, `_beaten`, as RB p10 and DPB p25 count "scared away"; the page's standing and
  defeated counts read the same; all of them if none is beaten), and, in a game whose referee
  types each foe's XP (`xp_awards.monster_table: false`), each catalogue monster's
  printed XP; the typed Monster XP form is
  unchanged. The public view keeps every Necrotic Gnome monster and closes the text.
  **The combat tracker.** `encounters` also holds `party` (references only:
  `{pid, kind: character|retainer|animal, assignment_id, ref, name}`) and `combat`
  (`{round, turn, initiative: {id: int}}`; monster `mid`s and party `pid`s share one
  namespace), both added idempotently (`_ADDED_ENCOUNTER_COLUMNS`). A party member's
  name, HP, AC, THAC0, saves and attack rows are read from the character on every
  view (`build_sheet` on the PC or the retainer's spec; an animal's from its stat
  block, as on the companion sheet); one that left the campaign shows `gone` and its
  actions answer 409. A party HP change runs `AwardsService.health_in` in the
  encounter's transaction with `target` None, `("retainer", id)` or `("animal", id)`
  (animals: damage/heal/set between 0 and their hp, never a bond release), so the
  sheet changes with a health receipt (`details.target` names the retainer or animal)
  and the owner is told; the page posts an `operation_id` per card so a double submit lands
  once. Party rolls reuse the sheet's on-sheet roll (`aose/sheet/rolls.py` `sheet_roll`, shared with `roll_routes`:
  saves and weapon attack/damage, every modifier counted) and add hit/miss against the
  target AC; they log and reach the Rolls page like monster rolls. Turn order is
  `rules.turn_order` (initiative high to low, a tie across sides marked `tied`, unset
  last, party first) and `rules.next_turn` (skips the down, including a monster that fled on a failed
  morale check until it rallies; past the last a new round
  begins, which clears initiative: it is rolled each round). Until someone has acted in a
  round (`combat.acted`), setting initiative gives the turn to whoever now comes first; a
  combatant removed on its turn passes it to the next (a new round when it was the
  last). The turn and initiative forms post the encounter's `revision` (409 when stale,
  so a double-clicked Next turn moves once). The dead roll nothing and the down only
  save. `set_initiative(values)`
  and `side_ids(view, side)` are the plug for initiative rolls; the page's form sets a
  side (group initiative) or each combatant; a row left as it stood keeps its value.
  `combat.from_sheet` lists combatants whose value came from a player's own sheet:
  an initiative roll on the sheet (`roll_routes` `post_roll`, kind `initiative`,
  shared with the campaign, i.e. not `self`) calls `EncounterService.sheet_initiative`
  before the roll is logged, which sets that PC's value (individual initiative) or
  the party side's (group: the sheet rolls "Party initiative") in the latest
  encounter of the campaign that has the PC and a round under way or initiative
  being set. The referee's own value for that combatant clears the mark, as do a
  new round and End combat; order rows carry `from_sheet`, and `hp`, `hp_max`,
  `fled` for their hit point state. The encounter page is a shared page
  (`SHARED_PAGES` in `lib/state.svelte.js`), so the referee's tab re-reads on the
  roll's live event. Components: `EncounterTracker.svelte` (initiative strip,
  turn order) and `EncounterParty.svelte` (picker, party cards).
  **The page at the table.** `Encounter.svelte` has two modes, `?mode=prep|run`
  (the payload's `mode`; unset, Run once `round` > 0, else Prep). Every POST's
  303 keeps it: `encounter_routes._back` reads `mode` from the form or the
  Referer's query. Run hides the add-monster panels, the party picker and the
  rename/delete form and orders the page turn order → monsters → party →
  encounter rolls → log; below 600px it is one column under a sticky `.enc-runbar`
  (round, whose turn, Next turn; the tracker then drops its own Next turn). Defeated
  monsters (hp ≤ 0) fold into one "Defeated (n)" button, off by default. Each living
  card has a Tick box; "All <kind>" ticks a group of the same base monster.
  Hit point states (`lib/encounter.js` `hpState`) mark bars, cards and turn-order
  rows: calm above half, wounded at half or less, critical at a quarter or less,
  out (struck through) at 0 or fled. The turn order's initiative strip rolls
  initiative (the same `POST …/rolls` kind `initiative`; the Encounter rolls panel
  keeps surprise and reaction) and prompts "Initiative rolled · Start combat" or
  "Round N: roll initiative" (`initiativePrompt`). On touch or narrow screens
  (`(pointer: coarse), (max-width: 600px)`, `ledger.css`) every campaign-page
  button, input, select and checkbox row is at least 44px tall.
  **Opening rolls** (the page's "Encounter rolls" panel, `components/EncounterRolls.svelte`, for surprise and reaction; initiative from the turn order's strip;
  `POST …/encounters/{e}/rolls`, `kind` surprise|initiative|reaction): `EncounterService.encounter_roll`
  rolls side against side through `encounters.surprise_both` (each side's die against
  its chance, the game's `surprised_on` by default or typed for a block's "4-in-6";
  a party surprised above a 1 notes that anyone surprised only on a 1 still acts),
  `initiative_both` (a die per side, an optional monster modifier, a tie read as
  the game's `initiative_tie`) or, when the campaign's ruleset has
  `individual_initiative` (`get()` carries it), `initiative_groups` (a die per
  standing monster group, by `base` name; players roll their own from the sheet),
  and `reaction` (the game's dice plus the typed CHA modifier on its table). Each die
  is its own tray group and its own roll log entry (labels "Party surprise",
  "Monsters initiative", "Goblin initiative"; subject the encounter's name); the
  summary goes on `log`. An initiative roll also feeds the combat tracker
  (`_apply_initiative` in the same transaction, the logic behind `set_initiative`):
  group initiative puts each side's total on every combatant of that side; individual
  initiative puts each group's total on its standing monsters and leaves the party's
  own values alone. The method returns the totals (`{party, monsters}`, `{groups}` or
  `{reaction}`).
- **Dungeon turn clock (referee only).** One clock per campaign.
  `GameProfile.turn_clock` (`TurnClockRules`, set in each `game.yaml`) gives the
  defaults: rest 1 turn in `rest_every` (6) with `rest_penalty`, a wandering
  monster check every `check_every` (2) turns at `check_chance`-in-6 (1), and the
  `lights` on offer (`{id, name, turns}`: torch 6, lantern 24 a flask).
  `aose/engine/turn_clock.py` is the pure clock over a plain dict (`turn`,
  `since_rest`, `since_check`, `checks_due` capped at 10, `settings`, `lights`
  `{id, name, turns, left, lit}`, `timers` `{id, name, kind effect|spell, left,
  turns, source}`): `advance(state, turns, resting, roll_check)` burns lit lights
  and every timer one a turn (a spent light stays listed at 0; an ended timer
  goes), counts exploring turns toward rest (rest turns reset it, still burn light
  and count toward checks; "rest overdue" logs once), and every `check_every`
  turns either adds a due check or, given `roll_check` (automatic checks), rolls
  it on its turn and stops the clock at an encounter, reporting the unspent turns.
  `rest_status` (due at `rest_every − 1` explored, overdue at `rest_every`),
  `wandering_roll` (1d6 as one tray group), `duration_turns` (a spell's duration
  text as whole turns, or turns dice such as `"1d6"` for the caller to roll;
  `None` for per level, permanent and the like). `aose/campaigns/turn_clock.py`
  (`TurnClockService`) keeps table `turn_clocks(campaign_id PK, state, log,
  revision)`; a GET never writes (no row reads a fresh clock at revision 0, the
  first change inserts it) and every change takes the page's `revision` (409 when
  stale, so a double click moves the clock once). Moving the clock on is game time for the
  characters too: `advance` runs `effects.advance` (spells, conditions, custom
  buffs; see "Spell dice and active effects") on every campaign character and its
  retainers by the turns actually spent × 60 rounds, in the clock's transaction,
  bumping each changed character's revision and logging what ended ("Thorin: Shield
  ended"). Wandering checks are secret: the
  clock's log, the referee's dice tray and `campaign_rolls` at `referee`.
  Hooks: `add_timer(name, turns, kind, source)` takes whole turns or dice (the
  spell-durations entry point, with `duration_turns`), and
  `settings.wandering_table` holds a table id the page links to
  (`/campaigns/{id}/tables/{table}`). Routes in `aose/web/turn_clock_routes.py`
  (prefix `/campaigns/{id}/clock`: `advance`, `check`, `skip`, `settings`,
  `lights`, `lights/{lid}` relight|douse|light|remove, `timers`,
  `timers/{tid}/remove`, `reset`); page `TurnClock.svelte`, linked from the
  roster.
- **Rollable tables (referee only).** The books' tables are
  `data/<game>/tables/*.yaml` (`aose/models/tables.py` `RollTable`, loaded as
  `GameData.roll_tables`; OSE: the 2026 Referee's Book dungeon encounters by level
  on its d4/d10 tens-and-units die, the wilderness terrain tables linking their
  sub-tables, gem values and types, jewellery, the magic item type and every item
  table, the item detail tables (ioun stones, robe of useful items…), sentient
  swords, dungeon stocking, adventuring parties and ruler reactions, and each
  table's B/X appendix version). A book table may link itself ("roll twice
  again"): past 5 links deep, or past `MAX_ROLLS` (200) rolls in all from one top-level roll
  (a chain of tables each rolling the next 20 times), the roll stops with a note rather than failing. An entry covers a span of the die
  (`3`, `"4-5"`, `"2/7"` on d4/d10) and has `text`, and optionally a catalogue
  `monster` (+ `variant`), a typed `slim` monster (name, HD, fixed HP, AC, morale;
  the referee's tables only), a number appearing `count`, an `item` and a linked
  `table` rolled `rolls` times; the loader checks every span covers the die once
  and every reference exists. `tables/treasure_types.yaml` (`TreasureRules`) holds
  types A–V (rows of `what`, d% `chance`, `amount`, magic rows' linked tables; P–T
  `individual`), the gem value table and the jewellery dice (3d6×100 gp, RB p157);
  `tables/wandering_chances.yaml` the X-in-6 chance per terrain (PB p229–233).
  `aose/engine/tables.py` (pure apart from dice) rolls a table in the dice tray
  (`roll_table`, nesting at most 5 deep), a monster's number appearing when the
  entry gives none (`number_appearing`: the first figure in a dungeon, the
  bracketed one when the table is `wilderness`, a 0 falling back to the other),
  `wandering_check` and `roll_treasure` (gems and jewellery valued one by one out
  of the tray, reported grouped, with the hoard's gp value).
  `aose/campaigns/tables.py` (`TableService`) keeps the referee's own tables in
  `roll_tables(id "c-…", campaign_id, name, kind, die, wilderness, note, entries)`
  (kinds encounter, wandering, treasure, other; links to book tables or the
  campaign's own, never in a loop, and a linked table can't be deleted) and every
  roll, check and treasure result on `table_results` (the last 30 per campaign:
  title, lines and the monsters it turned up). `to_encounter` adds a result's
  monster with its rolled number (at most 50 at once) to an encounter, a new one
  when none is chosen; a slim monster keeps its fixed HP (`EncounterService.add`
  `hp_mode="fixed"`). `wandering_tables()` lists the tables a wandering check (the
  turn clock) can roll. Routes in `aose/web/table_routes.py` (prefix
  `/campaigns/{id}/tables`; `new`, `check`, `treasure` and `results/…` before
  `{table_id}`), pages `Tables.svelte` (results, wandering check with terrain
  presets, treasure type, the referee's tables, the book tables) and `Table.svelte`
  (the editor, or a book table read-only), sharing `components/TableResult.svelte`.
- **Web surfaces.** `campaign_routes.py` and `templates/campaigns/` provide the
  roster, campaign creation/sharing controls, GM policy forms, HP forms, invitations/settings,
  allocation/preview/receipt pages and activity. The allocation page builds one
  `award_context` catalog and gives each recipient `not_usable` from their own class
  allowance; it hosts one `components/AcquisitionLot.svelte` per recipient (the lot is
  recipient-agnostic — a treasure package is a saved lot), filled from the
  `ShopPicker` in the `drawer-award-picker` overlay, and posts it as JSON in
  `lines_{assignment_id}` (bad JSON or a bad line → 400 naming the character); the
  select page can tick "Party stash" (`lines_stash`, `stash=1`). Referee-only
  `/campaigns/{id}/packages` (Ready/Awarded shelves; `Packages.svelte`) and
  `packages/new|{pid}` (`PackageEdit.svelte`, the same lot + `ShopPicker`; duplicate/
  delete as POSTs) are linked from the roster. Character index/sheet link to
  their campaigns; the index exposes owner sharing controls. Pages reuse the
  zine tokens and self-hosted fonts. Live campaign events (see Front end) keep
  the roster, its party stash and sheets current; a missed event is caught up
  on focus or after a 409. Campaign print/detail views supplement the ordinary print sheet with
  current HP, full spell/slot and document state, magic charges and other play
  data using the sanitized projection. Public/owner print defaults are unchanged.
  No direct item transfers between players (the Party stash is the shared
  route), calendar or chat; retainers receive only XP shares.
  Character withdrawal and member departure use a danger confirmation; an
  exited character retains its saved state/effective rules independently and
  cannot be re-added. Players can create another campaign character instead.

---

## Deployment

The app ships as a single Docker image and is deployed by building on the target
host (`git pull && docker compose up -d --build`) — no registry. GitHub Actions
checks every change (`.github/workflows/ci.yml`: ruff, front-end build, the full
suite, a Docker build) and, once CI passes on `main`, triggers the on-box build
(`.github/workflows/deploy.yml`). A push to `main` that merges a pull request
whose own run passed skips the suite (that run already tested the merged code);
a direct push runs it.

- **`aose/paths.py`** — `state_dir()` returns `AOSE_STATE_DIR` or, unset, the
  project root. Every mutable path (`characters/`, `drafts/`, `settings.json`,
  `users/`, `whitelist.txt`, `aose.sqlite3`) hangs off it, so one volume mount persists all
  state. `data/` and `examples/` stay anchored to the source tree: they are
  read-only content that ships with the code.
- **`create_app()` defaults are resolved at call time**, not as function default
  arguments, because default arguments freeze at import and would capture the
  environment too early. Explicit arguments still win, which is what lets tests
  inject `tmp_path`.
- **Image** (`Dockerfile`) — a `node:22-slim` stage runs `npm ci` + `npm run
  build:client` and the `python:3.12-slim` stage copies `aose/web/static/app/` in;
  editable install so `PROJECT_ROOT` lands at `/app` and templates/static/data
  resolve normally. Node is not in the runtime image.
    Runs as uid 1000. `HEALTHCHECK` polls `/healthz`. The web extra installs
    `google-auth[requests]` so production ID-token verification has its HTTP transport.
    WeasyPrint is deliberately
  absent; server-side PDF stays dormant.
- **uvicorn runs with `--proxy-headers`** so the app sees the real scheme behind
  a TLS-terminating proxy; the port is published only on `127.0.0.1`.
- **`docker-compose.yml`** — the app is the only default service. A `caddy`
  service sits behind `profiles: ["proxy"]` for hosts with no proxy of their
  own; on the production EC2 box the profile is never activated, so it cannot
  contend for :80/:443 with the host Caddy that already serves Foundry VTT.
- **`aose/web/ops_routes.py`** — `/healthz` and `/robots.txt`, both listed in
  `_PUBLIC_PREFIXES` so they answer without a session.
- **`aose/web/security_headers.py`** — `SecurityHeadersMiddleware` stamps
  `X-Robots-Tag: noindex, nofollow, noarchive, nosnippet` on every response,
  plus `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN` (the
  campaign pages frame our own sheets) and
  `Referrer-Policy: strict-origin-when-cross-origin`. Over HTTPS it adds
  `Strict-Transport-Security: max-age=31536000`, without `includeSubDomains`,
  because other services share the parent domain.
  Registered last in `create_app`, so it is outermost and also covers auth
  redirects and `/static`. Kept in the app rather than the proxy so the
  guarantee travels to any host.
- **`deploy/backup.sh` + `backup_state.py`** — SQLite online backup and integrity
  check before adding a standalone database snapshot to the nightly state
  tarball; live database/sidecars are excluded. Local files are archived too.
  Fourteen-day rotation and optional S3 copy via `AOSE_BACKUP_S3` remain in
  the shell wrapper. Restore into a clean state directory with the app stopped.
- **`deploy/deploy.sh` + `deploy.ps1`** — `deploy.sh` runs on the box:
  preflight (`.env`, session secret, `deploy/data` owned by uid 1000, clean
  checkout), fast-forward to `origin/<branch>`, pre-deploy `backup.sh`,
  `docker compose up -d --build app`, then waits on the container healthcheck.
  The prior image is kept as `aose-builder:previous`; an unhealthy new
  container restores that image and the old commit. The body is one brace
  group so the `git merge` that rewrites the script can't corrupt the running
  copy. `deploy.ps1` is the Windows-side wrapper: refuses unpushed/dirty work,
  then runs `deploy.sh` over SSH (`-SshHost` or `AOSE_DEPLOY_HOST`).
- **`.github/workflows/deploy.yml`** — runs `deploy.sh` on the instance through
  AWS SSM Run Command, so the box needs no inbound SSH. GitHub signs in to AWS
  by OIDC (an IAM role whose trust is pinned to this repo's `production`
  environment; no stored keys). Triggered by a successful CI run on a push to
  `main`, or by hand with a branch. One deploy at a time, never cancelled. The
  instance, region and role come from repository variables; the job polls
  `get-command-invocation` itself because `aws ssm wait` times out before an
  image build finishes, then prints `deploy.sh`'s output and fails on any
  non-`Success` status (including `deploy.sh`'s own rollback exit).

The operator runbook is [`DEPLOYMENT.md`](DEPLOYMENT.md).

---

## Companions & Holdings

Animals and vehicles are first-class storage locations owned by a character,
each with its own capacity that never contributes to the PC's encumbrance.

**Load and draft teams** (spec `2026-12-10-vehicle-draft-teams-design`):
- **Soft cap.** Every animal and vehicle has a soft cap, water vessels included.
  Weight never refuses a move onto one: `LocationPolicy.soft_capacity_cn`, with
  no `capacity_cn`. Past its limit the carrier is *over capacity* and cannot
  move (0 movement, 0 miles a day), like a character past their maximum load.
  Containers keep their hard cap.
- **Animal bands.** `companions.animal_status` reads the catalog's two load
  columns: up to the unencumbered max is `ready`; up to the encumbered max is
  `encumbered`, with the encumbered movement and miles; beyond that is
  `over_capacity`. Worn barding counts toward the load.
- **Refusals that remain.** `_check_capacity` still refuses all cargo on an
  animal with no load figures (dogs) and on a hitched animal. Neither is ever a
  Move target.
- **Draft teams.** `Animal.draft_units` gives pulling strength in
  half-draft-horses (draft horse 2, mule 1; mixed teams allowed).
  `Vehicle.team` (`VehicleTeam(min_units, double_capacity_cn)`, land vehicles
  only) replaced `cargo_capacity_extra_cn`. `AnimalInstance.hitched_to` is the
  only link: an animal is in at most one team. The old
  `VehicleInstance.extra_animals` flag is dropped on load by a before-validator;
  no SQL migration is needed, since the table shape did not change.
- **Vehicle states.** `companions.vehicle_status` gives the book's two tiers
  only:
  - no team is `unhitched`; fewer units than the minimum is `under_teamed`
    (both cannot move);
  - from the minimum team up is `cargo_capacity_cn`;
  - the double team is `double_capacity_cn`;
  - over the load is `over_capacity`.

  A downed animal stays hitched but pulls nothing.
- **Hitching.** `companions.hitch` refuses:
  - an animal that is not a draft animal;
  - a vehicle with no team (a water vessel);
  - a barded animal;
  - an animal carrying pack load;
  - going past the full team (2 × the minimum).

  `assign_armor` refuses a hitched animal. Removing a vehicle unhitches its team
  (`unhitch_team`). Routes: `POST /character/{id}/vehicle/{vid}/{hitch,unhitch}`
  with form field `animal_id`.
- **Campaign projection.** It carries `animals.hitched_to`.

**Item variants** (`aose/models/item.py`): three new discriminated-union members —
`Animal` (hd, hp, ac, attacks, morale, load limits), `Vehicle` (hull_points,
cargo_capacity_cn, vehicle_category, `weapon_slots`, `built_in_weapons`,
`per_section`/`max_sections`), `AnimalArmor` (`sets_ac` or `ac_bonus`, fits list) and
`ShipWeapon` (`weapon_kind` ram | catapult, fits list, THAC0, damage, range,
catapult crew table). All are catalog items purchasable through the existing
shop machinery.

**Roster instances** (`aose/models/character.py`): `AnimalInstance` and
`VehicleInstance` mirror `ContainerInstance`. Each has `instance_id`,
`catalog_id`, a mutable `name`, damage/hull fields, and a `contents: list[str]`
of loaded item ids. `ContainerInstance` gains `location` + `location_id` so a
container can be placed *on* an animal or vehicle (excluded from PC encumbrance).
`CharacterSpec` carries `animals: list[AnimalInstance]` and
`vehicles: list[VehicleInstance]`.

**Monster-stats engine** (`aose/engine/monster_stats.py`): HD string → THAC0,
attack bonus, and all five save scores. Two YAML lookup tables are loaded by
`GameData`: `data/<game>/monster_attack_matrix.yaml` (16 HD bands) and
`data/<game>/monster_saves.yaml` (9 HD bands). The engine imports only `models` and
`loader` — no cycle risk. Used by animal companions and by monster NPCs (below):
`monster_attack(monster)` reads a stat block's `attack_as_hd` row (else its HD),
and `monster_hit_dice(hd)` gives its HP dice (½ HD = 1d4, N HD = Nd8[+x]).

**Monster stat blocks** (`data/<game>/monsters/*.yaml` → `GameData.monsters`,
`aose/models/monster.py`): Referee's Book entries (AC, HD, attack-as, save-as,
average hp, attacks, movement, morale, alignment, XP, number appearing,
treasure type, ▶ abilities as feature-shaped `MonsterAbility`s). Today only the
normal human (RB p97), flagged `retainer: true` (hireable), `race_id: human`, and
carrying `weapons/armor/shields_allowed` like a class so the equipment allowance
works on it (`proficiency.equipment_profiles`). A **monster NPC** is a
`CharacterSpec` with `classes: []` and `monster: MonsterEntry(monster_id,
hp_roll, xp)` (a validator requires exactly one of classes / monster). The
engine branches on `spec.monster` in one place per derivation: THAC0
(`attack_bonus.thac0`), saves (`saves._base_saves`), HP (`hp._hp_total`: the
roll, plus the CON modifier (min 1) only when the stat block sets `hp_con_bonus`,
as the normal human does), AC (`armor_class._compute_ac`: the printed `ac` as the
unarmoured base, plus DEX only when the stat block sets `ac_dex_bonus`, as the
normal human does, PB p116 "effectively of level 0"; townsfolk keep DPB p134's
AC 10 whatever their DEX), XP (`leveling.grant_xp`: banked whole), features
(`features.iter_reached`: the stat block's abilities, never race features) and
the sheet's feature lists.

**Catalog data**: `data/<game>/equipment/animals.yaml` (7 animals: camel, draft/riding/
war horse, mule, hunting/war dog), `data/<game>/equipment/vehicles.yaml` (18 land and
water vehicles, PB p110–113), `data/<game>/equipment/tack.yaml` (dog armour, horse
barding, saddle & bridle, saddle bags container), `data/<game>/equipment/ship_weapons.yaml`
(catapult, the two galley rams, catapult shot and pitch shot — PB p113).
Those are OSE's. Dolmenwood's (DPB p120–123) are 6 horses and 8 hounds, tack
and vehicles. Its pack has no monster tables, so each `Animal` carries its own
printed `saves` and `attack_bonus` (the loader requires both on every animal
when the pack lacks `monster_saves.yaml` or `monster_attack_matrix.yaml`), and
the companions view prefers them to the tables (THAC0 = 19 − bonus). Its barding
and dog armour are "+2 AC": `AnimalArmor` takes exactly one of `sets_ac` (OSE)
or `ac_bonus`, read through `ac_for(natural_ac)`, and the item card shows
"AC +2". A horse's Load is its unencumbered cn; double it at half Speed is the
encumbered band.

**Ship weaponry** works like barding, with slots. A vessel's `weapon_slots`
caps each `weapon_kind` (`{ram: 1, catapult: 2}`); `built_in_weapons` (the war
galley's ram) count against them and are never stored or removable.
`VehicleInstance.weapons` lists the removable mounted ids. `companions.mount_weapon`
takes **one** from a stack in Carried or that vessel's hold (fit and a free slot;
weight never refuses: see the soft cap); `unmount_weapon` returns it to the hold. A
mounted weapon's `weight_cn` (catapult 10,000, incl. twenty shot) counts in
`vehicle_load_cn`, so past capacity the vessel is over capacity; mounted weapons
count in `holdings_count` (so the vessel can't be sold out from under them;
`unload_to_carried` unmounts first) and in campaign content facts as owned. On the
sheet they are the vessel group's equipped rows (`<vessel>_w<index>_<weapon id>`, so a stale page can't unmount another; Unequip →
`/vehicle/{id}/unequip`); `VehicleCard` carries `weapons` (with rules),
`weapon_slots` and `weapon_options` (mountable item instance ids).

**Rafts** are sized in 10′ × 10′ sections (`VehicleInstance.sections`): cost,
cargo and hull are per section (`vehicle_cost_gp`, `vehicle_capacity`);
`companions.set_sections` resizes, paying added sections from carried coins; a
shrink below the cargo aboard leaves the raft over capacity.

**Containers on carriers** count toward that carrier's load: at an animal or
vehicle location, `storage.location_load_cn` adds each container there by
`container_weight_cn` (own weight + contents × `weight_multiplier`), the same
helper PC encumbrance uses for carried containers. Carried and Stashed loads
leave containers out (encumbrance weighs them itself). A container keeps its own
hard cap aboard.

**Companions engine** (`aose/engine/companions.py`): buy/remove animals &
vehicles (deducting/refunding gold), assign/clear animal armour, load/unload
loose gear onto a carrier (soft-capped: see *Load and draft teams*), move a container between person
and carrier. `encumbrance.py` and `shop.py` skip containers whose `location !=
"person"`.

**Sheet view** (`aose/sheet/companions_view.py`): `companions_block(spec, data)`
assembles `AnimalCard` and `VehicleCard` view models — derives ascending AC
(overridden by equipped armour), THAC0/attack bonus, and saves from catalog stats
— and attaches resolved `InventoryRow` contents. Returns `None` when the
character has no companions. `CharacterSheet.companions` carries this block.

**Acquisition**: animals/vehicles share the normal shop catalog (grouped by their
`category`) and arrive as ordinary catalog `AcquisitionLine`s: `acquire.apply`'s
`Animal`/`Vehicle` branch makes a roster instance (one per unit) instead of an
inventory item, for the sheet's and the wizard's `/acquire` alike (`award_context`
offers no companions). At creation the wizard equipment step shows each animal or
vehicle as its own pane (a Move target, so gear moved onto it shows under it) and
sells it back from `POST /wizard/{draft}/companion/remove` (`kind`, `instance_id`,
`mode` sell/refund/drop — half, full or no refund, as a wizard item sells):
unlike the sheet, it does not refuse a loaded carrier but brings its load (and
worn barding) back to Carried with `storage.unload_to_carried`. On the sheet,
dedicated `POST /character/{id}/animal/{buy,remove,rename,hp,armor,unequip}`
routes and the parallel vehicle set (hull, hitch/unhitch) handle play-state
mutation. All follow the standard `_load_spec_or_404` → mutate → `save_character`
→ 303 pattern. **Removal invariant:** `animal/remove` and `vehicle/remove` refuse
(400) while `storage.holdings_count(spec, loc) > 0` — anything left would be
stranded at a location that no longer exists; worn barding is returned to Carried
(`clear_armor`) before an animal is removed.

**Sheet UI** — whose gear is whose: the PC's Possessions list shows everything the
PC owns wherever it is stored (animals and vehicles included); a companion's card
or sheet shows what that companion carries. Retainers' gear is theirs, so it is
not in the PC's list (nor the Wealth modal's rows).
- **Company list** (`CompanyList.svelte`, Possessions) — Retainers → Animals →
  Vehicles, one ruled row each; the Hire tool reads "at Charisma limit" when full.
- **Animal / vehicle card** (`CompanionSheets.svelte`, `modal-companion-{id}`,
  `data-keep-open`): stats (AC as the game prints it: one figure where
  `game.ac_system_pinned`, else descending [ascending]; movement as "Speed N"
  under `movement_display: speed`, as on the company glance), HP/hull stepper, a rubric *cannot move* flag (over
  capacity / no team) with the movement struck to 0, the vehicle's Team block
  (hitched animals, Hitch/Unhitch) or the animal's Hitch-to buttons,
  rename (`InlineEdit` → `…/rename`), what it carries (the same `InvPane` as
  Possessions, wrapped in `.sheaf` for the ledger styles), and Sell /
  Release (`…/remove` modes; disabled while `holds > 0`; a purchase this visit goes
  back from the shop's receipt instead). An item opened from the
  card returns to the card when it closes (`lib/overlay.svelte.js` `parent`).
  **Barding** is handled from the item: a carried `AnimalArmor` row's modal offers
  *Put on {animal}* for each animal it fits (`inv.bardingFor`, from each card's
  `armor_options`) → `animal/{id}/armor`; worn barding shows in the animal's
  Equipped (row id `{animal}_barding`) and its modal's Unequip → `animal/{id}/unequip`
  (no Move: `ItemModal movable={false}`).
  View model: `AnimalCard`/`VehicleCard` add `custom_name`, `cost_gp`, `holds`.
- **Company at a glance** (`modal-company`, `data-keep-open`) — the Record's
  Combat heading has a *Company* button: every companion's AC and HP/hull
  stepper in one card; a name opens that companion's card (which returns here).
- **Retainer card** — the at-a-glance play card (HP stepper, AC, THAC0, saves,
  loyalty, worn gear) with **Full sheet ☞**.
- **Retainer sheet** (`RetainerSheet.svelte`) — a client-side view, not a route:
  `Sheet.svelte` holds `retainerId` and swaps its `Sheaf` for the retainer's own
  two-leaf sheaf (Record: class/race/alignment, role and loyalty inline edits, XP
  bar, Grant (½) → `retainer/{rid}/xp`, Level up → `…/levelup` when `can_level`,
  Promote for a normal human (0-level XP row, Type instead of Class), abilities, saves, AC, HP stepper, weapons, movement;
  Possessions: their `InvPane` group, give/take guidance, Dismiss; and a third
  leaf, Grimoire, for a caster or a retainer with daily abilities — the PC's
  `GrimoireSheet` with `base` = `retainer/{rid}`, their group's books, innate
  list, and its `SpellsDrawer`/`PowersDrawer`/`SpellModal`/`InnateModal` beside the
  sheaf under a `ret-{rid}-` overlay-id prefix (`idp`)). Retainer routes
  303 to the PC's sheet; the re-render keeps `pageKey`, so the view survives its
  own posts. Opening pushes a same-URL history entry (`{aoseRetainer: id}`) so
  Back returns to the PC (on Possessions, via `Sheaf`'s `start` prop); same-URL
  `replaceState` in `commit()` preserves that state. Data: `RetainerCard.sheet` is
  the retainer's `build_sheet` dump minus `_RETAINER_SHEET_EXCLUDE` in `view.py`.
- **Hire** lists the characters for hire first (`ForHireList.svelte`, the payload's
  `hire.candidates`: the owner's own of the employer's game and, in a campaign, the
  referee's offers, each with its refusal and `monster`; in a game with wage offers
  each roster Hire carries the Offer select, read by kind), then the quick maker (`HireRetainer.svelte`), which offers only the class's allowed alignments
  (`retainer_class_options[].alignments`; `retainer/add` re-checks), plus *Random*
  for class, race and alignment (`retainer/add` settles each with
  `random_class_and_race` / `random_alignment`; a random race clamps the level to
  its cap; a blank name is rolled for the race, `engine/names.py` from the pack's
  `names.yaml` (`GameData.names`, loaded per pack; only `data/ose/` has one), else
  `default_name`: a Dolmenwood hire is named by kindred and class, "Breggle
  Fighter", and a townsfolk by its stat block). In an active campaign with offers
  it links to the campaign's Retainers for hire (`party_stash.retainers_for_hire`).
Print sheet includes a static text block in `sheet_print.html`.

### Bonded companions (`aose/engine/bonds.py`, `aose/models/companion.py`)

A creature a feature, spell or ritual lets the character keep. A
`CompanionGrant` sits on the granting feature (`companions:` on a class or race
feature, a chosen option or one of its tiers, read through `iter_reached` and
keyed by the feature's id) or, for a spell or ritual, in the pack's
`companions.yaml` (`GameData.companion_grants`, keyed by its `id`, with
`requires_spell` (scales with the level of a class that can cast it now),
`requires_caster`, `alignments` and `source`). The loader checks every grant's
`animal`, `monsters` and spell. Limits: `max_count` (int or `level`),
`hd_per_level`, `max_hd` (int or `level`); Hit Dice count whole, under 1 HD ½.
What it may be: one catalogue `animal` with `overrides` (a steed); else only
the listed bestiary `monsters` (familiars); else any in-play bestiary monster,
any catalogue animal, or one typed in (`custom`, only where the pack has monster
tables). Data: beast master (CC3), paladin warhorse (PB p62), chaos knight
infernal steed (DG p118), Dolmenwood hunter (DPB p68), mossling Bird friend's
Bird companion tier (DPB p112); `data/ose/companions.yaml`: *Animal Friendship*
(PB p154) and the demonic familiar (DG p142–143: `owner_hp` 1d4,
`owner_modifiers` `save:vs:familiar_magic` +2 via `features.companion_modifiers`,
`level_lost_on_death`). Temporary summons (Fairy Steed, Summon Flock) stay text.

A bonded companion is an `AnimalInstance` with `bond` (the grant key), `stats`
(its own `Animal` stat block: `from_bestiary`, `from_animal`, `custom`; hit
points rolled on its Hit Dice in the dice tray) and `owner_hp` (added in
`hp._hp_total`); those three are omitted from dumps at their defaults.
`items.catalog_item` returns `stats` in place of a catalog entry, so cards,
storage, load and HP routes treat it as an animal; `catalog_id` is
`bestiary:<id>`, the catalogue animal's id, or `custom`. Routes:
`POST /character/{id}/companion/bond` (`grant` plus `monster_id`/`variant`,
`animal_id` or `custom_*`, and `name`) and `…/companion/{iid}/release`
(`died=1` applies `energy_drain` one level, new-level XP, when the grant says
so); `animal/remove` refuses a bonded one. Sheet: `CharacterSheet.bonds`
(`BondsBlock` of `BondGrantView`s, omitted when none), `AnimalCard.bond*`/
`attacks`, and the page payload's `bond_catalogue` (in-play bestiary and
catalogue animals, only while an open-choice grant has room).
`BondModals.svelte` (`modal-bond`, the Company ribbon's *Companions*) and
`CompanyList` (a group per grant; spell and ritual grants (`optional`) only once
one serves). Campaigns: `content._facts` counts bonded animals under `bonds`,
not `catalog`, and every new or changed one must pass `bonds.check_bonded`
(grant, limits, the stat block its source gives, hit points within its dice);
the projection carries `bond`, `stats`, `owner_hp`.

### Phase B — Retainers

Hired classed NPCs (and normal humans, monster NPCs) stored as embedded `CharacterSpec`s
inside the hiring PC's `CharacterSpec.retainers: list[Retainer]`. Each `Retainer`
carries a `spec`, `loyalty: int`, `role: str`, and a uuid4 `id`.

**`Retainer` model** (`aose/models/character.py`): defined after `CharacterSpec`
with `CharacterSpec.model_rebuild()` to resolve the forward reference.

**Hireable characters** (spec `2026-12-11-hireable-characters`): every retainer
is a real character, checked out into its employer and checked back in.
- **Flag.** `CharacterSpec.for_hire`, from the Record's *For hire* row
  (`POST /character/{id}/for-hire`, `on`) or the wizard. Refused for a character in
  a campaign, a multi-class one or one with companions (`retainers.flag_refusal`);
  turning it off is refused while employed.
- **Storage guards** (`aose/characters/storage.py`, answered by app-level handlers):
  `save_character` refuses a record whose stored copy has `employment`
  (`CharacterEmployed`, 409) unless `release=True` (check-out/check-in only), and a
  `for_hire` spec holding retainers, animals, vehicles, strongholds or specialists
  (`ForHireRule`, 400). `delete_character` refuses an employed record. These two
  guards cover every sheet route.
- **Eligibility.** `retainers.hire_refusal(employer, npc, data)` is the one check
  (sheet list, hire routes, campaign pool): for hire and free, of the employer's own
  game (`ruleset.game`; characters never mix, ruling A91: refused with the reason,
  nothing converted, and `hiring.roster_candidates` never lists one; the hire route
  answers 400 with the reason through `hiring.game_refusal`), not the employer,
  employer not for hire, no companions, the CHA limit, a hireable monster, or one
  class within the employer's level and hiring rules, the same race method, and
  (race and class) a race in play that may take the class to that level.
- **Check out** (`retainers.check_out`, `aose/characters/hiring.py`): today's
  `hire` plus `character_id`/`home_ruleset` on the retainer and `employment` on the
  record. Routes: `retainer/hire` (`record_id`, terms) for the owner's own; the
  quick maker (`retainer/add`) saves a new for-hire record (with
  `hire_campaign_id` in a campaign), then checks it out. **One terms path**
  (ruling A92): both post their terms through `_retainer_terms` and apply them with
  `retainer_pay.with_terms` (OSE: a whole-gp fee as `wage_cp` and a share; a game
  with wage offers: `offer`, read by kind, blank for the default). The quick maker
  builds its NPC with `build_retainer_spec` / `build_monster_spec` in the
  employer's game, so a Dolmenwood caster's record already carries its premade
  book, rolled glamours and runes and grant rolls; hiring an existing for-hire
  character rolls nothing (its player made its choices). While employed, the
  retainer twins (`talent/add`, `talent/roll`, `grant-roll`) and every other
  retainer route act on the working copy; the locked record answers 409.
- **Check in** (`hiring.dismiss`, the `retainer/{rid}/remove` route): `home_spec`
  (the working copy, own rules back, for hire, free) goes back to a campaign offer
  (`RetainerPoolService.return_offer`) or the owner's record
  (`storage.release_character`, which writes only a record naming this employer
  and retainer). A legacy retainer becomes a new record, or goes back to the
  referee when its old hired row matches (`legacy_return`). Loyalty, role and
  terms (fee, share, offer) end; XP, HP, gear, coins, spell books and rolled
  choices (`feature_choices`, `grant_rolls`) go home. Deleting an employer dismisses its
  retainers first; import clears every link (`hiring.strip_links`).
- **Index and sheet:** summaries carry `for_hire`/`employed_by`; the sheet payload's
  `hire` has `for_hire`, `employment` (+ `own`), `flag_refusal` and `candidates`.
- **Stored keys:** `for_hire`, `employment` and `hire_campaign_id` are omitted at
  their defaults (`omit_when`), and a retainer's `character_id`/`home_ruleset`
  while unset, so a character that was never for hire dumps as before.

**`RetainerHiringRule`** (`aose/models/character_class.py`): `{min_level, allows}`
entries on `CharClass.retainer_hiring`. `allows` is `"any"`, `"none"`, or a list
of class ids. Only `assassin.yaml` carries non-default rules; all other classes
default to unrestricted hiring.

**Normal human** (`data/<game>/monsters/normal_human.yaml`, RB p97) is a monster, not a
class: a retainer may be hired as one (always, whatever the PC's class and
level; under Human in the hire form's race list; no level), and its Gaining XP
ability (`mechanical.class_on_xp`) lets it take a class later. Pre-2026-12-08
retainers stored with the retired `normal_human` class are converted by
`upgrade_spec_dict` (hosted startup migration and imports).

**Retainers engine** (`aose/engine/retainers.py`):
- `allowed_retainer_classes(hiring_spec, data)` — returns `"any"` or a `set` of
  class ids (empty = may not hire) derived from `retainer_hiring` rules on the PC's
  class. This is the AOSE per-class hiring tier, orthogonal to content/edition gates.
- `retainer_class_ids(hiring_spec, data)` — the single source of truth for what a
  retainer may be hired as a class: every class that is content/edition-available (`class_available` from `engine/sources`) AND permitted
  by `allowed_retainer_classes`. Used by the sheet option builder and the hire route.
  `retainer_monster_ids(data)` adds the hireable monsters (`retainer: true`).
- `initial_loyalty(hiring_spec, retainer_race_id, data)` — CHA base + racial
  modifiers (`retainer_loyalty_modifier` in race/class features; `except_same_race`
  flag for half-orc). Race-as-class double-counting is prevented in `_features_with`.
- `qualifying_abilities(...)` — 3d6 in order (`roll_abilities`), the whole array
  thrown away and rolled again until it qualifies (`MAX_ARRAYS` is a safety net):
  race and class checks the race's minimums on the rolled scores, applies its
  modifiers (optional human ones under `human_racial_abilities`), then the class's;
  a demihuman class or Basic character checks only the class's. Never bumped.
- The two builders below make an NPC under a given ruleset and race method, with
  no employer (the campaign pool uses them); `hire(spec, hiring_spec, data)` takes a ready NPC into a PC's service (a copy, the
  employer's rules without Training, loyalty from its CHA).
  `generate_retainer` / `generate_monster_retainer` = build + hire.
- `random_class_and_race(...)` settles a *Random* class and/or race from the
  hireable candidates (race and class: a random race open to one of them, then a
  class it may take; demihuman class: the class's own race, else human);
  `random_alignment`, `default_name`. **Hiring tables:** where the pack has
  `data/<game>/retainers.yaml` (`GameData.hiring`, `models/hiring.py`
  `HiringTables`; Dolmenwood DPB p134) and race and class are chosen separately,
  a random race is the default race on `dominant_chance` in `dominant_die` (4 in
  6), else a roll on the weighted kindred table (d12), and a random class is a
  roll on that kindred's d20 row; a result the campaign, the kindred or the
  content switches bar is re-rolled up to 20 times, then the uniform pick. The loader checks each table's weights
  sum to its die and every id exists. OSE (no file) makes no extra rng calls. A
  monster hire's random alignment draws from `alignment.ORDER`.
- `build_retainer_spec(...)` — abilities from `qualifying_abilities` (unless given),
  rolls one hit die per level to name level (the sheet adds CON to each), XP at the
  level's threshold, spends every earned skill expertise point
  (`skills.spread_unspent`; it also runs at `promote_to_class` and at retainer
  level-up, and takes no rng; see "Skills (d6)"), assigns the quick-equipment kit
  (`roll_kit` then `apply_kit`, built from the pack's kit steps, within the NPC's
  kindred bar; the Bard and Drow use their CC2 rows),
  and draws a random spell book (`starting_spells`: an arcane class with
  `starting_spell_books` (the Dolmenwood magician, DPB p72) carries a rolled
  premade book, stowed by `storage.landing_location_for`, and `roll_starting_spells`
  (`known=` the book's spells, which lead and count against the slots) fills its
  higher Ranks; otherwise `roll_starting_spells`: the wizard spell step's
  candidates; arcane = one spell per slot at each level, topped up to the INT
  beginning count under advanced books, plus beginning cantrips; mental = powers
  known; divine unchanged). Then, after the kit (so the kit's dice are unchanged),
  `roll_npc_choices` makes every pending grant roll (lowest Level first, modifier 0)
  and fills every choice group with `roll_dice` it has room for (D-4a-1: glamours,
  runes, knacks, Symbiotic Flesh; kindred groups first; runes double), looping until
  nothing changes; table-less groups (combat talents) are the employer's, through
  the retainer twins below. `promote_to_class` does the same. All of it inside
  `dice.unrecorded()` — no dice tray.
  Retainers are always single-class regardless of the `multiclassing` rule.
- `grant_retainer_xp(retainer, data, amount)` — halves positive XP (−50% rule)
  then delegates to `leveling.grant_xp`; a stat block with `earns_xp: false`
  (townsfolk) raises "Townsfolk retainers gain no XP." and its card's `earns_xp`
  hides the XP form.
- `build_monster_spec(...)` — a monster NPC: 3d6-in-order abilities (no
  minimums), the stat block's race with no racial modifiers, HP rolled once on its
  hit dice (the normal human's ½ HD = 1d4; the sheet adds CON under
  `hp_con_bonus`), a quick-equipment kit by its `*_allowed` fields unless
  `starting_equipment: false`; unrecorded. **Townsfolk** (`data/dolmenwood/monsters/
  townsfolk.yaml`, DPB p134-135) are such a monster: human, no kit, no XP, printed
  saves and attack bonus (`Monster.saves`, `save_as_hd`, `attack_bonus`, read by
  `monster_stats.monster_saves` and `monster_attack`), the printed AC (no
  `ac_dex_bonus`), and `promotable` by the
  referee to a class open to its kindred, keeping 0 XP.
- `promotion_class_ids(retainer, hiring_spec, data)` / `promote_to_class(...)` — a
  monster whose stat block gains a class on XP becomes a level-1 character of a
  class the PC may hire and its race may take (`class_open_to`: the race's class
  list when race and class are separate, else no class locked to another race —
  a normal human cannot become a dwarf) and whose minimums its scores already
  meet (never raised), keeping its XP; fresh HD and starting spells (a premade
  book where the class has them) and `roll_npc_choices`, unrecorded. A
  `promotable` stat block (townsfolk) is promoted the same way. The card's
  `promote_options` lists them.
- Giving and taking is `storage.move_thing` (`/inventory/move`) to/from
  `StorageLocation(kind="retainer", id=rid)`; there are no retainer-specific
  transfer helpers. **Worlds:** a retainer's things live in `retainer.spec` at
  `kind="carried"`; `storage.world_location(spec, loc)` maps any PC-scoped
  location to (owning spec, location inside it) and every coin/gem/jewellery
  move, grant, drop and convert goes through it, from either side.
  `storage.treasure_world` finds whose record holds a gem/jewellery piece; the
  gem/jewellery routes act there, so selling a retainer's gem pays the retainer.
  `Retainer`'s after-validator moves any stray `kind="retainer"` entries inside
  a retainer's spec (left by the pre-2026-12-04 coin/gem move) back to Carried.

**Hiring follows the PC's edition and content rules:**
Retainers take the hiring character's `race_method`:
- **Demihuman class**: all classes offered including race-as-class
  demihuman entries; no separate race is chosen (race-as-class entries carry their own
  race via `race_locked`; standard classes are human).
- **Race and class**: class and race are chosen separately;
  race-as-class entries are excluded; demihuman `allowed_classes` and `class_level_caps`
  are enforced at the route (governed by `lift_demihuman_restrictions`); optional human
  benefits apply to human retainers when `human_racial_abilities` is on.
- **Content gate**: classes and races not `content_available` under the ruleset are excluded.
  Shared predicates in `engine/sources.py` (`class_available`, `race_available`,
  `class_allowed_for_race`, `class_level_cap`) are consumed by both the wizard and
  the retainer layer — one source of truth.

**CHA accessors** (`aose/engine/ability_mods.py`): `max_retainers(cha)` and
`base_loyalty(cha)` read from the existing `_CHA_RETAINERS_MAX` and
`_CHA_RETAINERS_LOYALTY` tables.

**Sheet view**: `_retainer_cards(spec, data)` recursively calls `build_sheet` on
each retainer spec (safe because `retainer.spec.retainers` is always empty).
`_with_retainers` attaches cards and `max_retainers` to `CompanionsBlock`; it
also returns a non-None block when `retainer_class_options` exist (so the add
form is visible even for PCs with no existing companions). `CharacterSheet`
gains `race_id`, `retainer_class_options: list[dict]`, and
`retainer_race_options: list[dict]` (non-empty in Advanced only; drives the
race `<select>` in the hire form).

**Pay** (spec `2026-12-11-retainer-pay-design`; OSE Advanced *Retainers*: Wages and
Upkeep, Standard Rate, Shares of Treasure; Dolmenwood DPB p135, plan 4a).
`Retainer.wage_cp` is the negotiated fee in copper a day and `Retainer.share` the share
of treasure, one of six `ShareId`s (`none`, `quarter`, `third`, `half`, `two_thirds`,
`full`; `SHARE_FRACTION` and `SHARE_LABEL` in `models/game.py`); `days_paid`,
`wages_paid_cp` and `shares_paid_cp` tally what they were paid. Stored OSE retainers
keep their bytes: a before-validator reads the legacy `wage_gp` / `wages_paid_gp`
(×100) and a wrap serializer writes the gp key back in place while the value is whole
gp, so only a silver wage (Dolmenwood's 2sp and 5sp) stores `wage_cp`. Every
payment lands in the retainer's own purse (their Carried coins) as the fewest coins
(`credit_cp`: three days at 2sp is 6sp, not 0gp).

- **The game's terms** (`GameProfile.retainer_terms`, `RetainerTerms`, in the payload
  as `app.game.retainer_terms`, never per sheet): the `shares` the game offers (OSE
  `half, full, none`; Dolmenwood all six) and the `share_unit` party shares come in
  (OSE halves; Dolmenwood twelfths, a typed decimal within 0.01 of one: 4.33 is 4⅓).
  Every share select (the hire form, the for-hire list, the Record's *Pay* row, the
  pool and the referee's terms) lists them through `shares.js` `shareOptions(game)`.
- **Hire level** (`RetainerTerms.hire_level`, ruling A96; in the payload only when
  set): Dolmenwood's applicants are "Independent, Level 1 adventurers" (DPB p134),
  so the quick maker's Level starts at 1. Outside Strict Mode the table may pick
  higher (up to the employer's Level); under Strict, `retainer/add` refuses a Level
  above it ("Strict Mode: a hired adventurer is Level 1.") and the form caps its
  Level there. The referee's Retainers for hire may offer any Level. OSE has none
  and keeps its range.
- **Wage offers** (Dolmenwood, DPB p135): five `Offer(id, name, reaction, wage_cp,
  share)`, Mean to Lavish, with a `default_offer` (Standard). An offer is read by the
  NPC's kind (`retainer_pay.offer_terms`): a classless retainer (a monster: townsfolk)
  "expects a daily rate", so the offer's fee and no share; a classed one its share and
  no fee. `default_terms` gives a new hire the default offer (OSE: no fee, a half
  share); `offer_of` names the offer a retainer's terms match (the card's `offer`,
  None for "Custom"). The hire form, the retainer Record's *Pay* row, the campaign
  pool and the referee's terms all show one Offer select, with the reaction modifier
  as a hint; OSE keeps its free fee and share fields. Strict Mode hires on the
  default offer only, and `/terms` still refuses every change. `promote_to_class`
  re-terms a promoted townsfolk to the same offer's adventurer terms (the owner's
  `/promote`, outside Strict Mode). **Who promotes** (ruling A97, DPB p135): a stat
  block promoted by the referee's call (`retainers.referee_promotes`: `promotable`,
  not `class_on_xp`; townsfolk) is the owner's to promote only outside Strict Mode.
  Under Strict, `/promote` answers 400 ("Strict Mode: the referee promotes
  townsfolk.") and the card's `promote_options` is empty; the referee promotes from
  the campaign character page (`retainer-promote`, `AwardsService.retainer_promote`,
  kind `retainer_promote`), picking the class and the new offer (or fee and share)
  in one act, with a receipt showing the pay before and after. OSE's normal human
  takes its class on XP by rule, so its owner keeps Promote. The hiring
  reaction roll and applicant searches stay at the table (as OSE's, PB p116).
`aose/engine/retainer_pay.py` (pure): `set_terms`; `daily_bill`/`pay_days` pay N days
from Stashed then Carried (`spend_cp_across`, all-or-nothing, like the specialists'
payroll); `share_split`/`pay_shares` divide treasure by the total number of shares
(party shares in the game's unit plus each ticked retainer's: 2,750gp ÷ 5.5 = 500gp, a
half share 250gp; 1,400gp ÷ 4⅔ = 300gp, a two-thirds share 200gp), paid out of the treasure itself or (`from_purse`) from the employer's coins;
`frontend/src/lib/shares.js` mirrors the division for live totals in twelfths
(`SHARE_TWELFTHS`, `toTwelfths`, `shareSplit`, `offerLabel`, `reactionHint`, `shareOptions`), and its `poolSplit`
only suggests each retainer's coins on the award page (the server takes the referee's
figures, checking they fit the pool). The sheet's Company ☞ shows each retainer's terms and the day's
total; *Pay company* (`CompanyPay.svelte`, `modal-company-pay`) has one section per
cadence — Daily (retainers' fees), Monthly (specialists' wages), Treasure share — and
the retainer sheet's Record has a *Pay* row. Strict Mode: the owner hires on the
defaults and can't change terms (the referee's, `AwardsService.retainer_terms`, kind
`retainer_terms`, a receipt, from the campaign character page) and pays shares only
from their own coins. The projection carries the terms and tallies.

**Routes**: POST routes under `/character/{id}/retainer/` — `pay-days`, `pay-shares`
(`subset` + ticked `retainer_id`s), `{rid}/terms` (`wage_gp` in whole gp, stored as
`wage_cp`, and `share`; in a game with offers only `offer`, else "Choose an offer."),
`add` (takes `wage_gp` and `share`, or `offer`, too), `hire` (`record_id`, the same
terms as `add`), `{rid}/remove`,
`{rid}/hp`, `{rid}/loyalty`, `{rid}/role`, `{rid}/xp`, `{rid}/levelup`, `{rid}/promote` (not
under Strict for a townsfolk: the campaign's `characters/{aid}/retainer-promote`),
`{rid}/equip`, `{rid}/unequip`, and the twins of the PC's choice routes
`{rid}/talent/add`, `{rid}/talent/roll` and `{rid}/grant-roll` (the employer's picks
and rolls for the hireling's tables, on the retainer Record's `LevelupChoices`
filtered to `talent` and `grant_roll`; the grant roll keeps the Strict lock).
`{rid}/xp` answers 400 for a retainer that earns no XP. `{rid}/hp` adjusts the
retainer spec's HP via `death.take_damage`/`heal` (the ledger HP stepper); `delta`
is signed (−1 damage, +1 heal). The death routes (`death/next-round|bind|undo|
resurrect|bed-rest`) also answer under the retainer prefix; a retainer follows its own
ruleset copy.

`{rid}/equip` reuses `equip.equip` (same engine as the PC), omitting
`allowed_weapons`/`allowed_armor` (NPCs — DM controls gear). `{rid}/unequip`
reuses `equip.unequip`. Both redirect to the character sheet on success.

**Animal barding unequip**: `POST /character/{id}/animal/{inst_id}/unequip`
wraps `companions_engine.clear_armor`, returning the barding to the PC's
carried inventory (same as setting `armor_id=""` via the armor select form).

**Live-sheet click-to-modal**: equipped rows in retainer and animal inventory
panes are now clickable (was only the PC's carried pane). `InvPane.svelte`
computes the equipped-modal prefix per group kind (`"equipped"` for carried,
`"retainer-{id}-eq"` / `"animal-{id}-eq"` otherwise). Modals are emitted by
`InventoryModals.svelte`; retainer loose-item modals use a per-retainer URL prefix so
the Equip action in `InvRowActions.svelte` targets the retainer's equip route.

### Retainers for hire (campaign pool)

Hosted only. A campaign referee makes NPCs ahead of play and offers them to the
party (`aose/campaigns/retainer_pool.py`, `RetainerPoolService`). An offered NPC
is a real character owned by the referee, so the full sheet manages it
(equipment, shop, spells, XP, levelling) until it is hired. Table
`campaign_retainers(id, campaign_id, character_id → characters ON DELETE
CASCADE, spec, note, status offered|hired, hired_by, hired_character_id,
revision, …)`: an offered row points at its character (`spec` empty); a hired
row has `character_id` NULL and keeps a `spec` snapshot. Specs are made under
`offer_rules(campaign ruleset)` (Training off).
- **Terms.** Columns `wage_cp` (the fee in copper a day), `wage_gp` (written
  beside it as `wage_cp // 100`, for an older build) and `share` (any of the six
  `ShareId`s) plus a free-text `note`. The pool reads `wage_cp`, unless
  `wage_cp // 100 != wage_gp` (an older build wrote only `wage_gp`), when it reads
  `wage_gp × 100`. `_terms` takes a whole-gp fee and one of the game's offered
  shares, or, in a game with wage offers (Dolmenwood, DPB p135), a required
  `offer` read by the NPC's kind (`retainer_pay.offer_terms`); `generate` reads it
  after the roll, `edit` from the offered character, and `add_built` stores the
  game's `default_terms`. Players see `terms_text` ("1gp a day · half share",
  "0.2gp a day · no share"); each row also carries the `offer` its terms match
  (by kind, else None), and `Retainers.svelte` shows one Offer select (the
  roll-up form and each offer's Terms form; "Custom" when none matches) where the
  game has offers, else the fee and the game's shares. Hiring copies the terms
  onto the `Retainer`.
- **Schema history.** An older table gains the pay columns at startup
  (`repository.add_campaign_columns`, already in today's shape). A table that
  holds the old `CHECK(share IN ('half','full','none'))` (made with pay, or
  given it by pay's ALTER) is rebuilt once by `repository.migrate_retainer_offers`,
  from `Database.__init__` on its own connection (foreign keys off,
  `BEGIN IMMEDIATE`, the check repeated under the lock, `foreign_key_check`
  before the commit). Never from `ensure_schema`, which runs per request.
- **Making one** (referee only, active campaign): `generate` rolls one up and
  saves it as the referee's character. Class (or a hireable monster), race and
  alignment may be `random` (a random race and class roll the pack's hiring
  tables, as a local hire does); the race method (when `demihumans == "both"`) is
  picked, never random, and its refusal names the game's terms
  (`_method_text`). Level is 1–14, and a race's cap clamps a random race but
  refuses a chosen one. Or the referee builds one in the wizard (a retainer
  draft, see Wizard flow), which lands through `add_built` (409 if the
  campaign's rules moved; the character must be the referee's, under the offer
  rules). `edit` changes the terms only (at a revision); the name and the rest
  are the sheet's. `withdraw` deletes an offered NPC's character (cascading the
  row) or clears a hired row. `generation_options` feeds the roll-up form.
- **The sheet:** offered characters are left off the index
  (`offered_character_ids`); the sheet payload carries `retainer_offer` (a "For
  hire" row linking back to the campaign) and drops the Hire form's options. A
  referee handover (`respond_nomination`) moves offered characters to the new
  referee (`hand_over`).
- **Hiring** (any member, into their own character assigned to the campaign):
  `hire` checks `hire_refusal` (the engine's, an offer counting as for hire; an
  offer of another game is refused like any other),
  then `retainers.check_out` appends the NPC with its abilities, HP, kit and
  spells; the row is marked hired (a `status='offered'` guard, so a second hire
  is a 409) and keeps `character_id`, and the referee's character is locked
  (`employment`, a cross-owner write), all in one transaction. Dismissal returns
  it (`return_offer`: record written back, row `offered`); so does its employer
  leaving the campaign (`CampaignService` withdraw / remove member / leave call
  `release_for`, which returns only that campaign's offers). The referee can't
  withdraw an offer out on hire. Rows hired before 2026-12-11 have
  `character_id` NULL and a snapshot; `legacy_return` re-creates the referee's
  character from the working copy on dismissal.
- **Players' own:** campaign setting `players_hire_own` (column on `campaigns`,
  *Campaign restrictions*) lets a campaign character hire its owner's for-hire
  characters; off, only those rolled for this campaign (`hire_campaign_id`).
  `offers_for` lists the offers on the sheet's Hire list.
- **Privacy:** players see name, descriptor, alignment and terms; only the
  referee gets `stats` (abilities, HP, AC, THAC0, saves, gear and spells, from
  `build_sheet`) and the sheet link. Live events (`kind="retainers"`) refresh
  members' pages.
- **Pages:** `/campaigns/{id}/retainers` (`Retainers.svelte`, linked from the
  roster with the offer count) with `POST …/retainers/generate`, `…/build`,
  `…/{oid}` (terms), `…/{oid}/withdraw` and `…/{oid}/hire` (which goes on to the
  character's sheet).

### Strongholds (planner)

Spec `2026-12-10-stronghold-planner-design`; OSE Advanced *Strongholds*,
pp123–127. A stronghold is a **record, not a storage location**: Stashed and the
party stash already hold what a character leaves behind.

- **Data.** `data/<game>/strongholds.yaml` loads into `GameData.strongholds`
  (`StrongholdRules`, `aose/models/stronghold.py`; None when the file is
  missing). It holds the p126 structure table (each with `material: stone|wood`
  and `per: each|100ft|section`), the p127 interior features (`can_be_secret`
  for doors and trapdoors) and the book constants (tower and wall rates, town
  discount by material, 500gp a day, one engineer per 100,000gp at 750gp a
  month, 30-day months). Only stone and wood exist; the moat and delving count
  as stone.
- **Who may build.** `ClassFeature.stronghold: StrongholdGrant` marks the
  feature that lets a class build (its `gained_at_level` is the level).
  `price_factor` < 1 needs a `price_condition`: acolytes, clerics, cultists and
  drow in favour with their deity build at half price. No engine code names a
  class. Below the level, `below_level_note` warns but does not gate (p123).
- **Storage.** `CharacterSpec.strongholds: list[Stronghold]`: name, site
  (wilderness or town), status (`plan`, `approved`, `building` or
  `complete`), `approval` and `construction` (see *Construction* below),
  interior approach
  (`none`, `simple` +25%, or `detailed` itemised), `in_favour`,
  `engineers_waived`, notes, and `lines`, a discriminated union (`PlanLine`) of
  `structure`, `run` (wall or moat by length; a wall by height), `delving`,
  `tower` (designed by diameter and height; `bastion` halves it), `interior`
  (with `secret` at ×5) and `other` (a referee-priced item).
- **Engine** (`aose/engine/strongholds.py`, pure). `line_cost` validates and
  prices one line; `estimate` adds a plan up exactly as the p123 example does,
  with `Fraction` maths: structures less the town discount (stone pays 40%,
  wood 20%; `other` lines get none), plus the interior, gives the *value*; the
  *price* is the value × the class's factor when `in_favour` and the grant is
  reached; days, months and engineers always follow the full value. A table
  tower keeps its list price; a designed tower is always priced by the formula
  (a designed 20′×30′ tower is 16,000gp, the listed small tower 15,000gp).
  Mutators raise `StrongholdError` (HTTP 400); a built stronghold's lines,
  site, interior and price settings are frozen. Changing the job (adding,
  editing or removing a line, or the site or interior) clears a waiver of the
  engineers: the referee waived them for the job as it was.
- **Sheet.** `aose/sheet/strongholds_view.py` builds `sheet.strongholds`
  (cards with line rows and the estimate, plus the catalog and grant info);
  retainer sheets get none. Company ☞ lists each stronghold; its row opens
  `StrongholdSheet.svelte` as a client-side view (like a retainer's, with
  `history.pushState`). "Plan a stronghold" opens `StrongholdNew.svelte`.
- **Routes** (`aose/web/stronghold_routes.py`): `stronghold/new`, and under
  `stronghold/{sid}/`: `settings` (applies only the fields named in a
  `fields` list, so an unticked box clears), `line/add`,
  `line/{lid}/update`, `line/{lid}/remove`, `record`, `remove`.
- **Strict Mode.** The owner still plans freely. Waiving engineers, recording a
  plan as built and removing a built stronghold are the referee's, from the
  campaign character page: `AwardsService.stronghold` (`record`, `remove`,
  `waive`) writes a receipt like the training actions. Receipts and the
  campaign projection carry name, site, status and settings, never the notes or
  site note.
- **Print.** One line per stronghold: name, status (with the days done while
  building), site and value.

#### Construction

Spec `2026-12-10-stronghold-construction-design`; p123. A plan becomes a
building month by month, or is bought outright.

- **Statuses.** `plan` → (`approved`, Strict Mode only) → `building` →
  `complete`. `Stronghold.approval` (`Approval`) freezes the referee's figures:
  value, price, price factor, days, engineers required (and the book's count,
  `engineers_book`, for a later waiver change), whether engineers are waived,
  delivery months, and `buy`: an approval is to build (Begin only) or to buy
  outright (Buy only). While approved or building the plan's lines and
  settings are frozen; withdrawing an approval returns it to `plan` and keeps
  any engineers hired ahead.
  `Stronghold.construction` (`ConstructionState`) records the terms the build
  began on, the price paid, delivery months done, days done, wages paid and
  whether it was bought.
- **Engine** (`strongholds.py`). `begin` hires any engineers short (project
  hires, `HiredSpecialist.project` = the stronghold), then pays the price from
  Stashed then Carried (`shop.spend_cp_across`); if payment fails the new hires
  are removed. `buy` pays the price and completes at once (`bought`).
  `advance_month` runs one month: a delivery month is free; a building month
  needs every required engineer hired, pays the project hires their month
  (`specialists.pay_hires`) and adds 30 days (capped at the total); on the last
  day it completes and dismisses the project hires. `advance_month(expect=…)`
  takes the `position` (delivery and days done, delivery months, engineers
  required) the page showed, so a double click, or a click on a page from
  before a re-time or waiver, is refused. `set_delivery` re-times delivery
  before building starts (an unchanged value is refused); `set_waiver`
  mid-build sets the engineers required from `engineers_book`, and waiving
  dismisses the project's engineers. `abandon` refunds nothing: it notes what was paid,
  dismisses the project hires and returns the stronghold to `plan`.
  `record_built` and `remove_stronghold` release project hires. `progress`
  feeds the view.
- **View.** Each card adds `approval`, `construction`, `progress` and `begin`
  (price, engineers short, monthly wages, the payment split between Stashed
  and Carried, `affordable`). `StrongholdSheet.svelte` has a *Construction*
  ribbon: Begin or Buy, the progress ledger with *Advance a month*, re-time,
  waiver and Abandon, and a cost ledger once complete. Company ☞ shows
  "Building · month x of y".
- **Routes** (under `stronghold/{sid}/`): `begin` (`hire_engineers`,
  `delivery_months`), `buy`, `advance` (`at`), `withdraw`, `delivery`,
  `waiver`, `abandon`.
- **Strict Mode.** The owner can't begin or buy until the referee approves
  (`AwardsService.stronghold` action `approve`, with the referee's name and
  the delivery months), and can't re-time, waive, abandon or withdraw. The
  referee also advances, re-times, withdraws and abandons from the campaign
  page; each writes a receipt (an advance's names the wages paid). The owner may advance an approved build. The
  projection carries `approval` and `construction`.

### Hired specialists

Spec `2026-12-10-hired-specialists-design`; OSE Advanced *Hired Help*,
pp120–121, CC1 p25 (gunsmiths), CC2 p27 (energy weapon technicians).
Specialists are not retainers: no Charisma limit, no loyalty, no XP, no sheet.

- **Data, not code.** `data/<game>/specialists.yaml` loads into
  `GameData.specialists` (`Specialist`, `aose/models/specialist.py`,
  `extra="forbid"`). Common fields (wage `{gp, per: month|mission|service,
  minimum}`, summary, text blocks, `source`, `rule`, `available_when`) plus
  optional typed mechanic blocks: `speciality` (animal, race or text),
  `output` (products per months, troops maintained, boosts, max factor),
  `capacity`, `construction` (gp of a project each covers: the engineer),
  `service_prices`, `crafting`, `crew`. A new book's type is a YAML entry;
  only a new *kind* of mechanic is a new block. **The boss declares its
  helpers** (`boosts.needs`), so a later book's boss can use core helpers.
- **Loader checks:** boost `needs` ids, `available_when` fields and values
  against `RuleSet` (`Literal` options or a flag), `rule` names a flag,
  sources exist, some type has `construction`, and every item
  `breakage.repair_by` names a specialist. Core types get `bx: true`.
- **In play** (`specialists.in_play`): a type with a `rule` is in play exactly
  when the rule is on (the gunsmith with black powder firearms, technicians with
  energy weapons), otherwise `content_available` decides; then every
  `available_when` choice must match (technicians only under Commonplace or
  Exceptional availability, never Artefacts). `content_available` itself is
  unchanged: materials rely on their source test alongside their rule.
  Campaign content admission checks each *new* hire against the campaign's
  ruleset (`content._facts["specialists"]`).
- **Storage.** `CharacterSpec.specialists: list[HiredSpecialist]` (player
  characters only): type, `count` (20 rowers are one row), name, negotiated
  `wage_gp` (None = the book's), speciality, `works_under` (a boss's instance
  id), `project` (a stronghold id, for construction), months and gp paid,
  notes.
- **Engine** (`aose/engine/specialists.py`, pure). `hire`, `update`,
  `dismiss` (a dismissed boss leaves its helpers hired under no one; a boss
  row's count can't fall below what its helpers need). A row of N bosses
  produces N times as much and coordinates N times the helpers; each boost
  needs its full complement per boss. `output` gives the products in their
  simplest form ("½ a laser gun", "10 weapons"). `monthly_bill` and
  `pay_month` cover monthly hires not tied to a project, paid in arrears from
  Stashed then Carried (`shop.spend_cp_across`: all-or-nothing, change back to
  the location that finished the payment); `pay_service` records a one-off.
- **Strongholds read the engineer from here:** `strongholds.engineer_terms`
  takes the wage and gp-per-engineer from the type with `construction`,
  falling back to the `strongholds.yaml` constants.
- **Sheet and UI.** `aose/sheet/specialists_view.py` builds
  `sheet.specialists` (rows with text, output, helpers and possible bosses;
  the bill; the picker's types; animal and race names for specialities);
  retainer sheets get none. Company ☞ lists hires under *Specialists*; the
  Company head has *Hire specialist* and *Pay company*. `SpecialistModals.svelte`
  holds the picker and one card per hire; the monthly payroll is the Monthly section
  of `CompanyPay.svelte` (see Retainers: Pay).
- **Routes** (`aose/web/specialist_routes.py`), under
  `/character/{id}/specialists/`: `hire`, `{iid}/update`, `{iid}/dismiss`,
  `pay-month` (all, or the ticked `instance_id`s with `subset`),
  `{iid}/pay-service`. While a stronghold is building, its project engineers
  can't be dismissed or cut below what it still needs
  (`strongholds.project_hires_may_fall_to`); a project hire never works under
  a boss. Under Strict Mode a count rise on a negotiated wage, or a spy paid
  under the minimum, is refused.
- **Strict Mode.** The owner hires, pays and dismisses at the book wage; a
  negotiated wage is the referee's (`AwardsService.specialist`, kind
  `specialist`, with a receipt). The projection carries hires without notes.
