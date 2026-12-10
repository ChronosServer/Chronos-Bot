"""The owner's second litematic (2026-12-10): the hub, the station loops at -470/-262 -165,
the line dropping west to the station at -1361 -1305, the stations at 947 -634 / 954 -502.
On the live map (old drawing) these showed a line running past a station and coming back
diagonally, small jogs into stations, and elbows at turns."""
import gzip
import json
from pathlib import Path

import pytest

from boltmap.analyze import analyze
from boltmap.crawl import CrawlResult, crawl, is_bolt_rail
from boltmap.geometry import MIN_RUN, build_segments
from boltmap_helpers import FIXTURES, DictSource, require

FIXTURE = FIXTURES / "bolt_network_example_2.json.gz"
HUB = (264, 91, -162)


@pytest.fixture(scope="module")
def built():
    with gzip.open(require(FIXTURE), "rt", encoding="utf-8") as f:
        doc = json.load(f)
    src = DictSource({(x, y, z): (n, {}) for x, y, z, n in doc["blocks"]})
    regions = doc["regions"]
    rails = {}
    foreign = 0
    # the regions aren't joined to each other: crawl from a rail of every piece
    for p in sorted(p for p, b in src.blocks.items() if b[0].endswith("rail")):
        if p not in rails and is_bolt_rail(src, p):
            c = crawl(src, p, HUB, 7500, 3_000_000)
            rails.update(c.rails)
            foreign += c.foreign_rails

    def at_edge(p):   # a lane cut by the litematic's edge: like max_radius, not a station
        inside = [r for r in regions if r[0] <= p[0] <= r[1] and r[2] <= p[2] <= r[3]]
        return all(min(p[0] - r[0], r[1] - p[0], p[2] - r[2], r[3] - p[2]) <= 1 for r in inside)

    cr = CrawlResult(rails=rails, clipped={p for p in rails if at_edge(p)}, foreign_rails=foreign)
    net = analyze(cr, src, HUB, 40)
    segments, branches = build_segments(net)
    return net, segments


def _stations(net):
    return sorted(n.pos for n in net.nodes.values() if n.kind == "station")


def _into(segments, pos):
    return [s for s in segments if s.end == pos or s.start == pos]


def test_no_small_pieces(built):
    net, segments = built
    assert not [s for s in segments if s.length < MIN_RUN]


def test_station_loop_is_on_its_line(built):
    # picture 3: the lanes loop north past the station module and back; the line used to run
    # to z -178 and come back diagonally to a station at -452 -162
    net, segments = built
    st = [p for p in _stations(net) if -480 <= p[0] <= -440 and -190 <= p[2] <= -150]
    assert len(st) == 1
    assert st[0][0] == -470                       # on the N-S line from the junction
    (s,) = _into(segments, st[0])
    assert s.direction in ("N", "S") and s.start[0] == s.end[0] == -470


def test_dropping_line_ends_straight_in_one_station(built):
    # picture 4: W from the corner at -1150 -1305, down to y 67 and up again, into one station
    net, segments = built
    st = [p for p in _stations(net) if p[0] <= -1300]
    assert len(st) == 1 and st[0][2] == -1305
    line = [s for s in segments if s.start[2] == s.end[2] == -1305 and s.start[0] <= -1150]
    assert line and all(s.direction in ("E", "W") for s in line)
    assert any(s.type == "vertical" for s in line)


def test_stations_at_876_line_are_on_it(built):
    # picture 8: the station east of the junction at 876 -634 had a jog and a loop
    net, segments = built
    for z in (-634, -502):
        st = [p for p in _stations(net) if p[0] > 900 and p[2] == z]
        assert len(st) == 1, z
        (s,) = _into(segments, st[0])
        assert s.direction in ("E", "W") and s.start[2] == s.end[2] == z


def test_hub_has_four_arms(built):
    net, segments = built
    (hub,) = [n for n in net.nodes.values() if n.kind == "hub"]
    assert hub.connections == 4


LOOP = FIXTURES / "bolt_network_example_3.json.gz"


def test_cart_loop_station_is_one_station():
    # owner 2026-12-10: the line west from -1150 -1305 ends in ONE station; its cart-return
    # loop (lanes 2 apart west to -1383, then south) used to show as four stations
    with gzip.open(require(LOOP), "rt", encoding="utf-8") as f:
        doc = json.load(f)
    src = DictSource({(x, y, z): (n, {}) for x, y, z, n in doc["blocks"]})
    (x0, x1, z0, z1), = doc["regions"]
    c = crawl(src, (-1300, 67, -1308), HUB, 7500, 3_000_000)   # from the bolt, like a live scan
    clipped = {p for p in c.rails if min(p[0] - x0, x1 - p[0], p[2] - z0, z1 - p[2]) <= 1}
    net = analyze(CrawlResult(rails=c.rails, clipped=clipped, foreign_rails=c.foreign_rails),
                  src, HUB, 40)
    segments, _ = build_segments(net)
    stations = [n for n in net.nodes.values() if n.kind == "station"]
    assert len(stations) == 1 and stations[0].connections == 1
    assert stations[0].pos[2] == -1305 and -1390 <= stations[0].pos[0] <= -1360
    assert all(s.start[2] == s.end[2] == -1305 for s in segments)   # straight in, no jog


SHIFT = FIXTURES / "bolt_network_example_4.json.gz"


def test_line_shifting_across_a_diagonal_has_no_connector():
    # owner 2026-12-10: the E-W line runs at z 1510 west of the diagonal junction and at z 1518
    # east of it; each part ends on the diagonal, no made-up 8-block "N" piece to the marker
    with gzip.open(require(SHIFT), "rt", encoding="utf-8") as f:
        doc = json.load(f)
    src = DictSource({(x, y, z): (n, {}) for x, y, z, n in doc["blocks"]})
    (x0, x1, z0, z1), = doc["regions"]
    c = crawl(src, (-25, 92, 1424), HUB, 7500, 3_000_000)
    clipped = {p for p in c.rails if min(p[0] - x0, x1 - p[0], p[2] - z0, z1 - p[2]) <= 1}
    net = analyze(CrawlResult(rails=c.rails, clipped=clipped, foreign_rails=c.foreign_rails),
                  src, HUB, 40)
    segments, _ = build_segments(net)
    assert not [s for s in segments if s.direction in ("N", "S")]
    east = [s for s in segments if s.start[2] == s.end[2] == 1518]
    assert len(east) == 1
    end = min((east[0].start, east[0].end), key=lambda p: p[0])
    assert end[0] + end[2] == -101 + 1510          # on the diagonal x + z = 1409
