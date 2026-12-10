"""Lines -> exactly straight segments in the 8 compass directions, plus each segment's
distance from the hub along the network (for drawing the network outward from the middle).

How a line is straightened (owner, 2026-12-10: turns must look clean, no small elbows):
1. 3D Douglas-Peucker on the centreline (a climb or drop keeps its own vertices).
2. Every simplified piece becomes a *run*: one compass direction and one offset (a whole
   infinite line, e.g. "x = 264" or "x + z = 50"); consecutive runs in the same direction are
   made collinear (their slope breaks stay as vertices).
3. Runs shorter than MIN_RUN blocks are dropped (their neighbours meet directly).
4. Corners are where two neighbouring runs' lines cross, so a turn is one sharp corner
   instead of a straight piece plus a small diagonal piece.
Nodes then sit on the lines: a junction where its arms' lines cross, a station slid onto its
own line (its detector/activator rails are on one lane, a few blocks off the centreline).
"""
import heapq
import math
from dataclasses import dataclass, field

from boltmap.analyze import DIRS, Network, direction_index
from boltmap.blocks import Pos

SIMPLIFY_TOLERANCE = 2.0   # blocks (3D)
MIN_RUN = 5                # blocks: a straight run shorter than this is noise, not a piece
VERTICAL_MIN_RISE = 8      # |dy| at least this ...
VERTICAL_MIN_SLOPE = 0.25  # ... and at least this share of the length -> "vertical"

# direction vectors (x, z) of DIRS, N = -z
VEC = [(0, -1), (1, -1), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1)]
# line families (direction mod 4): normal n with n . (x, z) = offset c
NORMAL = [(1, 0), (1, 1), (0, 1), (-1, 1)]


@dataclass
class Segment:
    start: Pos
    end: Pos
    direction: str
    type: str
    length: int
    hub_distance: int | None
    line_index: int


@dataclass
class Branch:
    line_index: int
    points: list[Pos]          # oriented away from the hub
    hub_distance: int | None


@dataclass
class _Run:
    k: int                     # index into DIRS
    c: float                   # offset of its line (family k % 4)
    weight: int                # points it was fitted on
    breaks: list = field(default_factory=list)   # 3D points of slope breaks inside it
    head: tuple = None         # centreline point where it starts (for a U-turn connector)
    tail: tuple = None         # ... and ends

    @property
    def fam(self):
        return self.k % 4


def _hlen(a, b) -> float:
    return math.hypot(b[0] - a[0], b[2] - a[2])


def direction_of(a: Pos, b: Pos) -> str:
    return DIRS[direction_index(b[0] - a[0], b[2] - a[2])]


def segment_type(a: Pos, b: Pos) -> str:
    length = _hlen(a, b)
    rise = abs(b[1] - a[1])
    if rise >= VERTICAL_MIN_RISE and rise >= VERTICAL_MIN_SLOPE * length:
        return "vertical"
    return "diagonal" if len(direction_of(a, b)) == 2 else "straight"


def _douglas_peucker(pts, tol) -> list[int]:
    """3D simplification; returns the kept indices."""
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        a, b = pts[i], pts[j]
        ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        norm2 = ab[0] ** 2 + ab[1] ** 2 + ab[2] ** 2
        best, best_d = None, tol
        for k in range(i + 1, j):
            p = pts[k]
            ap = (p[0] - a[0], p[1] - a[1], p[2] - a[2])
            if norm2 == 0:
                d = math.sqrt(ap[0] ** 2 + ap[1] ** 2 + ap[2] ** 2)
            else:
                cx = ap[1] * ab[2] - ap[2] * ab[1]
                cy = ap[2] * ab[0] - ap[0] * ab[2]
                cz = ap[0] * ab[1] - ap[1] * ab[0]
                d = math.sqrt((cx * cx + cy * cy + cz * cz) / norm2)
            if d > best_d:
                best, best_d = k, d
        if best is not None:
            keep[best] = True
            stack += [(i, best), (best, j)]
    return [i for i, k in enumerate(keep) if k]


