# `/player` Command Group Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `/player` hybrid command group (`info`, `me`, `compare`, `link`, `unlink`) that shows stats-API data as Discord embeds.

**Architecture:** Three discord-light helper modules in `Chronos-Library/` (async API client, link store, embed builders), unit-tested with pytest; one thin cog `commands/playerCommand.py` that wires them to commands and autocomplete. All data comes from the stats API over HTTP (aiohttp, already a discord.py dependency), never the DB.

**Tech Stack:** Python 3.13/3.14, discord.py 2.7 (hybrid groups, app_commands autocomplete), aiohttp, pytest.

**Spec:** `docs/superpowers/specs/2026-12-10-player-command-design.md`. API contract: `docs/STATS_API.md` (read its Units, Badges, `/player`, `/compare`, `/search`, `/meta` sections).

## Global Constraints

- `/stats` (`commands/statsCommand.py`) is not changed.
- Every reply is a `discord.Embed` with footer `Chronos™`.
- No pings, ever: the bot is built with `allowed_mentions=discord.AllowedMentions.none()` (covers every message incl. reply pings).
- Never block the event loop: HTTP via aiohttp (async), file I/O of the link store is tiny and may stay sync.
- `info`, `me`, `compare`: anyone. `link`: member / trial / inactive role only (`bot.member_role`, `trial_member_role`, `inactive_member_role`), reply "Insufficient permission" otherwise. `unlink` with a `user` argument: administrators only.
- Nothing depends on being linked; `me` without a link replies how to link.
- Config block `player_command` in `config.json` is optional; every key has a code default (the live config.json is never overwritten). Keys and defaults:
  - `api_url`: `"http://127.0.0.1:8765/api/stats"`
  - `site_url`: `"https://www.chronosmc.com"` (head thumbnails: `{site_url}/cache/heads/{uuid}.png`)
  - `player_page_url`: `""` (template with `{uuid}` / `{name}`; empty = no website link line)
  - `links_path`: `"player_links.json"` (git-ignored already)
  - `compare_default_stats`: `["minecraft:custom|minecraft:play_time", "minecraft:custom|minecraft:deaths", "minecraft:custom|minecraft:mob_kills", "minecraft:custom|minecraft:walk_one_cm", "minecraft:custom|minecraft:jump"]`
  - `timeout_s`: `10`
