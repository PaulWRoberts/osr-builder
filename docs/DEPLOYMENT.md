# Deployment

How to run the AOSE Character Builder as a hosted, multi-tenant Docker
container on an AWS EC2 Ubuntu instance, alongside an existing Foundry VTT
install, unindexed and invite-only. Follow the sections in order — the app
will not work correctly until GCIP is set up (step 3), and it should not go
live behind a public DNS name until it does.

See also: [`docs/ARCHITECTURE.md`](ARCHITECTURE.md#deployment) for how the
pieces fit together, and
[`docs/superpowers/specs/2026-08-03-containerised-deployment-design.md`](superpowers/specs/2026-08-03-containerised-deployment-design.md)
for the full design rationale.

## 1. What this deploys

A single Docker container running the app with `AOSE_AUTH=1` (Google sign-in
via GCIP, per-user workspaces), bound to `127.0.0.1:8000` on the host. The
existing host Caddy — the one already fronting Foundry VTT — gets one
additional site block and reverse-proxies the new hostname to that port.
Nothing about the Foundry install changes. All mutable state (characters,
drafts, settings, per-user workspaces, the access grants) lives on one
bind-mounted directory, `deploy/data/`.

Keep the app a **single process** (the image's `uvicorn` runs no `--workers`).
Campaign pages hold a long-lived event stream (`GET /campaigns/events`,
Server-Sent Events) fed by an in-memory hub; a second worker would not hear
the first one's events. Caddy's `reverse_proxy` passes the stream through
unbuffered as-is; another proxy must not buffer `text/event-stream`.

## 2. Prerequisites

- An EC2 Ubuntu instance already running Foundry VTT under pm2, behind a
  host-installed Caddy.
- Ports 80 and 443 already open in the instance's security group (Foundry
  already needs these — no new ports are required).
- DNS control for `dungeoncrawl.quest`, to add the `ose` and `dolmenwood`
  subdomains.
- A Google account to create a Google Cloud project.

## 3. Google Cloud Identity Platform setup

Nothing exists yet for this app, so start from scratch:

1. Create a Google Cloud project at
   <https://console.cloud.google.com/projectcreate>. Note the **project ID**
   (not the display name) — it's a lowercase, hyphenated string you can also
   set explicitly on this screen.
2. Enable Identity Platform: <https://console.cloud.google.com/customer-identity>.
   Click **Enable Identity Platform**.
3. Add the Google sign-in provider: Identity Platform → **Providers** →
   **Add a provider** → **Google** → toggle Enable → **Save**.
4. Get the web app config: Identity Platform → **Providers** →
   **Application setup details**. Copy the `apiKey` and `authDomain` values
   shown there.
5. Configure the OAuth consent screen: **APIs & Services** → **OAuth consent
   screen**. User type **External**; fill in app name, support email and
   developer email. The default `email`/`profile` scopes are non-sensitive, so
   no Google verification review is needed. Leave it in **Testing** and only
   accounts listed under "Test users" can sign in at all — a second gate to
   maintain alongside the access grants (§9). **Publish** it and the grants
   become the single invite gate, which is the intended design.
6. Add the authorised domains: Identity Platform → **Settings** →
   **Security** → **Authorised domains** → add `builder.dungeoncrawl.quest`,
   `ose.dungeoncrawl.quest`, `dolmenwood.dungeoncrawl.quest` 
   and `localhost` if you plan to test locally first. A GCIP-created project
   starts with only `<project-id>.firebaseapp.com` and `<project-id>.web.app`
   — unlike a Firebase-console project, `localhost` is **not** there by
   default. The web SDK checks the page's domain against this list before
   opening the popup, so a missing entry fails as
   `auth/unauthorized-domain`, which `login.html` renders as the generic
   "Sign-in was cancelled or failed" — no error the user can act on.
7. **No service-account key is required**, and this is a property of how
   `aose/web/auth/verify.py` is written rather than a lucky default. It
   verifies the JWT against Google's public certificates using `google-auth`
   and binds it to the project via the `aud`/`iss` claims; it never calls an
   authenticated API. It deliberately does **not** use `firebase-admin`,
   which resolves Application Default Credentials before it inspects a token
   and therefore fails every sign-in on a keyless box. Confirmed end to end
   against a real GCIP project on 2026-08-03.

Map the values you collected to the `.env` variables you'll set in step 5:

| Console value | `.env` variable |
|---|---|
| Project ID | `AOSE_FIREBASE_PROJECT_ID` |
| `apiKey` | `AOSE_FIREBASE_API_KEY` |
| `authDomain` | `AOSE_FIREBASE_AUTH_DOMAIN` |

## 4. Install Docker on Ubuntu

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker "$USER"
```

The group change requires a new login shell (log out and back in, or
`newgrp docker`) before `docker` works without `sudo`.

**Small instances (e.g. `t3.micro`, 1 GB RAM):** the image build can run out
of memory. Add swap first:

```bash
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

## 5. Clone and configure

```bash
sudo mkdir -p /srv/aose && sudo chown "$USER" /srv/aose
cd /srv/aose
git clone <repo-url> aose-builder
cd aose-builder
cp .env.example .env
python3 -c "import secrets; print(secrets.token_urlsafe(32))"   # paste into AOSE_SESSION_SECRET
chmod 600 .env
mkdir -p deploy/data
sudo chown -R 1000:1000 deploy/data
```

Edit `.env` and fill in `AOSE_SESSION_SECRET` (from the command above) and
the three `AOSE_FIREBASE_*` values from step 3. Leave `AOSE_AUTH=1` and
`AOSE_STATE_DIR=/data` as they are in the template.

The final `chown` matters: the container runs as a non-root user (uid 1000),
and the bind-mounted `deploy/data` directory inherits host ownership, so the
app needs write access to it from the start.

**Games.** The hosted site serves each game on a host of its own:
`builder.dungeoncrawl.quest` for Old-School Essentials (the advertised name;
`ose.dungeoncrawl.quest` serves it too) and `dolmenwood.dungeoncrawl.quest`
for Dolmenwood. Every host in `AOSE_SITES` needs DNS, a Caddy block and an
Identity Platform authorised domain before the release that adds it deploys:
the deploy's smoke check fetches `/login` on each and rolls back if one fails. `docker-compose.yml` sets
`AOSE_GAMES: ose,dolmenwood` (the games offered; the first is the default) and
`AOSE_SITES` (which host serves which game) in the app's `environment:` block.
Those entries override `env_file`, and `deploy.sh` refuses a `.env` that
defines either. An unknown id in either stops startup, so the deploy rolls
back. See "Two sites" under §11 for moving to them.

## 6. DNS

Create `A` records for `ose` and `dolmenwood` pointing at the instance's
elastic IP. Verify they have propagated before continuing — Caddy's
certificate requests will fail otherwise:

```bash
dig +short ose.dungeoncrawl.quest
dig +short dolmenwood.dungeoncrawl.quest
```

## 7. Start the app

```bash
docker compose up -d --build
docker compose ps          # expect STATUS "running (healthy)" within ~30s
curl -s localhost:8000/healthz
```

Expected: `{"status":"ok"}`.

This starts only the `app` service — the bundled `caddy` service is gated
behind the `proxy` compose profile and is never activated here, so it cannot
contend with the host Caddy that already serves Foundry.

## 8. Add the Caddy site block

Foundry's Caddyfile already exists on the host and must not be replaced.
Append the contents of `deploy/caddy-site.example` to it:

```
ose.dungeoncrawl.quest, dolmenwood.dungeoncrawl.quest {
	reverse_proxy 127.0.0.1:8000
}
```

(The example also redirects the retired `ose-builder` name; see "Two sites".)

Then validate and reload:

```bash
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

Nothing about the existing Foundry site block changes — same pm2 process,
same update path, same Caddy binary. Caddy obtains and renews the TLS
certificates for the new hostnames automatically once this reload succeeds and
DNS is pointing at the instance.

## 9. Invite users

Access lives in the `access_grants` table of `deploy/data/aose.sqlite3`, one
row per email with the game packs it may use. Manage it with the admin script
inside the container; a change takes effect on the user's next request, so a
revoke also ends their open pages and live campaign streams:

```bash
docker compose exec app python -m aose.admin access grant someone@gmail.com --packs ose
docker compose exec app python -m aose.admin access grant friend@gmail.com --packs '*'   # every pack
docker compose exec app python -m aose.admin access list
docker compose exec app python -m aose.admin access revoke someone@gmail.com
```

`--packs` is a comma-separated list of game ids (`ose`, `dolmenwood`) or `*`.
Every grant and revoke is written to `access_log` with who made it. Emails in
`AOSE_ADMIN_EMAILS` (in `.env`, comma-separated) always get in with every
pack, so set your own address there before the first deploy of this version.

**Moving from `whitelist.txt`.** On first start, the app imports
`deploy/data/whitelist.txt` once, granting each listed email the hosted
games (`ose`) and writing a marker so it never imports again; later edits to
the file do nothing. A lone `*` line is not copied as a grant: instead every
account that already had a workspace at import time is let back in (with the
imported packs) the next time it signs in, and nobody new is. Check the
production file for a `*` line before deploying, and grant anyone who should
keep access by hand. `access import-whitelist --force` re-runs the import.

**Recycled addresses.** The first sign-in pins an email to its Google
account id. If a later sign-in brings the same email with a different id
(an address deleted and re-registered), it is refused and logged; run
`access confirm EMAIL` after checking, which forgets the old pin.

**The public tier.** `access grant EMAIL --public` gives the safe view of
OSE: names, numbers and book references, with no book text and no Carcass
Crawler. It does nothing until `AOSE_PUBLIC_TIER=1` is set in `.env` (the
leak checks run in CI with the test suite).

**Open sign-up to the safe view.** Add `AOSE_PUBLIC_OPEN=1` beside
`AOSE_PUBLIC_TIER=1` in `.env` and run `docker compose up -d`: anyone who
signs in with a verified Google account gets the safe view, with no grant.
Granted emails keep their grant (full access stays full). To close it again,
remove the line and restart; open accounts are then refused at their next
request, and their characters stay in the database.

**The public site and the full site.** `AOSE_SITES` in `docker-compose.yml`
marks `builder.dungeoncrawl.quest` `:public`. There everyone who signs in gets
the safe view, full grants and admins included, and public-tier accounts get
in whether or not `AOSE_PUBLIC_TIER` is set. Because a public site exists,
`ose.dungeoncrawl.quest` (and Dolmenwood) are full-only: a public-tier or open
account is refused at sign-in and on every page, so only full grants use them.
Who may sign in to builder at all is still the grants, plus `AOSE_PUBLIC_OPEN=1`
for anyone with a Google account.

**Limits.** The hosted app limits each client: 10 sign-ins a minute (40 an
hour) per address, 120 form posts a minute (3,000 an hour) per account and
600 page loads a minute per address; over that it answers 429 and asks the
browser to wait. A post body over 2 MB is refused. Each account keeps at most
200 characters (`AOSE_MAX_CHARACTERS`) and runs at most 20 campaigns
(`AOSE_MAX_CAMPAIGNS`); set either in `.env` to change it. The counts live in
memory, so a restart clears them. Rejections are logged as `rate limit:`
lines. `AOSE_RATE_LIMIT=0` turns the request limits off.

**Publishing the safe code.** `python tools/export_public.py OUT_DIR` writes a
copy of the app for a public repository: the code, the public packs' safe
view, the documents and the tests that don't quote the books. Every pack, the
import pipeline, the golden sheet snapshots and `.github` stay out, and it
stops if any code quotes the books. It never pushes: review the folder, then commit it to the public
repository (`--force` refreshes a folder that already holds its `.git`).
Files only the public repository has, such as its CI workflow, live under
`tools/public/` and are copied to the export's root, so every export carries
them; edit them there, not in the public repository.

**Syncing the public repository.** `.github/workflows/sync-public.yml` runs the
export on `main` once a day (06:23 UTC, or by hand from the Actions tab). When
the copy differs from `PaulWRoberts/osr-builder`'s `main`, it commits it on that
repository's `sync/from-builder` branch (rebuilt from `main` each run), opens a
pull request (or refreshes the open one) and turns on auto-merge: GitHub
squash-merges it once osr-builder's CI passes, and leaves it open when CI
fails. It does nothing when there is no change, and a leak fails the run and
pushes nothing. The public CI (`tools/public/.github/workflows/ci.yml`: lint,
front-end build, the test suite on the safe view, starting the app and
fetching its pages) runs on that pull request. It skips the tests that need a
private pack, as listed in `tools/public/tests/private_only.txt`; when a new
test can't pass on the safe view, that pull request's CI fails until the test
is listed there.

Setup, once (and again if osr-builder is deleted and created anew):

1. **Token.** A fine-grained personal access token whose only repository is
   `osr-builder`, with **Contents**, **Pull requests** and **Workflows** set to
   read and write (Workflows because the export carries the public CI file),
   saved in this repository as the Actions secret `AOSE_PUBLIC_TOKEN`. A token
   names repositories by id, so a re-created `osr-builder` must be selected
   in the token again. Pull requests it opens show as yours; renew the token
   before it expires.
2. **Auto-merge.** On osr-builder, Settings → General → Pull Requests: tick
   **Allow auto-merge** (and, optionally, **Automatically delete head
   branches**).
3. **Require CI on main.** On osr-builder, Settings → Rules → Rulesets → New
   branch ruleset: target the default branch, tick **Require status checks to
   pass** and add `Lint, build and test` (it appears once osr-builder's CI has
   run once). The sync turns auto-merge on only when main requires that
   check, so nothing merges untested; without it the pull request stays open
   to merge by hand.

An empty osr-builder (deleted and created again) has no `main` to open a pull
request against: the first run pushes the export straight to `main` as its
first commit, and every later run goes through a pull request.

**Dolmenwood.** Grant `dolmenwood` by hand, and only to yourself until the
publisher has answered (see the plan's open questions).

## 10. Verify end to end

This is where the two things that couldn't be checked from a development
machine get confirmed for real:

1. Visit `https://ose.dungeoncrawl.quest` and `https://dolmenwood.dungeoncrawl.quest`. Expect a redirect to
   `/login`.
2. Sign in with a Google account that has an access grant (§9). If it fails, the uvicorn log
   inside the container is where the reason is legible — every rejection
   writes a `sign-in rejected:` line naming the cause (bad token, unverified
   email, or not on the invite list). The browser deliberately only ever says
   "sign-in failed".

   ```bash
   docker compose logs -f app | grep "sign-in rejected"
   ```
3. Confirm the character list loads with seeded examples. Hosted characters
   live in `deploy/data/aose.sqlite3`; per-user drafts/settings remain under
   `deploy/data/users/<uid>/`.
4. Confirm no-index headers are present:

   ```bash
   curl -sI https://ose.dungeoncrawl.quest/ | grep -i x-robots-tag
   curl -s https://ose.dungeoncrawl.quest/robots.txt
   ```

   Expect `x-robots-tag: noindex, nofollow, noarchive, nosnippet` and a
   `Disallow: /` body.

## 11. Updating

Campaign management uses a fresh hosted SQLite store. Existing hosted character
JSON and `shares.json` are left untouched but are not imported or read as a
fallback. New logins seed each available game's examples once per user
in the database. Local auth-off JSON characters are unaffected. Export/import
remains the portable character format, without campaign membership or share
state. Campaigns are available only with `AOSE_AUTH=1`.

**Stable character ids (one-time).** Before deploying the version that addresses
characters by a stable id, run `deploy/backup.sh` by hand on the box and check
the archive exists — do not rely on the deploy script's backup alone. The first
start migrates `aose.sqlite3` in place: the per-owner slug column goes, and the
`public_shares` table becomes a `shared` flag on each character. Later starts
skip the migration. Old public share links (`/share/<token>`) no longer work; a
shared character is read at its own `/character/<id>` address, so owners
re-send that. Rolling back across this release (`deploy.sh` restores the previous
image/commit but not `deploy/data`) also requires restoring the pre-deploy DB
backup, because the old code cannot read the migrated `characters` table.

**Games seam (`campaigns.game`).** The first start after this release adds the
`campaigns.game` column (`TEXT NOT NULL DEFAULT 'ose'`) in place. The step is
idempotent and needs no action; back up as usual. Existing campaigns become OSE
campaigns. While only OSE is enabled, rolling back to the previous image is safe
for data: OSE rulesets are stored exactly as before (no `game` key) and the old
code ignores the `campaigns.game` column. One thing resets: the old code ignores
`default_presets`, so each user's chosen default preset falls back to the first
built-in. Once a second game is enabled (Phase 4), its rulesets carry `game`, which
the old code rejects, so a rollback then needs the pre-deploy backup restored.
The bundled game data moved from `data/` to `data/ose/`; the image carries it,
so nothing on the box changes.

**Slot encumbrance (Phase 1a).** No migration. A ruleset with `encumbrance: slots`
(a character, draft, preset or campaign) can't be read by a build from before
this release, so once anyone picks Slots a rollback needs the pre-deploy backup
restored. The STR option is left out of stored rulesets while off, so rulesets
that never chose Slots stay readable.

**Quick equipment (`quick_equipment`).** No schema change. A ruleset with the rule
off is stored exactly as before (the key is omitted while it is `False`), so
rolling back is safe until someone turns it on. After that, any preset,
campaign, draft or character with `quick_equipment: true` is rejected by a build
from before this release (main's `RuleSet` is `extra="forbid"`, so it can't read
the stored key), and a rollback needs the pre-deploy backup restored. Wizard
drafts also gain `gear_method`, `kit` and `other_possessions` keys; an older
build ignores them.

**D6 thief skills (`d6_thief_skills`) and expertise points.** No schema change
either. The rule is omitted from a stored ruleset while it is `False`, and a
character's `expertise_points` is omitted while it is empty, so nothing stored
before anyone uses the rule changes. After that, an older build rejects a record
with either key (its models forbid extra keys), and a rollback needs the
pre-deploy backup restored:
- a preset, campaign, draft or character storing `d6_thief_skills: true`;
- a character storing non-empty `expertise_points` (a character can keep points
  after the rule is switched off, so this can outlive the rule).

Characters that never used the rule stay readable.

**Retainer offers (Phase 4a).** The first start rebuilds the `campaign_retainers`
table (the referee's retainers for hire) in place, once: its share check widens
to every game's shares (quarter, third and two-thirds join half, full and none)
and it gains `wage_cp`, the fee in copper (`wage_gp` × 100). Every row is kept,
and `wage_gp` is still written beside `wage_cp`. The step is idempotent and needs
no action; back up as usual. A rollback reads OSE offers (whole gp; a half, full
or no share) unchanged, and anything the older build writes to the table this
build reads back. A Dolmenwood offer with a quarter, third or two-thirds share
can't be read by an older build, so once Dolmenwood is on a rollback needs the
pre-deploy backup restored.

**Examples seed per game (`seeded_games`).** The first start after this release
creates the `seeded_games` table (one row per user and game whose example
characters that user has been given) and backfills an `ose` row for every
existing user, since earlier builds seeded the OSE examples. The step runs on
every start and is idempotent; it needs no action beyond the usual backup. A
user is seeded with the examples of each game `AOSE_GAMES` makes available, once
per game, so switching a game on later (Dolmenwood: Ysolde Fennick) gives every
user that game's examples on their next visit, and nothing is seeded twice. An
older build ignores the table, so while only OSE is on rolling back is safe for
data; a user that older build adds is counted as seeded for OSE on the next
start of this one. Once a game is switched on, each user's next request stores
its example (Ysolde, a Dolmenwood ruleset), so from then on a build without that
game can't open her: an older build hides her from the list and answers 500 on
her sheet, for every user. A rollback past the switch-on therefore needs the
pre-deploy backup restored (see the Games seam paragraph, and "Games" above).

**Dolmenwood optional rules (Phase 4b).** No schema change. Death's door,
non-lethal attacks, two weapons and training reuse OSE's existing rule keys; the
new keys are omitted while unused, so stored data is unchanged until someone
uses them. After that an older build rejects the record (its models are
`extra="forbid"`), and a rollback needs the pre-deploy backup restored:
- a preset, campaign, draft or character storing `disallowed_gear: true` or
  `simple_spell_books: true`;
- a character storing `ability_losses` (a point lost at death's door, which
  outlives the rule);
- a character in training whose payment is not whole gold, stored as `cp_paid`
  (Dolmenwood's 62.5gp a week alone); a whole-gold payment is still written as
  `gp_paid`.

Characters that never used them stay readable.

**The referee's grant-roll modifier (`assignments.grant_roll_modifier`, Phase 4c).**
The first start after this release adds the column (`INTEGER NOT NULL DEFAULT 0`,
−2 to +2) to `assignments` in place: the modifier a Strict Mode campaign's referee
sets on a character's grant rolls (Dolmenwood's Rune Granted). Every existing
assignment gets 0. The step is idempotent and needs no action beyond the usual
backup. An older build ignores the column (it names its own columns when it
adds a character to a campaign, so the default fills it), so rolling back is
safe for data; the stored modifiers come back when this build returns.

No registry — the box builds from its own checkout. Once GitHub Actions is set
up (section 12), every push to `main` that passes CI deploys itself; the rest of
this section is what that runs, and how to run it by hand. `deploy/deploy.sh`
does the whole update: checks `.env` and `deploy/data` ownership, refuses a
dirty checkout, fast-forwards to `origin/main` (or a branch given as the first
argument), takes a backup with `backup.sh`, rebuilds and restarts the app, and
waits for the container healthcheck. If the new container doesn't turn healthy
within 120 s, it restores the previous image and commit and exits non-zero.

On the box:

```bash
/srv/aose/aose-builder/deploy/deploy.sh
```

From a Windows dev machine (checks the branch is committed and pushed, then
runs the same script over SSH):

```powershell
.\deploy\deploy.ps1 -SshHost ubuntu@ose.dungeoncrawl.quest -KeyFile D:\key.ppk
```

Set `AOSE_DEPLOY_HOST` (a `user@host` or an `~/.ssh/config` alias) and
`AOSE_DEPLOY_KEY` to drop the flags. A `.ppk` key is used through PuTTY's
`plink`; any other key (or none) goes through OpenSSH. If the `ubuntu` user
isn't in the `docker` group, `deploy.sh` uses passwordless `sudo docker`. `-SkipBackup` (or `AOSE_DEPLOY_SKIP_BACKUP=1` on the box) skips the
pre-deploy backup; `AOSE_DEPLOY_HEALTH_TIMEOUT` changes the wait. Backups land
in the same `/srv/aose/backups` rotation as the nightly cron job.

The manual equivalent, if ever needed:

```bash
cd /srv/aose/aose-builder
git pull
docker compose up -d --build
```

**Access grants and per-site games.** The first start adds the `access_grants`,
`access_log`, `sign_ins` and `access_meta` tables and imports `whitelist.txt`
once (§9). Before deploying: set `AOSE_ADMIN_EMAILS` in `.env` to your own
address, check `deploy/data/whitelist.txt` for a `*` line, and run
`deploy/backup.sh`. From this release a shared character's link needs the
viewer to be signed in, an email may only use the packs its grant names (on
any host), and the app refuses to start hosted with neither `AOSE_SITES` nor
`AOSE_GAMES` set. Rolling back is safe for data: the old code ignores the new
tables and goes back to reading `whitelist.txt`.

**Per-site games (`AOSE_SITES`).** `AOSE_SITES` maps host names to games
(`host=game`, comma-separated; a leading `*.` matches subdomains). Each host
then offers only its game, a character or campaign of the other game
redirects to the first host listed for its game, and an unknown host answers
404 (except `/healthz` and `/robots.txt`). It lives in `docker-compose.yml`,
never `.env`.

**Two sites (OSE and Dolmenwood).** The release that sets `AOSE_SITES` moves
the site from `ose-builder.dungeoncrawl.quest` to `ose.dungeoncrawl.quest` and
`dolmenwood.dungeoncrawl.quest`, and switches Dolmenwood on. The deploy's smoke
check fetches `/login` on every host in `AOSE_SITES` through the local Caddy
and rolls back if one fails, so do steps 1–4 **before** merging it:

1. **DNS:** `A` records for `ose` and `dolmenwood` pointing at the elastic IP
   (§6). Leave the `ose-builder` record in place.
2. **Caddy:** add the two names to the host Caddyfile as in
   `deploy/caddy-site.example`, keeping the `ose-builder` block, then
   `sudo caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy`.
   Don't touch the Foundry block or pm2. Check each name gets a certificate:
   `curl -s https://ose.dungeoncrawl.quest/healthz` and the same for
   `dolmenwood` should answer `{"status":"ok"}` over valid TLS (the current
   release serves any host).
3. **Sign-in:** add both names to Identity Platform's authorised domains
   (§3.6). The OAuth client needs no change: its redirect URI is on the
   `authDomain` (`<project>.firebaseapp.com`), which stays the same. If you
   ever added `ose-builder` to the client's authorised JavaScript origins,
   add the two new names beside it.
4. **Back up:** `deploy/backup.sh`. Dolmenwood characters stored from now on
   can't be opened by an older build, so a rollback past this release needs
   that backup restored.
5. **Merge.** `.env` needs no change (`AOSE_SITE_ADDRESS` is only for the
   bundled Caddy, unused on the box). Users sign in once more on the new
   host, since cookies are per host; their characters are tied to their
   account, not the host, so everything is there. Each site lists only its
   game's characters.
6. **Access:** imported players hold `ose` grants, so they can use the OSE site
   and get "No access" on the Dolmenwood one. Emails in `AOSE_ADMIN_EMAILS`
   use both. Grant Dolmenwood with `access grant EMAIL --packs ose,dolmenwood`.
7. **Retire the old name (done):** `ose-builder.dungeoncrawl.quest` is no
   longer in `AOSE_SITES`; its Caddy block may redirect to
   `builder.dungeoncrawl.quest`. A host left in `AOSE_SITES` that Caddy no
   longer serves fails every deploy's smoke check.

## 12. Deploying from GitHub Actions

`.github/workflows/deploy.yml` runs `deploy/deploy.sh` on the instance through
AWS Systems Manager (SSM) Run Command after CI passes on a push to `main`. You
can also run it by hand: **Actions → Deploy → Run workflow**, optionally naming
another branch. GitHub signs in to AWS with OpenID Connect, so there are no AWS
keys stored in GitHub, and the instance needs no inbound SSH port. The job log
shows `deploy.sh`'s output and fails if the deploy (or its rollback) fails.

Set it up once, in this order.

**1. Let SSM manage the instance.** Ubuntu AMIs ship the SSM agent as a snap;
check it is running:

```bash
sudo snap services amazon-ssm-agent
```

Then give the instance an IAM role with the AWS managed policy
`AmazonSSMManagedInstanceCore`. If the instance already has a role (for
example, for the S3 backup copy), attach the policy to that role; otherwise
create one: **EC2 → Instances → (instance) → Actions → Security → Modify IAM
role**. After a few minutes the instance appears under **Systems Manager →
Fleet Manager** as "Online". If it doesn't, restart the agent
(`sudo snap restart amazon-ssm-agent`).

**2. Trust GitHub's sign-in.** In **IAM → Identity providers → Add provider**,
choose OpenID Connect, provider URL `https://token.actions.githubusercontent.com`,
audience `sts.amazonaws.com`. (Skip this if the account already has it.)

**3. Create the deploy role.** In **IAM → Roles → Create role**, choose "Web
identity", the provider above, audience `sts.amazonaws.com`. Then replace its
trust policy with this, filling in your account id:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"Federated": "arn:aws:iam::<account-id>:oidc-provider/token.actions.githubusercontent.com"},
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {
      "StringEquals": {
        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
        "token.actions.githubusercontent.com:sub": "repo:PaulWRoberts/aose_character_builder:environment:production"
      }
    }
  }]
}
```

The `sub` condition means only jobs in this repository's `production`
environment can use the role. Give the role this inline policy, which allows
running the stock shell-script document on this one instance and reading the
result:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "ssm:SendCommand",
      "Resource": [
        "arn:aws:ec2:<region>:<account-id>:instance/<instance-id>",
        "arn:aws:ssm:<region>::document/AWS-RunShellScript"
      ]
    },
    {
      "Effect": "Allow",
      "Action": "ssm:GetCommandInvocation",
      "Resource": "*"
    }
  ]
}
```

