# AOSE Character Builder — UI Style Guide: The Sheaf

**Read this before any sheet/UI work.** The whole app is one design language, *the
sheaf*: parchment sheets laid on a candle-lit desk, Uncial headings, red banderoles, gem
buttons and wax seals. The canonical visual reference is
[`docs/redesign/glowup/c5-scrolls.html`](redesign/glowup/c5-scrolls.html) — **frozen**:
change the app, not the reference. The design spec is
`docs/superpowers/specs/2026-12-02-sheaf-ux-glowup-design.md`.

---

## 1. Stylesheets (all under `aose/web/static/sheaf/`, linked by `spa.py` in this order)

| File | Holds |
|---|---|
| `components.css` | Drawers, modals, inventory panes, shop, spell/ability tables, wizard step bodies, campaign forms — the parts that keep their own markup. Uses the component token names (`--sheet`, `--stamp`, `--box`, `--display`…). |
| `tokens.css` | Fonts (`@font-face`) and every token; sets the component token names to the sheaf palette. Loads after `components.css` so it wins. |
| `chrome.css` | Desk, brass plaque (☰ on phones), page parchment, base type, form furniture, credits. |
| `parts.css` | Primitives: `.parch` + torn edge, `.ribbon` banderole, `.gem`/`.gbtn`/`.mini`, `.seal`, rails, ink scroll rail, overlay skin, companion mini sheets. |
| `sheet.css` | The live sheet (`Sheaf.svelte`, sheets I–IV), **every rule scoped under `.sheaf`** (a test enforces it), plus the ≤ 900px phone layout. |
| `pages.css` | Roster, wizard, Rules of the Table, login, not-found — scoped under `.leafpage`. |
| `ledger.css` | Campaign pages (`.leafpage.ledger`) re-skinned as ledger sheets. |

`aose/web/static/print.css` is separate: it is inlined into `sheet_print.html` (print,
PDF, shares, campaign view).

## 2. Tokens

Ink `--ink #1b1009`, `--ink-2`, `--mute`, `--rule`; paper `--paper #ecdcb2`, `--paper-hi`,
`--paper-lo`, `--stain`; rubric red `--rubric #a3160d`, `--rubric-dk`. Use tokens, never
raw hex, except inside gem/seal gradients.

## 3. Typography (SIL OFL, self-hosted, Latin subsets)

| Use | Face | Token |
|---|---|---|
| Headings, titles, names, banners | Uncial Antiqua | `--unc` |
| Prose and values | IM Fell English (+ italic) | `--body` |
| Small-caps keys; **every clickable label** (gem buttons, wizard/ledger buttons, nav, wizard step tabs, sheet divider tabs, footer prev/next) | IM Fell English SC | `--sc` |
| Tiny uppercase captions, table heads | Alegreya Sans SC | `--cap` |
| Numbers | Alegreya (lining figures) | `--num` |

IM Fell has only old-style figures and no `′ −`; `tokens.css` maps those code points
to Alegreya under the IM Fell and IM Fell SC names. Set numbers in `--num` (`class="num"`).

**No Uncial on anything you click** (owner review, 2026-12-02). Its letterforms mislead on
short words: "Hire" reads "Dire", "Settings" reads "Sectings". Action labels and nav are
IM Fell English SC: a plain serif in the same period voice as the body, and kept apart from
`--cap`, which marks non-interactive captions. Sheet divider tabs follow the rule too (tester
report, 2026-12-03: "Particulars" read "Darciculars" and overflowed its tab). A test
(`test_action_labels_are_set_in_fell_small_caps_not_uncial`) guards this.

## 4. Primitives (reuse; don't reinvent)

- **Parchment** `.parch`, torn edge via `tornPolygon(seedFrom(id))` as an inline
  `clip-path`; the drop shadow goes on a wrapper (`filter: drop-shadow`) so it follows
  the tear. Seed from a stable id so a sheet always tears the same way. The cup ring is
  per sheet too: append `ringStain(seedFrom(key))` to the same inline style (sets
  `--ring`/`--ring2`; '' when the sheet has none). It sits on a margin at low alpha; never
  bake a ring into `.parch` itself — it would sit on the same spot on every sheet.
- **Banderole** `Ribbon.svelte` (`.rib-row` + `.ribbon`, lean from `lean(text)`), tools
  beside it.
- **Gem actions** `.gbtn` (boxed) and `.mini` (bare): a Fell small-caps label after `<span class="gem">`.
  `.danger` turns the label rubric.