def _offset(fam, p) -> float:
    n = NORMAL[fam]
    return n[0] * p[0] + n[1] * p[2]


def _proj(fam, c, p, exact=False):
    """Point of the line (fam, c) closest to p, as (x, z); exact = integer coordinates."""
    px, pz = p[0], p[2]
    if fam == 0:
        return (c, round(pz) if exact else pz)
    if fam == 2:
        return (round(px) if exact else px, c)
    if fam == 1:                                   # x + z = c
        x = (px - pz + c) / 2
        x = round(x) if exact else x
        return (x, c - x)
    x = (px + pz - c) / 2                          # z - x = c
    x = round(x) if exact else x
    return (x, c + x)


def _meet(f1, c1, f2, c2):
    """Crossing of two lines of different families, as (x, z)."""
    (a1, b1), (a2, b2) = NORMAL[f1], NORMAL[f2]
    det = a1 * b2 - a2 * b1
    return ((c1 * b2 - c2 * b1) / det, (a1 * c2 - a2 * c1) / det)


def _fit(points) -> list[_Run]:
    """A centreline -> runs (see the module doc), before any pruning."""
    idx = _douglas_peucker(points, SIMPLIFY_TOLERANCE)
    runs: list[_Run] = []
    for i, j in zip(idx, idx[1:]):
        a, b = points[i], points[j]
        if _hlen(a, b) < 1e-9:                     # straight up or down: a break, not a run
            if runs:
                runs[-1].breaks.append(b)
            continue
        k = direction_index(b[0] - a[0], b[2] - a[2])
        piece = points[i:j + 1]
        c = sum(_offset(k % 4, p) for p in piece) / len(piece)
        if runs and runs[-1].k == k:               # same direction: one line, keep the break
            r = runs[-1]
            r.c = (r.c * r.weight + c * len(piece)) / (r.weight + len(piece))
            r.weight += len(piece)
            r.breaks.append(a)
            r.tail = b
        else:
            runs.append(_Run(k, c, len(piece), [], a, b))
    return runs


def _float_corners(runs, first, last):
    """(x, z) where each run starts and ends; first/last: the line's two end points."""
    out = []
    for i, r in enumerate(runs):
        if i == 0:
            s = _proj(r.fam, r.c, first)
        else:
            p = runs[i - 1]
            s = _proj(r.fam, r.c, r.head) if p.fam == r.fam else _meet(p.fam, p.c, r.fam, r.c)
        if i == len(runs) - 1:
            e = _proj(r.fam, r.c, last)
        else:
            n = runs[i + 1]
            e = _proj(r.fam, r.c, r.tail) if n.fam == r.fam else _meet(r.fam, r.c, n.fam, n.c)
        out.append((s, e))
    return out


def _run_length(r, s, e) -> float:
    """Signed length along the run's own direction (negative = it would run backwards)."""
    vx, vz = VEC[r.k]
    return ((e[0] - s[0]) * vx + (e[1] - s[1]) * vz) / math.hypot(vx, vz)


def _prune(runs, first, last) -> list[_Run]:
    """Drop runs shorter than MIN_RUN (shortest first) while the line stays well-formed."""
    runs = list(runs)
    while len(runs) > 1:
        corners = _float_corners(runs, first, last)
        best, best_len = None, MIN_RUN
        for i, (r, (s, e)) in enumerate(zip(runs, corners)):
            length = _run_length(r, s, e)
            if length >= best_len:
                continue
            if 0 < i < len(runs) - 1:
                p, n = runs[i - 1], runs[i + 1]
                if p.fam == n.fam and p.k != n.k:  # a U-turn: the short piece joins them
                    continue
                if p.fam == n.fam and abs(p.c - n.c) > SIMPLIFY_TOLERANCE:
                    continue                       # a sideways step: keep it
            best, best_len = i, length
        if best is None:
            break
        gone = runs.pop(best)
        if 0 < best < len(runs) and runs[best - 1].k == runs[best].k:
            p, n = runs[best - 1], runs.pop(best)
            p.c = (p.c * p.weight + n.c * n.weight) / (p.weight + n.weight)
            p.weight += n.weight
            p.breaks += [gone.head] + n.breaks
            p.tail = n.tail
    return runs


