"""Turn the crawled rails into a network: complexes (junctions, stations, the hub) joined by
lines, each line being the two lanes of a bolt drawn as one centreline.

Rails are only connected by touching (26 neighbours): carts are piston-pushed, so rail shapes
say nothing about where a lane goes. Along a plain lane every rail has 2 rail neighbours;
where lanes cross (junctions, turns, station modules) rails have 3+ and form tight clusters.
"""
import math
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Literal

from boltmap.blocks import MODULE_CONTAINERS, Block, BlockSource, Pos
from boltmap.crawl import CrawlResult, ScanError

# tuning, measured on the owner's litematic (crossing squares are ~9x9, lanes 6 apart)
CLUSTER_LINK = 10     # hot rails this close (horizontal Chebyshev) are one crossing cluster
PAIR_MIN, PAIR_MAX = 3, 16  # lanes are 6 apart on straights, ~14 on the wide diagonals
PAIR_OVERLAP = 0.5    # share of the shorter lane that must run beside its partner
RAMP_MAX = 64         # an unpaired lane this short between two clusters is a turn ramp
STUB_MAX = 16         # an unpaired dead-end lane this short is a stub, not a line
ARM_PROBE = 16        # points along a line used to find which way it leaves a complex
MODULE_REACH = 8      # station module parts this close to a complex belong to it
CLIP_REACH = 2        # a line end this close to a clipped rail ended because of max_radius
SPUR_MAX = 4          # a dead-end branch this short off a lane is a leftover (foreign rails)
PLAIN_RAILS = frozenset({"rail", "powered_rail"})

DIRS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


@dataclass
class Node:
    id: int
    kind: Literal["hub", "station", "junction"]
    pos: Pos
    connections: int = 0


@dataclass
class Line:
    a: int | None
    b: int | None
    points: list[tuple[float, float, float]]
    lanes: int = 2


@dataclass
class Network:
    nodes: dict[int, Node]
    lines: list[Line]
    summary: dict = field(default_factory=dict)


def _neighbours(p):
    x, y, z = p
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                if dx or dy or dz:
                    yield (x + dx, y + dy, z + dz)


