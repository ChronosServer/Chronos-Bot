"""Read blocks straight from Minecraft region files (current chunk format)."""
import gzip
import io
import math
import os
import struct
import time
import zlib
from array import array
from collections import OrderedDict

import nbt.nbt as nbt

from boltmap.blocks import Block

_MASK64 = 0xFFFFFFFFFFFFFFFF
_AIR = {"air", "cave_air", "void_air"}


class UnsupportedChunk(Exception):
    pass


def _strip(name: str) -> str:
    return name[10:] if name.startswith("minecraft:") else name


def _palette(block_states) -> list[Block]:
    out = []
    for e in block_states["palette"]:
        props = {k: v.value for k, v in e["Properties"].items()} if "Properties" in e else {}
        out.append((_strip(e["Name"].value), props))
    return out


def _unpack(n_palette: int, longs) -> list[int]:
    bits = max(4, math.ceil(math.log2(n_palette)))
    per = 64 // bits
    mask = (1 << bits) - 1
    out = []
    for v in longs:
        v &= _MASK64
        for _ in range(per):
            out.append(v & mask)
            v >>= bits
    return out[:4096]


def decode_section(block_states) -> tuple[list[Block], list[int] | None]:
    """A section's palette and its 4096 indices ((y*16 + z)*16 + x), or None for a
    one-entry palette. Entries never span longs (1.16+)."""
    palette = _palette(block_states)
    if len(palette) <= 1 or "data" not in block_states:
        return palette, None
    return palette, _unpack(len(palette), block_states["data"].value)


def read_chunk(region_path: str, cx: int, cz: int):
    """The chunk's NBT, or None when the region file or the chunk doesn't exist."""
    if not os.path.exists(region_path):
        return None
    with open(region_path, "rb") as f:
        f.seek(4 * ((cx & 31) + (cz & 31) * 32))
        loc = struct.unpack(">I", f.read(4))[0]
        if loc == 0:
            return None
        f.seek((loc >> 8) * 4096)
        length, comp = struct.unpack(">IB", f.read(5))
        payload = f.read(length - 1)
    if comp == 1:
        raw = gzip.decompress(payload)
    elif comp == 2:
        raw = zlib.decompress(payload)
    elif comp == 3:
        raw = payload
    else:
        raise UnsupportedChunk(f"chunk {cx} {cz}: compression type {comp} not supported")
    return nbt.NBTFile(buffer=io.BytesIO(raw))


class RegionSource:
    """BlockSource over a dimension's region directory. Chunks are kept in an LRU (the crawl
    reads locally); a section is decoded only when a block in it is first read, into a
    compact array (~8 KiB). A chunk that can't be read is retried once, then counted and
    treated as empty."""

    def __init__(self, region_dir: str, max_chunks: int = 512, retry_wait: float = 0.5):
        self.region_dir = region_dir
        self.max_chunks = max_chunks
        self.retry_wait = retry_wait
        self.chunks_read = 0
        self.sections_decoded = 0
        self.chunks_failed = 0
        self.failed_chunks: list[tuple[int, int]] = []
        self._cache: OrderedDict = OrderedDict()

    def _load(self, cx, cz):
        path = os.path.join(self.region_dir, f"r.{cx >> 5}.{cz >> 5}.mca")
        for attempt in (0, 1):
            try:
                root = read_chunk(path, cx, cz)
                break
            except Exception as e:  # mid-save, corrupt, unsupported compression
                if attempt == 1:
                    print(f"[boltmap] chunk {cx} {cz} unreadable: {e!r}", flush=True)
                    self.chunks_failed += 1
                    self.failed_chunks.append((cx, cz))
                    return {}
                time.sleep(self.retry_wait)
        if root is None:
            return {}
        self.chunks_read += 1
        sections = {}
        for sec in root["sections"] if "sections" in root else []:
            if "block_states" not in sec:
                continue
            bs = sec["block_states"]
            pal = _palette(bs)
            raw = array("q", bs["data"].value) if len(pal) > 1 and "data" in bs else None
            sections[sec["Y"].value] = [pal, raw]   # unpacked on first use
        return sections

    def _chunk(self, cx, cz):
        key = (cx, cz)
        c = self._cache.get(key)
        if c is None:
            c = self._load(cx, cz)
            self._cache[key] = c
            if len(self._cache) > self.max_chunks:
                self._cache.popitem(last=False)
        else:
            self._cache.move_to_end(key)
        return c

    def block_at(self, x: int, y: int, z: int) -> Block | None:
        chunk = self._chunk(x >> 4, z >> 4)
        sec = chunk.get(y >> 4)
        if sec is None:
            return None
        if isinstance(sec, list):
            pal, raw = sec
            sec = (pal, None if raw is None else array("H", _unpack(len(pal), raw)))
            chunk[y >> 4] = sec
            self.sections_decoded += 1
        palette, idx = sec
        b = palette[0] if idx is None else palette[idx[((y & 15) * 16 + (z & 15)) * 16 + (x & 15)]]
        return None if b[0] in _AIR else b