**4. Configure GitHub.** In the repository's **Settings → Environments**,
create an environment named `production`. Under **Deployment branches and
tags**, limit it to `main` so another branch can't deploy unless you choose
it; add yourself as a required reviewer if you want to approve each deploy.
Then, under **Settings → Secrets and variables → Actions → Variables**, add:

| Variable | Value |
|---|---|
| `AWS_REGION` | The instance's region, for example `eu-west-2` |
| `AWS_DEPLOY_ROLE_ARN` | The deploy role's ARN from step 3 |
| `AOSE_INSTANCE_ID` | The instance id, `i-…` |
| `AOSE_SITE_URL` | Optional: `https://ose.dungeoncrawl.quest`, shown on the deployment |
| `AOSE_DEPLOY_USER` | Optional: the checkout's owner, if not `ubuntu` |
| `AOSE_DEPLOY_DIR` | Optional: the checkout, if not `/srv/aose/aose-builder` |

None of these are secret; the role's trust policy is what keeps other
repositories out.

These can be repository variables or variables on the `production`
environment. Until they are set, every push to `main` that passes CI shows a
failed Deploy run naming the missing variable.

**5. Test it.** Run **Actions → Deploy → Run workflow** on `main` and check the
log ends with `deployed <commit>` and `SSM status: Success`.

