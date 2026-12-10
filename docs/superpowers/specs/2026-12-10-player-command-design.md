# `/player` command group: design (2026-12-10)

Short design, approved by the owner in conversation.

## Why
Anyone in the Discord can look up a player's stats (or their own) and compare players,
with the same rules as the website: bots, slur filter, merged alts, former names.

## Commands (new cog `commands/playerCommand.py`, hybrid group `player`)
```
/player info <name> [scope] [include_bots]        anyone
/player me [scope] [include_bots]                 anyone (needs a link, else explains /player link)
/player compare <p1> <p2> [p3..p6] [stats] [scope] [range] [include_bots]   anyone
/player link <mc name>                            member / trial / inactive role only
/player unlink [user]                             own link; admins may unlink anyone
```
`/stats` stays exactly as it is (owner's decision).

## Decisions
- **Data from the stats API** (`127.0.0.1:8765`, a config key), never the DB directly, so the
  website's participant rules apply unchanged. API down / timeout → "Stats unavailable" reply.
  HTTP calls are async (never block the loop). 404 → "Player not found" (also slur-filtered).
- **Embeds, not images** (owner). Footer `Chronos™` as everywhere.
- **`info` / `me` card:** head (`cache/heads/<uuid>.png` served by the site, as thumbnail;
  none when missing), name, `aka`, bot label if `is_bot`, servers; 5 best ranks (`rank/of`),
  badges (display names from the API doc's badge table), latest 5 milestones + firsts
  (`earliest_known` / `approximate` worded as the API doc says), nearest rival, a link to the
  website player page (URL template = config key).
- **`compare`:** one embed, one row per stat, one value per player, leader in bold. Stats typed
  with autocomplete from `/keys` (up to 20). No stats given → a default set (config key):
  play time, deaths, mob kills, distance walked, jumps. `range` (`1w`, `1m`, ...) shows change
  over that period instead of totals.
- **Links:** `player_links.json` (repo root, git-ignored), atomic write (temp + `os.replace`).
  One MC account per Discord user; an account linked by someone else is refused; `link`
  checks the name resolves in the API and stores the uuid (renames keep working). Only the
  member roles may link. Nothing depends on being linked.
- **No pings, ever** (owner): every message sent with `AllowedMentions.none()`.
- Name autocomplete via `/search`.

## Not doing
Rendered images or charts, any change to `/stats`, any ping, verification beyond the role.

## Left to the builder
Embed layout details; number/unit formatting per the API doc's units table; exact config key
names; caching of autocomplete results.

## Next
The weekly recap (channel `1580528425033007144`) gets its own design.

## Revision (2026-12-10, owner, after first use)
- Layout changed to `/player [name]` (no name = your linked account; replaces `info` and
  `me`), `/compare`, `/link`, `/unlink`. Discord can't give one slash command both its own
  options and subcommands, so these are separate commands.
- Every optional option states its default in its description.
- The card shows the highest badge tier per family and server, with servers grouped.
- `members.json` carries each member's linked account (`minecraft: {uuid, name}` or null), so
  the website's member list can link to the player page.
- API: `/player` lists dated milestones before the "before tracking" ones (the card showed
  none: seeded rows, stamped with the first live run, filled the 50).
