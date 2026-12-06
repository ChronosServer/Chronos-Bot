"""The `bolt_map` block of config.json (every key optional) plus the server paths it needs."""
import os
from dataclasses import dataclass
from datetime import time

from boltmap.blocks import Pos

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

DEFAULTS = {
    "server": "smp",
    "dimension_dir": "dimensions/minecraft/the_nether/region",
    "start": [247, 92, -146],
    "hub_center": [264, 91, -162],
    "hub_radius": 40,
    "max_radius": 7500,
    "max_rails": 3000000,
    "timeout_minutes": 60,
    "weekly_day": "sunday",
    "weekly_time_utc": "04:00",
}


@dataclass(frozen=True)
class BoltConfig:
    start: Pos
    hub_center: Pos
    hub_radius: int
    max_radius: int
    max_rails: int
    timeout_minutes: int
    weekly_day: int          # 0 = Monday
    weekly_time_utc: time
    region_dir: str
    data_dir: str


def _pos(key, v):
    if not (isinstance(v, (list, tuple)) and len(v) == 3 and all(isinstance(n, int) for n in v)):
        raise ValueError(f"bolt_map.{key}: expected [x, y, z] integers, got {v!r}")
    return tuple(v)


def _positive_int(key, v):
    if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
        raise ValueError(f"bolt_map.{key}: expected a positive integer, got {v!r}")
    return v


def load_bolt_config(cfg: dict) -> BoltConfig:
    raw = cfg.get("bolt_map") or {}
    if not isinstance(raw, dict):
        raise ValueError("bolt_map: expected an object")
    b = {**DEFAULTS, **raw}
    day = str(b["weekly_day"]).lower()
    if day not in WEEKDAYS:
        raise ValueError(f"bolt_map.weekly_day: expected a weekday name, got {b['weekly_day']!r}")
    try:
        hh, mm = str(b["weekly_time_utc"]).split(":")
        at = time(int(hh), int(mm))
    except ValueError:
        raise ValueError(f"bolt_map.weekly_time_utc: expected HH:MM, got {b['weekly_time_utc']!r}") from None
    server = cfg["server"]
    key = b["server"]
    region_dir = os.path.join(server[f"{key}_path"], server[f"{key}_world_name"], b["dimension_dir"])
    return BoltConfig(
        start=_pos("start", b["start"]),
        hub_center=_pos("hub_center", b["hub_center"]),
        hub_radius=_positive_int("hub_radius", b["hub_radius"]),
        max_radius=_positive_int("max_radius", b["max_radius"]),
        max_rails=_positive_int("max_rails", b["max_rails"]),
        timeout_minutes=_positive_int("timeout_minutes", b["timeout_minutes"]),
        weekly_day=WEEKDAYS.index(day),
        weekly_time_utc=at,
        region_dir=region_dir,
        data_dir=os.path.join(server["website_path"], "data"),
    )
