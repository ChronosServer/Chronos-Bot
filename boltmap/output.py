"""boltmap.json (read by the website's bolt map) and boltmap.svg (lines only, for video)."""
from datetime import datetime

from boltmap.analyze import Network
from boltmap.geometry import Branch, Segment


def _xyz(p):
    return {"x": p[0], "y": p[1], "z": p[2]}


def build_document(net: Network, segments: list[Segment], *, rails: int, chunks_read: int,
                   chunks_failed: int, foreign_rails: int, clipped: int, scan_seconds: float,
                   now: datetime) -> dict:
    nodes = sorted(net.nodes.values(), key=lambda n: (n.kind != "hub", n.id))
    segs = [{
        "type": s.type,
        "direction": s.direction,
        "length": s.length,
        "start": _xyz(s.start),
        "end": _xyz(s.end),
        "hub_distance": s.hub_distance,
    } for s in segments]
    return {
        "segments": segs,
        "junctions": [{**_xyz(n.pos), "connections": n.connections} for n in nodes if n.kind == "junction"],
        "stations": [{**_xyz(n.pos), "is_hub": n.kind == "hub"} for n in nodes if n.kind in ("hub", "station")],
        "total_length": sum(s["length"] for s in segs),
        "progress": {"complete": True, "blocks_found": rails},
        "generated_at": now.isoformat(),
        "scan_seconds": round(scan_seconds, 1),
        "summary": {
            "rails": rails,
            "chunks_read": chunks_read,
            "chunks_failed": chunks_failed,
            "clipped": clipped,
            "single_lane": net.summary.get("single_lane", 0),
            "foreign_rails": foreign_rails,
        },
    }


def progress_document(previous: dict | None, blocks_found: int) -> dict:
    """What the page sees while a scan runs: the last map, marked incomplete."""
    prev = previous or {}
    doc = {
        "segments": prev.get("segments", []),
        "junctions": prev.get("junctions", []),
        "stations": prev.get("stations", []),
        "total_length": prev.get("total_length", 0),
    }
    doc["progress"] = {"complete": False, "blocks_found": blocks_found}
    return doc


def render_svg(branches: list[Branch], margin: int = 32, stroke: float = 3.0) -> str:
    """Lines only: one path per branch, drawn away from the hub, ordered by hub distance.
    1 unit = 1 block, x = world x, y = world z (north up, like the map)."""
    UNREACHABLE = 999999
    order = sorted(branches, key=lambda b: (b.hub_distance is None, b.hub_distance or 0, b.line_index))
    pts = [p for b in order for p in b.points]
    if pts:
        min_x = min(p[0] for p in pts) - margin
        min_z = min(p[2] for p in pts) - margin
        w = max(p[0] for p in pts) + margin - min_x
        h = max(p[2] for p in pts) + margin - min_z
    else:
        min_x = min_z = 0
        w = h = 2 * margin
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{min_x} {min_z} {w} {h}" '
           f'width="{w}" height="{h}">',
           f'<g id="lines" fill="none" stroke="#ebe8e6" stroke-width="{stroke}" '
           f'stroke-linecap="round" stroke-linejoin="round">']
    for i, b in enumerate(order):
        if len(b.points) < 2:
            continue
        d = "M" + " L".join(f"{p[0]} {p[2]}" for p in b.points)
        dist = UNREACHABLE if b.hub_distance is None else min(b.hub_distance, UNREACHABLE)
        out.append(f'<path id="line-{i:05d}-d{dist:06d}" d="{d}"/>')
    out.append("</g>")
    out.append("</svg>")
    return "\n".join(out) + "\n"
