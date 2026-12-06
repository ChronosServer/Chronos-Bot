import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from boltmap.analyze import Line, Network, Node
from boltmap.geometry import build_segments
from boltmap.geometry import Branch
from boltmap.output import build_document, progress_document, render_png, render_svg

PAGE_SEGMENT_KEYS = {"type", "direction", "length", "start", "end", "hub_distance"}


def _net():
    nodes = {
        0: Node(0, "hub", (0, 91, 0), 1),
        1: Node(1, "junction", (0, 92, -100), 2),
        2: Node(2, "station", (50, 92, -150), 1),
    }
    lines = [
        # stored far end first: the output must still draw it from the hub outward
        Line(1, 0, [(0.0, 92.0, -100.0), (0.0, 92.0, -50.0), (0.0, 91.0, 0.0)]),
        Line(1, 2, [(0.0, 92.0, -100.0), (50.0, 92.0, -150.0)]),
    ]
    return Network(nodes, lines, {"single_lane": 0, "dead_ends_clipped": 0})


def _doc():
    net = _net()
    segments, branches = build_segments(net)
    doc = build_document(net, segments, rails=1234, chunks_read=10, chunks_failed=1,
                         foreign_rails=5, clipped=0, scan_seconds=1.5,
                         now=datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc))
    return doc, branches


def test_document_shape():
    doc, _ = _doc()
    assert doc["stations"] == [{"x": 0, "y": 91, "z": 0, "is_hub": True},
                               {"x": 50, "y": 92, "z": -150, "is_hub": False}]
    assert doc["junctions"] == [{"x": 0, "y": 92, "z": -100, "connections": 2}]
    for s in doc["segments"]:
        assert set(s) == PAGE_SEGMENT_KEYS
        assert set(s["start"]) == {"x", "y", "z"}
    assert doc["segments"][0]["start"] == {"x": 0, "y": 91, "z": 0}
    assert doc["segments"][0]["hub_distance"] == 0
    assert doc["total_length"] == sum(s["length"] for s in doc["segments"]) == 171
    assert doc["progress"] == {"complete": True, "blocks_found": 1234}
    assert doc["summary"] == {"rails": 1234, "chunks_read": 10, "chunks_failed": 1, "clipped": 0,
                              "single_lane": 0, "foreign_rails": 5}
    assert doc["generated_at"] == "2026-12-06T12:00:00+00:00"
    json.dumps(doc)


def test_progress_document():
    p = progress_document(None, 5)
    assert p["segments"] == [] and p["junctions"] == [] and p["stations"] == []
    assert p["progress"] == {"complete": False, "blocks_found": 5}
    doc, _ = _doc()
    p = progress_document(doc, 7)
    assert p["segments"] == doc["segments"] and p["total_length"] == doc["total_length"]
    assert p["progress"] == {"complete": False, "blocks_found": 7}
    assert doc["progress"]["complete"] is True      # the previous doc isn't modified


def test_svg_lines_only():
    _, branches = _doc()
    svg = render_svg(branches)
    root = ET.fromstring(svg)
    ns = "{http://www.w3.org/2000/svg}"
    assert root.tag == ns + "svg" and root.get("viewBox")
    children = list(root)
    assert len(children) == 1 and children[0].tag == ns + "g" and children[0].get("id") == "lines"
    paths = list(children[0])
    assert paths and all(p.tag == ns + "path" for p in paths)
    ids = [p.get("id") for p in paths]
    assert all(re.fullmatch(r"line-\d{5}-d\d{6}", i) for i in ids)
    assert [int(i[-6:]) for i in ids] == sorted(int(i[-6:]) for i in ids)
    for p in paths:
        assert re.fullmatch(r"M-?\d+ -?\d+( L-?\d+ -?\d+)+", p.get("d"))
    assert paths[0].get("d").startswith("M0 0 ")   # drawn from the hub outward
    for bad in ("text", "rect", "circle", "transform", "class", "<use"):
        assert bad not in svg


def test_png_lines_on_transparent():
    import io
    from PIL import Image
    branches = [Branch(0, [(0, 92, 0), (1000, 92, 0)], 0),
                Branch(1, [(0, 92, 0), (0, 92, 500)], 0)]
    img = Image.open(io.BytesIO(render_png(branches, max_side=1000, margin=32)))
    assert img.mode == "RGBA"
    assert max(img.size) == 1000                      # longest side scaled to max_side
    w, h = img.size
    s = (w - 1) / (1000 + 64)                         # px per block
    on_line = img.getpixel((round((500 + 32) * s), round(32 * s)))
    assert on_line[3] > 200
    assert all(abs(c - e) <= 2 for c, e in zip(on_line[:3], (0xEB, 0xE8, 0xE6)))   # resampling rounds
    assert img.getpixel((w - 2, h - 2))[3] == 0       # background is transparent
    assert img.getpixel((round(32 * s), round((250 + 32) * s)))[3] > 200   # the south line


def test_png_empty_network():
    import io
    from PIL import Image
    img = Image.open(io.BytesIO(render_png([])))
    assert img.size[0] > 0 and img.getpixel((0, 0))[3] == 0
