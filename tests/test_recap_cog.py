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


class FailingChannel(Channel):
    """Sends `ok` messages, then raises like Discord would (403)."""

    def __init__(self, ok):
        super().__init__()
        self.ok = ok

    async def send(self, **kw):
        import discord
        if len(self.sent) >= self.ok:
            raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Missing Permissions")
        self.sent.append(kw)


def _two_message_week(cog, monkeypatch):
    import discord
    big = [discord.Embed(title=f"e{i}", description="x" * 4000) for i in range(2)]
    monkeypatch.setattr(sys.modules["commands.recapCommand"], "recap_embeds", lambda *a: big)


def test_send_fails_before_anything_went_out(cog, monkeypatch):
    save_state(cog.state_path, WEEK_END - 7 * 86400)
    cog.channel = FailingChannel(ok=0)
    cog.bot.get_channel = lambda i: cog.channel
    assert run(cog.tick(MONDAY_11)) == "send_failed"
    assert load_state(cog.state_path) == {"last_week_end": WEEK_END - 7 * 86400}
    assert cog.bot.sync_health["recap"]["ok"] is False


def test_partial_send_is_not_repeated(cog, monkeypatch):
    _two_message_week(cog, monkeypatch)
    save_state(cog.state_path, WEEK_END - 7 * 86400)
    cog.channel = FailingChannel(ok=1)
    cog.bot.get_channel = lambda i: cog.channel
    assert run(cog.tick(MONDAY_11)) == "send_failed"
    assert load_state(cog.state_path) == {"last_week_end": WEEK_END}
    assert run(cog.tick(MONDAY_11)) == "not_due"
    assert len(cog.channel.sent) == 1


def test_unexpected_error_is_recorded_not_raised(cog, monkeypatch):
    save_state(cog.state_path, WEEK_END - 7 * 86400)

    async def broken(*a):
        raise KeyError("uuid")
    monkeypatch.setattr(sys.modules["commands.recapCommand"], "collect", broken)
    assert run(cog.tick(MONDAY_11)) == "error"
    assert cog.channel.sent == []
    assert "KeyError" in cog.bot.sync_health["recap"]["error"]


def test_no_restart_after_unload(cog):
    run(cog.cog_unload())
    cog._restart()
    assert not cog.recap_loop.is_running()


class Ctx:
    def __init__(self):
        self.sent = []
        self.interaction = None

    async def defer(self, **kw):
        pass

    async def send(self, embed=None, embeds=None, **kw):
        self.sent.append(embed.to_dict() if embed else [e.to_dict() for e in embeds])


def test_post_refuses_a_week_already_posted(cog):
    # Monday 05:00: the week that just ended (Dec 7-14) is what /recap post means
    now = datetime(2026, 12, 14, 5, tzinfo=timezone.utc)
    save_state(cog.state_path, WEEK_END)
    ctx = Ctx()
    run(cog.post_for(ctx, now, force=False))
    assert "already posted" in ctx.sent[-1]["description"]
    assert cog.channel.sent == []
    run(cog.post_for(ctx, now, force=True))
    assert len(cog.channel.sent) == 1
    assert load_state(cog.state_path) == {"last_week_end": WEEK_END}


def test_one_recap_command_preview_by_default(cog):
    """Owner: one /recap command. No options = preview (only you, nothing posted);
    post=True posts; every option says its default."""
    import discord
    from discord.ext import commands

    async def tree():
        bot = commands.Bot(command_prefix="!!", intents=discord.Intents.default())
        await bot.add_cog(type(cog)(bot))
        return {c.name: c for c in bot.tree.get_commands()}

    cmds = run(tree())
    assert set(cmds) == {"recap"}
    params = {p.name: p for p in cmds["recap"].parameters}
    assert set(params) == {"post", "force"}
    assert all("default" in p.description.lower() for p in params.values())

    ctx = Ctx()
    run(cog.recap.callback(cog, ctx))
    assert ctx.sent and isinstance(ctx.sent[0], list)  # the recap's embeds, to the caller
    assert cog.channel.sent == []
    run(cog.recap.callback(cog, ctx, post=True))
    assert len(cog.channel.sent) == 1
    assert "Posted the recap" in ctx.sent[-1]["description"]
