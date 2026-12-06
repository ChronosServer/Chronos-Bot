"""One whole scan: crawl -> analyze -> segments -> boltmap.json + boltmap.svg + boltmap.png, with the previous
map kept as boltmap.json.prev until the new one is written (restored on any failure)."""
import json
import os
import shutil
import time
import traceback
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from datetime import time as dtime

from boltmap.analyze import analyze
from boltmap.blocks import BlockSource
from boltmap.config import BoltConfig
from boltmap.crawl import ScanError, crawl
from boltmap.geometry import build_segments
from boltmap.output import build_document, progress_document, render_png, render_svg
from boltmap.world import RegionSource

JSON_NAME = "boltmap.json"
SVG_NAME = "boltmap.svg"
PNG_NAME = "boltmap.png"


@dataclass
class ScanReport:
    ok: bool
    error: str | None = None
    rails: int = 0
    segments: int = 0
    junctions: int = 0
    stations: int = 0
    total_length: int = 0
    chunks_failed: int = 0
    seconds: float = 0.0
    svg_path: str | None = None
    png_path: str | None = None


def _write_atomic(path: str, text: str):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def _write_atomic_bytes(path: str, data: bytes):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _read_json(path: str):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def recover(data_dir: str) -> bool:
    """Undo an interrupted scan: put the previous map back (old timestamp kept), or, with no
    backup, replace an incomplete file by an empty complete one. True if anything changed."""
    path = os.path.join(data_dir, JSON_NAME)
    prev = path + ".prev"
    if os.path.exists(prev):
        os.replace(prev, path)
        return True
    doc = _read_json(path)
    if doc is not None and not doc.get("progress", {}).get("complete", True):
        empty = progress_document(None, 0)
        empty["progress"] = {"complete": True, "blocks_found": 0}
        _write_atomic(path, json.dumps(empty))
        return True
    return False


def run_scan(cfg: BoltConfig, source: BlockSource | None = None, now_fn=time.time) -> ScanReport:
    """Never raises: a failure comes back as ScanReport(ok=False, error=...)."""
    t0 = time.monotonic()
    os.makedirs(cfg.data_dir, exist_ok=True)
    path = os.path.join(cfg.data_dir, JSON_NAME)
    svg_path = os.path.join(cfg.data_dir, SVG_NAME)
    png_path = os.path.join(cfg.data_dir, PNG_NAME)
    previous = _read_json(path)
    try:
        if os.path.exists(path):
            shutil.copy2(path, path + ".prev")   # copy2 keeps the old mtime ("Scanned X ago")
        if source is None:
            source = RegionSource(cfg.region_dir)

        def progress(n):
            _write_atomic(path, json.dumps(progress_document(previous, n)))

        progress(0)
        deadline = time.monotonic() + cfg.timeout_minutes * 60
        result = crawl(source, cfg.start, cfg.hub_center, cfg.max_radius, cfg.max_rails,
                       deadline=deadline, progress=progress)
        net = analyze(result, source, cfg.hub_center, cfg.hub_radius,
                      failed_chunks=set(getattr(source, "failed_chunks", [])), deadline=deadline)
        segments, branches = build_segments(net)
        seconds = time.monotonic() - t0
        doc = build_document(
            net, segments, rails=len(result.rails),
            chunks_read=getattr(source, "chunks_read", 0),
            chunks_failed=getattr(source, "chunks_failed", 0),
            foreign_rails=result.foreign_rails, clipped=len(result.clipped),
            scan_seconds=seconds, now=datetime.fromtimestamp(now_fn(), timezone.utc))
        _write_atomic(svg_path, render_svg(branches))
        _write_atomic_bytes(png_path, render_png(branches))
        _write_atomic(path, json.dumps(doc))
        if os.path.exists(path + ".prev"):
            os.remove(path + ".prev")
        return ScanReport(True, None, len(result.rails), len(doc["segments"]), len(doc["junctions"]),
                          len(doc["stations"]), doc["total_length"], doc["summary"]["chunks_failed"],
                          round(seconds, 1), svg_path, png_path)
    except Exception as e:
        if not isinstance(e, ScanError):
            traceback.print_exc()
        try:
            recover(cfg.data_dir)
        except OSError:
            traceback.print_exc()
        msg = str(e) if isinstance(e, ScanError) else f"{type(e).__name__}: {e}"
        return ScanReport(False, msg, seconds=round(time.monotonic() - t0, 1))


RETRY_AFTER = timedelta(days=1)   # a failed scan is retried at most this often


def is_due(last_ok: float | None, now: datetime, weekly_day: int, weekly_time: dtime,
           last_attempt: float | None = None) -> bool:
    """Due when no successful scan happened since the latest weekly slot (day + time, UTC),
    and the last attempt (if it failed) is at least RETRY_AFTER ago."""
    now = now.astimezone(timezone.utc)
    slot = now.replace(hour=weekly_time.hour, minute=weekly_time.minute, second=0, microsecond=0)
    slot -= timedelta(days=(now.weekday() - weekly_day) % 7)
    if slot > now:
        slot -= timedelta(days=7)
    if last_ok is not None and last_ok >= slot.timestamp():
        return False
    if last_attempt is not None and last_attempt >= slot.timestamp():
        return now.timestamp() - last_attempt >= RETRY_AFTER.total_seconds()
    return True


def load_state(path: str) -> dict:
    doc = _read_json(path)
    doc = doc if isinstance(doc, dict) else {}
    out = {}
    for k in ("last_ok", "last_attempt"):
        v = doc.get(k)
        out[k] = float(v) if isinstance(v, (int, float)) else None
    return out


def save_state(path: str, last_ok: float | None, last_attempt: float | None):
    _write_atomic(path, json.dumps({"last_ok": last_ok, "last_attempt": last_attempt}))
