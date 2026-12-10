"""The /player cog's commands, run against the real stats API app (synthetic world).

The cog's HTTP client is swapped for one that calls the FastAPI app in-process, so the
commands see real API responses. Discord is a stub context that records what was sent."""
import asyncio
import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api import cache
from api.main import create_app

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Chronos-Library"))
from statsApiLibrary import StatsApiError, StatsApiUnavailable, _encode  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
U1 = "11111111-1111-4111-8111-111111111111"
U2 = "22222222-2222-4222-8222-222222222222"
FAKE = "33333333-3333-3333-8333-333333333333"  # version-3 uuid = Carpet fake player
MEMBER_ROLE = 890
ADMIN_FREE = SimpleNamespace(administrator=False)


class InProcessApi:
    """StatsApi stand-in: same get()/meta() contract, served by the TestClient."""

    def __init__(self, client):
        self.client = client
        self.down = False

    async def get(self, path, **params):
        if self.down:
            raise StatsApiUnavailable("down")
        r = self.client.get("/api/stats" + path, params=_encode(params))
        body = r.json()
        if r.status_code >= 400:
            raise StatsApiError(r.status_code, body.get("error") or str(body.get("detail")))
        return body

    async def meta(self):
        return await self.get("/meta")

    async def close(self):
        pass


class Ctx:
    def __init__(self, user_id=1, roles=(MEMBER_ROLE,), admin=False):
        self.author = SimpleNamespace(id=user_id, display_name=f"user{user_id}",
                                      roles=[SimpleNamespace(id=r) for r in roles],
                                      guild_permissions=SimpleNamespace(administrator=admin))
        self.sent = []

    async def defer(self, **kw):
        pass

    async def send(self, embed=None, **kw):
        self.sent.append(embed.to_dict())

    @property
    def last(self):
        return self.sent[-1]


@pytest.fixture
def cog(world, run_snapshot, tmp_path, monkeypatch):
    world.set_usercache("smp", {U1: "Alice", U2: "Bob", FAKE: "Cane"})
    world.set_scoreboard("smp", ["kills"], [("Alice", "kills", 3), ("Bob", "kills", 7)],
                         {"t": ["Alice", "Bob"]})
    world.add_stats("smp", U1, {"minecraft:custom": {"minecraft:jump": 50, "minecraft:play_time": 72000}})
    world.add_stats("smp", U2, {"minecraft:custom": {"minecraft:jump": 80}})
    world.add_stats("smp", FAKE, {"minecraft:custom": {"minecraft:jump": 5}})
    run_snapshot(1_000_000)
    world.add_stats("smp", U1, {"minecraft:custom": {"minecraft:jump": 90, "minecraft:play_time": 72000}})
    run_snapshot(1_000_900)
    monkeypatch.setenv("CHRONOS_STATS_DB", world.db_path)

    # the cog reads ./config.json and ./Chronos-Library at import: give it its own
    cfg_dir = tmp_path / "botroot"
    cfg_dir.mkdir()
    (cfg_dir / "config.json").write_text(json.dumps({
        "bot": {"member_role": str(MEMBER_ROLE), "trial_member_role": "891", "inactive_member_role": "892"},
        "server": {"website_path": str(tmp_path / "site")},
        "player_command": {"links_path": str(tmp_path / "links.json")},
    }))
    monkeypatch.chdir(cfg_dir)
    monkeypatch.syspath_prepend(str(REPO))
    sys.modules.pop("commands.playerCommand", None)
    mod = importlib.import_module("commands.playerCommand")

    cache.clear()
    with TestClient(create_app()) as client:
        c = mod.player(bot=None)
        c.api = InProcessApi(client)
        yield c
    cache.clear()


def run(coro):
    return asyncio.run(coro)


def test_info_card(cog):
    ctx = Ctx()
    run(cog.player.callback(cog, ctx, "alice"))
    d = ctx.last
    assert d["title"] == "Alice"
    assert d["footer"]["text"] == "Chronos™"
    assert "p=Alice" in d["description"] and "scope=all" in d["description"]
    ranks = next(f for f in d["fields"] if f["name"] == "Best ranks")["value"]
    assert "Jump" in ranks


def test_info_unknown_player(cog):
    ctx = Ctx()
    run(cog.player.callback(cog, ctx, "nobody_here"))
    assert ctx.last["description"] == "Player not found."


def test_api_down(cog):
    cog.api.down = True
    ctx = Ctx()
    run(cog.player.callback(cog, ctx, "Alice"))
    assert ctx.last["description"].startswith("Stats are unavailable")


def test_compare_default_stats(cog):
    ctx = Ctx()
    run(cog.compare.callback(cog, ctx, "Alice", "Bob"))
    d = ctx.last
    fields = {f["name"]: f["value"] for f in d["fields"]}
    assert list(fields)[0] == "Play time"
    assert fields["Jump"].splitlines() == ["**Alice: 90**", "Bob: 80"]