- Head thumbnail only when `<server.website_path>/cache/heads/<uuid>.png` exists on disk.
- Discord limits: field value ≤ 1024 chars, ≤ 25 fields, description ≤ 4096; never send an empty field value (use `—`).
- `compare` takes stats as five optional autocompleted options `stat1..stat5` (Discord can't autocomplete inside a list). Deviation from the spec's "up to 20", noted to the owner.

## Review Focus

1. A player whose `name` is `null` (≈1.6k old players): every embed shows `uuid[:8]` instead of crashing or printing "None". → Task 3 test `test_card_null_name`.
2. A brand-new or bot player with empty `stats`, `badges`, `milestones`, `firsts`, `rivals`: card still sends, no empty field values. → Task 3 test `test_card_empty_player`.
3. API down / timeout / non-JSON: command replies "Stats are unavailable right now." instead of "Something went wrong". → Task 1 test `test_unavailable_on_connection_refused`, Task 4 handler.
4. `compare` where two names resolve to the same merged player (API 400): the API's error text is shown. → Task 1 test `test_400_carries_api_message`.
5. Long `aka` lists / many badges overflow 1024 chars: truncated with `…`. → Task 3 test `test_card_truncates_long_fields`.

---

### Task 1: Stats API client + config + no-ping default

**Files:**
- Create: `Chronos-Library/statsApiLibrary.py`
- Modify: `main.py:50` (add `allowed_mentions=discord.AllowedMentions.none()` to `commands.Bot(...)`)
- Modify: `config.json` (add the `player_command` block with the defaults above)
- Test: `tests/test_player_api_client.py`

**Interfaces:**
- Produces:
  - `load_player_config(data: dict) -> dict`: `data.get('player_command')` deep-merged over `DEFAULTS` (the Global Constraints values).
  - `class StatsApiError(Exception)`: `.status: int`, `.message: str` (API's `error`, or `detail` stringified, or `f'HTTP {status}'`).
  - `class StatsApiUnavailable(Exception)`: connection refused, timeout, non-JSON body.
  - `class StatsApi(base_url: str, timeout_s: float)`: `async get(path: str, **params) -> dict` (drops `None` params, bools as `'true'/'false'`, lists joined by `,`); `async meta() -> dict` (cached 300 s); `async close()`. Owns one lazily created `aiohttp.ClientSession`.

- [ ] **Step 1: Write the failing tests** (spin up an `aiohttp.web` app on `127.0.0.1:0` inside `asyncio.run`; add `Chronos-Library` to `sys.path` in the test file)
  - `test_get_returns_json_and_encodes_params`: handler echoes query; `get('/x', a=1, b=None, c=True, u=['p','q'])` → query `{'a':'1','c':'true','u':'p,q'}`, no `b`.
  - `test_404_raises_api_error`: `{"error":"player not found"}` 404 → `StatsApiError` with `.status == 404`, `.message == 'player not found'`.
  - `test_400_carries_api_message`: 400 `{"error":"need at least 2 distinct players"}` → `.message` equals that text.
  - `test_unavailable_on_connection_refused`: base url on a closed port → `StatsApiUnavailable`.
  - `test_meta_is_cached`: two `meta()` calls → handler hit once.
  - `test_load_player_config_defaults_and_override`: `{}` → `api_url == 'http://127.0.0.1:8765/api/stats'`; `{'player_command': {'timeout_s': 3}}` → `timeout_s == 3`, other keys default.
- [ ] **Step 2: Run** `python -m pytest tests/test_player_api_client.py -q` → FAIL (module missing).
- [ ] **Step 3: Implement** `statsApiLibrary.py` and the config/main.py edits.
- [ ] **Step 4: Run** the same → PASS; `python -m pytest tests -q` → all pass.
- [ ] **Step 5: Commit** `feat(player): stats API client, player_command config, no pings`

### Task 2: Link store

**Files:**
- Create: `Chronos-Library/playerLinkLibrary.py`
- Test: `tests/test_player_links.py`

**Interfaces:**
- Produces:
  - `class LinkTaken(Exception)`: `.discord_id: str` (holder).
  - `class LinkStore(path: str)`: file shape `{"<discord id>": {"uuid": str, "name": str|None, "linked_at": int}}`; missing file = empty; corrupt file raises (never silently wiped).
    - `get(discord_id: int|str) -> dict | None`
    - `link(discord_id, uuid: str, name: str | None) -> None`: raises `LinkTaken` if another id holds `uuid`; relinking yourself replaces your entry.
    - `unlink(discord_id) -> bool`
  - Writes atomically (`path + '.tmp'` then `os.replace`). Ids stored as strings.

- [ ] **Step 1: Write the failing tests**: `test_link_and_get`, `test_relink_self_replaces`, `test_link_taken_by_other` (raises, `.discord_id == '1'`), `test_unlink_returns_false_when_absent`, `test_persists_across_instances`, `test_corrupt_file_raises` (`json.JSONDecodeError`).
- [ ] **Step 2: Run** `python -m pytest tests/test_player_links.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(player): Discord-Minecraft link store`

### Task 3: Formatting + embed builders

**Files:**
- Create: `Chronos-Library/playerFormatLibrary.py`
- Test: `tests/test_player_format.py`

**Interfaces:**
- Consumes: API response dicts (shapes in `docs/STATS_API.md`), `/meta.settings.badges`.
- Produces:
  - `display_name(name: str|None, uuid: str) -> str` (`uuid[:8]` when name is falsy).
  - `stat_label(category: str, key: str) -> str`: `('minecraft:mined','minecraft:stone')` → `'Mined · Stone'`; `('minecraft:picked_up','minecraft:oak_log')` → `'Picked up · Oak log'`; `('scoreboard','digs')` → `'Scoreboard · digs'`.
  - `format_value(category: str, key: str, value: int) -> str` per the API Units section: `walk_one_cm` 123456789 → `'1,234.6 km'`, 12345 → `'123.5 m'` (< 1 km in m); `play_time` 720000 → `'10.0 h'`; `damage_dealt` 125 → `'12.5'`; counts with thousands separators (`1234567` → `'1,234,567'`).
  - `parse_stat_arg(text: str) -> str`: returns `'category|key'`; accepts `'minecraft:mined|minecraft:stone'` as is, `'mined|stone'`, `'mined stone'` → `'minecraft:mined|minecraft:stone'`; `'scoreboard digs'` / `'scoreboard|digs'` → `'scoreboard|digs'`; bad input raises `ValueError`.
  - `badge_name(badge_key: str, badge_settings: dict) -> str`: names from the API doc's badge table, tier by position in the matching settings list (`firsts`, `top1`, `big_numbers`, `category_tiers` → I/II/III with the category noun); unknown/retired → generic family name (`'Firsts'`, `'Champion'`…); `veteran`/`regular`/`night_owl`/`overtaker` fixed names.
  - `when_text(at: int, earliest_known: int, approximate: int) -> str`: earliest_known → `'before tracking'`; approximate → `'by <t:{at}:d>'`; else `'<t:{at}:R>'`.
  - `player_card(p: dict, badge_settings: dict, head_url: str|None, page_url: str|None) -> discord.Embed`: title = display name (+ `' (bot)'` if `is_bot`); description = `also known as …` (if aka) + servers line; fields: **Best ranks** (top 5 of stats+scoreboards by `rank/of`, then larger `of`; `#rank of of · label · value`), **Badges** (comma list, scope-free), **Milestones** (latest 5 with `earliest_known == 0`, `threshold label · when`), **Firsts** (count + latest 3), **Rival** (entry with smallest `gap`: `other_name`, gap, `overtake_days` when not null). Empty section → value `—`. Each value truncated to 1024 with `…`. `page_url` → last description line `[View on chronosmc.com](url)`. Footer `Chronos™`.
  - `compare_embed(c: dict, keys: list[str], range_name: str|None, requested_from: int|None) -> discord.Embed`: one field per key in `keys` order (label), value = one line per player `name: value`, the strict maximum bolded (ties: all tied bolded, all-zero: none bolded); title `Compare` or `Compare · gain over {range}`; when `c['effective_from'] > requested_from` add `since <t:{effective_from}:d>` to the description. Footer `Chronos™`.

- [ ] **Step 1: Write the failing tests**: one test per bullet above with the exact values shown, plus `test_card_null_name` (name None → title starts with `uuid[:8]`), `test_card_empty_player` (all lists empty → every field value `'—'`, `embed.to_dict()` succeeds), `test_card_truncates_long_fields` (aka of 300 names → description ≤ 4096, every field ≤ 1024, ends `…`), `test_compare_bolds_leader_and_ties`.
- [ ] **Step 2: Run** `python -m pytest tests/test_player_format.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(player): stat formatting and player/compare embeds`

### Task 4: The `/player` cog

**Files:**
- Create: `commands/playerCommand.py`
- Modify: `CLAUDE.md` (Discord bot layout: one short `/player` paragraph: API-backed, links file, no pings, config block)

**Interfaces:**
- Consumes: everything above. Reads `config.json` at import (`player_command`, `bot.*_role`, `server.website_path`) like other cogs.
- Produces: `class player(commands.Cog)` with a plain `@commands.hybrid_group(name='player')` (no fallback; the bare text form `!!player` replies with usage); subcommands:
  - `info(name: str, scope: str = 'all', include_bots: bool = False)`
  - `me(scope: str = 'all', include_bots: bool = False)`
  - `compare(p1: str, p2: str, p3=None, p4=None, p5=None, p6=None, stat1..stat5=None, scope='all', range=None, include_bots=False)`: stats = given `parse_stat_arg` results, else `compare_default_stats`; `range` passed to `/compare`, `requested_from = now - range_presets[range]` (from `meta()`; `all` → `None`).
  - `link(name: str)`: `guild_only`, role check; `/player/<name>` → store `uuid`, `name`; refuse `is_fake` ("That's a fake player."); `LinkTaken` → "That account is already linked to someone else; ask an admin." Reply confirms with the current name.
  - `unlink(user: discord.Member = None)`: no user → own; user given → requires `ctx.author.guild_permissions.administrator`, else "Insufficient permission".
  - Autocomplete: `name`/`p1..p6` from `/search` players (`include_bots=true`, `limit=25`, choice name = player name, value = name); `stat1..5` from `/search` stats + objectives (choice name = `stat_label`, value = `'category|key'` / `'scoreboard|<objective>'`); `scope` from `meta()['scopes']`; `range` from `meta()['settings']['range_presets']` + `'all'`. Autocomplete swallows every exception and returns `[]`.
  - Every command `await ctx.defer()` first; `StatsApiUnavailable` → "Stats are unavailable right now."; `StatsApiError` 404 → "Player not found."; other `StatsApiError` → its `.message`; `ValueError` from `parse_stat_arg` → "Unknown stat `<text>`."
  - `cog_unload` closes the `StatsApi` session.

- [ ] **Step 1: Load check** — `python -c "import asyncio,discord,sys; sys.path.append('./Chronos-Library'); from discord.ext import commands; b=commands.Bot(command_prefix='!!', intents=discord.Intents.default()); asyncio.run(b.load_extension('commands.playerCommand')); print([c.qualified_name for c in b.walk_commands()])"` → prints `player`, `player info`, `player me`, `player compare`, `player link`, `player unlink`.
- [ ] **Step 2: Implement the cog** until Step 1 passes.
- [ ] **Step 3: Local smoke test against a real API**: build a small DB with the test fixtures (`tests/conftest.py` FakeWorld + one snapshot), run `python -m uvicorn api.main:create_app --factory --port 8765` against it, and call the cog's command callbacks with a stub `ctx` (records `send` kwargs) for: info by name, info unknown name (→ "Player not found."), compare 2 players default stats, compare with range `1w`, link/relink/unlink in a temp links file, API stopped (→ "Stats are unavailable right now."). Each reply is an embed with footer `Chronos™` and `to_dict()` passes.
- [ ] **Step 4: Full tests** `python -m pytest tests -q` → all pass.
- [ ] **Step 5: Commit** `feat(player): /player info, me, compare, link, unlink`

### Deploy note (for the owner, not a task)
`bash deploy/update.sh` treats `commands/` + `Chronos-Library/` as bot code (offers the bot restart). `check_config.py` will report `player_command` as MISSING: optional, defaults apply; add it only to change a value. Slash commands sync to the guild on restart.
