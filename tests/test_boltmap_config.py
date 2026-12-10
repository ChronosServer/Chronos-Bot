import os
from datetime import time

import pytest

from boltmap.blocks import RAILS
from boltmap.config import load_bolt_config
from boltmap_helpers import FIXTURE, LitematicSource, require

SERVER = {"smp_path": "/s", "smp_world_name": "w", "website_path": "/web"}


def test_defaults():
    c = load_bolt_config({"server": SERVER})
    assert c.start == (247, 92, -146)
    assert c.hub_center == (264, 91, -162)
    assert c.hub_radius == 40
    assert c.max_radius == 7500
    assert c.max_rails == 3000000
    assert c.timeout_minutes == 60
    assert c.weekly_day == 6
    assert c.weekly_time_utc == time(4, 0)
    assert c.region_dir == os.path.join("/s", "w", "dimensions/minecraft/the_nether/region")
    assert c.data_dir == os.path.join("/web", "data")


def test_override_and_validation():
    c = load_bolt_config({"server": SERVER, "bolt_map": {"hub_radius": 50, "weekly_day": "friday"}})
    assert c.hub_radius == 50
    assert c.weekly_day == 4
    with pytest.raises(ValueError, match="bolt_map.weekly_day"):
        load_bolt_config({"server": SERVER, "bolt_map": {"weekly_day": "someday"}})
    with pytest.raises(ValueError, match="bolt_map.hub_radius"):
        load_bolt_config({"server": SERVER, "bolt_map": {"hub_radius": "x"}})
    with pytest.raises(ValueError, match="bolt_map.weekly_time_utc"):
        load_bolt_config({"server": SERVER, "bolt_map": {"weekly_time_utc": "25:00"}})
    with pytest.raises(ValueError, match="bolt_map.start"):
        load_bolt_config({"server": SERVER, "bolt_map": {"start": [1, 2]}})


def test_litematic_source():
    src = LitematicSource(require(FIXTURE))
    assert src.block_at(247, 92, -146)[0] in RAILS
    assert len(src.positions(RAILS)) == 14366
    assert len(src.positions({"detector_rail"})) == 24
