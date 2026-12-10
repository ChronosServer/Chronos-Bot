"""The recap cog's hourly tick: when it posts, and that it posts once."""
import asyncio
import importlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Chronos-Library"))
from recapLibrary import load_state, save_state  # noqa: E402
from statsApiLibrary import StatsApiUnavailable  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
MONDAY_11 = datetime(2026, 12, 14, 11, tzinfo=timezone.utc)
WEEK_END = int(datetime(2026, 12, 14, tzinfo=timezone.utc).timestamp())


class Channel:
    def __init__(self):
        self.sent = []

    async def send(self, **kw):
        self.sent.append(kw)


class QuietApi:
    def __init__(self):
        self.down = False

    async def get(self, path, timeout_s=None, **params):
        if self.down:
            raise StatsApiUnavailable("down")
        return {"rows": [], "series": {}, "trigger": None}

    async def close(self):
        pass


@pytest.fixture
def cog(tmp_path, monkeypatch):
    root = tmp_path / "botroot"
    root.mkdir()
    (root / "config.json").write_text(json.dumps({
        "bot": {}, "server": {},
        "weekly_recap": {"channel_id": "42", "state_path": str(tmp_path / "recap_state.json")},
    }))
    monkeypatch.chdir(root)
    monkeypatch.syspath_prepend(str(REPO))
    sys.modules.pop("commands.recapCommand", None)
    mod = importlib.import_module("commands.recapCommand")
    channel = Channel()
    bot = SimpleNamespace(get_channel=lambda i: channel if i == 42 else None)
    c = mod.recap(bot)
    c.api = QuietApi()
    c.channel = channel
    c.state_path = str(tmp_path / "recap_state.json")
    return c


def run(coro):
    return asyncio.run(coro)


def test_first_start_does_not_post(cog):
    assert run(cog.tick(MONDAY_11)) == "baseline"
    assert cog.channel.sent == []
    assert load_state(cog.state_path) == {"last_week_end": WEEK_END}


def test_due_posts_once(cog):
    save_state(cog.state_path, WEEK_END - 7 * 86400)
    assert run(cog.tick(MONDAY_11)) == "posted"
    assert len(cog.channel.sent) == 1
    msg = cog.channel.sent[0]
    assert msg["embeds"][0].title == "Weekly recap"
    assert msg["allowed_mentions"].everyone is False
    assert load_state(cog.state_path) == {"last_week_end": WEEK_END}
    assert run(cog.tick(MONDAY_11)) == "not_due"
    assert len(cog.channel.sent) == 1


def test_unavailable_posts_nothing(cog):
    save_state(cog.state_path, WEEK_END - 7 * 86400)
    cog.api.down = True
    assert run(cog.tick(MONDAY_11)) == "unavailable"
    assert cog.channel.sent == []
    assert load_state(cog.state_path) == {"last_week_end": WEEK_END - 7 * 86400}
    assert cog.bot.sync_health["recap"]["ok"] is False
