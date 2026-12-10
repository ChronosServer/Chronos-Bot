# Bolt map scanner

Reads the SMP nether's region files directly (no RCON), follows the bolt network from the
hub and writes what the website's bolt map (`/boltmap/`) draws. Design:
`docs/superpowers/specs/2026-12-06-boltmap-scanner-design.md`.

## Running it
- `/boltscan` (admin only, also `!!boltscan`): scans now and posts the result with
  `boltmap.svg` and `boltmap.png` attached.
- Weekly: the cog checks every hour and scans when no scan succeeded since the last
  `weekly_day` + `weekly_time_utc` slot (default Sunday 04:00 UTC); a failed weekly scan is
  retried at most once a day. Survives restarts (last success and last attempt in
  `boltmap_state.json`, repo root, git-ignored).
- `/sync_status` shows the last scan (`boltmap`) and the loop.
- A scan takes the old map's place only when it succeeds. While it runs, `boltmap.json`
  carries the old map with `progress.complete: false` (the page shows "Scanning…"). On a
  failure, or a bot restart mid-scan, the previous file comes back with its old timestamp.

## Files (in `<server.website_path>/data/`)
| File | What |
|---|---|
| `boltmap.json` | read by the page: `segments`, `junctions`, `stations`, `total_length`, `progress`; plus `segments[].hub_distance`, `generated_at`, `scan_seconds`, `summary` |
| `boltmap.svg` | lines only, for video: one `<path>` per branch, drawn away from the hub |
| `boltmap.png` | the same lines as a picture: transparent background, line colour `#ebe8e6`, north up, longest side 4096 px (~0.6 px per block on today's network) |
| `boltmap.json.prev` | the previous map, only while a scan runs |

`boltmap.json` is in the site's nginx `/data/` whitelist; `boltmap.svg` and `boltmap.png` may
not be (add them to that regex only if they should be public; the Discord attachments work
regardless). Each scan overwrites `boltmap.png`: a `boltmap.png` there from before
2026-12-06 (not written by this bot) is replaced.

`summary`: `rails` (rails kept), `chunks_read`, `chunks_failed` (unreadable chunks, skipped:
mid-save or LZ4-compressed; a line cut by one ends there without a station), `clipped` (rails at the `max_radius` edge), `single_lane` (lines
drawn from one lane only: a lane broken or a single-lane spur), `foreign_rails` (rails of other
rail systems touching the network, left out).

## Config (`config.json` `bolt_map`, every key optional)
| Key | Default | |
|---|---|---|
| `server` | `smp` | which `server.<key>_path` / `_world_name` |
| `dimension_dir` | `dimensions/minecraft/the_nether/region` | relative to the world folder |
| `start` | `[247, 92, -146]` | a rail on a hub ramp; the crawl starts here |
| `hub_center` | `[264, 91, -162]` | everything within `hub_radius` is the hub station |
| `hub_radius` | `40` | |
| `max_radius` | `7500` | rails farther from the hub are not followed (the page's scan area) |
| `max_rails` | `3000000` | a scan finding more stops with an error |
| `timeout_minutes` | `60` | |
| `weekly_day`, `weekly_time_utc` | `sunday`, `04:00` | |

## How the network is recognised
- Rails (`rail`, `powered_rail`, `detector_rail`, `activator_rail`) that touch (26
  neighbours) are connected. Rail shapes are ignored: carts are piston-pushed.
- A bolt rail has a piston within 2 blocks. Piston-less pieces are kept only when they join
  bolt rails far apart, or are small pieces with detector/activator rails (station modules);
  other touching rail systems are left out.
- Rails with 3+ rail neighbours form crossing clusters (lanes cross there). The two lanes of
  a line (6 apart on straights, ~14 on the wide diagonals) are paired into one centreline.
- A cluster where lines meet: hub (near `hub_center`), station (detector + activator rails
  with a chest/hopper), pass-through (2 opposite lines: dissolved), junction (anything else;
  `connections` = lines meeting, 2 = a turn). Every line end is a station (the drop-in /
  slime-elevator kind), except ends at `max_radius`. A short single-lane piece between two
  stations is part of a station (a cart-return loop) and
  is dropped, with any station it leaves without a line.
- Lines become straight segments in 8 directions (`N` = -z). `vertical` = rises or drops at
  least 8 blocks and at least 1 per 4 along (the page draws every type the same colour since
  2026-12-10; only the tooltip names it).
- Straightening (`boltmap/geometry.py`, owner 2026-12-10: clean turns, no small elbows): each
  simplified piece is snapped to one direction and one offset (a whole line), pieces shorter
  than `MIN_RUN` (5) are dropped, and corners sit where neighbouring lines cross. A junction
  sits where its arms' lines cross (the crossing most arms pass through); a station is slid
  onto its line (its detector/activator rails are on one lane, a few blocks off centre); a line
  whose last few blocks bend at a crossing goes straight into the node instead. A line that doesn't
  run through its junction (it shifts sideways across the crossing) ends where it crosses a
  junction line, instead of getting a connector piece to the marker.

Tuning constants are at the top of `boltmap/analyze.py` and `boltmap/crawl.py`. Tests run the
whole scanner on the owner's schematics (`bolt_network_example.litematic`, origin
(-181, 86, -1862), and `bolt_network_example_2/_3/_4.json.gz`, origin (264, 124, -162),
stored as only rails, pistons, chests and hoppers). They are world data: they live in the
git-ignored `private/fixtures/` on the dev machine only, never pushed; without them those
tests skip.
`python -m pytest tests/test_boltmap_*.py` checks a change.

## The page (`ChronosServer.github.io/boltmap.html`)
Draws `segments` start to end in one colour whatever their `type` (owner, 2026-12-10; the
tooltip names straight / diagonal / vertical; the legend has one "Bolt line" entry), with round
line caps so corners join.
Junctions and stations sit exactly on the line ends, so markers line up without any offset.

## Animating the SVG in DaVinci Resolve
Paths are named `line-<index>-d<distance>`, where distance = blocks along the network from
the hub to where the path starts, and every path is drawn starting at its hub end. In Fusion,
import the SVG (each path becomes a shape), animate each shape's write-on end from 0 to 1, and
delay each one's start by `distance ÷ speed` (e.g. at 500 blocks/s, `d001500` starts at 3 s),
so the network grows outward from the middle at an even speed.