def test_compare_stat_and_range(cog):
    ctx = Ctx()
    run(cog.compare.callback(cog, ctx, "Alice", "Bob", stat1="custom jump", stat2="scoreboard|kills",
                             time_range="all"))
    d = ctx.last
    assert d["title"] == "Compare · gain over all"
    assert [f["name"] for f in d["fields"]] == ["Jump", "Scoreboard · kills"]


def test_compare_bad_stat(cog):
    ctx = Ctx()
    run(cog.compare.callback(cog, ctx, "Alice", "Bob", stat1="stone"))
    assert ctx.last["description"].startswith("Unknown stat `stone`")


def test_compare_same_player_twice_shows_api_error(cog):
    ctx = Ctx()
    run(cog.compare.callback(cog, ctx, "Alice", "alice"))
    assert ctx.last["description"] and "Player not found" not in ctx.last["description"]


def test_me_without_link(cog):
    ctx = Ctx()
    run(cog.player.callback(cog, ctx))
    assert "/link" in ctx.last["description"]


def test_link_me_unlink(cog):
    ctx = Ctx(user_id=7)
    run(cog.link.callback(cog, ctx, "Alice"))
    assert ctx.last["description"].startswith("Linked to **Alice**")
    run(cog.player.callback(cog, ctx))
    assert ctx.last["title"] == "Alice"
    run(cog.unlink.callback(cog, ctx))
    assert ctx.last["description"] == "Your link was removed."
    run(cog.player.callback(cog, ctx))
    assert "/link" in ctx.last["description"]


def test_link_needs_member_role(cog):
    ctx = Ctx(roles=())
    run(cog.link.callback(cog, ctx, "Alice"))
    assert ctx.last["description"] == "Insufficient permission"


def test_link_taken_and_fake(cog):
    run(cog.link.callback(cog, Ctx(user_id=1), "Alice"))
    ctx = Ctx(user_id=2)
    run(cog.link.callback(cog, ctx, "Alice"))
    assert "already linked to <@1>" in ctx.last["description"]
    run(cog.link.callback(cog, ctx, FAKE))
    assert "fake player" in ctx.last["description"]


def test_unlink_other_needs_admin(cog):
    run(cog.link.callback(cog, Ctx(user_id=1), "Alice"))
    other = SimpleNamespace(id=1, display_name="user1")
    ctx = Ctx(user_id=2)
    run(cog.unlink.callback(cog, ctx, other))
    assert ctx.last["description"] == "Insufficient permission"
    ctx = Ctx(user_id=3, admin=True)
    run(cog.unlink.callback(cog, ctx, other))
    assert ctx.last["description"] == "user1's link was removed."


def test_unlink_text_form_typo_is_an_error_not_your_own_link(cog):
    """`!!unlink <typo>`: the member converter must fail, not fall back to None
    (which would remove the caller's own link)."""
    from discord.ext import commands
    from discord.ext.commands.view import StringView

    ctx = SimpleNamespace(guild=None, bot=SimpleNamespace(guilds=[], get_user=lambda _id: None),
                          message=SimpleNamespace(mentions=[], guild=None),
                          view=StringView("nosuchmember"),
                          current_parameter=None, current_argument=None)
    param = cog.unlink.clean_params["user"]
    with pytest.raises(commands.BadArgument):
        run(cog.unlink.transform(ctx, param, None))


def _raise(status, message):
    async def get(path, **params):
        raise StatsApiError(status, message)
    return get


def test_long_api_error_is_clipped(cog):
    cog.api.get = _raise(400, "bad " * 2000)
    ctx = Ctx()
    run(cog.player.callback(cog, ctx, "Alice"))
    assert len(ctx.last["description"]) <= 4096


def test_422_is_a_plain_message(cog):
    cog.api.get = _raise(422, "[{'loc': ['query', 'x'], 'msg': 'junk'}]")
    ctx = Ctx()
    run(cog.player.callback(cog, ctx, "Alice"))
    assert ctx.last["description"] == "Invalid input."


def test_compare_names_the_missing_player(cog):
    ctx = Ctx()
    run(cog.compare.callback(cog, ctx, "Alice", "nobody_here"))
    assert ctx.last["description"] == "Player `nobody_here` not found."


def test_commands_and_option_defaults(cog):
    """/player [name] (empty = you), /compare, /link, /unlink; every optional slash option
    says its default (the owner: 'it should tell you what defaults are')."""
    import discord
    from discord.ext import commands

    async def main():
        bot = commands.Bot(command_prefix="!!", intents=discord.Intents.default())
        await bot.add_cog(type(cog)(bot))
        return {c.name: c for c in bot.tree.get_commands()}

    cmds = run(main())
    assert set(cmds) == {"player", "compare", "link", "unlink"}
    for cmd in cmds.values():
        for p in cmd.parameters:
            if not p.required:
                assert "default" in p.description.lower(), f"/{cmd.name} {p.name}: {p.description}"