How it runs: SSM executes commands as root, so the job runs
`sudo -iu <AOSE_DEPLOY_USER> -- <AOSE_DEPLOY_DIR>/deploy/deploy.sh <branch>`,
which keeps the checkout owned by that user exactly as a manual run would.
`deploy.sh` fetches from `origin`, so the box must be able to pull the
repository, which is private. Give it a read-only
[deploy key](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/managing-deploy-keys),
as the checkout's owner:

```bash
ssh-keygen -t ed25519 -N '' -f ~/.ssh/aose_deploy -C aose-deploy
ssh-keyscan github.com >> ~/.ssh/known_hosts    # then compare with GitHub's published fingerprints
cd /srv/aose/aose-builder
git config core.sshCommand "ssh -i ~/.ssh/aose_deploy -o IdentitiesOnly=yes"
git remote set-url origin git@github.com:PaulWRoberts/aose_character_builder.git
```

Add `~/.ssh/aose_deploy.pub` under the repository's **Settings → Deploy keys**
with write access left off, then check with `git fetch origin` and one manual
`deploy/deploy.sh main` before relying on the workflow. `core.sshCommand` lives
in the checkout's own config, so the SSM run (`sudo -iu <user>`) uses the same
key.

**Environments on a private repository.** Required reviewers and branch rules
on environments need a paid GitHub plan for private repositories. Check that
**Settings → Environments → production** still exists and still limits
deployment to `main`; the trust policy above names the environment, so if the
environment can't be kept, change the role's `sub` condition to
`repo:PaulWRoberts/aose_character_builder:ref:refs/heads/main` and remove the
`environment:` line from `deploy.yml` in the same change.

