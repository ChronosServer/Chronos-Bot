import random

from boltmap.world import RegionSource, decode_section
from boltmap_helpers import chunk_with_blocks, make_section, write_region

RAIL = ("powered_rail", {"shape": "east_west", "powered": "false"})


def test_decode_section_sizes():
    for n in (2, 16, 17, 256):
        palette = [("air", {})] + [(f"block_{i}", {}) for i in range(n - 1)]
        rng = random.Random(n)
        indices = [rng.randrange(n) for _ in range(4096)]
        pal, got = decode_section(make_section(0, palette, indices)["block_states"])
        assert pal == palette
        assert got == indices


def test_decode_single_entry_palette():
    pal, got = decode_section(make_section(0, [("netherrack", {})])["block_states"])
    assert pal == [("netherrack", {})]
    assert got is None


def test_region_source_roundtrip(tmp_path):
    # chunk (2, -1) is in r.0.-1; local block (3, 87, 9) -> world (35, 87, -7)
    write_region(tmp_path / "r.0.-1.mca", {(2, -1): chunk_with_blocks({(3, 87, 9): RAIL})})
    # chunk (-1, -1) is in r.-1.-1; local (15, 92, 0) -> world (-1, 92, -16); section Y may be negative
    write_region(tmp_path / "r.-1.-1.mca", {(-1, -1): chunk_with_blocks({(15, 92, 0): RAIL, (0, -5, 0): ("netherrack", {})})})
    src = RegionSource(str(tmp_path), retry_wait=0)
    assert src.block_at(35, 87, -7) == RAIL
    assert src.block_at(35, 88, -7) is None          # air
    assert src.block_at(100, 87, 100) is None         # no region file
    assert src.block_at(3 * 16, 87, -7) is None       # region exists, chunk not generated
    assert src.block_at(-1, 92, -16) == RAIL
    assert src.block_at(-16, -5, -16) == ("netherrack", {})
    assert src.chunks_failed == 0
    assert src.chunks_read >= 2


def test_bad_chunk_counted(tmp_path):
    write_region(tmp_path / "r.0.0.mca", {}, raw={(0, 0): (4, b"lz4 data"), (1, 0): (2, b"not zlib")})
    src = RegionSource(str(tmp_path), retry_wait=0)
    assert src.block_at(0, 90, 0) is None
    assert src.block_at(16, 90, 0) is None
    assert src.block_at(1, 90, 1) is None  # cached as empty, not counted twice
    assert src.chunks_failed == 2
    assert sorted(src.failed_chunks) == [(0, 0), (1, 0)]


def test_sections_decoded_lazily(tmp_path):
    # review I3: only the sections actually read are decoded, and the cache is small
    write_region(tmp_path / "r.0.0.mca", {(0, 0): chunk_with_blocks(
        {(1, 10, 1): RAIL, (1, 90, 1): RAIL, (1, 120, 1): RAIL})})
    src = RegionSource(str(tmp_path), retry_wait=0)
    assert src.max_chunks <= 512
    assert src.block_at(1, 90, 1) == RAIL
    assert src.sections_decoded == 1
    assert src.block_at(1, 91, 1) is None
    assert src.sections_decoded == 1