- **Wax seal** `.seal`: overlay close, Level up (live/grey), the wizard's locked step.
- **Ink fields** `.f > .k + .v`; boxed variants (score boxes, save circles, AC shield,
  HP trapezoid, initiative ring, coins).
- **Ink scroll rail** `ScrollArea.svelte` / `InkRail.svelte` for every fixed-size list:
  native scrollbar hidden, rail only when overflowing, sticky `li.grp` headings. On phones
  a list caps at six rows and "… n more ☞" opens it full-screen.
- **Sheets** `Sheaf.svelte`: fixed 1100 × 850 sheets scaled by `fitScale`, divider tabs
  (`role=tab`), the C5 shuffle, lower sheets `inert`, `#sheet-n` read on load.

## 5. Overlays & interaction model

One controller: `frontend/src/lib/overlay.svelte.js` (open state) +
`lib/events.js` (event-delegated triggers) + `components/Overlay.svelte` (the panel).
**One surface open at a time.** Dismiss = scrim click, `[data-close]` (the × in `.ov-head`),
or `Esc`.

Three surface types, all children of the same model:

| Type | Class | Trigger attr | When |
|---|---|---|---|
| **Drawer** (right slide) | `.overlay.drawer` | `data-drawer="id"` | big tabbed panels: equipment, spells management |
| **Modal** (centred) | `.overlay.modal` | `data-modal="id"` | detail (feature/spell), advancement, matrix, encumbrance, notes, rest |
| **Popover** (anchored) | `.overlay.popover` | `data-pop="id"` | small inline edits: HP, ability temp-mod, coins |

To add an overlay:
1. Add the trigger: `<button type="button" class="mini" data-modal="modal-foo"><span class="gem"></span>Foo</button>`.
2. Add the panel in `pages/sheet/SheetModals.svelte` (or the component that owns it):
   `<Overlay id="modal-foo" label="Foo">` (`kind="drawer"` / `"pop"` for the others)
   with an `.ov-head` (title + `<button class="x" data-close>×</button>`) and
   `.ov-body`. No wiring needed — triggers are event-delegated.
3. Real `<form method="post" action="/character/{id}/…">` inside; never leave an
   empty `action`. The app submits it by fetch; after success a modal/popover
   closes and a drawer stays open (tab and scroll kept). A modal marked `data-keep-open`
   (the companion mini sheets) also stays open. Add `data-reset` when the
   form's inputs have static defaults that should clear after submitting.
   An overlay opened from *inside* a `data-keep-open` card (an item on the mule)
   returns to that card when it closes — still one surface at a time. Pass
   `closeOverlay({ back: false })` when leaving for somewhere else entirely.

**Templated detail modal:** `modal-feature` renders from the opening trigger's
`data-title` / `data-text` (or structured data attached with
`{@attach payload({...})}`), exposed as `overlay.payload`.

**Per-spell and per-item modals** are rendered one per row and carry their own
cast/restore/clear or equip/stash/drop forms. The "Manage" drawers keep the bulk
operations (memorise/forget/learn, shop, grants). To add a per-item modal: render it
from `pages/sheet/InventoryModals.svelte` (see `ItemModal.svelte`); spell rows are
handled automatically by `SpellRow.svelte` / `SpellModal.svelte`.

**Roll → Confirm at level-up.** Sub-name-level advancement is a deliberate two-step:
a `POST …/level-up/{class_id}/roll` stores the HP in `CharacterSpec.pending_level_up`,
then `POST …/confirm` commits it and bumps the level. Under Strict Mode the pending roll
locks after one press; Strict off allows re-roll before confirm. At/beyond name level the
roll step is skipped entirely — only `/confirm` is shown. Mirrors the wizard's L1 HP step.
Per-class `modal-levelup-{class_id}` modals are rendered by `SheetModals.svelte` from
`sheet.level_up_modals`; `LevelUpModal` is built in `aose/sheet/view.py`. The roll
route redirects to `#modal-levelup-{class_id}`, which reopens the modal after the roll.

---

## 6. ⚠️ Invariants & gotchas (learned the hard way)