def _round_offsets(runs):
    """Integer offsets; two perpendicular diagonals need c1 + c2 even to cross on a block."""
    prev = None
    for r in runs:
        c = round(r.c)
        if prev is not None and r.fam in (1, 3) and prev.fam in (1, 3) and r.fam != prev.fam \
                and (c + prev.c) % 2:
            c += 1 if r.c > c else -1
        r.c = c
        prev = r


def _eight_way(a: Pos, b: Pos) -> list[Pos]:
    """b, reached from a in at most two exact 8-way pieces (for the rare connector)."""
    dx, dz = b[0] - a[0], b[2] - a[2]
    if dx == 0 and dz == 0:
        return [b] if b != a else []
    sx, sz = (dx > 0) - (dx < 0), (dz > 0) - (dz < 0)
    diag = min(abs(dx), abs(dz))
    axis = max(abs(dx), abs(dz)) - diag
    if axis == 0 or diag == 0:
        return [b]
    axis_step = (sx * axis, 0) if abs(dx) >= abs(dz) else (0, sz * axis)
    diag_step = (sx * diag, sz * diag)
    first = axis_step if axis >= diag else diag_step
    total = math.hypot(dx, dz)
    y = int(round(a[1] + (b[1] - a[1]) * math.hypot(*first) / total))
    return [(a[0] + first[0], y, a[2] + first[1]), b]


def _y_near(xz, candidates) -> int:
    p = min(candidates, key=lambda q: (q[0] - xz[0]) ** 2 + (q[2] - xz[1]) ** 2)
    return int(round(p[1]))


def _polyline(runs, first, last) -> list[Pos]:
    """Rounded runs -> integer points, every consecutive pair exactly 8-way."""
    verts: list[Pos] = []

    def add(xz, y):
        p = (int(xz[0]), y, int(xz[1]))
        if not verts:
            verts.append(p)
        elif p != verts[-1]:
            verts.extend(_eight_way(verts[-1], p))

    for i, r in enumerate(runs):
        if i == 0:
            add(_proj(r.fam, r.c, first, exact=True), int(round(first[1])))
        else:
            p = runs[i - 1]
            if p.fam == r.fam:                     # a U-turn or sideways step: two corners
                add(_proj(p.fam, p.c, p.tail, exact=True), int(round(p.tail[1])))
                add(_proj(r.fam, r.c, r.head, exact=True), int(round(r.head[1])))
            else:
                xz = _meet(p.fam, p.c, r.fam, r.c)
                add((round(xz[0]), round(xz[1])), _y_near(xz, [p.tail, r.head]))
        for b in r.breaks:                         # slope breaks along the run
            add(_proj(r.fam, r.c, b, exact=True), int(round(b[1])))
    r = runs[-1]
    add(_proj(r.fam, r.c, last, exact=True), int(round(last[1])))
    return verts


NODE_TRIM = 24      # blocks: end pieces this short may be skipped to reach a node in line
NODE_ON_LINE = 1.5  # blocks: a line this close to a node runs through it


def _dist_to_line(r, p) -> float:
    return abs(_offset(r.fam, p) - r.c) / math.hypot(*NORMAL[r.fam])


def _trim_to_node(runs, node, at_start, first, last):
    """Lanes bend where they leave a crossing: if a later run of the line already passes
    through the node, drop the short runs before it, so the line goes straight in."""
    if node is None or len(runs) < 2:
        return runs
    seq = runs if at_start else runs[::-1]
    corners = _float_corners(runs, first, last)
    corners = corners if at_start else corners[::-1]
    walked = 0.0
    for j in range(1, min(4, len(seq))):
        walked += abs(_run_length(seq[j - 1], *corners[j - 1]))
        if walked > NODE_TRIM:
            break
        if _dist_to_line(seq[j], node) <= NODE_ON_LINE:
            seq = seq[j:]
            return seq if at_start else seq[::-1]
    return runs


