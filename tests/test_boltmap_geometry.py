import pytest

from boltmap.analyze import analyze
from boltmap.crawl import crawl
from boltmap.geometry import MIN_RUN, build_segments, direction_of, segment_type, straighten
from boltmap_helpers import litematic

START = (247, 92, -146)
HUB = (264, 91, -162)


def _eight_way(a, b):
    dx, dz = b[0] - a[0], b[2] - a[2]
    return (dx or dz) and (dx == 0 or dz == 0 or abs(dx) == abs(dz))


def test_straighten_wobbly_axis_line():
    pts = [(264.0 + (0.5 if i % 2 else 0.0), 92.0, -float(i)) for i in range(101)]
    pts[-1] = (264.0, 92.0, -100.0)
    assert straighten(pts) == [(264, 92, 0), (264, 92, -100)]


def test_straighten_45_bend():
    pts = [(float(i), 92.0, 0.0) for i in range(51)] + [(50.0 + i, 92.0, -float(i)) for i in range(1, 31)]
    out = straighten(pts)
    assert out == [(0, 92, 0), (50, 92, 0), (80, 92, -30)]
    assert direction_of(out[0], out[1]) == "E"
    assert direction_of(out[1], out[2]) == "NE"


def test_straighten_skewed_piece_is_one_run():
    # owner 2026-12-10: no small elbows; a slightly skewed piece is one straight run
    out = straighten([(0.0, 92.0, 0.0), (20.0, 92.0, 3.0)])
    assert out == [(0, 92, 2), (20, 92, 2)]


def test_straighten_rounded_turn_is_one_corner():
    # lanes round a corner over a few blocks: drawn as one sharp corner, no small diagonal
    pts = ([(float(i), 92.0, 0.0) for i in range(48)] + [(48.0, 92.0, -1.0), (49.0, 92.0, -2.0)]
           + [(50.0, 92.0, -float(i)) for i in range(3, 31)])
    assert straighten(pts) == [(0, 92, 0), (50, 92, 0), (50, 92, -30)]


def test_straighten_keeps_a_real_chamfer():
    pts = ([(float(i), 92.0, 0.0) for i in range(41)] + [(40.0 + i, 92.0, -float(i)) for i in range(1, 11)]
           + [(50.0, 92.0, -float(i)) for i in range(11, 41)])
    assert straighten(pts) == [(0, 92, 0), (40, 92, 0), (50, 92, -10), (50, 92, -40)]


def test_types():
    assert segment_type((0, 92, 0), (0, 92, -100)) == "straight"
    assert direction_of((0, 92, 0), (0, 92, -100)) == "N"
    assert segment_type((0, 92, 0), (20, 92, 20)) == "diagonal"
    assert direction_of((0, 92, 0), (20, 92, 20)) == "SE"
    assert segment_type((0, 92, 0), (0, 152, -120)) == "vertical"
    assert segment_type((0, 92, 0), (0, 40, -120)) == "vertical"
    assert segment_type((0, 92, 0), (0, 99, -120)) == "straight"


@pytest.fixture(scope="module")
def built():
    src = litematic()
    net = analyze(crawl(src, START, HUB, 7500, 3_000_000), src, HUB, 40)
    return net, build_segments(net)


def test_litematic_segments_exact(built):
    net, (segments, branches) = built
    assert segments
    for s in segments:
        assert _eight_way(s.start, s.end), s
        assert s.length == round(((s.end[0] - s.start[0]) ** 2 + (s.end[2] - s.start[2]) ** 2) ** 0.5)
        assert s.hub_distance is not None


def test_litematic_branches_point_away_from_hub(built):
    net, (segments, branches) = built
    hub = next(n for n in net.nodes.values() if n.kind == "hub")
    from_hub = [b for b in branches if b.points[0] == hub.pos]
    assert len(from_hub) == hub.connections
    for b in from_hub:
        assert b.hub_distance == 0
    first = {s.line_index: s for s in segments if s.hub_distance is not None}
    by_line = {}
    for s in segments:
        by_line.setdefault(s.line_index, []).append(s)
    for segs in by_line.values():
        ds = [s.hub_distance for s in segs]
        assert ds == sorted(ds)            # walking a line goes away from the hub
        for a, b in zip(segs, segs[1:]):
            assert a.end == b.start        # segments of a line join up


def test_litematic_roof_climb_is_vertical(built):
    # the line from the roof station (30, 151, -1025) down to the E-W line climbs ~60 blocks
    # over ~120: that stretch is its own "vertical" segment, the flat part is not
    net, (segments, branches) = built
    near = [s for s in segments if abs(s.start[0] - 29) <= 3 and -1030 <= min(s.start[2], s.end[2]) <= -690]
    vertical = [s for s in near if s.type == "vertical"]
    assert vertical
    assert max(abs(s.end[1] - s.start[1]) for s in vertical) >= 50
    assert any(s.type == "straight" for s in near)


def test_straighten_keeps_slope_break():
    flat = [(0.0, 92.0, -float(i)) for i in range(100)]
    climb = [(0.0, 92.0 + i / 2, -100.0 - i) for i in range(1, 121)]
    out = straighten(flat + climb)
    assert len(out) == 3
    assert out[0] == (0, 92, 0) and out[2] == (0, 152, -220)
    assert out[1][0] == 0 and abs(out[1][2] + 100) <= 2 and abs(out[1][1] - 92) <= 1


def test_litematic_no_small_pieces(built):
    # every piece is at least MIN_RUN long: no elbows at turns, no jogs into nodes
    net, (segments, branches) = built
    assert not [s for s in segments if s.length < MIN_RUN]


def test_litematic_stations_on_their_line(built):
    # a station sits on its line's axis: the piece into it keeps the line's direction
    net, (segments, branches) = built
    stations = {n.pos for n in net.nodes.values() if n.kind == "station"}
    by_line = {}
    for s in segments:
        by_line.setdefault(s.line_index, []).append(s)
    for segs in by_line.values():
        last = segs[-1]
        if last.end in stations and len(segs) > 1:
            assert last.length >= 16 or last.direction == segs[-2].direction, last


def test_litematic_lines_meet_at_nodes(built):
    # every line starts and ends exactly on its nodes (the page draws them there)
    net, (segments, branches) = built
    for line, b in zip(net.lines, branches):
        ends = {b.points[0], b.points[-1]}
        for nid in (line.a, line.b):
            if nid is not None:
                assert net.nodes[nid].pos in ends