1. **Closed overlays must not capture clicks or focus** — `pointer-events:none` until
   `.on`, and `Overlay.svelte` sets `inert` while closed, so Tab and screen readers
   skip it (a faded-out panel was still in the Tab order, and Enter on the wizard's
   invisible "Discard draft" deleted the draft). An open modal or drawer is
   `aria-modal` and keeps Tab inside itself (`lib/events.js`); popovers stay
   non-modal. Any new always-present overlay needs the same discipline
   (`tests/test_browser_keyboard_overlays.py`).
   The 3D dice tray (`#dice-tray`, z-index 70, appended to `<body>`) is always
   `pointer-events:none` — dice are shown, never clicked. The sheet's dice dock
   (`components/DiceDock.svelte`, `.dicedock` in `parts.css`, z-index 40) is fixed
   beside the sheaf, never in it; on phones it is just the die, at the right end of the
   divider-tab bar (the tabs make room for it), so it never covers a figure on the leaf.
   **A figure that rolls** (a score, save circle, Hit/Dmg cell, skill chance) is a
   `button.roll`/`button.rollfig` calling `rollClick` (`lib/rolls.svelte.js`); its
   breakdown moves to the label beside it. Inside a clickable row the roll handler
   prevents the row's own `data-modal`.
2. **Overlays live outside transformed or filtered ancestors.** The sheaf stage is
   transformed and leaves carry filters; a `position:fixed` overlay inside them is
   anchored to the leaf, not the viewport. Render overlays beside `<Sheaf>`, never in a sheet.
   A scroll container is a captor too: iOS WebKit (every iPhone browser) lays a fixed box
   inside a scrolled overflow box against its content, so the phone `ScrollArea` slip
   strips the folio's overflow while open. `tests/test_browser_phone_layers.py` checks
   this rule in real Chromium and WebKit at phone size. Desktop WebKit does **not** show
   the iOS symptom, so a full-screen layer is tested by its ancestors, not by a screenshot.
3. **No `feTurbulence`, no `mix-blend-mode`, no remote assets** — texture is gradients
   and self-hosted images; tests reject `http` and `mix-blend-mode` in sheaf CSS.
4. **Static files are served `no-cache`** (`NoCacheStaticFiles` in `app.py`). Keep it.
   `print.css` is read once at import: restart the server after editing it.
5. **Scope new sheet rules under `.sheaf`** and page rules under `.leafpage`; the
   component sheet still owns generic names (`.btn`, `.bar`, `.group`, `.tag`, `.pip`,
   `.coin`, `.tab`), so new sheet parts use distinct names (`.folio`, `.ltab`, `.fcol`,
   `.acshield`, `.metab`, `.encbar`).
6. **Nothing reloads, so nothing resets by itself.** Local picks re-derive from
   `app.dataVersion` (a writable `$derived`) or the form opts into `data-reset`; never
   `form.reset()` a form with data-driven values. A POST re-render keeps `pageKey`, so the
   sheet on top stays on top.
7. **SSR is real in tests** (`AOSE_SSR=1`): client-only state (fit scale, shuffle,
   phone caps) must not change server markup that route tests read.
8. **The read-only render has no form and no link** (`href=` never appears). Keep it.
9. **Print degrades to ink:** one sheet per landscape Letter page, no desk or tear,
   banners outlined, lists in full.
10. **Type floor at the scale clamp.** The sheet scales down to 0.8 (`fitScale`), so an
    authored size renders at 0.8 × itself on a 1280 × 720 laptop. Captions are authored
    at 12.5 px or more (10 px rendered), values a player reads in play larger still;
    `tests/test_browser_sheet_legibility.py` measures every sheet at the clamp. On
    phones The Record pins AC, HP and initiative (`.glance`) above the leaf as it
    scrolls; the section order (identity, abilities, saves, combat) is the owner's and
    stays.
11. **Phone rows of actions must not depend on flex wrapping.** iOS WebKit has kept a
    wrapping row of `nowrap` gem labels on one line, pushing it under the leaf's ink
    rail and off screen; Chromium wrapped the same row, so browser tests missed it.
    On phones a ribbon with two or more tools tiles them on a two-column grid
    (`minmax(0,1fr)` tracks) and lets each label wrap; give any new phone row of
    actions the same fixed tracks or `white-space:normal` labels. `chrome.css` sets
    `-webkit-text-size-adjust:100%` so Safari never enlarges text past the layout.

---

## 7. The shared acquisition picker (`components/ShopPicker.svelte`)

Every "get a thing" surface mounts the one `ShopPicker`: the sheet's Shop drawer, the
wizard equipment step and the award page's `drawer-award-picker`. It is pure
presentation: it renders the server's `catalog` (an `AcquisitionCatalog` from
`aose/engine/acquire.py`) and calls `onpick(line, mode)` with an `AcquisitionLine`;
the host posts the line (`lib/acquire.js` `postLine`) or keeps it (the award lot).
**Never gate tabs or buttons on page data** — the catalog's context preset decides:

