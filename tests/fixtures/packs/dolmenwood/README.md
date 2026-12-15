A test fixture, not Dolmenwood content: the smallest pack the real loader accepts, filed under the id `dolmenwood` (the only other `GameId`) with distinct `fx_` ids, so a leak between packs shows up as a missing or foreign id. Loaded only by `tests/twin.py` `fixture_games()`; never put it under `data/`.

Kit files: `quick_equipment.yaml` (pack steps, a choose-or-roll table, the `{step: class}`/`{step: race}` placeholders), `classes/fx_warden.yaml` `kit:` (roll with spans and `rolls: 2`, a plain choose) and `races/fx_kin.yaml` `kit:` (items plus an optional-entry trinket note) prove the kit schema holds Dolmenwood's shape with no engine change.

Skills fixtures (invented numbers): the general skills `fx_listen`, `fx_search` and `fx_survival` in `game.yaml` (shown as targets); `fx_prowler`, a class with a 3-level skill table and expertise gated on `variable_weapon_damage` (a stand-in for Phase 2's `skill_expertise`; `fx_standard` turns it on); and `fx_kin`'s `fx_keen_ears`, a `set_max` on `fx_listen`, a conditional bonus to `fx_search` and a conditional `set_max` on `fx_survival` (Dolmenwood's "Survival 5 when foraging" shape).

Spell-book fixtures: `spell_books: {capacity: 3, known_capped: false}` in `game.yaml`; the list `fx_arcane` (`spell_lists.yaml`) with `fx_spark`, `fx_ward`, `fx_glimmer`, `fx_hush` (level 1) and `fx_bolt` (level 2) in `spells/fx_spells.yaml`; and `fx_scribe`, an arcane class with two premade starting books ("Fx Primer", "Fx Folio"), the magician's shape.

Shared choice tables: `choice_tables/fx_charms.yaml` (five charms, `option_uses: {per_day: 2}`; `fx_wisp` keeps its own `{per_day: 1}`) is drawn by two groups with `options_from`: `races/fx_fey.yaml`'s `fx_fey_charm` (pick 1) and `classes/fx_charmer.yaml`'s `fx_charms` (`pick_by_level {1: 1, 2: 2, 3: 3}`), both rolling d6 beside the hand pick (the OSE tiefling convention), so a charm the kindred took is off the class's table. The table's `option_uses` also carries `period_by_level` (once per Level, once per week from Level 3); `fx_ember` is `repeatable` (two picks, two uses), and `fx_chime`'s tier `fx_chime_peal` (Level 2) is usable once ever.

Option tiers and kindred capacities: `choice_tables/fx_crafts.yaml`'s `fx_weaving` has tiers `fx_weaving_thread` (Level 1) and `fx_weaving_rope` (Level 3, once a day); `races/fx_moss.yaml` draws it with `fx_craft` (pick 1) and has `fx_marks` (cosmetic, `pick_by_level {1: 1, 2: 2, 3: 3}`), a kindred group earning a pick a Level.

Grant rolls: `classes/fx_charmer.yaml`'s `fx_favour` (2d6 at each Level from 2, +1 from Level 3) gives nothing on 2 or less, one more `fx_charms` pick on 3-7 and one `fx_greater` pick (pick 0, d6, inline options `fx_bloom`, `fx_gale`) above.

Monsters: `monsters/fx_villager.yaml`, a stat block with printed `saves` and `attack_bonus` (the pack has no monster tables, so the loader requires both), `earns_xp: false` and `starting_equipment: false` (Dolmenwood townsfolk's shape); not hireable, so no page lists it.

Hiring tables: `retainers.yaml` (invented), a 1-in-2 dominant kindred (`fx_kin`, the default race), a d2 kindred table (`fx_kin`, `fx_fey`) and a d4 class row for each, the shape of DPB p134's Adventurer Kindred and Class by Kindred tables.
