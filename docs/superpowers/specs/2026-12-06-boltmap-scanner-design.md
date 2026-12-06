# Bolt network scanner (`boltmap.json`) — design

Status: approved by the owner, 2026-12-06; implemented and merged to `master` the same day
(see "As built" at the end for where the build differs from this text).

## Intent

The website's bolt map (`ChronosServer.github.io/boltmap.html`, `/boltmap/`) draws the SMP
nether bolt network from `/data/boltmap.json`, but nothing produces that file. The bot gets a
scanner that reads the SMP nether's region files directly (no RCON), follows the network
outward from the hub, and writes `boltmap.json` in the shape the page already reads. Success:
the map shows every bolt line connected to the hub as straight lines, with junctions, stations
and the hub where they really are, without hand edits, refreshed weekly.

## How the network is built (learned from `bolt_network_example.litematic`)

The owner's litematic (repo root, 27 sub-regions, ~213k blocks) holds a representative part of
the network including the hub. **Litematic origin in the world: (-181, 86, -1862)**, i.e.
world = litematic + origin. Every litematic coordinate below is converted to world coords.

- **Lane.** A 3-wide strip: pistons / sticky pistons, a zigzag of `powered_rail` and curved
  `rail` (alternating each block along travel), and a comparator clock underneath. Carts are
  pushed by pistons, so rail `shape`s do **not** form a followable track: never trace by shape,
  only by adjacency.
- **Line (bolt).** Two lanes, one per travel direction, rail centres **6 blocks apart**, with a
  divider (glass, decoration) between. Example: N-S line north of the hub, lanes at x=261 and
  x=267, rails at y=92.
- **Connectivity.** Treating rails (`rail`, `powered_rail`, `detector_rail`, `activator_rail`)
  that touch in any of the 26 neighbouring positions as connected, the whole litematic network
  is **one component of 14,324 rails**. Along a plain lane every rail has exactly 2 rail
  neighbours (13,784 of them).
- **Crossings.** Lanes cross each other at rail level. Where two lines meet, their 4 lanes
  cross in a small square (~9x9) of rails with 3-5 neighbours. A 90° turn, a T and an X all
  look like that; they differ only in how many line arms leave the square. Measured in the
  litematic: crossing squares of 15-20 such rails; a few 2-4-rail clusters at plain corners
  and lane ends.
- **Junction branches.** E.g. at x 261-268, z -1517/-1511 and z -1255/-1249 (y 92): the N-S
  line has a branch turning east to another bolt (owner-confirmed junctions). The litematic cuts
  the branch off, so there they look like short links across the line; in the world the branch
  continues.
- **45° bends** (to diagonal lines) are smooth: no crossing, the lane chain just changes
  direction. Diagonal lanes are a staircase of curved rails with sticky pistons.
- **Slopes ("vertical sections").** Lines change height, up or down (e.g. 1 up per 2 forward
  through the bedrock roof to a station above it). Lanes stay rail-connected across height
  changes.
- **Station module.** All 8 stations in the litematic share one module at a lane end / stub:
  about 3 `detector_rail`, 1 `activator_rail`, 2 `chest`, ~7 `hopper`, 2 `dropper`,
  1 `dispenser`, 3 `note_block`, inside a crossing-like cluster. One station also has a nether
  portal; some lines use lecterns in their clock (a lane variant, irrelevant to detection).
- **Drop-in / elevator station (a second station type, owner 2026-12-06).** At (-115, 92, 53)
  the cart drops onto the rail from above and starts there; at (-109, 92, 53) the incoming
  lane ends and the cart goes onto a slime-block elevator. No detector module. The litematic
  holds only the rail layer here (region 4 is 1 block tall), so the shaft above and the slime
  elevator are not in it: in the litematic this shows only as a line whose lanes end
  (a departing lane starting at x=-115, an arriving lane ending at x=-109).
- **Hub.** The hub centre (264, 91, -162) is the middle of the big 4-way crossing of the main
  N-S and E-W lines, with turn ramps around it. The ramps lead to elevators that push carts up
  to the hub panel / start area. The scan start (247, 92, -146) is a rail on one of those
  ramps. The hub is a crossing complex, not the detector-rail station module.

## Goals

- Admin-only `/boltscan` (hybrid command, `administrator=True`) starts a scan in the background
  and reports the result; plus an automatic scan **weekly**.
- Crawl from the start block through touching rails only; read only chunks the network passes
  through.
