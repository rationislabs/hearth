# Hearth

Hearth: a self-hosted ledger for two people: what to watch, read, cook, play and talk
about, where to go, and what the plants need. Reflex over SQLite, one database
file, no accounts.

It ships empty: everything you see is what you add. To look around first, fill a separate demo
ledger with made-up data (Alex and Sam in Vienna) and run it on its own port:

```sh
export HEARTH_DATA_DIR=/tmp/hearth-demo
(cd hearth && .venv/bin/python -m alembic upgrade head)
hearth/.venv/bin/python scripts/seed/seed_demo.py
cd hearth && .venv/bin/reflex run --env prod --single-port --frontend-port 3100 --backend-host 127.0.0.1
```

| Tonight | Dates |
|---|---|
| ![Tonight: a place, a recipe, a question and a game dealt for the evening](docs/screenshots/tonight.png) | ![Dates: the wishlist on a map, visited places in green](docs/screenshots/dates-map.png) |

| Us | One recipe |
|---|---|
| ![Us: one card at a time to vote on, and everything you both said yes to](docs/screenshots/us.png) | ![A recipe's ingredients and steps, with Start cooking](docs/screenshots/recipe.png) |

| Chores | Budget |
|---|---|
| ![Chores: what is due or late, who did each one last, and each person's count for the last 30 days](docs/screenshots/chores.png) | ![Budget: this month per category against its limit, the bills as one fixed line, and who owes whom](docs/screenshots/budget.png) |

| Check-in | |
|---|---|
| ![Check-in: today's mood and closeness, the question of the week, and your own last eight weeks](docs/screenshots/checkin.png) | |

## Pages

| Route | What it holds |
|---|---|
| `/` | Tonight: one place, one recipe, one question, one game and one show, dealt as cards (reshuffle any one), a wheel of up to ten photos, an outfit and the photo gallery |
| `/us` | The vote deck: one card at a time from places, films, recipes and games, the other person's yeses first (buttons, arrow keys or a swipe), and everything you both said yes to |
| `/home` | What needs doing: bills unpaid this month, budget categories over their limit, thirsty plants, chores due, dinners not planned |
| `/me` | Your own things: what you are watching and reading, today's workout and stretch, whether you checked in today |
| `/library` | Films, series and anime, with watch progress and optional TMDB descriptions |
| `/books` | Four shelves: want to buy, want to read, reading, read |
| `/recipes`, `/meal-plan` | Recipes with ingredients and steps, a cook mode, a cook log and a weekly plan |
| `/dates` | Places you want to go, a map, the log of dates you went on, and trips |
| `/music` | Spotify playlists mirrored locally, tagged by vibe via Last.fm |
| `/convo` | Conversation questions, one at a time, filtered by audience and depth |
| `/checkin` | A daily check-in: how you feel and how close you feel, a private note, your last eight weeks, and a question of the week to talk about. Entries are yours alone; the other person sees only that you checked in today. There is no login, so this rests on the header picker: privacy by agreement, not by password |
| `/household` | Chores (either of you ticks one off; who did how many in the last 30 days), plants and watering, shops worth remembering, games, and two to play on one screen: Pong and Connect with Words |
| `/admin` | Budget (categories with a monthly limit, who paid for what, split 50/50, Settle up); bills: amount, how often, the month it falls due, and whether this one is paid; cars you own (service, inspection and insurance dates, marked when one is under 30 days away) and cars you want; links you open often; and ideas, a shared inbox with a status and a project |
| `/fitness` | Log sets with last time and your best shown as you type, and guided stretch routines with a timer and a streak |
| `/news` | World headlines from fourteen public RSS desks (BBC, NPR, DW, Al Jazeera and more), at most ten per desk, last 36 hours, filterable by desk. No key, no account |

The bar has four rooms: Tonight, Us (the vote deck, dates, conversation, check-in), Home (overview,
household, recipes, meal plan, admin) and Me (overview, fitness, library, books, music, news).
The "+" in the bar takes a paste of links or a line of text and sorts it into shops, links,
places and ideas, with the ad tracking stripped; you check each guess before it is saved.
Every route still works on its own, so bookmarks keep working. Most lists carry a
per-person want-to-try vote, a 1-10 rating and notes, edited in place.

## Run it with Docker

You need Docker with Compose v2.24 or later and a free [Tailscale](https://tailscale.com) account.
Every phone or laptop that should open the app joins the same tailnet. The tailnet needs MagicDNS and HTTPS Certificates enabled
(Tailscale admin console > DNS), or the `https://hearth.<tailnet>.ts.net` address cannot get a certificate.

```bash
mkdir hearth && cd hearth
# download compose.yml and .env.example from this repository into this folder
cp .env.example .env && chmod 600 .env
# paste a Tailscale auth key into TS_AUTHKEY (admin console > Settings > Keys; not ephemeral)
# set HEARTH_ALLOWED_HOST to hearth.<your-tailnet>.ts.net (admin console > DNS)
docker compose up -d
```

Open `https://hearth.<your-tailnet>.ts.net`. The first visit asks for your two names and,
optionally, your home location. Change either later under Settings (the gear icon). Do not
set `PORT`: the frontend is built for port 3000 inside the container, and another value breaks
the websocket. For the same reason, reach it over https (as above) or publish it on port 3000
only (`-p 127.0.0.1:3000:3000`): over plain http the page connects to port 3000, whatever
port it was opened on.

**Who is voting.** The name in the header is who this browser votes as. Tap it to switch to
the other person, so a shared phone works. There is no password: your tailnet is the login, and the
app cannot tell two people on one device apart.

**Updating.** `docker compose pull && docker compose up -d`. Every start backs up the
database first (`hearth-prestart-*.db.gz`, the last five kept), then migrates it.

**Upgrading from couples-app.** The project is now called Hearth, and its image is
`ghcr.io/rationislabs/hearth`. Take the new `compose.yml`, and in `.env` rename every
`LEDGER_` setting to `HEARTH_` and `COUPLES_VERSION` to `HEARTH_VERSION`. The first start
renames `ledger.db` and the `ledger-*.db.gz` backups for you. To keep your old address, set
`TS_HOSTNAME=couples`. A host install runs `./setup.sh` again for its new `hearth/.venv`.

**Rolling back.** Downgrades are not automatic. Set `HEARTH_VERSION` in `.env` to the
version you came from, then restore the pre-start backup taken just before the update.

**Backups.** Every night at `HEARTH_BACKUP_AT` (default 03:30, in `TZ`) the app writes a
verified, compressed copy of the database and mirrors your photos into the `backups` volume.
`HEARTH_BACKUP_AT` must be `HH:MM` with two-digit hours (e.g. `03:30`); anything else falls
back to 03:30 with a warning in the logs. The last 30 nightly copies are kept. If a backup
fails, or none has run for 48 hours, a red dot shows on the settings gear. Point the `backups` volume at a
second disk or a synced folder: a backup on the same disk as the data does not survive that
disk. If you bind-mount a host folder instead of the named volume, it must be writable by
uid 10001.

**Restoring.**

```bash
docker compose stop app
docker compose run --rm app restore /backups/hearth-<stamp>.db.gz
docker compose up -d
```

The current database is kept as `hearth.db.before-restore`, so a wrong pick can be undone.

**Optional integrations.** TMDB, Spotify and Last.fm keys go in `.env`; they never enter the
database or a backup. `compose.yml` passes only these names from `.env` to the app:
`TMDB_API_KEY`, `TMDB_READ_TOKEN`, `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`,
`SPOTIFY_REDIRECT_URI`, `SPOTIFY_REFRESH_TOKEN`, `LASTFM_API_KEY`, `TZ`, `HEARTH_BACKUP_AT`
and `HEARTH_BACKUP_KEEP` (`TS_AUTHKEY` goes only to the Tailscale sidecar). A new key added to
`.env` must also be listed in the app's `environment:` in `compose.yml`. Spotify's one-time
`scripts/data/spotify_sync.py --auth` opens a browser, so run it from a checkout of this
repository on a machine with one, then copy the `SPOTIFY_REFRESH_TOKEN` it writes into the
`.env` next to `compose.yml`.

**Security note.** The container's root filesystem stays writable because Reflex writes
`__pycache__/*.pyc` under `/app` and `/app/hearth/.web/backend/upload_is_used`; your data
is still only in the data and backups volumes.

## Setup

Needs Linux, Python 3.12, [uv](https://docs.astral.sh/uv/) and Node.js 22 (Reflex builds the frontend with it).

```bash
./setup.sh --home "48.8566,2.3522"     # your own lat,lon; see ./setup.sh --help
./hearth.sh start                      # prod build on 127.0.0.1:3100
```

`setup.sh` creates the venv, copies `.env.example` to `.env`, builds an empty
database and runs `scripts/ops/preflight.py`. Then edit `.env`:

- The two names and the home location: the first page asks for them, and Settings changes them later.
- API keys, only if you use the matching importers (TMDB, Spotify, Last.fm)

`./hearth.sh` also has `stop`, `restart`, `status`, `logs`, `check` (bind
address) and `watch` (rebuild on save).

## No login, by design

The app has no authentication. It binds to loopback only and is meant to be
reached over [Tailscale](https://tailscale.com/) with `tailscale serve`, so the
tailnet is the login. Do not put it on the open internet. `./hearth.sh check`
and `scripts/ops/preflight.py` verify the bind address, firewall and backups.

## Adding data

Everything can be typed into the app. For bulk loads:

| Script | Input |
|---|---|
| `scripts/import/import_places.py` | Google Takeout saved-list CSVs, or a pasted list of Maps links |
| `scripts/import/import_convo.py` | `csv/convo.csv`: `ordinal,text,audience,depth` (depth `light`, `medium` or `deep`; audiences in the script) |
| `scripts/data/spotify_sync.py` | your Spotify playlists (needs Spotify keys) |
| `scripts/data/tmdb_fill.py` | fills missing library descriptions from TMDB |
| `scripts/data/geocode_places.py`, `categorize_places.py` | coordinates and types for saved places |

Each script's docstring has its full usage. `csv/`, `json/` (API caches) and
`gallery/` are gitignored.

## Backups

On a host install (./setup.sh), ./backup_db.sh writes a verified, compressed copy of hearth.db to backups/; in Docker the app does this itself (see "Run it with Docker"). It uses SQLite's online backup API. Never `cp` the database while the
app runs: under WAL the copy can miss the newest writes.

## Tests

No pytest. Each test file is a plain script, run from the repo root:

```bash
tests/run.sh
```

Run `tests/run.sh`: it runs every test on a fresh temporary database, so nothing
touches your real data.

## Schema changes

Alembic, through `reflex db makemigrations` and `reflex db migrate`. Keep
migrations additive, and run `./backup_db.sh` before migrating a database you
care about.

---

Descriptions, genres and years come from TMDB. This product uses the TMDB API
but is not endorsed or certified by TMDB.

This project was built with AI assistance.