| Host | Preset | What it shows | Modes (`catalog.modes`) | Footer |
|---|---|---|---|---|
| Sheet drawer (Market and Workshop) | `sheet_context` | Two intents: **Market** (the Shop, buy) and **Found or given** (Item · Enchanted item · Spell book or scroll · Gems, jewellery & coins · Something else, all add) | buy + add | `ShopFoot` with Done |
| Wizard equipment step | `wizard_context` | The Market alone (no magic), beside "Your gear" | buy | `ShopFoot` with Next |
| Award page | `award_context` | Tabs (Items · Enchanted · Spell books & scrolls · Treasure; no companions), every category folded | add | the award lot |

**One button per row.** Intents (`data-intent`, `aria-pressed`, `role="group"`) split
buying from recording, so a row never carries both Buy and Add. The sheet opens on
the Market; a trigger's `data-shop` (Scribe's `data-shop="scribe"`) opens Found or
given at that choice (`start` prop). Panes and Found choices always render and hide
with `hidden` (SSR and tests see them; `.equip-ui [hidden]` keeps them hidden). Under a
**strict shop** (`catalog.free_adds` false) the Found choices stay visible but
disabled with a banner, except Something else (a note).

**Finding things.** A search box (`#shop-search`, label "Search items"), a category
index (nav on desktop, a "Jump to…" select on phones) with everyday categories, then
rarely bought ones after a bar. Category order, names and which are rarely bought
come from the game's `shop_categories` (`catalog.folded`); rarely bought ones start
folded and a search opens any category. Rows the owner can't use sink to the foot of
their category with a "Not usable" tag, and say why, in words, when the row name is
pressed (phones have no hover). The weight column follows `catalog.weight`.

**The footer** (`components/ShopFoot.svelte`, every host that spends coins): the purse
(every coin on the person on wide screens, gp on phones; "Belt pouch" when that is
where the coins are), spent this visit, the load line (`lib/shop.js` `loadText`), a
Receipt toggle that opens the visit's lines above the bar (one surface; Esc closes it
first) each with a full-price Return, the exit (Done or Next), and a `role="status"`
line naming the last purchase. Phones stack it in two rows; touch targets are 40 px.
Labels in the drawer are sentence case (the global `button` uppercase is overridden).

Props: `gold` (the purse in gp; Buy greys out above it, and only the cost greys, not
the name; omit for add-only hosts), `onpick`, `addLabel` (names every free-add button),
`notUsable` (a host list of ids its owner can't use, overriding the rows'
`class_allowed`) with `notUsableTitle` (the reason; the award page names "this
character's class"), `start`, and the `treasureExtra` snippet (the sheet's coin form
at the top of Treasure). New tabs or choices belong in the catalog builder and the
presets, not in the component.

The award page holds picks in `components/AcquisitionLot.svelte`, one per recipient: an
ordered, recipient-agnostic list of lines (count box clamped 1–1000 and written back,
identified tick + appearance) posted as JSON in `lines_{assignment_id}`. Owned-item
management (equip, move, sell) stays in the inventory panes, not the picker.

---

## 8. Self-hosting / replacing a font (the trap)

A corrupt subset renders a few glyphs and silently falls back for the rest. Before
committing a face, verify coverage with `fontTools` (in the venv), including the
dingbats the sheaf uses — `☞ ❦ ✓ † ′ × ·`:

```python
from fontTools.ttLib import TTFont
cmap = TTFont("aose/web/static/fonts/uncial-antiqua-400.woff2").getBestCmap()
print(sum(1 for c in cmap if 32 <= c < 127))   # ~95 for full Latin ASCII
print([hex(c) for c in map(ord, "☞❦✓†′×·") if c not in cmap])  # missing dingbats
```

Use one weight-range `@font-face` for a variable font. Draw a missing dingbat as inline
SVG rather than relying on fallback. Credit every asset in `aose/web/static/CREDITS.md`
and the page footer.

---

## 9. Checklist for new UI

- [ ] Matches C5: parchment, Uncial heading, banderole sections, gem actions, ink fields.
- [ ] Tokens only; numbers in `--num`.
- [ ] Sheet rules under `.sheaf`, page rules under `.leafpage`; no clashing generic names.
- [ ] Lists of play-dependent length sit in a `ScrollArea`; phones cap and open them.
- [ ] New overlay: `data-*` trigger, `.ov-head` with `data-close`, `.ov-body`, real form
      `action`; rendered outside the sheaf stage.
- [ ] Caster/optional content gated on the view model.
- [ ] Acquisition UI comes from `ShopPicker` + the catalog presets; no per-page gates.
- [ ] Phone (≤ 900px) checked; print checked; no console errors.
