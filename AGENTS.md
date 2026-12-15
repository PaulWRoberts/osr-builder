# AOSE Character Builder — agent notes

A character builder for Advanced Old-School Essentials: Python + FastAPI with
Pydantic v2 models and YAML game data, and a Svelte 5 front end (no page
reloads). Local single-user by default; hosted multi-user (Google sign-in,
per-user workspaces, campaigns) with `AOSE_AUTH=1`. Every route still mutates by
URL: pages return a JSON payload to the Svelte app (or an HTML shell embedding
it), and POSTs answer 303.

This file is the quick orientation. Keep it short: the deep reference lives in
the docs listed under [Reference](#reference).

## Rules

**Before you start**
- **Sheet or UI work:** read [`docs/STYLE-GUIDE.md`](docs/STYLE-GUIDE.md) first.
  It holds the sheaf design system and hard-won invariants (closed-overlay
  `pointer-events`, overlays outside the transformed stage, font coverage,
  `no-cache` static).
- **Subsystem work:** read its section in
  [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for where it lives and the
  invariants it must keep.
- **Game mechanics:** check the rule against the rulebook before encoding it.
  You need the PDF, or excerpts from it in Markdown. If you have neither, ask
  the user for them rather than working from memory.

**While you work**
- **Data, not code:** class and race bonuses are `GrantedModifier` data. No
  engine module names a class or race id. No `aose/engine/` or `aose/sheet/`
  module names a game id either (`tests/test_no_game_ids_in_engine.py` guards it).
- **Routes reach game data only through `game_data(request, subject)`** (see
  "Games" in `docs/ARCHITECTURE.md`); there is no global game data. The one
  exception is the character index, which reads the registry per card
  (`games.for_ruleset`) because a mixed list would raise `MixedGamesError`; the
  payload and `render()` read the recorded game back with `request_game_id`.
- **Keep the engine pure and acyclic:** `aose/engine/` modules are side-effect
  free derivations. The import order is roughly
  `models → loader → magic → features → {armor_class, saves, attacks}`.
- **Migrations:** local JSON character shapes need no migration shims (change
  the shape, then update `examples/` and the tests). The hosted SQLite database
  holds tester data, so a schema change needs an idempotent startup migration
  (see `_migrate_characters` in `aose/characters/database.py`).
- **Test the real app:** for hosted-only pages, run the dev sign-in server
  (below) rather than testing a copy of the page.

**Tests for front-end changes**
- Add 1–3 Playwright tests when a change adds or alters a user flow or touches
  XP, levelling or awards. Skip tests for styling or copy changes.
- Check the results the rules produce (totals, level, HP), not just that
  elements are on screen.
- Use role or label locators, falling back to `data-testid`. No fixed waits, no
  snapshots.
- Put pure rules maths in unit tests instead (Python under `tests/`, or
  `frontend/tests/` for front-end helpers).
- Run the full suite before the PR and fix failures. Never skip or delete a test
  to get it passing.
- WebKit can't run in the cloud, so run the mobile tests in Chromium and say so
  in the PR.

**Keeping the docs current** (in the same PR as the change)
- **`AGENTS.md`:** update it whenever a command, path, folder, rule or
  convention it names changes, so it never points at something that's gone. No
  per-feature notes here.
- **`docs/ARCHITECTURE.md`:** update the subsystem's section in place whenever
  its design, data shape or invariants change. Don't append dated entries; add a
  section only for a genuinely new subsystem.
- **`docs/CHANGELOG.md`:** add one row at the top (date, feature, branch,
  spec/plan slug) for each merged PR that changes what players, referees or
  whoever deploys the app see or rely on: features, rules and content,
  user-visible fixes, and data-shape, hosting or deployment changes. Skip
  refactors, test-only and docs-only changes, and follow-up tweaks to a feature
  that already has a row. Full prose goes in the spec or plan.

## Setup and running

Commands are given for Windows (PowerShell) and Linux/macOS. The venv isn't
activated automatically, so always call its Python; bare `uvicorn` or `pytest`
won't work.

| Step | Windows | Linux / macOS |
|---|---|---|
| Create the venv | `python -m venv .venv` | `python3 -m venv .venv` |
| Install (app + test deps) | `.venv\Scripts\python.exe -m pip install -e ".[web,dev]"` | `.venv/bin/python -m pip install -e ".[web,dev]"` |
| Install front-end deps | `npm --prefix frontend install` | same |
| Build the front end | `npm --prefix frontend run build` | same |
| Run the app (port 8000) | `.venv\Scripts\python.exe -m uvicorn aose.web.app:app --reload` | `.venv/bin/python -m uvicorn aose.web.app:app --reload` |
| Run with dev sign-in (port 8139) | `.venv\Scripts\python.exe -m aose.devserver --reset` | `.venv/bin/python -m aose.devserver --reset` |

- Rebuild the front end after editing `frontend/src/`, or keep
  `npm --prefix frontend run watch` running. The built bundle
  (`aose/web/static/app/`) is gitignored; without it pages show a "not built"
  notice.
- **Dev sign-in** is needed for hosted-only pages (campaigns, sharing,
  usernames). It uses a throwaway `.devstate/` and seeds "Dev Campaign" with
  `Referee` (GM), `Player` (a member with a character) and `Player2` (pending).
  Sign in at `/dev/login?as=Referee`; any 3–24 character name works. To be two
  users at once, use `http://referee.localhost:8139/` and
  `http://player.localhost:8139/`, since cookies are per host. `--reset`
  re-seeds. The dev server sets `AOSE_SITES`: `localhost` and `*.localhost`
  serve OSE, `dolmenwood.localhost:8139` (and `referee.dolmenwood.localhost`)
  serves Dolmenwood. Dev users get every pack.
- **`AOSE_GAMES`** (comma-separated game ids; the first is the default) limits
  which games new characters, presets and campaigns can use. Unset, every pack
  under `data/` is available. The hosted site sets it to `ose,dolmenwood` in
  `docker-compose.yml`; tests ignore it (conftest removes it).
- **`AOSE_SITES`** (`host=game,...`, `*.` for subdomains) gives each host one
  game; unknown hosts answer 404. `host=game:public` makes a public site
  (everyone gets the public view; the other sites become full-only). Hosted mode needs it or `AOSE_GAMES`. Set it
  in `docker-compose.yml`, never `.env`. **`AOSE_ADMIN_EMAILS`** (in `.env`)
  always get in with every pack. Other hosted access is a grant per email
  (`python -m aose.admin access grant`); `whitelist.txt` is imported once.
  Tests remove both variables. **`AOSE_PUBLIC_TIER=1`** lets public-tier
  grants (`access grant --public`) in, to the safe view of the public packs;
  **`AOSE_PUBLIC_OPEN=1`** (with it) lets any Google account in to that view.
  Hosted request limits are on unless **`AOSE_RATE_LIMIT=0`** (tests set it);
  `AOSE_MAX_CHARACTERS` and `AOSE_MAX_CAMPAIGNS` cap each account.
- **Safe-code export:** `python tools/export_public.py OUT_DIR` writes the code
  plus the public packs' safe view, leak-checked, for a public repository.
  It never pushes. `tools/public/` holds files only the public repository
  has, or has its own version of (its CI, `README.md`, `LICENSE` and
  `tests/private_only.txt`); the export copies them to its root.
  `sync-public.yml` runs the export daily and opens a pull request on
  osr-builder when it changed. The export ships the tests, minus the golden
  sheets and any test file that quotes the books; the public CI runs them on
  the safe view, skipping the tests `tools/public/tests/private_only.txt` names
  (`tests/conftest.py` reads it). A new test that needs a private pack (any
  Dolmenwood test) or book text fails the sync pull request's CI until it is
  listed there.
- **Public site licence:** the public view follows the OSE Third-Party License
  v1.8: Necrotic Gnome books only, names and numbers but no book text, and the
  title and notices in `data/ose/public.yaml` (`product`). See "The public
  view and the public tier" in `docs/ARCHITECTURE.md`.
- `.claude/launch.json` has `preview_start` configs for both (`aose-app` on
  port 8138, `aose-app-auth` on 8139). They use the Windows venv path.

## Tests

| What | Windows | Linux / macOS |
|---|---|---|
| Full suite | `.venv\Scripts\python.exe -m pytest tests/ -q -n auto` | `.venv/bin/python -m pytest tests/ -q -n auto` |
| One file or test | `.venv\Scripts\python.exe -m pytest tests/test_leveling.py -q` | `.venv/bin/python -m pytest tests/test_leveling.py -q` |
| Browser tests only | `.venv\Scripts\python.exe -m pytest tests/test_browser_*.py -q` | `.venv/bin/python -m pytest tests/test_browser_*.py -q` |
| Lint (ruff) | `.venv\Scripts\python.exe -m ruff check aose tests tools` | `.venv/bin/python -m ruff check aose tests tools` |
| Install the browsers (once) | `.venv\Scripts\python.exe -m playwright install chromium webkit` | `.venv/bin/python -m playwright install chromium webkit` |

- **CI:** `.github/workflows/ci.yml` runs the lint, the front-end build, the
  full suite (Chromium only) and a Docker image build on every pull request and
  push to `main`; a push that merges a pull request whose run passed skips the
  suite. Ruff checks only the rules in `pyproject.toml`
  (`[tool.ruff.lint]`); widen them deliberately.
- `-n auto` (pytest-xdist) spreads the suite over every core; drop it for a
  single test.
- Tests never touch your real data: `tests/conftest.py` points `AOSE_STATE_DIR`
  at a temp folder per process.
- Tests need Node and npm. `tests/conftest.py` sets `AOSE_SSR=1`, so page HTML
  is the real Svelte markup, and rebuilds the bundle when `frontend/src/` is
  newer.
- Golden sheet snapshots (`tests/golden/`, OSE and Dolmenwood) gate every change
  to sheet output; regenerate deliberately with `AOSE_UPDATE_GOLDEN=1` and review
  the diff. Blocks shared by every sheet sit once under `__catalogues__`.
- **Front-end unit tests** live in `frontend/tests/*.test.js` (`node:test`). The
  full suite runs them through `tests/test_frontend_unit.py`.
- **Browser tests** (`tests/test_browser_*.py`) drive the live app through
  Playwright and skip until the browsers are installed. Use the `browser`
  fixture from `tests/conftest.py` (one Chromium per worker, reduced motion so
  the 3D dice stay off) rather than launching your own.
- **Speed:** `pyproject.toml` sets `--dist worksteal` so idle workers take
  tests from busy ones, and `tests/conftest.py` caches game-data loads and
  FastAPI's per-route setup across the many apps tests build. Keep new fixtures
  cheap: build an app per test only when the test needs its own state.
- **Cloud sessions:** install only Chromium. WebKit can't run there, so the
  WebKit (iPhone) cases skip. If the browser download is blocked but a
  Chromium is preinstalled, install the Python `playwright` version that matches
  it (for example `pip install playwright==1.63.0`) instead of downloading.
- On Windows a trailing `PermissionError` on `pytest-current` is a known pytest
  9 temp-folder quirk; ignore it.

## Where things live

| Path | What it holds |
|---|---|
| `aose/models/` | Pydantic v2 models: `CharacterSpec` (`character.py`), `RuleSet`, `GameProfile` (`game.py`), races, classes, skills (`skill.py`), the `Item` union, spells, storage, acquisition, starting kits (`kit.py`), strongholds, specialists, the monster catalogue (`bestiary.py`), turning tables (`turning.py`), rollable tables and treasure types (`tables.py`) |
| `aose/data/` | `loader.py`: `GameData.load(data_dir)`, the single side-effecting loader (`items` is a flat dict keyed by id); `games.py`: the `Games` registry, `AOSE_GAMES`, rule pins and the public registry; `public.py`: the sanitizer that writes a pack's public view (closed text replaced, private sources removed), driven by each pack's `public.yaml` |
| `aose/engine/` | Pure, cycle-free rules derivations, one module per topic (see below) |
| `aose/sheet/` | `view.py` `build_sheet(spec, data)` assembles every derivation for the live sheet; `companions_view.py`, `strongholds_view.py`, `specialists_view.py`, `faith.py`, `research_view.py`, `rolls.py` (`sheet_roll`: the roll a sheet figure stands for) |
| `aose/characters/` | Persistence: `storage.py` (local JSON or hosted), `database.py` (SQLite unit of work), `drafts.py`, `settings.py`, `shares.py`, `hiring.py` (retainers checked out and in), `access.py` (hosted access grants: who may sign in and which packs) |
| `aose/campaigns/` | Hosted campaigns: membership, GM policy, content admission, private projections, HP and XP awards, treasure packages, party stash, retainers for hire, the dice log (`rolls.py`), encounters, play sessions and adventures (`sessions.py`), the dungeon turn clock (`turn_clock.py`), rollable tables (`tables.py`) |
| `aose/web/` | FastAPI app and routes (`routes.py`, `wizard.py`, `wizard_kit.py` (the equipment step's kit-or-buy choice and kit), `settings_routes.py`, `campaign_routes.py`, `encounter_routes.py`, `share_routes.py`, `stronghold_routes.py`, `specialist_routes.py`, `research_routes.py`, `roll_routes.py` (on-sheet dice), `portrait_routes.py` (serving portraits, a character's pick), `turn_clock_routes.py` (the referee's dungeon turn clock), `table_routes.py` (rollable tables), `session_routes.py` (the referee's session hub, Back in town, End fight), `effect_routes.py` (active effects and time passing)), `game_context.py` (the one way to game data), `sites.py` (`AOSE_SITES` host→game map and each request's narrowed registry), `spa.py` (payload/shell), `ssr.py` (test-time Node SSR); Jinja only for print/share sheets and login |
| `aose/web/auth/` | Sign-in config, middleware (access and site checks per request), token verifier, usernames, dev login |
| `aose/devserver.py` | The dev sign-in server |
| `aose/admin.py` | Hosted admin CLI: `python -m aose.admin access list\|grant\|revoke\|confirm` and `health --deep` |
| `frontend/` | Svelte 5 + Vite: `src/pages/` (one component per page, `registry.js`), `src/components/`, `src/lib/`; builds to `aose/web/static/app/` |
| `data/<game>/` | One folder per game (`data/ose/`, `data/dolmenwood/`), each with a `game.yaml` profile and its YAML game data: `races/`, `classes/`, `monsters/` (hireable stat blocks), `bestiary/` (the referee's monster catalogue), `tables/` (rollable tables, treasure types, wandering chances), `equipment/`, `spells/`, `cults/`, `choice_tables/` (shared option tables), plus spell lists, optional rules and presets, bonded-companion grants from spells and rituals (`companions.yaml`), enchantments, materials, sources, languages, secondary skills, starting kits (`quick_equipment.yaml`), hiring tables (`retainers.yaml`), random names (`names.yaml`), conditions (`conditions.yaml`), strongholds, specialists, and the portrait library (`portraits/`: `portraits.yaml` and WebP files, built by `tools/portraits.py`) |
| `examples/` | Example characters, seeded for new users |
| `tests/` | pytest suite, including `test_browser_*.py` (Playwright); `twin.py` is the second-game harness, and `fixtures/packs/` holds a small on-disk test pack (never under `data/`) |
| `import/`, `tools/` | `tools/export_public.py` (the safe-code export) and `tools/public/` (files only the public repository has); rulebook import pipeline, per game (`--game`; units prefixed for non-OSE games); `import/markdown/` and `import/pdfs/` are gitignored local scratch; see the `import-content` skill in `.claude/skills/`. `tools/portraits.py --game <id>` builds `data/<game>/portraits/` from the gitignored `import/portraits/<game>/*.png` |
| `deploy/` | Caddy configs, deploy and backup scripts; see `docs/DEPLOYMENT.md` |
| `.github/workflows/` | `ci.yml` (lint, build, tests, Docker build), `deploy.yml` (deploys `main` through AWS SSM after CI passes), `disk-check.yml` (daily free-disk check on the instance through SSM) and `sync-public.yml` (daily export to a pull request on osr-builder) |

**Engine modules** (`aose/engine/`), grouped by topic:
- **Combat and stats:** `ability_mods`, `armor_class`, `attack_bonus`,
  `attacks`, `checks` (on-sheet rolls), `saves`, `hp`, `initiative`, `proficiency`, `dice`,
  `monster_stats`, `encounters`, `morale` (morale and loyalty checks),
  `turn_clock` (the referee's dungeon turns), `tables` (rollable tables, treasure types), `alignment`, `turning` (turning the undead)
- **Features and modifiers:** `features`, `feature_choices`, `magic`,
  `enchant`, `states`, `effects` (spell dice, active effects, conditions), `innate`, `cults`
- **Levelling and XP:** `leveling`, `level_choices`, `grant_rolls`, `high_level`, `training`,
  `xp_awards`, `energy_drain`, `death`
- **Items and inventory:** `items`, `item_match`, `equip`, `loadouts`, `ammo`,
  `materials`, `identify`, `inventory_actions`, `storage`, `encumbrance`,
  `slots`, `possessions`, `quick_equipment`, `detail`
- **Money and acquisition:** `currency`, `valuables`, `shop`, `acquire`,
  `party_stash`
- **Spells:** `spells`, `spell_sources`, `research`, `custom_spells`
- **Identity:** `age`, `languages`, `names`, `portraits`, `secondary_skills`, `skills`
- **Companions and property:** `companions`, `bonds` (bonded companions: beast master, hunter, steeds, familiars), `retainers`, `retainer_pay`, `specialists`,
  `strongholds`
- **Content and rules:** `sources`, `presets`

**Creating a character:** the wizard runs
`preset → [rules] → abilities → [method] → [race] → class → adjust → class_setup → identity → equipment → review`,
with bracketed steps shown only when the character's ruleset needs them. The
step logic, the character data model and how presets reach a character are in
`docs/ARCHITECTURE.md` under "Character spec, wizard & settings".

## Reference

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): the living design of every
  subsystem, including the character data model.
- [`docs/STYLE-GUIDE.md`](docs/STYLE-GUIDE.md): the sheaf design system for the
  sheet and UI.
- [`docs/CHANGELOG.md`](docs/CHANGELOG.md): the dated ledger of landed features.
- [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md): hosting, the state folder
  (`AOSE_STATE_DIR`) and backups.
- `docs/superpowers/specs/` and `docs/superpowers/plans/`: full per-feature
  designs.
