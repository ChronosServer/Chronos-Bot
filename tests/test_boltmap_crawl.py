import math

import pytest

from boltmap.blocks import PISTONS, RAILS
from boltmap.crawl import ScanError, crawl
from boltmap_helpers import DictSource, litematic, neighbours26

START = (247, 92, -146)
HUB = (264, 91, -162)


def _run(src, **kw):
    args = dict(start=START, hub_center=HUB, max_radius=7500, max_rails=3_000_000)
    args.update(kw)
    return crawl(src, **args)


def _component(src, start):
    rails = set(src.positions(RAILS))
    seen, todo = {start}, [start]
    while todo:
        p = todo.pop()
        for q in neighbours26(p):
            if q in rails and q not in seen:
                seen.add(q)
                todo.append(q)
    return seen


def _has_piston(src, p):
    x, y, z = p
    return any((src.block_at(x + a, y + c, z + b) or ("",))[0] in PISTONS
               for a in range(-2, 3) for b in range(-2, 3) for c in (-1, 0, 1))


def test_crawl_litematic_reaches_every_bolt_rail():
    src = litematic()
    res = _run(src)
    comp = _component(src, START)
    bolt = {p for p in comp if _has_piston(src, p)}
    assert len(bolt) > 14000
    assert bolt <= set(res.rails)
    assert all(res.rails[p][0] in RAILS for p in res.rails)
    assert not res.clipped


def test_start_not_rail():
    with pytest.raises(ScanError, match="start block is not a rail at 247 92 -146"):
        _run(DictSource({}))


def test_foreign_line_dropped():
    src = litematic()
    blocks = dict(src.blocks)
    # a piston-less rail line leaving the west lane of the N-S line (x=261) westwards, one
    # block up, attached diagonally to the lane rail at (261, 92, -1600)
    assert blocks[(261, 92, -1600)][0] in RAILS
    foreign = [(260 - i, 93, -1600) for i in range(40)]
    for p in foreign:
        assert p not in blocks
        blocks[p] = ("rail", {"shape": "east_west"})
    res = _run(DictSource(blocks))
    kept = [p for p in foreign if p in res.rails]
    assert len(kept) <= 3          # only rails still within 2 of the lane's pistons
    assert res.foreign_rails >= 37


def test_clipping():
    res = _run(litematic(), max_radius=1000)
    assert res.clipped
    assert all(math.hypot(x - HUB[0], z - HUB[2]) <= 1000 for x, _, z in res.rails)


def test_max_rails():
    with pytest.raises(ScanError, match="more than 100 rails"):
        _run(litematic(), max_rails=100)


def test_deadline():
    with pytest.raises(ScanError, match="timed out"):
        _run(litematic(), deadline=0.0)


def test_station_machinery_kept():
    # inside a station module the detector and activator rails sit in separate
    # piston-less pieces; all of them must survive (station detection needs them)
    src = litematic()
    comp = _component(src, START)
    machinery = {p for p in comp if src.block_at(*p)[0] in ("detector_rail", "activator_rail")}
    assert len(machinery) >= 28
    assert machinery <= set(_run(src).rails)
