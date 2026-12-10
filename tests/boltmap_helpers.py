"""Test-only block sources for the bolt map scanner."""
import math
from pathlib import Path

import nbt.nbt as nbt
import pytest

# The owner's schematics are world data: kept on the dev machine only (git-ignored, never
# pushed; the repo is public). Tests that need one skip when it is missing.
FIXTURES = Path(__file__).resolve().parent.parent / "private" / "fixtures"
FIXTURE = FIXTURES / "bolt_network_example.litematic"


def require(path):
    """Skip the test when a private fixture isn't on this machine."""
    if not Path(path).exists():
        pytest.skip(f"private fixture {Path(path).name} not present (not in git)")
    return path
ORIGIN = (-181, 86, -1862)  # the owner's litematic origin in the world


def _strip(name):
    return name[10:] if name.startswith("minecraft:") else name


class DictSource:
    def __init__(self, blocks):
        self.blocks = dict(blocks)

    def block_at(self, x, y, z):
        return self.blocks.get((x, y, z))

    def positions(self, names):
        return [p for p, b in self.blocks.items() if b[0] in names]


class LitematicSource(DictSource):
    """Every non-air block of a litematic, shifted to world coordinates."""

    def __init__(self, path=FIXTURE, origin=ORIGIN):
        f = nbt.NBTFile(str(path))
        blocks = {}
        ox0, oy0, oz0 = origin
        for reg in f["Regions"].values():
            pos = [reg["Position"][k].value for k in "xyz"]
            size = [reg["Size"][k].value for k in "xyz"]
            # a negative size extends the region the other way from its position
            mins = [p + s + 1 if s < 0 else p for p, s in zip(pos, size)]
            sx, sy, sz = (abs(s) for s in size)
            palette = []
            for e in reg["BlockStatePalette"]:
                props = {k: v.value for k, v in e["Properties"].items()} if "Properties" in e else {}
                palette.append((_strip(e["Name"].value), props))
            bits = max(2, math.ceil(math.log2(len(palette))))
            mask = (1 << bits) - 1
            big = 0  # litematic entries span longs: treat the array as one bit string
            for i, v in enumerate(reg["BlockStates"].value):
                big |= (v & 0xFFFFFFFFFFFFFFFF) << (64 * i)
            for idx in range(sx * sy * sz):
                v = (big >> (idx * bits)) & mask
                if v == 0 and palette[0][0] == "air":
                    continue
                if palette[v][0] in ("air", "cave_air", "void_air"):
                    continue
                x = idx % sx
                z = (idx // sx) % sz
                y = idx // (sx * sz)
                blocks[(mins[0] + x + ox0, mins[1] + y + oy0, mins[2] + z + oz0)] = palette[v]
        super().__init__(blocks)


# ---------- region files (current chunk format) ----------

def pack_indices(indices, palette_len):
    """Pack 4096 palette indices the way chunk sections do: entries never span longs."""
    bits = max(4, math.ceil(math.log2(palette_len)))
    per = 64 // bits
    longs = []
    for i in range(0, len(indices), per):
        v = 0
        for j, idx in enumerate(indices[i:i + per]):
            v |= idx << (j * bits)
        longs.append(v - (1 << 64) if v >= 1 << 63 else v)  # NBT longs are signed
    return longs


def make_section(y, palette, indices=None):
    """A section compound; palette = [(name, props)], indices = 4096 ints (None = all palette[0])."""
    sec = nbt.TAG_Compound()
    sec.tags.append(nbt.TAG_Byte(name="Y", value=y))
    bs = nbt.TAG_Compound(name="block_states")
    pal = nbt.TAG_List(name="palette", type=nbt.TAG_Compound)
    for name, props in palette:
        e = nbt.TAG_Compound()
        e.tags.append(nbt.TAG_String(name="Name", value=name if ":" in name else "minecraft:" + name))
        if props:
            p = nbt.TAG_Compound(name="Properties")
            for k, v in props.items():
                p.tags.append(nbt.TAG_String(name=k, value=v))
            e.tags.append(p)
        pal.tags.append(e)
    bs.tags.append(pal)
    if len(palette) > 1:
        data = nbt.TAG_Long_Array(name="data")
        data.value = pack_indices(indices, len(palette))
        bs.tags.append(data)
    sec.tags.append(bs)
    return sec


def make_chunk(sections):
    root = nbt.NBTFile()
    root.name = ""
    lst = nbt.TAG_List(name="sections", type=nbt.TAG_Compound)
    lst.tags.extend(sections)
    root.tags.append(lst)
    return root


def chunk_with_blocks(blocks):
    """blocks: {(lx, y, lz): (name, props)} inside one chunk (lx, lz 0..15) -> chunk NBT."""
    by_sec = {}
    for (lx, y, lz), b in blocks.items():
        by_sec.setdefault(y // 16, {})[(lx, y % 16, lz)] = b
    sections = []
    for sy, bl in sorted(by_sec.items()):
        palette = [("air", {})]
        indices = [0] * 4096
        for (lx, ly, lz), b in bl.items():
            if b not in palette:
                palette.append(b)
            indices[(ly * 16 + lz) * 16 + lx] = palette.index(b)
        sections.append(make_section(sy, palette, indices))
    return make_chunk(sections)


def write_region(path, chunks, raw=None):
    """chunks: {(cx, cz): NBTFile} (absolute chunk coords inside this region), compressed with
    zlib. raw: {(cx, cz): (compression_byte, payload_bytes)} written as is (broken chunks)."""
    import io
    import struct
    import zlib
    entries = {}
    for (cx, cz), root in chunks.items():
        buf = io.BytesIO()
        root.write_file(buffer=buf)
        entries[(cx, cz)] = (2, zlib.compress(buf.getvalue()))
    entries.update(raw or {})
    header = bytearray(8192)
    body = bytearray()
    sector = 2
    for (cx, cz), (comp, payload) in entries.items():
        blob = struct.pack(">IB", len(payload) + 1, comp) + payload
        blob += b"\0" * (-len(blob) % 4096)
        n = len(blob) // 4096
        i = 4 * ((cx & 31) + (cz & 31) * 32)
        header[i:i + 4] = struct.pack(">I", (sector << 8) | n)
        body += blob
        sector += n
    Path(path).write_bytes(bytes(header) + bytes(body))


_LITEMATIC = None


def litematic():
    """The fixture, loaded once per test session. Don't mutate it: copy .blocks first."""
    global _LITEMATIC
    if _LITEMATIC is None:
        _LITEMATIC = LitematicSource(require(FIXTURE))
    return _LITEMATIC


def neighbours26(p):
    x, y, z = p
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                if dx or dy or dz:
                    yield (x + dx, y + dy, z + dz)
