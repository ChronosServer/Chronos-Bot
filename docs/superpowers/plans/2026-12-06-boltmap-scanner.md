# Bolt Network Scanner Implementation Plan

> **Status:** executed 2026-12-06 and merged to `master`. Deviations are listed in the spec's
> "As built" section.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A bot scanner that crawls the SMP nether bolt network from the hub through region files and writes `boltmap.json` (for the website's bolt map) and a lines-only `boltmap.svg`, by admin command and weekly.

**Architecture:** A plain-Python package `boltmap/` (no discord imports) does everything testable: region/chunk decoding behind a `BlockSource` interface, a rail flood fill, graph analysis (clusters → lanes → lines → junctions/stations → straight segments), and the JSON/SVG writers. A thin cog `commands/boltmapCommand.py` runs it in a thread for `/boltscan` and a weekly loop. Tests run the whole analysis on the owner's litematic through a litematic-backed `BlockSource`.

**Tech Stack:** Python 3.13 local / 3.14 server, `nbt==1.5.1` (already a dependency, NBT parsing only), discord.py hybrid commands, pytest.

**Spec:** `docs/superpowers/specs/2026-12-06-boltmap-scanner-design.md` (read it first; this plan argues from it).

## Global Constraints

- Litematic origin in the world: **(-181, 86, -1862)**; world = litematic + origin.
- Defaults: start **(247, 92, -146)**, hub centre **(264, 91, -162)**, `hub_radius` **40**, `max_radius` **7500**, `max_rails` **3000000**, `timeout_minutes` **60**, weekly **sunday 04:00 UTC**, server `smp`, `dimension_dir` **`dimensions/minecraft/the_nether/region`** (relative to `<smp_path>/<smp_world_name>`).
- Rails = `rail`, `powered_rail`, `detector_rail`, `activator_rail` (names compared without the `minecraft:` prefix everywhere).
- Adjacency = the 26 neighbouring positions. Never trace by rail `shape`.
- Bolt rail = a `piston` / `sticky_piston` / `piston_head` within 2 blocks horizontally (Chebyshev) and 1 vertically. Piston-less runs kept only if they reach a bolt rail again or contain a station module; one run explored at most **256** rails.
- Station module = ≥ 2 `detector_rail` + ≥ 1 `activator_rail` + ≥ 1 `chest`/`hopper` within 8 blocks. **Every line end is a station**, except ends caused by `max_radius` clipping.
- Directions: `N` = -z, `E` = +x; 8-way strings `N NE E SE S SW W NW`. Segment `type`: `diagonal` for 2-letter directions; `vertical` when |Δy| ≥ 8 and |Δy| ≥ length/4; else `straight`. `length` = horizontal Euclidean, rounded.
- JSON keys the page reads must stay exactly: `segments[].{type,direction,length,start{x,y,z},end{x,y,z}}`, `junctions[].{x,y,z,connections}`, `stations[].{x,y,z,is_hub}`, `total_length`, `progress.{complete,blocks_found}`. No `waypoints`.
- SVG: **lines only** (no markers, no text, no names visible); `M`/`L` only; no transforms/CSS/`<use>`/background; 1 unit = 1 block, x = world x, y = world z; one `<g id="lines">`; each path `id="line-{index:05d}-d{hub_distance:06d}"`, drawn away from the hub, ordered by `hub_distance`.
- Bot conventions (CLAUDE.md): every reply an Embed with footer `Chronos™`; heavy work in `asyncio.to_thread`; every command answers; config read at import with a relative path; file sizes checked against `guild.filesize_limit`.
- Tests never read the repo's `config.json`; `boltmap/` takes a config dict.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Start block isn't a rail** (moved/broken hub ramp): scan fails with "start block is not a rail at x y z", the old map stays. Test in Task 3.
2. **A chunk that can't be read** (mid-save, LZ4-compressed, corrupt): that chunk is counted in `chunks_failed`, the scan finishes. Test in Task 2.
3. **Bot restarts mid-scan** (file left at `complete: false`): the cog's startup restores the previous file; the page stops polling. Test in Task 8 (`recover_incomplete`).
4. **A foreign rail line touching a lane** (piston-less farm line): not on the map, no fake terminus station. Test in Task 3.
5. **A scan that exceeds `max_rails` / timeout**: error, old file restored with its old mtime. Test in Task 8.

---

## File Structure

| Path | Responsibility |
|---|---|
| `boltmap/__init__.py` | empty |
| `boltmap/config.py` | `BoltConfig` dataclass + `load_bolt_config(cfg)` (defaults, validation, region dir) |
| `boltmap/blocks.py` | `Pos`, `Block`, `BlockSource` protocol, name constants |
| `boltmap/world.py` | region file reader, section decode, `RegionSource` (chunk LRU, retry, counters) |
| `boltmap/crawl.py` | `crawl(...) -> CrawlResult` (flood fill + bolt-rail filter + clipping) |
| `boltmap/analyze.py` | rails → clusters/complexes → lanes → lines → classified nodes (`Network`) |
| `boltmap/geometry.py` | lines → straight 8-way segments, types, lengths, `hub_distance`, orientation |
| `boltmap/output.py` | `build_document(...)`, `render_svg(...)` |
| `boltmap/scan.py` | `run_scan(...)` orchestration, progress/restore file handling, `is_due(...)` |
| `commands/boltmapCommand.py` | cog: `/boltscan`, weekly loop, sync_health |
| `commands/syncCommand.py` | `/sync_status` lists `boltmap` + its loop |
| `config.json` | `bolt_map` block at defaults |
| `tests/boltmap_helpers.py` | `LitematicSource`, `DictSource`, region-file writer for tests |
| `tests/fixtures/bolt_network_example.litematic` | copy of the owner's file |
| `tests/test_boltmap_*.py` | tests per module |
| `docs/BOLTMAP.md`, `CLAUDE.md` | operator notes, DaVinci how-to, layout section |

Shared types (defined in Task 1, used everywhere):
```python
Pos = tuple[int, int, int]                 # (x, y, z) world
Block = tuple[str, dict[str, str]]         # ("powered_rail", {"shape": "east_west", ...}), no "minecraft:"
class BlockSource(Protocol):
    def block_at(self, x: int, y: int, z: int) -> Block | None: ...   # None = air / unloaded
```

---

### Task 1: Config, block types, test sources

**Files:**
- Create: `boltmap/__init__.py`, `boltmap/config.py`, `boltmap/blocks.py`, `tests/boltmap_helpers.py`, `tests/fixtures/bolt_network_example.litematic` (copy of repo-root file), `tests/test_boltmap_config.py`

**Interfaces:**
- Produces:
  - `blocks.RAILS: frozenset[str]`, `blocks.PISTONS = {"piston","sticky_piston","piston_head"}`, `blocks.MODULE_CONTAINERS = {"chest","hopper"}`, `Pos`, `Block`, `BlockSource`.
  - `config.BoltConfig` (frozen dataclass): `start: Pos`, `hub_center: Pos`, `hub_radius: int`, `max_radius: int`, `max_rails: int`, `timeout_minutes: int`, `weekly_day: int` (0=Monday), `weekly_time_utc: datetime.time`, `region_dir: str`, `data_dir: str`.
  - `config.load_bolt_config(cfg: dict) -> BoltConfig`: reads `cfg["bolt_map"]` (optional, defaults from Global Constraints), `cfg["server"]["<server>_path"]`, `["<server>_world_name"]`, `["website_path"]`; `region_dir = os.path.join(path, world_name, dimension_dir)`, `data_dir = os.path.join(website_path, "data")`. Raises `ValueError("bolt_map.<key>: ...")` on a wrong type / unknown weekday / bad time.
  - `tests/boltmap_helpers.LitematicSource(path, origin=(-181, 86, -1862))`: `BlockSource` over the litematic; also `.positions(names: set[str]) -> list[Pos]`.
  - `tests/boltmap_helpers.DictSource(blocks: dict[Pos, Block])`.

- [ ] **Step 1: Write failing tests** in `tests/test_boltmap_config.py`:
  - `test_defaults`: `load_bolt_config({"server": {"smp_path": "/s", "smp_world_name": "w", "website_path": "/web"}})` → `start == (247, 92, -146)`, `hub_center == (264, 91, -162)`, `hub_radius == 40`, `max_radius == 7500`, `weekly_day == 6`, `weekly_time_utc == time(4, 0)`, `region_dir == os.path.join("/s", "w", "dimensions/minecraft/the_nether/region")`, `data_dir == os.path.join("/web", "data")`.
  - `test_override_and_validation`: `"bolt_map": {"hub_radius": 50, "weekly_day": "friday"}` → 50, 4; `{"weekly_day": "someday"}` and `{"hub_radius": "x"}` → `pytest.raises(ValueError, match="bolt_map.")`.
  - `test_litematic_source`: `LitematicSource(fixture).block_at(247, 92, -146)[0] in RAILS` (the start block), and `len(src.positions(RAILS)) == 14366`, and `len(src.positions({"detector_rail"})) == 24`.
- [ ] **Step 2:** `python -m pytest tests/test_boltmap_config.py -q` → FAIL (module not found).
- [ ] **Step 3: Implement.** Litematic decode note for the helper: per sub-region, `Position` + `Size` (a negative size means the region extends the other way: min corner = pos + size + 1 on that axis); palette `BlockStatePalette`; `BlockStates` long array packed with **entries spanning longs** (unlike chunk sections), bits = max(2, ceil(log2(len(palette)))); index = (y * sz + z) * sx + x. Mask longs with `& 0xFFFFFFFFFFFFFFFF` (nbt gives signed). Strip `minecraft:`.
- [ ] **Step 4:** same command → PASS.
- [ ] **Step 5: Commit** `feat(boltmap): config, block types, litematic test source`.

### Task 2: Region reader and `RegionSource`

**Files:**
- Create: `boltmap/world.py`, `tests/test_boltmap_world.py`; Modify: `tests/boltmap_helpers.py` (add `write_region(path, chunks: dict[(cx, cz), nbt.TAG_Compound], compression=2)`).

**Interfaces:**
- Consumes: `Block`, `BlockSource`.
- Produces:
  - `world.decode_section(block_states: TAG_Compound) -> tuple[list[Block], list[int] | None]` (palette, 4096 indices or None for a 1-entry palette). Index order `(y*16 + z)*16 + x`; bits = max(4, ceil(log2(len(palette)))); entries **don't** span longs (`64 // bits` per long).
  - `world.read_chunk(region_path: str, cx: int, cz: int) -> TAG_Compound | None` (None = not generated / no file). Reads the 4 KiB location table itself; compression byte 1 = gzip, 2 = zlib, 3 = none; anything else (4 = LZ4, or the 128 "external" flag) raises `UnsupportedChunk`. Parse with `nbt.nbt.NBTFile(buffer=io.BytesIO(raw))`.
  - `class RegionSource(BlockSource)`: `__init__(region_dir: str, max_chunks: int = 4096, retry_wait: float = 0.5)`; `block_at`; counters `chunks_read: int`, `chunks_failed: int`, `failed_chunks: list[tuple[int, int]]`. Decoded chunk = dict `section_y -> (palette, indices)` in an `OrderedDict` LRU. A chunk that raises while reading/parsing is retried once after `retry_wait`, then counted failed and treated as empty (cached as empty so it isn't retried again).

- [ ] **Step 1: Write failing tests:**
  - `test_decode_section_sizes`: build sections with palettes of 1, 16, 17, 256 entries and a known pattern (e.g. index i → `i % len(palette)`), pack with the non-spanning rule in the test; `decode_section` returns the same indices; palette 1 → `None`.
  - `test_region_source_roundtrip`: `write_region` a region with one chunk at (cx=2, cz=-1) whose section Y=5 places `powered_rail{shape:east_west}` at local (3, 7, 9) → `RegionSource(dir).block_at(2*16+3, 5*16+7, -16+9) == ("powered_rail", {"shape": "east_west"})`; a neighbouring air position → `None`; a chunk not written → `None`; negative coordinates map to region file `r.-1.-1.mca` correctly (test one in that file too).
  - `test_bad_chunk_counted`: a chunk with compression byte 4 and one with garbage zlib → `block_at` returns `None`, `chunks_failed == 2`, no exception; `retry_wait=0` in tests.
- [ ] **Step 2:** `python -m pytest tests/test_boltmap_world.py -q` → FAIL.
- [ ] **Step 3: Implement** per the interface.
- [ ] **Step 4:** → PASS.
- [ ] **Step 5: Commit** `feat(boltmap): region/chunk reader`.

### Task 3: Crawl

**Files:**
- Create: `boltmap/crawl.py`, `tests/test_boltmap_crawl.py`

**Interfaces:**
- Consumes: `BlockSource`, `RAILS`, `PISTONS`, `BoltConfig` fields.
- Produces:
  - `class ScanError(Exception)` (message shown to the admin).
  - `@dataclass CrawlResult`: `rails: dict[Pos, Block]` (kept rails only), `clipped: set[Pos]` (kept rails that had a rail neighbour beyond `max_radius`), `foreign_rails: int`.
  - `crawl(source: BlockSource, start: Pos, hub_center: Pos, max_radius: int, max_rails: int, deadline: float | None = None, progress: Callable[[int], None] | None = None) -> CrawlResult`. `deadline` = `time.monotonic()` value; exceeded → `ScanError("scan timed out")`; more than `max_rails` → `ScanError("more than N rails, stopped")`; start not a rail → `ScanError(f"start block is not a rail at {x} {y} {z}")`. `progress(n_rails)` called at most every 5 s.
  - `is_bolt_rail(source, pos) -> bool` per Global Constraints.

Algorithm (not determined by the tests):
```
BFS over rails from start (26-neighbourhood); a neighbour beyond max_radius (horizontal
Euclidean from hub_center) is not visited, the current rail goes into `clipped`.
Piston-less handling: after the BFS, take the subgraph of piston-less rails; for each of
its connected components C: keep C if it touches a bolt rail at ≥ 2 distinct places
(it bridges bolt rails) or contains ≥ 1 detector_rail and ≥ 1 activator_rail; otherwise
drop C (foreign_rails += len(C)). During the BFS, a piston-less run (consecutive
piston-less rails since the last bolt rail, tracked as BFS depth since a bolt rail) longer
than 256 is not expanded further and its rails are dropped.
```

- [ ] **Step 1: Write failing tests:**
  - `test_crawl_litematic_reaches_everything`: `LitematicSource` fixture, defaults → `len(result.rails) >= 14231` (every bolt rail of the litematic; measured 14,231 have a piston within 2) and `result.foreign_rails` counts no rail that has a piston nearby.
  - `test_start_not_rail`: `DictSource({})` → `ScanError` matching `"start block is not a rail at 247 92 -146"`.
  - `test_foreign_line_dropped`: litematic blocks + a 40-rail piston-less line attached diagonally to a lane rail (built in `DictSource` from `LitematicSource` blocks) → none of the 40 rails in `result.rails`, `foreign_rails >= 40`.
  - `test_clipping`: `max_radius=1000` on the litematic → no kept rail farther than 1000 from the hub, `clipped` non-empty.
  - `test_max_rails`: `max_rails=100` → `ScanError` matching `"more than 100 rails"`.
- [ ] **Step 2:** `python -m pytest tests/test_boltmap_crawl.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** → PASS.
- [ ] **Step 5: Commit** `feat(boltmap): rail crawl with bolt-rail filter`.

### Task 4: Analysis: complexes, lanes, lines

**Files:**
- Create: `boltmap/analyze.py`, `tests/test_boltmap_analyze.py`

**Interfaces:**
- Consumes: `CrawlResult`, `BlockSource` (for chest/hopper lookups), `BoltConfig`.
- Produces:
  - `@dataclass Node`: `id: int`, `kind: Literal["hub","station","junction"]`, `pos: Pos`, `connections: int`.
  - `@dataclass Line`: `a: int | None`, `b: int | None` (node ids at each end, None only transiently), `points: list[tuple[float, float, float]]` (centreline, ordered a → b, includes the node positions as first/last point), `lanes: int` (1 or 2).
  - `@dataclass Network`: `nodes: dict[int, Node]`, `lines: list[Line]`, `summary: dict` (`single_lane`, `dead_ends_clipped`).
  - `analyze(crawl: CrawlResult, source: BlockSource, hub_center: Pos, hub_radius: int) -> Network`.

Algorithm (thresholds are tunable constants at the top of the module; tune on the litematic, then on the live scan):
```
1. deg(p) = rail neighbours in the 26-neighbourhood.
2. Hub cluster = every rail within hub_radius (horizontal) of hub_center.
   Hot clusters = rails with deg >= 3 outside the hub, single linkage, horizontal
   Chebyshev distance <= CLUSTER_LINK (10).
3. Chains = connected components of rails in no cluster. Order each as a path; record for
   each end the cluster it touches (26-adjacent) or None. A component with no ends (a loop):
   cut at its rail nearest the hub.
4. Pair lanes: for each chain, partner = the chain with the most of its rails within
   PAIR_MIN..PAIR_MAX (4..9) blocks horizontally of this chain's rails; mutual best partners
   with overlap >= 50% of the shorter chain form one line. Centreline = for each rail of the
   longer lane, midpoint with the nearest rail of the partner (x, y, z averaged), in the
   longer lane's order.
5. Complexes: an unpaired chain shorter than RAMP_MAX (64) with both ends on clusters merges
   those clusters (union-find) into one complex and is dropped as a line (turn ramps).
   A chain with both ends on the same cluster is dropped.
6. Line ends: an end on a complex -> that complex. An end on None (dead end):
   - if any of the line's end rails is within 2 blocks of crawl.clipped -> drop that end
     (summary.dead_ends_clipped += 1, the line just ends at its last point),
   - else -> a terminus station node at the midpoint of the (one or two) lane end rails.
7. Classify complexes (arms = lines ending there; arm direction = snapped 8-way direction of
   the line's first ARM_PROBE (16) blocks leaving the complex):
   - hub cluster -> Node(kind="hub", pos=hub_center); arms end exactly at hub_center.
   - module (>= 2 detector_rail and >= 1 activator_rail in or within 8 of the complex, and a
     chest/hopper within 8 of one of them, looked up via source.block_at) -> station at the
     module rails' centroid.
   - 2 arms with opposite directions, no module -> pass-through: join the two lines into one.
   - 1 arm, no module -> terminus station (same as a dead end).
   - otherwise -> junction, connections = number of arms, pos = centroid of the complex's
     largest hot cluster (rounded), y = median rail y of that cluster.
8. Every line's points start/end at its node positions (prepend/append).
```

- [ ] **Step 1: Write failing tests** (on the litematic, through `crawl` + `analyze` with defaults; positions in world coords; "near" = horizontal distance ≤ 8):
  - `test_hub`: exactly one node of kind `hub`, at `(264, 91, -162)`.
  - `test_module_stations`: compute the module positions in the test as clusters of `detector_rail`/`activator_rail` from `LitematicSource.positions` (single linkage 10); there are 8, and each has exactly one `station` node near it.
  - `test_dropin_station`: a `station` node near `(-112, 92, 53)` (the drop-in start at -115 and elevator end at -109, owner-described).
  - `test_known_junctions`: a junction with `connections == 4` near `(264, 92, -696)` (main N-S line × E-W line), with `connections == 3` near `(29, 92, -696)` (T where the slope line from the roof station meets the E-W line), with `connections == 2` near `(-55, 92, -696)` (corner turning north to the station of litematic region 20).
  - `test_cut_branches_not_junctions`: no junction near `(264, -1514)` or `(264, -1252)` (their branches are cut off in the litematic).
  - `test_no_double_lines`: for every pair of lines, the median horizontal distance from one's points to the other's is not within 4..9 over ≥ 50% of the shorter (lanes were paired).
- [ ] **Step 2:** `python -m pytest tests/test_boltmap_analyze.py -q` → FAIL.
- [ ] **Step 3: Implement.** If a known-feature test fails after implementing, print the nodes near it and tune the constants; do not change the expected features (they are owner-confirmed or read from the litematic).
- [ ] **Step 4:** → PASS.
- [ ] **Step 5: Commit** `feat(boltmap): network analysis (lanes, lines, junctions, stations)`.

### Task 5: Geometry: straight segments and hub distance

**Files:**
- Create: `boltmap/geometry.py`, `tests/test_boltmap_geometry.py`

**Interfaces:**
- Consumes: `Network`, `Line`, `Node`.
- Produces:
  - `@dataclass Segment`: `start: Pos`, `end: Pos`, `direction: str`, `type: str`, `length: int`, `hub_distance: int | None`, `line_index: int`.
  - `@dataclass Branch`: `line_index: int`, `points: list[Pos]` (oriented away from the hub), `hub_distance: int | None`.
  - `straighten(points: list[tuple[float, float, float]]) -> list[Pos]`: Douglas-Peucker (horizontal, tolerance 2.0) then **elbow decomposition**: each vertex-to-vertex step (dx, dz) becomes ≤ 2 pieces, the longer first: an axis piece and a 45° piece (`diag = min(|dx|, |dz|)`, `axis = max - diag`); zero-length pieces dropped; y linearly interpolated along the step. Vertices rounded to ints first. Every consecutive pair in the output is exactly 8-way.
  - `direction_of(a: Pos, b: Pos) -> str`, `segment_type(a: Pos, b: Pos) -> str` (per Global Constraints).
  - `build_segments(net: Network) -> tuple[list[Segment], list[Branch]]`: straighten every line; Dijkstra over nodes (edge weight = line's horizontal length) from the hub node; orient each line so its first point is the end with the smaller distance; `hub_distance` of a segment = its start node's distance + horizontal length walked along the line to the segment start (rounded); lines not reachable from the hub get `None`.

- [ ] **Step 1: Write failing tests:**
  - `test_straighten_exact_8way`: a wobbly N-S centreline (x alternating 264/264.5) → one piece, direction `N`/`S`, x constant. A 45° bend (east 50, then NE 30) → two pieces, `E` then `NE`, `|dx| == |dz|` on the second. A skewed step (dx=20, dz=3) → `E` piece of 17 then `SE` piece of 3.
  - `test_types`: (0,92,0)→(0,92,-100) `straight`/`N`/100; (0,92,0)→(20,92,20) `diagonal`/`SE`/28; (0,92,0)→(0,152,-120) `vertical`; (0,92,0)→(0,40,-120) `vertical` (down).
  - `test_litematic_segments`: on the litematic network every segment is exactly 8-way; every segment's start is not farther from the hub (by `hub_distance`) than its end; `hub_distance` of segments touching the hub node is 0..length.
- [ ] **Step 2:** `python -m pytest tests/test_boltmap_geometry.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** → PASS.
- [ ] **Step 5: Commit** `feat(boltmap): straight 8-way segments and hub distance`.

### Task 6: JSON document and SVG

**Files:**
- Create: `boltmap/output.py`, `tests/test_boltmap_output.py`

**Interfaces:**
- Consumes: `Network`, `Segment`, `Branch`.
- Produces:
  - `build_document(net, segments, *, rails: int, chunks_read: int, chunks_failed: int, foreign_rails: int, clipped: int, scan_seconds: float, now: datetime) -> dict`: keys per Global Constraints plus `segments[].hub_distance`, `generated_at` (ISO UTC), `scan_seconds`, `summary{rails, chunks_read, chunks_failed, clipped, single_lane, foreign_rails}`, `progress{complete: True, blocks_found: rails}`; `total_length` = sum of segment lengths; stations = hub + station nodes (`is_hub` true only for the hub); junctions = junction nodes.
  - `progress_document(previous: dict | None, blocks_found: int) -> dict`: previous doc's segments/junctions/stations/total_length (or empty) with `progress{complete: False, blocks_found}`.
  - `render_svg(branches: list[Branch], margin: int = 32, stroke: float = 3.0) -> str`.

- [ ] **Step 1: Write failing tests:**
  - `test_document_shape`: a tiny hand-made `Network` (hub + one junction + one terminus, two lines) → `doc["stations"]` has one `is_hub: True` at the hub pos; `doc["junctions"][0]["connections"]` correct; every segment has exactly the page's keys plus `hub_distance`; `total_length == sum(lengths)`; `json.dumps(doc)` works.
  - `test_progress_document`: `progress_document(None, 5)` → empty lists, `complete False`, `blocks_found 5`; with a previous doc keeps its segments.
  - `test_svg_lines_only`: parse with `xml.etree`; root has a `viewBox`; the only child of the root is `<g id="lines">`; it contains only `<path>`; each `d` matches `^M[-\d. ]+( L[-\d. ]+)*$`; ids match `line-\d{5}-d\d{6}` and are sorted by the distance part; no `<text>`, `<rect>`, `<circle>`, `transform`, `class` anywhere; each path's first point is the branch's hub-near end.
- [ ] **Step 2:** `python -m pytest tests/test_boltmap_output.py -q` → FAIL.
- [ ] **Step 3: Implement.** Unreachable branches (`hub_distance None`) go last with `d999999`.
- [ ] **Step 4:** → PASS.
- [ ] **Step 5: Commit** `feat(boltmap): boltmap.json document and lines-only svg`.

### Task 7: Scan orchestration and schedule

**Files:**
- Create: `boltmap/scan.py`, `tests/test_boltmap_scan.py`

**Interfaces:**
- Consumes: everything above; `write_json_atomic` semantics (temp + `os.replace`), reimplemented here (no import from `commands/`).
- Produces:
  - `@dataclass ScanReport`: `ok: bool`, `error: str | None`, `rails`, `segments`, `junctions`, `stations`, `total_length`, `chunks_failed`, `seconds`, `svg_path: str | None`.
  - `run_scan(cfg: BoltConfig, source: BlockSource | None = None, now_fn=time.time) -> ScanReport` (never raises; `source` default = `RegionSource(cfg.region_dir)`). Files in `cfg.data_dir`: `boltmap.json`, `boltmap.svg`, backup `boltmap.json.prev`.
    1. If `boltmap.json` exists, `shutil.copy2` it to `boltmap.json.prev` (keeps mtime).
    2. Progress: write `progress_document(prev, n)` atomically every ≤ 5 s via the crawl callback.
    3. On success: write SVG then JSON atomically; delete `.prev`.
    4. On any exception: restore (`recover`), return `ok=False` with the message (`ScanError` text as is, others `"<Type>: <msg>"`).
  - `recover(data_dir: str) -> bool`: if `.prev` exists `os.replace` it over `boltmap.json` (old mtime kept) → True; elif `boltmap.json` has `progress.complete == False` → write an empty complete document → True; else False.
  - `is_due(last_ok: float | None, now: datetime, weekly_day: int, weekly_time: time) -> bool`: slot = the latest datetime ≤ now (UTC) on `weekly_day` at `weekly_time`; due iff `last_ok is None or last_ok < slot.timestamp()`.
  - State file `boltmap_state.json` (repo root, `{"last_ok": <unix>}`), not `sync_state.json` (the sync cog rewrites that file whole; two writers would lose updates): `load_last_ok(path) -> float | None`, `save_last_ok(path, ts)`.

- [ ] **Step 1: Write failing tests** (tmp `data_dir`, `LitematicSource` as `source`):
  - `test_run_scan_writes_files`: `ok`, `boltmap.json` has `progress.complete True`, `boltmap.svg` exists, no `.prev` left.
  - `test_failure_restores_previous`: write an old `boltmap.json`, set its mtime to 2026-01-01; scan with `DictSource({})` → `ok False`, error contains `"start block is not a rail"`, file content and mtime unchanged.
  - `test_max_rails_restores` (Review Focus 5): `bolt_map.max_rails = 100` → `ok False`, old file intact.
  - `test_recover_incomplete` (Review Focus 3): `boltmap.json` with `complete False` and a `.prev` → `recover` restores `.prev`; without `.prev` → writes `complete True` with empty lists.
  - `test_is_due`: weekly sunday 04:00; now = Sunday 2026-12-06 05:00 UTC, last_ok = Saturday → True; last_ok = Sunday 04:30 → False; now = Sunday 03:00, last_ok = previous Sunday 04:30 → False; `last_ok None` → True.
- [ ] **Step 2:** `python -m pytest tests/test_boltmap_scan.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** → PASS; then the whole suite `python -m pytest tests -q` → all pass.
- [ ] **Step 5: Commit** `feat(boltmap): scan orchestration, restore on failure, weekly schedule`.

### Task 8: Cog, config, `/sync_status`, docs

**Files:**
- Create: `commands/boltmapCommand.py`, `docs/BOLTMAP.md`
- Modify: `config.json` (add `bolt_map` block at defaults), `commands/syncCommand.py` (`sync_status`: names tuple + loops list), `CLAUDE.md` (a "Bolt map scanner" section: package layout, rules from Global Constraints, files written, state file)

**Interfaces:**
- Consumes: `load_bolt_config`, `run_scan`, `recover`, `is_due`, `load_last_ok`, `save_last_ok`, `ScanReport`.
- Produces: cog `boltmap` with `scan_loop` (a `tasks.loop(hours=1)`), `self.lock: asyncio.Lock`, `async def run(self) -> ScanReport | None` (None = already running); writes `bot.sync_health["boltmap"]` in the same shape as `syncCommand.record` (`ok`, `last_ok`, `seconds`, `error`).

- [ ] **Step 1: Implement the cog.** Config read at import (`with open('config.json')`), `CFG = load_bolt_config(...)`. In `__init__`: `recover(CFG.data_dir)` (Review Focus 3), start `scan_loop`. `run()`: lock, `await asyncio.to_thread(run_scan, CFG)` under `asyncio.wait_for(..., CFG.timeout_minutes*60 + 60)`, record health, on ok `save_last_ok`. `scan_loop`: `if is_due(load_last_ok(...), now, CFG.weekly_day, CFG.weekly_time_utc): await self.run()`; `before_loop` waits until ready; `.error` handler logs and restarts in 30 s (copy `syncCommand`'s pattern). `/boltscan`: `@commands.hybrid_command`, `@app_commands.default_permissions(administrator=True)`, `@commands.has_permissions(administrator=True)`; defer; "already running" Embed if locked; else Embed "Scanning…" then a result Embed (rails, segments, junctions, stations, total length, chunks failed, seconds; or the error) with footer `Chronos™`, `boltmap.svg` attached when ≤ `ctx.guild.filesize_limit` (else its server path in the Embed). Reply via `ctx.send`, falling back to `ctx.channel.send` on `discord.HTTPException` (a scan may outlive the 15-minute interaction window).
- [ ] **Step 2: `/sync_status`:** add `'boltmap'` to the names tuple and `('bolt map loop', cog.scan_loop)` to the loops when `self.bot.get_cog('boltmap')` exists.
- [ ] **Step 3: Verify the cog loads** without Discord: `python -c "import sys; sys.path[:0]=['.','./Chronos-Library']; import ast; ast.parse(open('commands/boltmapCommand.py').read())"` and the bot's own load check if available locally (`python main.py` with a dummy token is not possible; at minimum `python -c "import importlib, sys; sys.path[:0]=['.']; importlib.import_module('commands.boltmapCommand')"` from the repo root → no error).
- [ ] **Step 4: Docs.** `docs/BOLTMAP.md`: what the scanner does, config keys + defaults, files written (`boltmap.json`, `boltmap.svg`, `.prev`, `boltmap_state.json`), how to read `summary`, tuning constants in `analyze.py`, the nginx note (`boltmap.svg` needs adding to the `/data/` whitelist only if it should be public), and the DaVinci how-to: import the SVG in Fusion, each path's "write on" end animated 0→1, start time offset = the `d` number in its name ÷ chosen blocks-per-second. Add the `TEMP_INFO.md` command for the owner to confirm the nether region dir: `ls /opt/chronos/servers/smp/server/world-smp0/dimensions/minecraft/the_nether/region | head` (TEMP_INFO.md is untracked; write it, don't commit it).
- [ ] **Step 5: Full suite** `python -m pytest tests -q` → all pass.
- [ ] **Step 6: Commit** `feat(boltmap): /boltscan command, weekly scan, sync_status, docs` (do not commit `TEMP_INFO.md` or the repo-root litematic).

---

## Rollout (after the plan, with the owner)

1. Owner runs the `TEMP_INFO.md` path check; fix `bolt_map.dimension_dir` if it differs.
2. Push, `bash deploy/update.sh --check`, then `update.sh` (bot code → it offers to restart the bot).
3. Owner runs `/boltscan`, compares the map with the world, reports wrong spots; tune `analyze.py` constants if needed.
