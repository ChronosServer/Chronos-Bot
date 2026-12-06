import json
import os
from datetime import datetime, time, timezone

from boltmap.config import load_bolt_config
from boltmap.scan import is_due, recover, run_scan
from boltmap_helpers import DictSource, litematic


def _cfg(tmp_path, **bolt):
    return load_bolt_config({"server": {"smp_path": str(tmp_path / "srv"), "smp_world_name": "w",
                                        "website_path": str(tmp_path / "web")},
                             "bolt_map": bolt})


def _old_map(cfg):
    os.makedirs(cfg.data_dir, exist_ok=True)
    path = os.path.join(cfg.data_dir, "boltmap.json")
    with open(path, "w") as f:
        json.dump({"segments": [{"old": True}], "junctions": [], "stations": [], "total_length": 1,
                   "progress": {"complete": True, "blocks_found": 1}}, f)
    stamp = datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp()
    os.utime(path, (stamp, stamp))
    return path, stamp


def test_run_scan_writes_files(tmp_path):
    cfg = _cfg(tmp_path)
    rep = run_scan(cfg, source=litematic())
    assert rep.ok, rep.error
    with open(os.path.join(cfg.data_dir, "boltmap.json")) as f:
        doc = json.load(f)
    assert doc["progress"]["complete"] is True
    assert rep.segments == len(doc["segments"]) > 0
    assert rep.stations == len(doc["stations"]) and rep.junctions == len(doc["junctions"])
    assert rep.svg_path == os.path.join(cfg.data_dir, "boltmap.svg") and os.path.exists(rep.svg_path)
    assert not os.path.exists(os.path.join(cfg.data_dir, "boltmap.json.prev"))
    assert rep.png_path == os.path.join(cfg.data_dir, "boltmap.png")
    with open(rep.png_path, "rb") as f:
        assert f.read(4)[1:] == b"PNG"
    assert not os.path.exists(rep.png_path + ".tmp")


def test_failure_restores_previous(tmp_path):
    cfg = _cfg(tmp_path)
    path, stamp = _old_map(cfg)
    rep = run_scan(cfg, source=DictSource({}))
    assert not rep.ok
    assert "start block is not a rail" in rep.error
    with open(path) as f:
        assert json.load(f)["segments"] == [{"old": True}]
    assert os.path.getmtime(path) == stamp
    assert not os.path.exists(path + ".prev")


def test_max_rails_restores(tmp_path):
    cfg = _cfg(tmp_path, max_rails=100)
    path, stamp = _old_map(cfg)
    rep = run_scan(cfg, source=litematic())
    assert not rep.ok and "more than 100 rails" in rep.error
    with open(path) as f:
        assert json.load(f)["segments"] == [{"old": True}]
    assert os.path.getmtime(path) == stamp


def test_recover_incomplete(tmp_path):
    cfg = _cfg(tmp_path)
    path, stamp = _old_map(cfg)
    os.replace(path, path + ".prev")
    with open(path, "w") as f:
        json.dump({"segments": [], "progress": {"complete": False, "blocks_found": 9}}, f)
    assert recover(cfg.data_dir) is True
    with open(path) as f:
        assert json.load(f)["segments"] == [{"old": True}]
    assert os.path.getmtime(path) == stamp
    # no backup: an empty but complete map, so the page stops polling
    with open(path, "w") as f:
        json.dump({"segments": [], "progress": {"complete": False, "blocks_found": 9}}, f)
    assert recover(cfg.data_dir) is True
    with open(path) as f:
        doc = json.load(f)
    assert doc["progress"]["complete"] is True and doc["segments"] == []
    assert recover(cfg.data_dir) is False      # nothing to do


def test_is_due():
    sun4 = (6, time(4, 0))
    now = datetime(2026, 12, 6, 5, 0, tzinfo=timezone.utc)        # a Sunday
    saturday = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc).timestamp()
    assert is_due(saturday, now, *sun4) is True
    after_slot = datetime(2026, 12, 6, 4, 30, tzinfo=timezone.utc).timestamp()
    assert is_due(after_slot, now, *sun4) is False
    early = datetime(2026, 12, 6, 3, 0, tzinfo=timezone.utc)
    last_week = datetime(2026, 11, 29, 4, 30, tzinfo=timezone.utc).timestamp()
    assert is_due(last_week, early, *sun4) is False
    assert is_due(None, early, *sun4) is True


def test_end_to_end_from_region_files(tmp_path):
    # the litematic written out as real region files, scanned through RegionSource
    from collections import defaultdict

    from boltmap_helpers import chunk_with_blocks, write_region
    cfg = _cfg(tmp_path)
    blocks = litematic().blocks
    chunks = defaultdict(dict)
    for (x, y, z), b in blocks.items():
        chunks[(x >> 4, z >> 4)][(x & 15, y, z & 15)] = b
    regions = defaultdict(dict)
    for (cx, cz), bl in chunks.items():
        regions[(cx >> 5, cz >> 5)][(cx, cz)] = chunk_with_blocks(bl)
    os.makedirs(cfg.region_dir)
    for (rx, rz), ch in regions.items():
        write_region(os.path.join(cfg.region_dir, f"r.{rx}.{rz}.mca"), ch)
    from_regions = run_scan(cfg)
    assert from_regions.ok, from_regions.error
    with open(os.path.join(cfg.data_dir, "boltmap.json")) as f:
        doc = json.load(f)
    assert doc["summary"]["chunks_failed"] == 0 and doc["summary"]["chunks_read"] > 0
    direct = run_scan(_cfg(tmp_path / "direct"), source=litematic())
    assert (from_regions.rails, from_regions.segments, from_regions.junctions, from_regions.stations,
            from_regions.total_length) == (direct.rails, direct.segments, direct.junctions,
                                           direct.stations, direct.total_length)


def test_is_due_backs_off_after_failure():
    # review I5: a failing scan is retried at most once a day, not every hour
    sun4 = (6, time(4, 0))
    now = datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc)
    saturday = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc).timestamp()
    tried_at_5 = datetime(2026, 12, 6, 5, 0, tzinfo=timezone.utc).timestamp()
    assert is_due(saturday, now, *sun4, last_attempt=tried_at_5) is False
    later = datetime(2026, 12, 7, 5, 30, tzinfo=timezone.utc)
    assert is_due(saturday, later, *sun4, last_attempt=tried_at_5) is True


def test_last_attempt_state(tmp_path):
    from boltmap.scan import load_state, save_state
    p = str(tmp_path / "boltmap_state.json")
    assert load_state(p) == {"last_ok": None, "last_attempt": None}
    save_state(p, last_ok=1.0, last_attempt=2.0)
    assert load_state(p) == {"last_ok": 1.0, "last_attempt": 2.0}
