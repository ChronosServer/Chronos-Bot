"""Flood fill over touching rails from the start block, keeping only the bolt network."""
import math
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable

from boltmap.blocks import PISTONS, RAILS, Block, BlockSource, Pos

PISTON_REACH = 2        # a bolt rail has a piston within this many blocks horizontally
PISTONLESS_MAX = 256    # longest piston-less run explored before giving up on it
BRIDGE_SPAN = 8         # a piston-less piece joining bolt rails farther apart than this is kept
MACHINERY_MAX = 64      # a small piston-less piece with detector/activator rails = station machinery
PROGRESS_EVERY = 5.0    # seconds


class ScanError(Exception):
    """A scan that can't produce a map; the message is shown to the admin."""


@dataclass
class CrawlResult:
    rails: dict[Pos, Block]
    clipped: set[Pos] = field(default_factory=set)
    foreign_rails: int = 0


def _neighbours(p):
    x, y, z = p
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                if dx or dy or dz:
                    yield (x + dx, y + dy, z + dz)


def is_bolt_rail(source: BlockSource, pos: Pos) -> bool:
    x, y, z = pos
    r = PISTON_REACH
    for dy in (0, -1, 1):
        for dx in range(-r, r + 1):
            for dz in range(-r, r + 1):
                b = source.block_at(x + dx, y + dy, z + dz)
                if b is not None and b[0] in PISTONS:
                    return True
    return False


def crawl(source: BlockSource, start: Pos, hub_center: Pos, max_radius: int, max_rails: int,
          deadline: float | None = None,
          progress: Callable[[int], None] | None = None) -> CrawlResult:
    first = source.block_at(*start)
    if first is None or first[0] not in RAILS:
        raise ScanError(f"start block is not a rail at {start[0]} {start[1]} {start[2]}")
    hx, _, hz = hub_center
    rails: dict[Pos, Block] = {start: first}
    bolt: dict[Pos, bool] = {}
    run: dict[Pos, int] = {}      # piston-less rails since the last bolt rail
    clipped: set[Pos] = set()
    queue = deque([start])
    bolt[start] = is_bolt_rail(source, start)
    run[start] = 0 if bolt[start] else 1
    last_progress = time.monotonic()
    while queue:
        p = queue.popleft()
        if run[p] > PISTONLESS_MAX:
            continue
        for q in _neighbours(p):
            if q in rails:
                continue
            b = source.block_at(*q)
            if b is None or b[0] not in RAILS:
                continue
            if math.hypot(q[0] - hx, q[2] - hz) > max_radius:
                clipped.add(p)
                continue
            rails[q] = b
            bolt[q] = is_bolt_rail(source, q)
            run[q] = 0 if bolt[q] else run[p] + 1
            queue.append(q)
            if len(rails) > max_rails:
                raise ScanError(f"more than {max_rails} rails, stopped")
        now = time.monotonic()
        if deadline is not None and now > deadline:
            raise ScanError("scan timed out")
        if progress is not None and now - last_progress >= PROGRESS_EVERY:
            progress(len(rails))
            last_progress = now
    if deadline is not None and time.monotonic() > deadline:
        raise ScanError("scan timed out")

    # piston-less pieces: keep the ones that join bolt rails far apart (part of the
    # network) or are station machinery (small, with detector/activator rails; a module's
    # detector and activator rails sit in separate pieces); drop the rest (foreign systems)
    foreign = 0
    seen: set[Pos] = set()
    for p in list(rails):
        if bolt[p] or p in seen:
            continue
        comp, todo, touches = [], [p], []
        seen.add(p)
        while todo:
            c = todo.pop()
            comp.append(c)
            for q in _neighbours(c):
                if q not in rails:
                    continue
                if bolt[q]:
                    touches.append(q)
                elif q not in seen:
                    seen.add(q)
                    todo.append(q)
        names = {rails[c][0] for c in comp}
        module = len(comp) <= MACHINERY_MAX and bool(names & {"detector_rail", "activator_rail"})
        bridge = bool(touches) and (
            max(t[0] for t in touches) - min(t[0] for t in touches) > BRIDGE_SPAN
            or max(t[2] for t in touches) - min(t[2] for t in touches) > BRIDGE_SPAN)
        if not (module or bridge):
            for c in comp:
                del rails[c]
                clipped.discard(c)
            foreign += len(comp)
    return CrawlResult(rails=rails, clipped=clipped, foreign_rails=foreign)