def direction_index(dx: float, dz: float) -> int:
    """0..7 into DIRS (N = -z, E = +x)."""
    ang = math.degrees(math.atan2(dx, -dz)) % 360
    return int((ang + 22.5) // 45) % 8


class _UnionFind:
    def __init__(self):
        self.parent = {}

    def find(self, a):
        self.parent.setdefault(a, a)
        while self.parent[a] != a:
            self.parent[a] = self.parent[self.parent[a]]
            a = self.parent[a]
        return a

    def union(self, a, b):
        self.parent[self.find(a)] = self.find(b)


@dataclass
class _Chain:
    rails: list[Pos]                     # ordered along the lane
    ends: list[int | None]               # cluster id touched at [first, last] end, None = dead end
    partner: int | None = None


def _check(deadline):
    if deadline is not None and time.monotonic() > deadline:
        raise ScanError("scan timed out")


def _prune_spurs(rails: dict[Pos, Block]) -> dict[Pos, Block]:
    """Drop short dead-end branches of plain rails that hang off a lane, plus the rail they
    hang from when the lane stays connected without it. These are the last rails of a
    foreign rail system kept because they sit beside the lane's pistons; left in, they
    would make the lane look like a junction and their tip like a station."""
    removed: set[Pos] = set()

    def nb(p):
        return [q for q in _neighbours(p) if q in rails and q not in removed]

    for leaf in [p for p in rails if len(nb(p)) == 1 and rails[p][0] in PLAIN_RAILS]:
        if leaf in removed:
            continue
        path, prev, cur = [leaf], None, leaf
        for _ in range(SPUR_MAX):
            ns = [q for q in nb(cur) if q != prev]
            if len(ns) != 1:
                break
            nxt = ns[0]
            others = [q for q in nb(nxt) if q not in path]
            if len(others) >= 2 and len(nb(nxt)) >= 3:
                # nxt joins the lane: drop the spur, and nxt too when it is only a bump
                removed.update(path)
                if rails[nxt][0] in PLAIN_RAILS and _connected(others):
                    removed.add(nxt)
                break
            if rails[nxt][0] not in PLAIN_RAILS:
                break
            path.append(nxt)
            prev, cur = cur, nxt
    return {p: b for p, b in rails.items() if p not in removed}


def _connected(points) -> bool:
    """Are these points one piece by touching each other (26 neighbours)?"""
    pts = set(points)
    if not pts:
        return True
    start = next(iter(pts))
    seen, todo = {start}, [start]
    while todo:
        c = todo.pop()
        for q in _neighbours(c):
            if q in pts and q not in seen:
                seen.add(q)
                todo.append(q)
    return len(seen) == len(pts)


def _clusters(rails: dict[Pos, Block], deg, hub_center, hub_radius):
    """Map rail -> cluster id. Cluster 0 is the hub; others are crossing clusters."""
    hx, _, hz = hub_center
    cid = {}
    for p in rails:
        if math.hypot(p[0] - hx, p[2] - hz) <= hub_radius:
            cid[p] = 0
    hot = [p for p in rails if deg[p] >= 3 and p not in cid]
    grid = defaultdict(list)
    for p in hot:
        grid[(p[0] // CLUSTER_LINK, p[2] // CLUSTER_LINK)].append(p)
    uf = _UnionFind()
    for p in hot:
        uf.find(p)
        gx, gz = p[0] // CLUSTER_LINK, p[2] // CLUSTER_LINK
        for a in (-1, 0, 1):
            for b in (-1, 0, 1):
                for q in grid[(gx + a, gz + b)]:
                    if max(abs(q[0] - p[0]), abs(q[2] - p[2])) <= CLUSTER_LINK:
                        uf.union(p, q)
    roots = {}
    for p in hot:
        r = uf.find(p)
        if r not in roots:
            roots[r] = len(roots) + 1
        cid[p] = roots[r]
    return cid


def _chains(rails, cid):
    """Ordered lanes made of the rails outside every cluster."""
    free = {p for p in rails if p not in cid}
    nb = {p: [q for q in _neighbours(p) if q in free] for p in free}
    seen, chains = set(), []
    for p in free:
        if p in seen:
            continue
        comp, todo = [], [p]
        seen.add(p)
        while todo:
            c = todo.pop()
            comp.append(c)
            for q in nb[c]:
                if q not in seen:
                    seen.add(q)
                    todo.append(q)
        ends = [c for c in comp if len(nb[c]) <= 1]
        first = ends[0] if ends else min(comp)   # a loop: cut anywhere
        order, prev, cur = [first], None, first
        visited = {first}
        while True:
            nxt = [q for q in nb[cur] if q not in visited]
            if not nxt:
                break
            prev, cur = cur, nxt[0]
            visited.add(cur)
            order.append(cur)
        if len(order) < len(comp):   # not a simple path (shouldn't happen): keep the rest too
            order += [c for c in comp if c not in visited]

        def touched(end):
            ids = {cid[q] for q in _neighbours(end) if q in cid}
            return min(ids) if ids else None

        chains.append(_Chain(order, [touched(order[0]), touched(order[-1])]))
    return chains


def _pair(chains, deadline=None):
    """Mutual-best pairing of lanes running PAIR_MIN..PAIR_MAX blocks apart."""
    owner = {}
    grid = defaultdict(list)
    for i, ch in enumerate(chains):
        for p in ch.rails:
            owner[p] = i
            grid[(p[0] // PAIR_MAX, p[2] // PAIR_MAX)].append(p)
    beside = [defaultdict(int) for _ in chains]
    for i, ch in enumerate(chains):
        _check(deadline)
        for p in ch.rails:
            best, best_d = None, None
            gx, gz = p[0] // PAIR_MAX, p[2] // PAIR_MAX
            for a in (-1, 0, 1):
                for b in (-1, 0, 1):
                    for q in grid[(gx + a, gz + b)]:
                        j = owner[q]
                        if j == i or abs(q[1] - p[1]) > 4:
                            continue
                        d = math.hypot(q[0] - p[0], q[2] - p[2])
                        if best_d is None or d < best_d:
                            best, best_d = j, d
            if best is not None and PAIR_MIN <= best_d <= PAIR_MAX:
                beside[i][best] += 1
    best_of = {}
    for i, counts in enumerate(beside):
        if counts:
            j = max(counts, key=counts.get)
            shorter = min(len(chains[i].rails), len(chains[j].rails))
            if counts[j] >= PAIR_OVERLAP * shorter:
                best_of[i] = j
    for i, j in best_of.items():
        if best_of.get(j) == i:
            chains[i].partner = j


def _centreline(lane: list[Pos], other: list[Pos]):
    grid = defaultdict(list)
    for q in other:
        grid[(q[0] // PAIR_MAX, q[2] // PAIR_MAX)].append(q)
    pts = []
    for p in lane:
        gx, gz = p[0] // PAIR_MAX, p[2] // PAIR_MAX
        cands = [q for a in (-1, 0, 1) for b in (-1, 0, 1) for q in grid[(gx + a, gz + b)]]
        if not cands:
            continue
        q = min(cands, key=lambda q: (q[0] - p[0]) ** 2 + (q[2] - p[2]) ** 2)
        pts.append(((p[0] + q[0]) / 2, (p[1] + q[1]) / 2, (p[2] + q[2]) / 2))
    return pts


def analyze(crawl: CrawlResult, source: BlockSource, hub_center: Pos, hub_radius: int,
            failed_chunks=frozenset(), deadline: float | None = None) -> Network:
    """failed_chunks: (cx, cz) of chunks that couldn't be read; a line cut there doesn't end
    in a station. deadline: time.monotonic() value, ScanError("scan timed out") after it."""
    _check(deadline)
    rails = _prune_spurs(crawl.rails)
    deg = {p: sum(1 for q in _neighbours(p) if q in rails) for p in rails}
    cid = _clusters(rails, deg, hub_center, hub_radius)
    chains = _chains(rails, cid)
    _check(deadline)
    _pair(chains, deadline)
    _check(deadline)

    # turn ramps merge their clusters into one complex; short dead-end stubs are dropped
    uf = _UnionFind()
    for c in set(cid.values()):
        uf.find(c)
    lines_src = []   # (lane, partner lane or None, ends)
    done = set()
    single = 0
    for i, ch in enumerate(chains):
        if i in done:
            continue
        done.add(i)
        if ch.partner is not None:
            j = ch.partner
            done.add(j)
            other = chains[j]
            lane, part = (ch, other) if len(ch.rails) >= len(other.rails) else (other, ch)
            # ends of the pair: each lane end takes the cluster touched at the matching end
            # of the partner too (one lane may stop short of the cluster)
            ends = list(lane.ends)
            p_first, p_last = part.rails[0], part.rails[-1]
            near_first = (math.dist(p_first, lane.rails[0]) <= math.dist(p_last, lane.rails[0]))
            p_ends = part.ends if near_first else part.ends[::-1]
            ends = [e if e is not None else pe for e, pe in zip(ends, p_ends)]
            lines_src.append((lane.rails, part.rails, ends))
            continue
        a, b = ch.ends
        n = len(ch.rails)
        if a is not None and b is not None and (a == b or n < RAMP_MAX):
            if a != b:
                uf.union(a, b)
            continue
        if (a is None or b is None) and n < STUB_MAX:
            continue
        single += 1
        lines_src.append((ch.rails, None, [a, b]))

    complex_of = {c: uf.find(c) for c in set(cid.values())}
    complex_rails = defaultdict(list)
    for p, c in cid.items():
        complex_rails[complex_of[c]].append(p)
    hub_complex = complex_of.get(0)

    # build lines with complex ids (None = dead end)
    raw_lines = []
    for lane, part, ends in lines_src:
        pts = _centreline(lane, part) if part else [tuple(map(float, p)) for p in lane]
        if len(pts) < 2:
            continue
        e = [complex_of[x] if x is not None else None for x in ends]
        raw_lines.append({"pts": pts, "ends": e, "lane_ends": [lane[0], lane[-1]]
                          + ([part[0], part[-1]] if part else []), "lanes": 2 if part else 1})

    nodes: dict[int, Node] = {}
    next_id = [0]

    def new_node(kind, pos):
        n = Node(next_id[0], kind, tuple(int(round(v)) for v in pos))
        nodes[n.id] = n
        next_id[0] += 1
        return n.id

    machinery = [p for p, b in rails.items() if b[0] in ("detector_rail", "activator_rail")]

    def module_at(prs):
        xs = [p[0] for p in prs]
        zs = [p[2] for p in prs]
        lo_x, hi_x = min(xs) - MODULE_REACH, max(xs) + MODULE_REACH
        lo_z, hi_z = min(zs) - MODULE_REACH, max(zs) + MODULE_REACH
        parts = [p for p in machinery if lo_x <= p[0] <= hi_x and lo_z <= p[2] <= hi_z]
        det = [p for p in parts if rails[p][0] == "detector_rail"]
        act = [p for p in parts if rails[p][0] == "activator_rail"]
        if len(det) < 2 or not act:
            return None
        for d in det:
            for dx in range(-MODULE_REACH, MODULE_REACH + 1):
                for dz in range(-MODULE_REACH, MODULE_REACH + 1):
                    for dy in range(-3, 4):
                        b = source.block_at(d[0] + dx, d[1] + dy, d[2] + dz)
                        if b is not None and b[0] in MODULE_CONTAINERS:
                            return tuple(sum(p[i] for p in parts) / len(parts) for i in range(3))
        return None

    def arm_dir(line, at_start):
        pts = line["pts"] if at_start else line["pts"][::-1]
        far = pts[min(len(pts) - 1, ARM_PROBE)]
        return direction_index(far[0] - pts[0][0], far[2] - pts[0][2])

    # arms per complex
    arms = defaultdict(list)    # complex -> [(line index, at_start)]
    for i, ln in enumerate(raw_lines):
        for k, e in enumerate(ln["ends"]):
            if e is not None:
                arms[e].append((i, k == 0))

    # pass-through complexes: join their two lines (repeat until none left)
    node_of_complex = {}
    alive = [True] * len(raw_lines)

    def classify(c, allow_pass=True):
        prs = complex_rails[c]
        if c == hub_complex:
            return ("hub", hub_center)
        mod = module_at(prs)
        if mod is not None:
            return ("station", mod)
        live = [(i, s) for i, s in arms[c] if alive[i]]
        if len(live) == 1:
            return ("station", tuple(sum(p[i] for p in prs) / len(prs) for i in range(3)))
        if len(live) == 2 and allow_pass:
            (i1, s1), (i2, s2) = live
            d1, d2 = arm_dir(raw_lines[i1], s1), arm_dir(raw_lines[i2], s2)
            if i1 != i2 and (d1 - d2) % 8 == 4:
                return ("pass", None)
        # junction: centre of the largest crossing cluster of the complex
        by_cluster = defaultdict(list)
        for p in prs:
            by_cluster[cid[p]].append(p)
        core = max(by_cluster.values(), key=len)
        ys = sorted(p[1] for p in core)
        cx = sum(p[0] for p in core) / len(core)
        cz = sum(p[2] for p in core) / len(core)
        return ("junction", (cx, ys[len(ys) // 2], cz))

    def merge_pass(c):
        (i1, s1), (i2, s2) = [(i, s) for i, s in arms[c] if alive[i]]
        l1, l2 = raw_lines[i1], raw_lines[i2]
        p1 = l1["pts"] if not s1 else l1["pts"][::-1]      # ends at c
        p2 = l2["pts"] if s2 else l2["pts"][::-1]          # starts at c
        e1 = l1["ends"][0] if not s1 else l1["ends"][1]
        e2 = l2["ends"][1] if s2 else l2["ends"][0]
        le1 = l1["lane_ends"]
        merged = {"pts": p1 + p2, "ends": [e1, e2], "lanes": min(l1["lanes"], l2["lanes"]),
                  "lane_ends": le1 + l2["lane_ends"]}
        alive[i1] = alive[i2] = False
        raw_lines.append(merged)
        alive.append(True)
        ni = len(raw_lines) - 1
        for e, at_start in ((e1, True), (e2, False)):
            if e is None:
                continue
            arms[e] = [(j, s) for j, s in arms[e] if j not in (i1, i2)] + [(ni, at_start)]
        arms[c] = []

    # a merge moves the far end of a short line, which can change a neighbour's arm
    # directions: repeat until no complex is a pass-through any more
    changed = True
    while changed:
        changed = False
        for c in list(arms):
            _check(deadline)
            if classify(c)[0] == "pass":
                merge_pass(c)
                changed = True

    failed_near = set()
    for cx, cz in failed_chunks:
        for x in range(cx * 16 - CLIP_REACH, cx * 16 + 16 + CLIP_REACH):
            for z in range(cz * 16 - CLIP_REACH, cz * 16 + 16 + CLIP_REACH):
                failed_near.add((x, z))

    clipped_near = set()
    for p in crawl.clipped:
        for dx in range(-CLIP_REACH, CLIP_REACH + 1):
            for dz in range(-CLIP_REACH, CLIP_REACH + 1):
                clipped_near.add((p[0] + dx, p[2] + dz))

    lines: list[Line] = []
    dead_clipped = 0
    for i, ln in enumerate(raw_lines):
        if not alive[i]:
            continue
        ids = []
        for k, e in enumerate(ln["ends"]):
            end_pt = ln["pts"][0] if k == 0 else ln["pts"][-1]
            if e is None:
                lane_ends = ln["lane_ends"]
                if any((p[0], p[2]) in clipped_near or (p[0], p[2]) in failed_near for p in lane_ends):
                    dead_clipped += 1
                    ids.append(None)
                    continue
                mod = module_at([tuple(int(v) for v in end_pt)])
                ids.append(new_node("station", mod if mod else end_pt))
                continue
            if e not in node_of_complex:
                kind, pos = classify(e, allow_pass=False)
                node_of_complex[e] = new_node(kind, pos)
            ids.append(node_of_complex[e])
        pts = list(ln["pts"])
        if ids[0] is not None:
            pts.insert(0, tuple(float(v) for v in nodes[ids[0]].pos))
        if ids[1] is not None:
            pts.append(tuple(float(v) for v in nodes[ids[1]].pos))
        lines.append(Line(ids[0], ids[1], pts, ln["lanes"]))
        for nid in ids:
            if nid is not None:
                nodes[nid].connections += 1
    lines = _drop_station_machinery(nodes, lines)
    # complexes with no lines at all (isolated) still matter if they are the hub
    if hub_complex is not None and hub_complex not in node_of_complex:
        node_of_complex[hub_complex] = new_node("hub", hub_center)
    return Network(nodes, lines, {"single_lane": single, "dead_ends_clipped": dead_clipped})


def _drop_station_machinery(nodes: dict[int, Node], lines: list[Line]) -> list[Line]:
    """A short single-lane piece between two stations is part of a station (a cart-return loop,
    owner 2026-12-10: one station's loop showed as four stations), not a
    line: drop it, and drop a station left with no line. Repeats, since dropping one piece can
    leave the next one between two stations."""
    def hlen(pts):
        return sum(math.hypot(b[0] - a[0], b[2] - a[2]) for a, b in zip(pts, pts[1:]))

    changed = True
    while changed:
        changed = False
        for ln in lines:
            if ln.lanes != 1 or ln.a is None or ln.b is None or hlen(ln.points) >= RAMP_MAX:
                continue
            if nodes[ln.a].kind == "station" and nodes[ln.b].kind == "station":
                lines = [x for x in lines if x is not ln]
                for nid in (ln.a, ln.b):
                    nodes[nid].connections -= 1
                    if nodes[nid].connections <= 0:
                        del nodes[nid]
                changed = True
                break
    return lines
