import math

import pytest

from boltmap.analyze import analyze
from boltmap.crawl import crawl
from boltmap_helpers import litematic

START = (247, 92, -146)
HUB = (264, 91, -162)


@pytest.fixture(scope="module")
def net():
    src = litematic()
    return analyze(crawl(src, START, HUB, 7500, 3_000_000), src, HUB, 40)


def _h(a, b):
    return math.hypot(a[0] - b[0], a[2] - b[2])


def _near(net, kind, pos, r=8):
    return [n for n in net.nodes.values() if n.kind == kind and _h(n.pos, pos) <= r]


def _clusters(points, link=10):
    groups = []
    for p in points:
        hit = [g for g in groups if any(max(abs(p[0] - q[0]), abs(p[2] - q[2])) <= link for q in g)]
        merged = [p]
        for g in hit:
            merged += g
            groups.remove(g)
        groups.append(merged)
    return groups


def test_hub(net):
    hubs = [n for n in net.nodes.values() if n.kind == "hub"]
    assert len(hubs) == 1
    assert hubs[0].pos == HUB


def test_module_stations(net):
    src = litematic()
    modules = _clusters(src.positions({"detector_rail", "activator_rail"}))
    assert len(modules) == 8
    for g in modules:
        c = (sum(p[0] for p in g) / len(g), 0, sum(p[2] for p in g) / len(g))
        assert len(_near(net, "station", c)) == 1, f"module at {c}"


def test_dropin_station(net):
    # owner: the cart drops in at -115 92 53, the arriving lane ends at -109 92 53
    assert len(_near(net, "station", (-112, 92, 53))) == 1


def test_known_junctions(net):
    x = _near(net, "junction", (264, 92, -696))
    assert [n.connections for n in x] == [4]          # main N-S line x E-W line
    t = _near(net, "junction", (29, 92, -696))
    assert [n.connections for n in t] == [3]          # slope line from the roof station meets E-W
    c = _near(net, "junction", (-55, 92, -696))
    assert [n.connections for n in c] == [2]          # corner turning north to a station


def test_cut_branches_not_junctions(net):
    # real junctions in the world, but the litematic cuts their branches off
    assert not _near(net, "junction", (264, 92, -1514), 12)
    assert not _near(net, "junction", (264, 92, -1252), 12)


def test_lines_end_at_nodes(net):
    for line in net.lines:
        assert line.a in net.nodes and line.b in net.nodes
        assert line.points[0] == pytest.approx(net.nodes[line.a].pos)
        assert line.points[-1] == pytest.approx(net.nodes[line.b].pos)


def test_no_double_lines(net):
    # the two lanes of a line are drawn as one: no two lines run side by side 3..9 apart
    def sample(line):
        return line.points[::4]
    for i, a in enumerate(net.lines):
        pa = sample(a)
        for b in net.lines[i + 1:]:
            pb = sample(b)
            if len(pa) < 5 or len(pb) < 5:
                continue
            close = sum(1 for p in pa if 3 <= min(_h(p, q) for q in pb) <= 9)
            assert close < 0.5 * min(len(pa), len(pb)), (a.points[0], b.points[0])


def _summary(n):
    kinds = sorted((k.kind, k.connections) for k in n.nodes.values())
    return kinds, len(n.lines)


def test_foreign_line_leaves_no_trace(net):
    # review C1: the 2-3 foreign rails kept beside the lane's pistons must not make a
    # junction, a station or a single-lane line
    from boltmap_helpers import DictSource
    from boltmap.blocks import RAILS
    src = litematic()
    blocks = dict(src.blocks)
    for i in range(40):
        blocks[(260 - i, 93, -1600)] = ("rail", {"shape": "east_west"})
    s2 = DictSource(blocks)
    n2 = analyze(crawl(s2, START, HUB, 7500, 3_000_000), s2, HUB, 40)
    assert _summary(n2) == _summary(net)


def test_unreadable_chunk_is_not_a_station():
    # review I4: a chunk that can't be read cuts the line; its cut ends are not stations
    from boltmap_helpers import DictSource
    src = litematic()
    hole = (261 >> 4, -1400 >> 4)             # a chunk on the main N-S line
    blocks = {p: b for p, b in src.blocks.items() if (p[0] >> 4, p[2] >> 4) != hole}
    s2 = DictSource(blocks)
    n2 = analyze(crawl(s2, START, HUB, 7500, 3_000_000), s2, HUB, 40, failed_chunks={hole})
    assert not [n for n in n2.nodes.values() if n.kind == "station"
                and abs(n.pos[0] - 264) <= 10 and -1430 <= n.pos[2] <= -1370]


def test_analyze_deadline():
    # review I2: the deadline covers the analysis too
    from boltmap.crawl import ScanError
    src = litematic()
    res = crawl(src, START, HUB, 7500, 3_000_000)
    with pytest.raises(ScanError, match="timed out"):
        analyze(res, src, HUB, 40, deadline=0.0)
