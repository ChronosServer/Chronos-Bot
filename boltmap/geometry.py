"""Lines -> exactly straight segments in the 8 compass directions, plus each segment's
distance from the hub along the network (for drawing the network outward from the middle)."""
import heapq
import math
from dataclasses import dataclass

from boltmap.analyze import DIRS, Network, direction_index
from boltmap.blocks import Pos

SIMPLIFY_TOLERANCE = 2.0   # blocks (3D)
VERTICAL_MIN_RISE = 8      # |dy| at least this ...
VERTICAL_MIN_SLOPE = 0.25  # ... and at least this share of the length -> "vertical"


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


def _douglas_peucker(pts, tol):
    """3D simplification, so a climb or drop keeps its own vertices."""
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
    return [p for p, k in zip(pts, keep) if k]


def straighten(points: list[tuple[float, float, float]]) -> list[Pos]:
    """A centreline -> integer points where every consecutive pair is exactly 8-way."""
    verts = [tuple(int(round(v)) for v in p) for p in _douglas_peucker(points, SIMPLIFY_TOLERANCE)]
    out: list[Pos] = [verts[0]]
    for a, b in zip(verts, verts[1:]):
        dx, dz = b[0] - a[0], b[2] - a[2]
        if dx == 0 and dz == 0:
            continue
        sx, sz = (dx > 0) - (dx < 0), (dz > 0) - (dz < 0)
        diag = min(abs(dx), abs(dz))
        axis = max(abs(dx), abs(dz)) - diag
        axis_step = (sx * axis, 0) if abs(dx) >= abs(dz) else (0, sz * axis)
        diag_step = (sx * diag, sz * diag)
        pieces = [axis_step, diag_step] if axis >= diag else [diag_step, axis_step]
        total = math.hypot(dx, dz)
        cx, cz, walked = a[0], a[2], 0.0
        for px, pz in pieces:
            if px == 0 and pz == 0:
                continue
            cx, cz = cx + px, cz + pz
            walked += math.hypot(px, pz)
            y = int(round(a[1] + (b[1] - a[1]) * walked / total))
            out.append((cx, y, cz))
    if len(out) == 1:
        out.append(verts[-1])
    return out


def _polyline_length(pts) -> float:
    return sum(_hlen(a, b) for a, b in zip(pts, pts[1:]))


def build_segments(net: Network) -> tuple[list[Segment], list[Branch]]:
    straight = [straighten(line.points) for line in net.lines]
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
            hd = None if da is None else int(round(da + walked))
            segments.append(Segment(a, b, direction_of(a, b), segment_type(a, b),
                                    int(round(_hlen(a, b))), hd, i))
            walked += _hlen(a, b)
    return segments, branches