**Smoke check.** After the new container reports healthy, `deploy.sh` runs
`python -m aose.admin health --deep` inside it (the database opens, its tables
are there, a sample of characters parses) and fetches `/login` on each host
named in `AOSE_SITES`, through the local Caddy. A failure rolls back like a
failed health check.

Deploys queue rather than overlap, and one is never cancelled midway. The job
deploys whatever `origin/main` is when it runs; if a newer commit has landed
since CI started, that commit's own CI run deploys again once it passes.

## 13. Backups

`deploy/backup.sh` archives `deploy/data/` nightly (and before every deploy),
keeps 14 days locally but never more than the newest 10 tarballs
(`AOSE_BACKUP_RETAIN_DAYS`, `AOSE_BACKUP_KEEP`), and optionally copies to S3. `backup_state.py` first uses SQLite's online backup
facility and checks the resulting snapshot. The tarball includes that complete
`data/aose.sqlite3` snapshot and other state files; live database/WAL/SHM/journal
files are excluded. The helper needs host Python 3.10+ with sqlite3 (no external
packages); set `AOSE_BACKUP_PYTHON` to its executable if it is not `python3`.
Install the cron job:

```bash
crontab -e
```

```
0 3 * * * /srv/aose/aose-builder/deploy/backup.sh >> /var/log/aose-backup.log 2>&1
```