def _straight_line(points, first=None, last=None, nodes=(None, None)) -> tuple[list[Pos], list[_Run]]:
    """nodes: the line's (start, end) node positions, for _trim_to_node."""
    first = first or points[0]
    last = last or points[-1]
    runs = _prune(_fit(points), first, last)
    runs = _trim_to_node(runs, nodes[0], True, first, last)
    runs = _trim_to_node(runs, nodes[1], False, first, last)
    if not runs:                                   # no horizontal extent at all
        a = tuple(int(round(v)) for v in first)
        b = tuple(int(round(v)) for v in last)
        return ([a, b] if a != b else [a, a]), runs
    _round_offsets(runs)
    out = _polyline(runs, first, last)
    if len(out) == 1:
        out.append(out[0])
    return out, runs


def straighten(points: list[tuple[float, float, float]]) -> list[Pos]:
    """A centreline -> integer points where every consecutive pair is exactly 8-way."""
    return _straight_line(points)[0]


def _merge_alike(pts: list[Pos]) -> list[Pos]:
    """Drop a vertex between two pieces of the same direction and type (a slope break too
    small to change the type is not worth a separate segment)."""
    out = list(pts[:1])
    for i in range(1, len(pts) - 1):
        a, b, c = out[-1], pts[i], pts[i + 1]
        if direction_of(a, b) == direction_of(b, c) and segment_type(a, b) == segment_type(b, c) \
                and segment_type(a, c) == segment_type(a, b):
            continue
        out.append(b)
    if len(pts) > 1:
        out.append(pts[-1])
    return out


def _polyline_length(pts) -> float:
    return sum(_hlen(a, b) for a, b in zip(pts, pts[1:]))


def _place_nodes(net: Network, interiors, fits):
    """Move junctions to where their arms' lines cross and stations onto their line.
    fits[i]: the runs of line i (fitted without its node ends). Mutates net.nodes' pos."""
    arms: dict[int, list[_Run]] = {}
    outward: dict[int, tuple[int, int]] = {}      # id(run) -> its direction away from the node
    for line, runs in zip(net.lines, fits):
        if not runs:
            continue
        if line.a is not None:
            arms.setdefault(line.a, []).append(runs[0])
            outward[id(runs[0])] = VEC[runs[0].k]
        if line.b is not None:
            arms.setdefault(line.b, []).append(runs[-1])
            v = VEC[runs[-1].k]
            outward[id(runs[-1])] = (-v[0], -v[1])
    for nid, ends in arms.items():
        node = net.nodes[nid]
        if node.kind == "hub":
            continue
        if node.kind == "station" and len(ends) == 1:
            r = ends[0]
            x, z = _proj(r.fam, round(r.c), node.pos, exact=True)
            node.pos = (int(x), node.pos[1], int(z))
            continue
        # where two arms' lines cross, picking the crossing that most arms pass through
        # (a line that kinks at the junction has two parallel arms: one of them gets a jog,
        # rather than every arm getting one towards a point in between)
        def off_lines(xz):
            return sum(abs(_offset(r.fam, (xz[0], 0, xz[1])) - r.c) / math.hypot(*NORMAL[r.fam])
                       for r in ends)

        best = None
        for i, r1 in enumerate(ends):
            for r2 in ends[i + 1:]:
                if r1.fam == r2.fam:
                    continue
                x, z = _meet(r1.fam, r1.c, r2.fam, r2.c)
                xz = (round(x), round(z))
                away = math.hypot(xz[0] - node.pos[0], xz[1] - node.pos[2])
                if away > 24:                      # not this junction's crossing
                    continue
                key = (round(off_lines(xz), 3), away)
                if best is None or key < best[0]:
                    best = (key, xz)
        if best is not None:
            node.pos = (int(best[1][0]), node.pos[1], int(best[1][1]))
    return arms, outward


