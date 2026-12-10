# Chronos discord bot

## Description

A Discord bot for the Chronos Minecraft SMP. It has commands that display and manage the
servers (see [Commands](#commands)), background jobs that feed the Chronos website, and a
stats subsystem (see [Stats tracking](#stats-tracking-website-stats-pages)) that stores
player stat and scoreboard history in SQLite and serves it to the website through a
read-only API.

The bot is still a work in progress, some commands may not fully function or they may contain issues.

### Dependencies

* Any os, Linux & Windows run scripts are included
* Python 3.12 or newer (developed on 3.13, the live server runs 3.14)
* discord.py, rcon, psutil, nbt and the rest of `requirements.txt`
* Install requirements with running $ pip install -r requirements.txt (the tests also
  need `requirements-dev.txt`, see below)
* The bot no longer uses `nest_asyncio` (it breaks on Python 3.14); `main.py` starts the client with `client.start()` inside `asyncio.run(main())`

### Installing
* Clone the repository with $ git clone https://github.com/ChronosServer/Chronos-Bot.git or download and unzip the latest release
* Fill out config.json
* Optinal: edit some of the command files to contain your server's information

### Running the bot

* Windows: Run the start.bat file
* Linux: ./start.sh (has auto-restart)

## Stats tracking (website Stats pages)

Besides the Discord bot, this repo holds the backend for the Chronos website's Stats
section:

* `bot/snapshot.py` reads every tracked world's player stat files and `scoreboard.dat`
  directly (no RCON) and stores only the values that changed in a SQLite database.
  Configure it with the `stats_tracking` block in `config.json`. It runs every 15
  minutes via `deploy/systemd/chronos-stats-snapshot.timer`.
* After each snapshot, `bot/derive.py` works out activity, server totals, milestones,
  firsts, badges, rivalries and the stat spotlight.
* **Tuning** lives in the `stats_tracking` block of `config.json`: tracked servers, bot
  filtering, milestone and badge thresholds, rivalry and spotlight rules, Mojang lookup
  limits, and the API's date presets, limits and cache. Every key is optional and defaults
  to the built-in value in `api/settings.py`; a bad value stops the snapshot and the API
  with an error naming the key. The API shows the values the website needs under
  `/meta.settings`.
* `api/` is a read-only FastAPI service (`deploy/systemd/chronos-stats-api.service`,
  127.0.0.1:8765) that nginx exposes at `/api/stats/` (`deploy/nginx/`).
* **Setting up the database:** see [docs/STATS_DATABASE.md](docs/STATS_DATABASE.md).
  It covers configuration, first setup, upgrades, health checks, backup and reset.
* **Importing old world backups** into the stats history:
  `tools/import_backups.py`, see [tools/README.md](tools/README.md). It adds the backups
  as earlier points on the timeline, so graphs, totals and firsts reach back years;
  firsts and milestones that fall between two points are marked `approximate`.
* `dictionaries/` holds every-scoreboard's `dictionary-<version>.json` files (1.16 to
  26.2, except 1.19.1, 1.19.3 and 1.19.4). They list the scoreboard objectives that just
  copy vanilla stats, which the snapshot and the import skip (the names of every bundled
  version count, not only the current one). The snapshot reads `dictionaries/` first and
  only fetches from GitHub when a version is missing.
* Docs: [docs/STATS_DATABASE.md](docs/STATS_DATABASE.md) (operator guide),
  [tools/README.md](tools/README.md) (backup import), [docs/STATS_API.md](docs/STATS_API.md) (the
  HTTP contract the website builds against), [docs/STATS_PLAN.md](docs/STATS_PLAN.md) (feature scope) and
  `CLAUDE.md` (full technical notes: rules, deploy order).

Run the tests with (Python 3.12 or newer):

    pip install -r requirements.txt -r requirements-dev.txt
    python -m pytest tests -q

When deploying the API on a server that already runs the bot, install only the three
API packages (`fastapi`, `uvicorn[standard]`, `orjson`) and run `bot/snapshot.py` once
before starting the API. `pip install -r requirements.txt` also works, but its exact pins
move the bot's installed packages: run it with `--dry-run` first. See `CLAUDE.md`.

## Help

If you run into any issues, please contact chezloc on discord. Or join the [Chronos Discord](https://discord.gg/VvPucVAjUS)

## Authors

- chezloc

## Commands

Every command is a hybrid command: it works as a slash command (`/ping`), by mentioning
the bot (`@Chronos ping`) and with the text prefix (`!!ping`). Which of the three are on
is set in `config.json` (`bot.slash_commands`, `bot.mention_prefix`, `bot.text_prefix`;
only the text prefix needs the Message Content intent). Slash commands are registered to
the Chronos guild only. `help` lists everything.

* Admin only (Discord administrator; `ban` needs Ban Members)
    - ban | ban a user by ID, optionally deleting their recent messages
    - boltscan | scan the SMP nether bolt network and update the website's bolt map (+ an SVG of it)
    - color | change a player's color on the SMP (scoreboard teams), or list the colors
    - execute | run a console command on a server via RCON
    - purge | delete the most recent messages in the channel
    - recap | show last week's stats recap only to you; `post` posts it to the recap channel now
      (`force` repeats a week that was already posted)
    - reload | reload all command files and re-sync slash commands
    - restart | restart a server, optionally respawning its bots afterwards
    - setstatus | change the bot's status text
    - stattransfer | move all scoreboard stats from one player to another
    - sync | sync storage, server status, forum archive and member list to the website now
    - sync_members | re-export the member directory to the website now
    - sync_status | show when each website sync last ran and when it runs next, and the
      Minecraft link check (how many members are linked, renamed accounts, broken links)
    - webserver | upload, delete or list files on the website file server
    - whitelist | add, remove or list whitelisted players (single name or a .txt file)
* Members only (member, trial member or inactive member role from `config.json`)
    - link | link your Minecraft account to your Discord account: `player` with no name then
      shows your card, and the website's member list links you to your stats page
    - region | download a region file and its entities file from a server
    - setdisplay | show a scoreboard in the SMP sidebar
    - structure | download, upload or list structure (.nbt) files on a server
* Public
    - calc | evaluate a math expression
    - compare | up to 6 players side by side (default: play time, deaths, mob kills, distance
      walked, jumps; or pick up to 5 stats), as totals or the gain over a time range
    - hardware | CPU, RAM, swap, disk and network usage of the host
    - help | list commands
    - online | which players are online on each server
    - ping | bot latency
    - player | a player's stats card: best ranks, badges, milestones, firsts and closest rival;
      no name = your own (needs `link`)
    - stats | leaderboards from player stats and scoreboards
    - status | which servers are online, and whether Main Storage is running
    - storage | count an item in Main/Dig Storage, or show the 10 most stored items
    - tps | each server's average TPS over the last 300 seconds
    - unlink | remove your Minecraft link (admins can remove anyone's)
    - worldsize | size on disk of every world, the SMP recordings and the webserver

Background jobs (no command needed): server status to the website every 5 minutes,
storage scan + forum archive every 8 hours, member directory every hour, a bolt network
scan every week (Sunday 04:00 UTC, see `docs/BOLTMAP.md`), a weekly stats recap posted to the
recap channel (Monday 10:00 UTC, `weekly_recap` in `config.json`), and crash report alerts
posted to the crash log channel as soon as a server writes one.

`player`, `compare` and the weekly recap read the stats API (`player_command.api_url`, default
`http://127.0.0.1:8765/api/stats`), so they need `chronos-stats-api.service` running. Every
option shows its default in Discord. Links are kept in `player_links.json` (not in git) and
exported with the member list. Every hour, before that export, each link's Minecraft name is
refreshed from the stats API (a rename shows up without re-linking); links to an account
the stats don't know, or held by someone without a member role, are listed in `sync_status`
(nothing is unlinked automatically; admins use `unlink @user`). The bot never pings anyone (`allowed_mentions` is off for
every message).

## Version History
* 1.0
    * Initial Release
* Stats backend
    * Change-only stats snapshots, derived achievements and the read-only stats API for the website
    * Python 3.14 support (`nest_asyncio` removed)
* Bolt map scanner
    * `/boltscan` + weekly scan of the SMP nether bolt network from region files: `boltmap.json` for the website's bolt map and a lines-only `boltmap.svg` + `boltmap.png`
* Player cards + weekly recap
    * `/player`, `/compare`, `/link`, `/unlink`: stats cards and comparisons in Discord from the stats API, self-service account links for members (also in `members.json` for the website)
    * Weekly stats recap to a channel every Monday, `/recap [post] [force]`; player lists, milestones, firsts, rivalries and the spotlight are SMP only (real players, bots filtered)
    * The bot never pings anyone
    * Linked Minecraft names refresh hourly; link health in `/sync_status`