To also copy off-instance, set `AOSE_BACKUP_S3=s3://your-bucket/aose` in
`.env` and attach an IAM role to the instance granting `s3:PutObject` on
that bucket. The AWS CLI must be installed (`sudo apt-get install -y
awscli`).

**Disk.** `.github/workflows/disk-check.yml` runs `deploy/disk_check.sh` on
the instance every day at 07:41 UTC through SSM (the deploy's role and
variables, under the `production` environment). It only reads: free space on
the checkout's disk and Docker's, `docker system df` and the backups' size.
It fails, and GitHub emails you, when a disk has under 3 GB free or is over
85% full (`AOSE_DISK_WARN_MB`, `AOSE_DISK_WARN_PCT`). Container logs are
capped at 3 × 10 MB per container in `docker-compose.yml`, and `deploy.sh`
clears old images and build cache after every deploy. Run the check by hand
from Actions → Disk check → Run workflow.

**Restoring** (stop the stack first, preserve the previous state separately,
and extract into a clean directory so stale database sidecars cannot survive):

```bash
docker compose down
mv deploy/data deploy/data-before-restore
tar -xzf /srv/aose/backups/aose-<timestamp>.tar.gz -C deploy/
docker compose up -d
```

## 14. Troubleshooting

- **Redirect loop on login** — `AOSE_SESSION_SECRET` is empty, or the app
  isn't seeing `X-Forwarded-Proto`. Confirm the Caddy block uses
  `reverse_proxy` (which sets forwarding headers automatically) and that the
  container command still has `--proxy-headers` (it's baked into the
  `Dockerfile` `CMD`, so this only breaks if that was overridden).