def _attach_point(node, run, others, outward):
    """Where a line ends at a junction: the junction itself when the line runs through it,
    else where the line crosses one of the junction's lines that does (a line that shifts
    sideways across a crossing: owner 2026-12-10, no made-up connector piece to the marker)."""
    pos = node.pos
    if node.kind != "junction" or run is None or _dist_to_line(run, pos) <= NODE_ON_LINE:
        return pos
    best = None
    for r in others:
        if r is run or r.fam == run.fam or _dist_to_line(r, pos) > NODE_ON_LINE:
            continue
        x, z = _meet(run.fam, run.c, r.fam, r.c)
        away = math.hypot(x - pos[0], z - pos[2])
        ox, oz = outward[id(r)]                    # only on the part of r that leaves the node
        if (x - pos[0]) * ox + (z - pos[2]) * oz <= 0:
            continue
        if away <= NODE_TRIM and (best is None or away < best[0]):
            best = (away, (int(round(x)), pos[1], int(round(z))))
    return best[1] if best else pos


def build_segments(net: Network) -> tuple[list[Segment], list[Branch]]:
    """Also moves junction and station positions in net.nodes onto the drawn lines."""
    interiors = []
    for line in net.lines:
        pts = list(line.points)
        if line.a is not None and len(pts) > 2:
            pts = pts[1:]
        if line.b is not None and len(pts) > 2:
            pts = pts[:-1]
        interiors.append(pts)
    fits = [_prune(_fit(p), p[0], p[-1]) if len(p) >= 2 else [] for p in interiors]
    for runs in fits:
        _round_offsets(runs)
    arms, outward = _place_nodes(net, interiors, fits)

    straight = []
    for line, pts, runs in zip(net.lines, interiors, fits):
        a = b = None
        if line.a is not None:
            a = _attach_point(net.nodes[line.a], runs[0] if runs else None, arms.get(line.a, []),
                              outward)
        if line.b is not None:
            b = _attach_point(net.nodes[line.b], runs[-1] if runs else None, arms.get(line.b, []),
                              outward)
        fa = tuple(map(float, a)) if a else None
        fb = tuple(map(float, b)) if b else None
        out, _ = _straight_line(pts, fa, fb, (fa, fb))
        if a is not None and out[0] != a:          # hub, or a junction off this line's axis
            out = [a] + _eight_way(a, out[0])
        if b is not None and out[-1] != b:
            out = out + _eight_way(out[-1], b)
        out = [p for i, p in enumerate(out) if i == 0 or p != out[i - 1]]
        out = _merge_alike(out)
        if len(out) == 1:
            out.append(out[0])
        straight.append(out)

    lengths = [_polyline_length(p) for p in straight]
    hub = next((n.id for n in net.nodes.values() if n.kind == "hub"), None)
    # Dijkstra over nodes, lines are edges
    adj: dict[int, list[tuple[int, float]]] = {}
    for line, length in zip(net.lines, lengths):
        if line.a is not None and line.b is not None:
            adj.setdefault(line.a, []).append((line.b, length))
            adj.setdefault(line.b, []).append((line.a, length))
    dist: dict[int, float] = {}
    if hub is not None:
        heap = [(0.0, hub)]
        while heap:
            d, n = heapq.heappop(heap)
            if n in dist:
                continue
            dist[n] = d
            for m, w in adj.get(n, []):
                if m not in dist:
                    heapq.heappush(heap, (d + w, m))

    segments: list[Segment] = []
    branches: list[Branch] = []
    for i, (line, pts) in enumerate(zip(net.lines, straight)):
        da = dist.get(line.a) if line.a is not None else None
        db = dist.get(line.b) if line.b is not None else None
        # start at the end nearer the hub; a missing end (clipped) or unreachable end is far
        flip = (da is None and db is not None) or (da is not None and db is not None and db < da)
        if flip:
            pts = pts[::-1]
            da = db
        branches.append(Branch(i, pts, None if da is None else int(round(da))))
        walked = 0.0
        for a, b in zip(pts, pts[1:]):
            if a == b:
                continue
            hd = None if da is None else int(round(da + walked))
            segments.append(Segment(a, b, direction_of(a, b), segment_type(a, b),
                                    int(round(_hlen(a, b))), hd, i))
            walked += _hlen(a, b)
    return segments, branches
