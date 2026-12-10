"""The members export's link check (name sync + /sync_status report), run against the
real stats API app: a renamed account gets its new name, an unknown uuid is reported."""
import importlib
import json
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api import cache
from api.main import create_app
from tests.test_player_cog import REPO, U1, U2, InProcessApi, run

sys.path.insert(0, str(REPO / "Chronos-Library"))
from playerLinkLibrary import LinkStore, format_link_report  # noqa: E402

GONE = "44444444-4444-4444-8444-444444444444"


@pytest.fixture
def members(world, run_snapshot, tmp_path, monkeypatch):
    world.set_usercache("smp", {U1: "Alice", U2: "Bob"})
    world.add_stats("smp", U1, {"minecraft:custom": {"minecraft:jump": 5}})
    world.add_stats("smp", U2, {"minecraft:custom": {"minecraft:jump": 5}})
    run_snapshot(1_000_000)
    monkeypatch.setenv("CHRONOS_STATS_DB", world.db_path)
    root = tmp_path / "botroot"
    root.mkdir()
    links = tmp_path / "links.json"
    (root / "config.json").write_text(json.dumps({
        "bot": {"guild_id": "1", "member_role": "890", "trial_member_role": "891",
                "inactive_member_role": "892"},
        "server": {"website_path": str(tmp_path / "site")},
        "player_command": {"links_path": str(links)},
    }))
    monkeypatch.chdir(root)
    monkeypatch.syspath_prepend(str(REPO))
    sys.modules.pop("commands.membersExport", None)
    mod = importlib.import_module("commands.membersExport")
    store = LinkStore(str(links))
    store.link(10, U1, "OldAlice")   # renamed since linking
    store.link(11, U2, "Bob")        # unchanged, but left the server
    store.link(12, GONE, "Ghost")    # the stats don't know this account
    cache.clear()
    with TestClient(create_app()) as client:
        cog = mod.membersExport.__new__(mod.membersExport)  # no loop start
        cog.bot = SimpleNamespace()
        cog.api = InProcessApi(client)
        yield cog, store
    cache.clear()


def test_link_check_renames_and_reports(members):
    cog, store = members
    run(cog._check_links({"10", "12"}))
    assert store.get(10)["name"] == "Alice"
    assert store.get(11)["name"] == "Bob"
    rep = cog.bot.link_report
    assert rep["members"] == 2 and rep["linked"] == 3 and rep["api_ok"]
    assert rep["missing"] == ["12"] and rep["not_member"] == ["11"]
    text = "\n".join(format_link_report(rep))
    assert "<@10>: OldAlice → Alice" in text
    assert "<@12>: Minecraft account not found" in text
    assert "<@11>: no member role" in text


def test_link_check_api_down_changes_nothing(members):
    cog, store = members
    cog.api.down = True
    run(cog._check_links({"10", "11", "12"}))
    assert store.get(10)["name"] == "OldAlice"
    assert cog.bot.link_report["api_ok"] is False
    assert "stats API unavailable" in "\n".join(format_link_report(cog.bot.link_report))


def test_link_check_broken_file_never_raises(members, capsys):
    cog, store = members
    with open(store.path, "w") as f:
        f.write("{broken")
    run(cog._check_links({"10"}))
    assert not hasattr(cog.bot, "link_report")
    assert "link check failed" in capsys.readouterr().out


def test_link_check_has_its_own_time_budget(members, monkeypatch):
    """A slow API must not eat the export's timeout: the check gives up, names unchanged."""
    import asyncio
    import commands.membersExport as mod
    cog, store = members
    monkeypatch.setattr(mod, "LINK_CHECK_TIMEOUT", 0.2)

    async def slow(uuid):
        await asyncio.sleep(5)

    cog._current_name = slow
    import time
    start = time.monotonic()
    run(cog._check_links({"10"}))
    assert time.monotonic() - start < 2
    assert store.get(10)["name"] == "OldAlice"
