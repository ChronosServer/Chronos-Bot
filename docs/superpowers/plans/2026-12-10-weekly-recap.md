# Weekly Recap Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (owner chose native execution for this feature set). Steps use checkbox (`- [ ]`) syntax.

**Goal:** A weekly stats recap posted to Discord channel `1580528425033007144`, plus `/recap preview` and `/recap post`.

**Architecture:** `Chronos-Library/recapLibrary.py` holds everything testable: config defaults, week bounds + due check + state file, async data collection through `StatsApi`, embed building and message packing. `commands/recapCommand.py` is a thin cog (hourly `tasks.loop`, two admin commands, `sync_health['recap']`). `/sync_status` lists it.

**Tech Stack:** discord.py 2.7, aiohttp via `statsApiLibrary.StatsApi`, pytest; formatting reused from `playerFormatLibrary`.

**Spec:** `docs/superpowers/specs/2026-12-10-weekly-recap-design.md`

## Global Constraints
- Every embed footer `Chronos™`; never ping (global `AllowedMentions.none()` already in main.py; also pass it on `channel.send`).
- API through `StatsApi` only; no DB reads. Bots excluded (`include_bots` false).
- Config block `weekly_recap`, optional, defaults:
  `channel_id "1580528425033007144"`, `weekly_day "monday"`, `weekly_time_utc "10:00"`,
  `state_path "recap_state.json"`, `totals_scopes ["smp","cmps"]`,
  `totals_stats ["minecraft:custom|minecraft:play_time","minecraft:custom|minecraft:mob_kills","minecraft:custom|minecraft:deaths"]`,
  `active_stat "minecraft:custom|minecraft:play_time"`, `active_scope "all"`,
  `digging_objective "dig-all"`, `digging_scope "smp"`,
  `gain_stats ["minecraft:custom|minecraft:mob_kills","minecraft:custom|minecraft:aviate_one_cm","minecraft:custom|minecraft:walk_one_cm","minecraft:custom|minecraft:deaths"]`,
  `top_n 5`, `feed_max 8`, `rivalries 3`.
- Discord: ≤ 10 embeds and ≤ 6000 total chars per message; field ≤ 1024; description ≤ 4096.

## Review Focus
1. First start with no state file must not post. → `test_first_start_does_not_post`.
2. A section whose API call fails with 400 (e.g. `dig-all` missing on a scope) is dropped, the rest still posts. → `test_missing_objective_drops_section`.
3. API unreachable: nothing posted, state untouched, retried next hour. → `test_unavailable_posts_nothing`.
4. Feeds with more rows than one page: paging stops at the week start, counts are right. → `test_feed_paging_stops_at_week_start`.
5. Huge week: messages split so each ≤ 10 embeds / 6000 chars. → `test_pack_messages_limits`.

---

### Task 1: Schedule, state, packing (pure)
**Files:** Create `Chronos-Library/recapLibrary.py`; Test `tests/test_recap.py`
**Produces:**
- `load_recap_config(data: dict) -> dict` (block over `DEFAULTS`).
- `week_bounds(now: datetime, weekly_day: str, weekly_time_utc: str) -> tuple[int, int]`: the latest slot ≤ now on that weekday/time; the week reported is the 7 days ending at that slot's Monday-style midnight: `end` = slot date 00:00 UTC, `start` = end − 7 days (unix ints).
- `load_state(path) -> dict` (`{'last_week_end': int|None}`; missing/corrupt file → `None` value) and `save_state(path, last_week_end: int)` (atomic).
- `is_due(state: dict, now, day, time) -> tuple[bool, int]`: returns (due, week_end); not due when `last_week_end >= week_end`.
- `pack_messages(embeds: list[discord.Embed]) -> list[list[discord.Embed]]`.
- [ ] Tests: `test_week_bounds_monday_10` (2026-12-14 10:30 UTC → end 2026-12-14 00:00, start 2026-12-07 00:00; 2026-12-14 09:59 → previous week), `test_is_due_and_state_roundtrip`, `test_pack_messages_limits` (25 embeds of ~1500 chars → every message ≤ 10 embeds and sum(len) ≤ 6000, order kept).
- [ ] RED, implement, GREEN, commit `feat(recap): schedule, state and message packing`.

### Task 2: Data collection + embeds
**Files:** Modify `Chronos-Library/recapLibrary.py`; Test `tests/test_recap_build.py` (real API app in-process, like `tests/test_player_cog.py`)
**Consumes:** `StatsApi.get`, `playerFormatLibrary.{stat_label, key_label, format_value, display_name}`.
**Produces:**
- `async collect(api, cfg, start: int, end: int) -> dict` with keys `totals` (`{scope: [(stat, gain)]}`), `active`, `diggers` (lists of `(name, value)`), `gains` (`[(stat, name, value)]`), `milestones`, `firsts` (rows in the week, newest first), `rivalries` (rows), `spotlight` (dict or None). Each section independently: `StatsApiError` → that section empty; `StatsApiUnavailable` propagates.
- Feeds paged via `before=next` (`limit=200`, max 10 pages) until a row's `at < start`; keep `start <= at < end`, `earliest_known == 0`, `approximate == 0`.
- `spotlight_text(s: dict) -> str | None` per the API doc's sentence table.
- `recap_embeds(data: dict, cfg: dict, start: int, end: int) -> list[discord.Embed]`: header embed titled `Weekly recap · <t:start:D> – <t:end-1:D>` with totals lines; one embed per non-empty section; nothing at all → one embed "Quiet week: nothing to report.".
- [ ] Tests: `test_collect_and_embeds` (synthetic world with runs inside the week: active list order, a milestone/first in the week appears, header totals), `test_missing_objective_drops_section`, `test_quiet_week`, `test_feed_paging_stops_at_week_start` (fake api object returning 3 pages), `test_spotlight_text_templates`.
- [ ] RED, implement, GREEN, commit `feat(recap): collect the week and build the embeds`.

### Task 3: Cog + /sync_status
**Files:** Create `commands/recapCommand.py`; Modify `commands/syncCommand.py` (sync_status names + loop), `config.json` (`weekly_recap` block), `.gitignore` (`recap_state.json`), `CLAUDE.md` (short section); Test `tests/test_recap_cog.py`
**Produces:** cog `recap` with `recap_loop` (`tasks.loop(hours=1)`, restart-on-error like boltmap), `async post_week(channel, start, end) -> bool`, hybrid group `recap` with `preview` and `post` (administrator only, `app_commands.default_permissions(administrator=True)`).
- Loop: state missing → save current `week_end` without posting (log it). Due → collect, send to channel, then `save_state`; `StatsApiUnavailable` → record failure, no state change.
- [ ] Tests: `test_first_start_does_not_post`, `test_due_posts_once` (second tick posts nothing), `test_unavailable_posts_nothing` — via a `tick(now)` method the loop calls, with a stub channel and stub api.
- [ ] Load check: the cog loads and lists `recap`, `recap preview`, `recap post`.
- [ ] Full suite, commit `feat(recap): weekly recap loop and /recap commands`.