- **"not invited" 403 after sign-in** — the email has no row in
  `access_grants` (`python -m aose.admin access list`), the address was
  re-registered to a new Google account (`access confirm`), or a different
  Google account was used than expected. The log line distinguishes this from an unverified email address,
  which returns the same 403 for a completely different reason.
- **"Google sign-in isn't set up for <host> yet"** on the sign-in page — that
  host is missing from Identity Platform's authorised domains (step 3.6).
- **"… hasn't been invited yet"** — that email has no grant; add one with
  `python -m aose.admin access grant`.
- **Sign-in popup closes with no visible error** — the domain is missing
  from GCIP's authorised domains list (step 3.6), or the consent screen is
  still in Testing mode and this account isn't a listed test user.
- **`DefaultCredentialsError` in the log** — something has reintroduced
  `firebase-admin` into the verification path. It cannot work without a
  service-account key; see step 3.7 and `aose/web/auth/verify.py`.
- **Permission errors writing characters/drafts** — `deploy/data` isn't
  owned by uid 1000 on the host; re-run the `chown` from step 5.
- **Certificate not issued** — DNS isn't pointing at the instance yet, or
  port 80 is blocked in the security group.
- **Disk full** (`No space left on device` in the app log, 500s, or a deploy
  whose rollback fails with `unable to write file`) — `deploy.sh` clears old
  images and build cache after every deploy and refuses to start with less
  than 2 GB free (`AOSE_DEPLOY_MIN_FREE_MB`). To recover by hand:
  `df -h /`, `sudo docker system df`, then `sudo docker builder prune -af`
  and `sudo docker image prune -f`; check `du -sh /srv/aose/backups` too
  (or run `deploy/disk_check.sh`, which prints all of these).
  If a rollback was cut short, reset the checkout
  (`sudo -iu ubuntu git -C /srv/aose/aose-builder reset --hard origin/main`)
  and run the deploy again.

## 15. Known gaps

Server-side PDF export (`/character/{id}/pdf`) is deliberately not available
in this image — WeasyPrint is not installed, since the feature has never
worked even in local dev. The route returns a clear "unavailable" message
rather than erroring. It's deferred to be developed properly later, not
forgotten.
