"""recapLibrary: weekly schedule, state file and message packing."""
import sys
from datetime import datetime, timezone
from pathlib import Path

import discord

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Chronos-Library"))

from recapLibrary import (  # noqa: E402
    is_due, load_recap_config, load_state, pack_messages, save_state, week_bounds,
)


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def ts(*a):
    return int(utc(*a).timestamp())


def test_config_defaults():
    cfg = load_recap_config({})
    assert cfg["channel_id"] == "1580528425033007144"
    assert cfg["weekly_day"] == "monday" and cfg["weekly_time_utc"] == "10:00"
    assert load_recap_config({"weekly_recap": {"top_n": 3}})["top_n"] == 3


def test_week_bounds_monday_10():
    # 2026-12-14 is a Monday
    assert week_bounds(utc(2026, 12, 14, 10, 30), "monday", "10:00") == (ts(2026, 12, 7), ts(2026, 12, 14))
    assert week_bounds(utc(2026, 12, 14, 9, 59), "monday", "10:00") == (ts(2026, 11, 30), ts(2026, 12, 7))
    assert week_bounds(utc(2026, 12, 17, 3, 0), "monday", "10:00") == (ts(2026, 12, 7), ts(2026, 12, 14))


def test_is_due_and_state_roundtrip(tmp_path):
    path = str(tmp_path / "recap_state.json")
    assert load_state(path) == {"last_week_end": None}
    now = utc(2026, 12, 14, 11)
    due, end = is_due({"last_week_end": ts(2026, 12, 7)}, now, "monday", "10:00")
    assert due and end == ts(2026, 12, 14)
    save_state(path, end)
    assert load_state(path) == {"last_week_end": end}
    assert is_due(load_state(path), now, "monday", "10:00") == (False, end)
    (tmp_path / "recap_state.json").write_text("{broken")
    assert load_state(path) == {"last_week_end": None}


def test_pack_messages_limits():
    embeds = [discord.Embed(title=f"e{i}", description="x" * 1500) for i in range(25)]
    messages = pack_messages(embeds)
    assert [e.title for m in messages for e in m] == [f"e{i}" for i in range(25)]
    for m in messages:
        assert 1 <= len(m) <= 10
        assert sum(len(e) for e in m) <= 6000
    small = [discord.Embed(title=str(i)) for i in range(12)]
    assert [len(m) for m in pack_messages(small)] == [10, 2]


def test_command_week_is_the_last_finished_week():
    from recapLibrary import last_finished_week
    # Monday 05:00, before the 10:00 post: the week that just ended
    assert last_finished_week(utc(2026, 12, 14, 5), "monday") == (ts(2026, 12, 7), ts(2026, 12, 14))
    assert last_finished_week(utc(2026, 12, 14, 0), "monday") == (ts(2026, 12, 7), ts(2026, 12, 14))
    assert last_finished_week(utc(2026, 12, 13, 23), "monday") == (ts(2026, 11, 30), ts(2026, 12, 7))