- Output exactly the JSON the page reads (below): straight segments in 8 compass directions,
  junctions with a connection count, stations, the hub station, total length, progress.
- Testable without a server: the detection runs on the litematic in tests.
- An **SVG of the network** for animating in DaVinci Resolve (lines drawing outward from the
  hub), and data that lets the website do the same animation later (owner, 2026-12-06).

## Non-goals

- Lines not rail-connected to the start block are **not** found (owner, 2026-12-06).
- The hub elevators, panel and start area are not mapped (the crawl ends where rails end).
- No station names, no lane-level drawing, no turn markers (see Turns), no website changes
  in this work (the page's load animation comes later, in the website repo; this work only
  provides `hub_distance` for it).
- No history of past scans.

## Anti-goals (would be a failure even if it "works")

- A fake junction where a line just continues (e.g. a 2-arm collinear cluster).
- Wobbly lines: segments must be exactly straight (axis or 45°).
- Double lines: the two lanes of a line must be drawn as one line.
- Blocking the bot's event loop, or a scan error wiping the last good `boltmap.json`.
- Reading all ~900 region files within the 7,500 radius.

## Constraints

- Python 3.14 on the server, discord.py hybrid-command conventions (CLAUDE.md "Discord bot
  layout"): every reply an Embed with footer `Chronos™`, heavy work in `asyncio.to_thread`,
  every command answers, config read at import with a relative path.
- World: `server.smp_path` + `server.smp_world_name`. The current layout keeps dimensions under
  `<world>/dimensions/minecraft/<dim>/region` (the storage command uses
  `dimensions/minecraft/overworld/region`); the nether is expected at
  `dimensions/minecraft/the_nether/region`. **Verify on the server** (via `TEMP_INFO.md`) before
  relying on it; the path is a config key either way.
- Chunk format: current (26.x) chunk NBT: `sections[]` with `Y` and
  `block_states{palette, data}`, packed longs that don't span entries (1.16+), bits per entry =
  max(4, ceil(log2(len(palette)))); a section with a 1-entry palette has no `data`. Region
  chunks may be zlib/gzip (the `nbt` library's `RegionFile`) or, if the server enables it, LZ4;
  an unsupported compression must fail that chunk loudly, not silently drop it.
- The server is live while scanning: read region files read-only, in place. A chunk that fails
  to parse (mid-save) is retried once after a short wait, then counted in `chunks_failed` and
  skipped; the scan still completes.
- `/data/boltmap.json` is already in the nginx whitelist (website repo CLAUDE.md).
- The page hardcodes `CENTER_X = 264, CENTER_Z = -162, SCAN_RADIUS = 7500`; keep the scanner's
  hub centre and max radius in step with those defaults.

## Approaches (owner picked A, 2026-12-06)

- **A. Rail crawl (chosen).** Start at the start block, flood through 26-neighbour touching
  rails, then derive lanes → lines → junctions/stations from the rail graph. Cost scales with
  the network, not the area; handles diagonals, slopes and lane variants uniformly. Limit:
  anything joined only through non-rail parts is not followed (wanted at the hub elevators).
- B. Lane-pattern matching over every chunk in the radius: finds disconnected lines (not
  wanted), ~900 region files per scan, brittle to variants / diagonals / slopes.
- C. Rasterise rails top-down and fit lines: same full-area cost, loses height, fuzzy
  junctions.

## Design

### Where it lives

- `boltmap/` (new plain-Python package at the repo root, no discord imports):
  - `world.py`: block source over region files (chunk cache, section decode, block-entity
    lookups not needed: block states suffice).
  - `crawl.py`: the rail flood fill.
  - `analyze.py`: rails → clusters → lanes → lines → segments/junctions/stations.
  - `output.py`: the JSON document.
  - A `BlockSource` interface (`block_at(x, y, z) -> (name, props) | None`) so tests use a
    litematic-backed source (litematic decode in the tests' helper, with the origin offset).
- `commands/boltmapCommand.py`: the cog: `/boltscan`, the weekly loop, progress writes,
  atomic JSON write (reuse `syncCommand.write_json_atomic` or an equivalent), the crash-restart
  pattern of `syncCommand`'s loops, and an entry in `/sync_status` (bot.sync_health key
  `boltmap` + the loop's next run).
- `config.json`: a new `bolt_map` block (all optional, defaults in code):
  ```json
  "bolt_map": {
    "server": "smp",
    "dimension_dir": "dimensions/minecraft/the_nether/region",
    "start": [247, 92, -146],
    "hub_center": [264, 91, -162],
    "hub_radius": 40,
    "max_radius": 7500,
    "weekly_day": "sunday",
    "weekly_time_utc": "04:00",
    "max_rails": 3000000,
    "timeout_minutes": 60
  }
  ```

### 1. Crawl

- BFS over rail blocks from `start` (must itself be a rail, else fail: "start block is not a
  rail"). Neighbours: the 26 positions around a rail.
- Chunks are loaded on demand from their region file and decoded once; only sections are kept
  as compact arrays. LRU bound on decoded chunks (the BFS frontier is local, so a few thousand
  chunks in memory at most). Unloaded/never-generated chunks = no blocks.
- While a chunk is decoded, also record positions of the station-module blocks (`chest`,
  `hopper`, `dropper`, `dispenser`) so station detection needs no second pass.
- **Bolt-rail filter** (other rail systems sometimes touch the lanes, owner 2026-12-06). A
  *bolt rail* has a piston, sticky piston or piston head within 2 blocks horizontally and
  1 vertically (measured on the litematic: 14,231 of 14,366 rails, 99.1%; the rest sit in
  station modules, crossings and one slope lane). The crawl walks through piston-less rails
  too, but a run of piston-less rails is kept only if it leads back to bolt rails or contains
  a station module (detector + activator rails); a piston-less branch that dead-ends is
  dropped, so a touching farm/storage line never becomes a fake line or terminus station.
  Exploration of one piston-less run stops after 256 rails (dropped as non-bolt), so a big
  foreign system can't eat the scan. Dropped rails are counted in `summary.foreign_rails`.
- Rails farther than `max_radius` (horizontal) from `hub_center` are not expanded (recorded as
  `clipped` in the summary). `max_rails` and `timeout_minutes` abort with an error (old file
  kept).
- Progress callback every ~5 s: rails found so far (`progress.blocks_found`).

### 2. Graph and clusters

- Degree = number of rail neighbours. "Hot" rails: degree ≥ 3.
- Cluster hot rails by single linkage (horizontal distance ≤ 10, the measured crossing square
  is ~9). Each cluster's footprint = its rails' bounding box grown by 3.
- Everything within `hub_radius` of `hub_center` (horizontal) is one **hub cluster** regardless
  of degree.

### 3. Lane pieces and arms

- Remove cluster rails; the remaining rails form chains (degree ≤ 2). Each chain runs between
  two clusters, or a cluster and a dead end, or two dead ends.
- **Short single lanes** between clusters (turn ramps inside a junction complex, e.g. the
  ramps around the hub and the turn ramps at junctions) are absorbed: a chain shorter than
  ~64 rails whose both ends touch clusters within ~64 blocks merges those clusters into one
  **junction complex**. Exact thresholds tuned on the litematic.
- **Pair lanes into lines:** two chains leaving the same complex(es) that are parallel (same
  snapped direction) with centres 5-8 blocks apart are one line; its centreline is the midpoint
  of the pair. An unpaired long chain is still drawn as a line (one lane broken or a single-lane
  spur) and counted in the summary as `single_lane`.
- A complex's **arms** = lines leaving it, grouped by direction.

### 4. Classification

| Complex | Rule |
|---|---|
| Hub | the hub cluster: one station `is_hub: true` at `hub_center`; its arms end at it |
| Station (module) | contains or touches (≤ 8 blocks) ≥ 2 `detector_rail` and ≥ 1 `activator_rail` and ≥ 1 chest/hopper. Position = the module's centroid |
| Station (terminus) | **every line end is a station** (owner, 2026-12-06): a line whose lanes end (dead-end rails of both lanes, or of a single-lane spur, within ~16 blocks of each other), e.g. the drop-in start + slime-elevator end at (-115, 92, 53). Position = midpoint of the lane ends. Exception: an end caused by `max_radius` clipping is not a station (counted in `summary.clipped`) |
| Junction | not a station, and ≥ 3 arms, or 2 arms that aren't collinear (a 90°/45° turn) |
| Pass-through | 2 collinear arms, not a station: dissolved, the line continues through it |

- **Turns:** stored as junctions with `connections: 2` (no separate marker on today's page, as
  its legend has none; a future page could style 2-connection junctions differently).
- Junction position = the least-squares intersection of its arms' centrelines, rounded;
  falls back to the cluster centroid. `y` = median rail y of the cluster.
- `connections` = number of arms.

### 5. Straight segments

- Each line's centreline (node to node) is simplified (Douglas-Peucker, tolerance ~2 blocks)
  into runs; each run is snapped to the nearest of 8 directions (N, NE, E, SE, S, SW, W, NW;
  north = -z) and made exactly straight: axis runs share one x or z, diagonal runs have
  |dx| = |dz|. Consecutive runs meet at a shared corner point (that corner is a 45° bend: no
  marker, just two segments).
- Each run is one segment; segments end at junction/station/hub positions, so lines visibly
  meet the markers.
- `type`: `diagonal` for 2-letter directions; `vertical` when |Δy| ≥ 8 and |Δy| ≥ length/4
  (up or down alike; it is a label + dashed style on the top-down map); else `straight`.
- `length` = horizontal Euclidean length rounded to a whole block. `total_length` = the sum.

### 6. Output: `<website_path>/data/boltmap.json`

Fields the page reads (keep exactly):
```json
{
  "segments": [
    {"type": "straight|diagonal|vertical", "direction": "N|NE|...", "length": 312,
     "start": {"x": 264, "y": 92, "z": -1600}, "end": {"x": 264, "y": 92, "z": -1912}}
  ],
  "junctions": [{"x": 264, "y": 92, "z": -1514, "connections": 3}],
  "stations": [{"x": 264, "y": 91, "z": -162, "is_hub": true}, {"x": 29, "y": 91, "z": -755, "is_hub": false}],
  "total_length": 123456,
  "progress": {"complete": true, "blocks_found": 210000}
}
```
Extra fields (ignored by today's page): `segments[].hub_distance` = network distance in
blocks from the hub to the segment's start along the drawn lines (shortest path), with
`start` always the end nearer the hub, so a later page can draw segments outward in
`hub_distance` order; `generated_at` (ISO UTC),
`scan_seconds`, `summary` {`rails`, `chunks_read`, `chunks_failed`, `clipped`, `single_lane`,
`dead_ends`}. No `waypoints` (every segment is one straight run).

- During a scan the file is rewritten every ~5 s with the **previous** scan's
  segments/junctions/stations (or empty ones on the first scan) and
  `progress: {complete: false, blocks_found: N}`; the page polls while incomplete.
- On success: the full document with `complete: true`, atomic write (temp + `os.replace`).
- On failure: the previous document is restored with `complete: true` (so the page doesn't
  poll forever), the error is logged and reported.

### 6b. SVG: `<website_path>/data/boltmap.svg`

For DaVinci Resolve (Fusion imports SVG paths as shapes that can be animated with "write on")
and for anyone wanting a vector picture of the network.
- Written with the JSON after every successful scan (atomic), and attached to the `/boltscan`
  result in Discord (size-checked against `guild.filesize_limit`). Needs a new entry in the
  site's nginx `/data/` whitelist only if it should be public (owner's call at deploy; the
  Discord attachment works regardless).
- Plain, importer-friendly SVG: absolute coordinates, `M`/`L` path commands only, no
  transforms, no CSS classes, no `<use>`, no text, no background. `viewBox` = the network's
  bounding box + margin, **1 unit = 1 block**, x right = east, y down = south (= world z), so it
  matches the top-down map.
- **Lines only** (owner, 2026-12-06): no markers, no hub, no text, no names visible. One
  group `lines` holding the drawn network split into **branches**: walking outward from the
  hub, a branch is one continuous path from the hub or a junction to the next
  junction/station, always drawn **away from the hub** (so "write on" grows outward). Paths are
  ordered by `hub_distance`, and each path's (invisible) `id` carries it:
  `line-00420-d001234` (index, distance), because Fusion keeps names but not custom
  attributes. Stroke only, round joins/caps.
- Each path's write-on start = its id's distance / speed; a short how-to goes in
  `docs/BOLTMAP.md`. The owner will try it in DaVinci later (months out), so no DaVinci check
  gates the rollout.

### 7. Running

- `/boltscan` (admin): if a scan is running, answer "already running"; else defer, reply
  "Scanning..." and post an Embed when done: rails, segments, junctions, stations, total
  length, chunks failed, time; or the error.
- Weekly: a `tasks.loop` that checks hourly and runs when the last successful scan (kept in
  `sync_state.json`, key `boltmap_last_ok`) is ≥ 7 days old and it is past
  `weekly_day`/`weekly_time_utc`; this survives bot restarts. Same crash-restart handler as the
  sync loops; shows in `/sync_status`.
- One `asyncio.Lock` so the command and the loop never scan at once. The whole scan runs in
  `asyncio.to_thread`; progress writes happen from the thread (file I/O only).

### 8. Tests (`tests/test_boltmap_*.py`, no network, no server)

- Section decoding on hand-built chunk NBT (palette sizes 1, 16, 17, 256; bit packing).
- A litematic-backed `BlockSource` (`tests/fixtures/bolt_network_example.litematic`, the
  owner's file, offset (-181, 86, -1862)); start (247, 92, -146):
  - one component, every litematic rail reached;
  - the hub station at (264, 91, -162);
  - the 8 detector-module stations at their world positions (computed in the test from the
    litematic, not hardcoded guesses);
  - the crossings found in the litematic (main N-S × E-W lines, the T's, the 90° corners) as
    junctions with the right `connections`; the cut-off branches at z -1517/-1511 and
    -1255/-1249 are **not** junctions in the litematic (their branch is missing there);
  - every segment exactly straight in its direction; no two segments drawn for one line
    (no parallel segments ~6 apart).
- SVG: parses as XML, uses only `M`/`L`, every branch starts nearer the hub than it ends,
  ids sorted by distance, nothing but `<path>`s inside `lines`.
- Small synthetic networks (a straight line, an L, a T, an X, a 45° bend, a slope down) built
  through the same `BlockSource` interface.

### 9. Rollout

1. Owner checks the nether region path on the server (command in `TEMP_INFO.md`).
2. Deploy via `update.sh` (bot code → it offers to restart the bot).
3. Owner runs `/boltscan`, checks the map against the world, reports wrong spots.
4. The weekly loop then keeps it fresh.

## Owner answers (2026-12-06)

1. Every line end is a station.
2. Other rail systems sometimes touch the bolt lanes: handled by the bolt-rail filter (Crawl).
3. Lines don't cross over/under each other without joining: plain 26-neighbour adjacency
   stays. Diagonal junctions weren't ruled out: the clustering must not assume arms are
   axis-aligned (arms are grouped by snapped 8-way direction).

## Builder's calls (made in the design, owner can override)

- If the bot dies mid-scan, the cog restores the previous `boltmap.json` with `complete: true`
  on startup (else the page polls forever).
- A failed scan restores the previous file **with its old timestamp** (`os.utime`), so the
  page's "Scanned X ago" stays honest.
- The weekly scan's result is logged to the console and shown in `/sync_status`; not posted
  to a channel.

## Left to the builder

Exact clustering / merge / pairing thresholds (tune on the litematic, then on the first live
scan), module and function names, LRU size, the litematic decoder for tests, Embed wording.

## As built (2026-12-06)

Where the implementation differs from the text above (each was a recorded decision):
- **Lane pairing range 3..16**, not 5-8: the litematic's wide diagonal has lanes ~14 apart.
- **Station machinery filter:** a piston-less piece is kept when it has a detector **or** an
  activator rail and is ≤ 64 rails (a module's detector and activator rails are separate
  pieces); bridges are kept when their attachment points span > 8 blocks.
- **Foreign spurs:** the 2-3 foreign rails kept beside a lane's pistons are pruned in
  `analyze` (dead-end plain-rail branches ≤ 4 long, plus the bump rail they hang from).
- **Unpaired dead-end lanes < 16 rails** are dropped as stubs; a complex with one line arm
  is a terminus station (the drop-in station is found this way).
- **Unreadable chunks:** a line cut by one ends without a station.
- **Junction position:** centroid of the complex's largest crossing cluster (not a
  least-squares intersection); pass-through merging runs to a fixed point.
- **Station modules** are found after the crawl (detector/activator rails + a chest/hopper
  looked up within 8), not while decoding.
- **Simplification is 3D** (tolerance 2), so climbs keep their own vertices; vertex steps are
  split into an axis piece + a 45° piece (1-3 block elbows can appear at node ends).
- **Weekly state** lives in `boltmap_state.json` (`last_ok`, `last_attempt`), not
  `sync_state.json`; a failed weekly scan is retried at most once a day.
- **Chunk cache:** 512 chunks, sections unpacked lazily into compact arrays.
- **Timeout:** the deadline covers crawl and analysis; the cog holds its lock until the scan
  thread ends (no `wait_for`).
- **SVG:** lines only (owner), as described in 6b.
