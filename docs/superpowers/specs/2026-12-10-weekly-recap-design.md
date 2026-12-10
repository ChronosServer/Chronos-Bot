# Weekly recap: design (2026-12-10)

Short design, approved by the owner ("do whatever you think, I trust you").

## Why
Make the stats visible in Discord every week and give people something to react to:
mostly celebrating players, headed by a short server-wide summary.

## What
Every Monday 10:00 UTC the bot posts a recap of the past week (Monday 00:00 → Monday 00:00
UTC) to channel `1580528425033007144`:
1. **Header:** week dates; per scope (`smp`, `cmps`) the week's gain in a few whole-server
   totals (play time, mob kills, deaths).
2. **Most active:** top 5 by play-time gain (scope `all`).
3. **Top diggers:** top 5 by `dig-all` gain on SMP.
4. **Biggest gains:** the #1 gainer of each configured stat (mob kills, elytra distance, walked
   distance, deaths).
5. **Milestones this week:** newest first, up to 8, "+N more".
6. **Firsts this week:** up to 8, "+N more".
7. **Rivalries to watch:** 3 soonest overtakes.
8. **Did you know?** one spotlight fact.

Bots excluded and slur-filtered players never shown (the API's defaults). Names are plain
text; the bot never pings (`AllowedMentions.none()`, already global). Empty sections are
dropped; a week with nothing at all posts one "Quiet week" line.

## Decisions
- **Built in the bot from the existing stats API** (the `/player` client + formatting); no
  API or website change. Rejected: a new `/recap` API route (heavier, the site doesn't need
  it); a rendered image (loses text/links, as decided for `/player`).
- Exact week bounds via `from`/`to`, so a late or repeated post shows the same week.
- Loop checks hourly (like the bolt map); state file `recap_state.json` (git-ignored) holds
  the last posted week. **First start without a state file posts nothing** and waits for the
  next Monday (no surprise post at deploy time). API down → retry next hour. Listed in
  `/sync_status`.
- Admin commands: `/recap preview` (only you see it, slash; text form posts to the channel
  you typed in), `/recap post` (posts last week's recap to the recap channel now, and marks
  it posted).
- Discord limits: ≤ 10 embeds and ≤ 6000 chars per message, so embeds are packed into as
  many messages as needed.
- Optional `weekly_recap` config block; every key has a default (live config.json untouched).

## After review (2026-12-10)
- Rivalries and the spotlight fact are read when posting (the API has no "as of" for them),
  so a late post shows them as of then; the rest is exactly the week.
- A failed Discord send never repeats a partly posted week; any error keeps the hourly pace.
- (Revised 2026-12-10, owner: one command `/recap [post] [force]`, no options = preview; player
  lists, milestones, firsts, rivalries and the spotlight read SMP only, `feed_scope`.)
- `/recap preview` / `/recap post` use the last finished week (also on Monday before 10:00);
  `post` refuses a week already posted unless `force`.
- Known, not fixed: a server whose first tracked row falls inside the week counts its whole
  total as that week's gain in the header (needs an API change; rare).

## Not doing
Badges earned this week (needs a new API feed), per-hour activity, charts.
