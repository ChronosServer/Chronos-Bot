"""recapLibrary.collect + recap_embeds against the real stats API app (synthetic world)."""
import asyncio
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import cache
from api.main import create_app

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Chronos-Library"))
from recapLibrary import (  # noqa: E402
    collect, load_recap_config, recap_embeds, spotlight_text,
)
from statsApiLibrary import StatsApiError, StatsApiUnavailable, _encode  # noqa: E402

U1 = "11111111-1111-4111-8111-111111111111"
U2 = "22222222-2222-4222-8222-222222222222"
START = 1_000_000
END = START + 7 * 86400
HOUR = 72000


class InProcessApi:
    def __init__(self, client):
        self.client = client

    async def get(self, path, timeout_s=None, **params):
        r = self.client.get("/api/stats" + path, params=_encode(params))
        body = r.json()
        if r.status_code >= 400:
            raise StatsApiError(r.status_code, body.get("error") or str(body.get("detail")))
        return body


def run(coro):
    return asyncio.run(coro)


def custom(**kv):
    return {"minecraft:custom": {f"minecraft:{k}": v for k, v in kv.items()}}


@pytest.fixture
def api(world, run_snapshot, monkeypatch):
    world.set_usercache("smp", {U1: "Alice", U2: "Bob"})
    teams = {"t": ["Alice", "Bob"]}
    world.set_scoreboard("smp", ["dig-all"], [("Alice", "dig-all", 10), ("Bob", "dig-all", 10)], teams)
    world.add_stats("smp", U1, {**custom(play_time=10 * HOUR, mob_kills=5),
                                "minecraft:mined": {"minecraft:stone": 500}})
    world.add_stats("smp", U2, custom(play_time=HOUR, mob_kills=1))
    run_snapshot(START - 3600)
    world.set_scoreboard("smp", ["dig-all"], [("Alice", "dig-all", 900), ("Bob", "dig-all", 2010)], teams)
    world.add_stats("smp", U1, {**custom(play_time=14 * HOUR, mob_kills=105),
                                "minecraft:mined": {"minecraft:stone": 1500}})
    world.add_stats("smp", U2, {**custom(play_time=9 * HOUR, mob_kills=3),
                                "minecraft:crafted": {"minecraft:crafter": 1}})
    run_snapshot(START + 86400)
    monkeypatch.setenv("CHRONOS_STATS_DB", world.db_path)
    cache.clear()
    with TestClient(create_app()) as client:
        yield InProcessApi(client)
    cache.clear()


def _section(embeds, title):
    return next(e.to_dict() for e in embeds if e.title and e.title.startswith(title))


def test_collect_and_embeds(api):
    cfg = load_recap_config({})
    data = run(collect(api, cfg, START, END))
    assert [n for n, _ in data["active"]] == ["Bob", "Alice"]  # +8 h vs +4 h
    assert data["diggers"][0] == ("Bob", 2000)
    assert ("minecraft:custom|minecraft:mob_kills", "Alice", 100) in data["gains"]
    assert any(m["key"] == "minecraft:stone" and m["threshold"] == 1000 for m in data["milestones"])
    assert any(f["key"] == "minecraft:crafter" for f in data["firsts"])

    embeds = recap_embeds(data, cfg, START, END)
    head = embeds[0].to_dict()
    assert head["title"] == "Weekly recap"
    assert f"<t:{START}:D>" in head["description"]
    assert "**SMP** · 12.0 h play time" in head["description"]
    assert _section(embeds, "Most active")["description"].splitlines()[0] == "1. Bob · 8.0 h"
    assert "Bob · 2,000" in _section(embeds, "Top diggers")["description"]
    assert "Alice · 1,000 Mined · Stone" in _section(embeds, "Milestones")["description"]
    assert "Bob" in _section(embeds, "Firsts")["description"]
    for e in embeds:
        assert e.to_dict()["footer"]["text"] == "Chronos™"
        assert len(e) <= 6000


def test_missing_objective_drops_section(api):
    cfg = load_recap_config({"weekly_recap": {"digging_scope": "nosuchscope"}})
    data = run(collect(api, cfg, START, END))
    assert data["diggers"] == []
    embeds = recap_embeds(data, cfg, START, END)
    assert not any(e.title and e.title.startswith("Top diggers") for e in embeds)
    assert any(e.title and e.title.startswith("Most active") for e in embeds)


def test_quiet_week(api):
    cfg = load_recap_config({})
    later = END + 30 * 86400
    data = run(collect(api, cfg, later, later + 7 * 86400))
    data["rivalries"], data["spotlight"] = [], None  # current-state sections
    embeds = recap_embeds(data, cfg, later, later + 7 * 86400)
    assert len(embeds) == 1
    assert "Quiet week" in embeds[0].to_dict()["description"]


def test_unavailable_propagates():
    class Down:
        async def get(self, path, timeout_s=None, **params):
            raise StatsApiUnavailable("down")

    with pytest.raises(StatsApiUnavailable):
        run(collect(Down(), load_recap_config({}), START, END))


def test_feed_paging_stops_at_week_start():
    pages = {
        None: {"rows": [{"at": END + 5, "uuid": "a", "name": "A", "category": "minecraft:mined",
                         "key": "minecraft:stone", "threshold": 1000, "earliest_known": 0, "approximate": 0},
                        {"at": END - 5, "uuid": "a", "name": "A", "category": "minecraft:mined",
                         "key": "minecraft:dirt", "threshold": 1000, "earliest_known": 0, "approximate": 0}],
               "next": "p2"},
        "p2": {"rows": [{"at": START + 5, "uuid": "b", "name": "B", "category": "minecraft:mined",
                         "key": "minecraft:sand", "threshold": 1000, "earliest_known": 0, "approximate": 1},
                        {"at": START + 4, "uuid": "b", "name": "B", "category": "minecraft:mined",
                         "key": "minecraft:gravel", "threshold": 1000, "earliest_known": 0, "approximate": 0}],
               "next": "p3"},
        "p3": {"rows": [{"at": START - 5, "uuid": "c", "name": "C", "category": "minecraft:mined",
                         "key": "minecraft:clay", "threshold": 1000, "earliest_known": 0, "approximate": 0}],
               "next": "p4"},
    }
    calls = []

    class Fake:
        async def get(self, path, timeout_s=None, **params):
            if path in ("/milestones", "/firsts"):
                calls.append((path, params.get("before")))
                if path == "/firsts":
                    return {"rows": [], "next": None}
                return pages[params.get("before")]
            if path == "/spotlight":
                return {"trigger": None}
            return {"rows": [], "series": {}}

    data = run(collect(Fake(), load_recap_config({}), START, END))
    assert [m["key"] for m in data["milestones"]] == ["minecraft:dirt", "minecraft:gravel"]
    assert ("/milestones", "p4") not in calls  # stopped once a row was before the week


def test_spotlight_text_templates():
    base = {"server_key": "smp", "uuid": "u", "name": "Placer", "category": "minecraft:mined",
            "key": "minecraft:obsidian", "value": 48000}
    assert spotlight_text({**base, "trigger": "outlier", "detail": {"median": 1200, "ratio": 40.0}}) == \
        "Placer has mined 40× more obsidian than the average player."
    assert spotlight_text({**base, "trigger": "rare", "detail": {"holders": 3}}) == \
        "Only 3 players have ever mined obsidian. Placer has 48,000."
    assert spotlight_text({**base, "trigger": "recent_first", "detail": {"at": 5}}) == \
        "Placer was the first on SMP to mine obsidian."
    assert spotlight_text({**base, "trigger": "mover", "detail": {"from": 100, "delta": 47900}}) == \
        "Placer went from 100 to 48,000 obsidian mined this week."
    assert spotlight_text({"trigger": None}) is None


def test_negative_digging_gains_are_left_out():
    class Fake:
        async def get(self, path, timeout_s=None, **params):
            if path == "/leaderboard" and params.get("kind") == "scoreboard":
                return {"rows": [{"uuid": "a", "name": "A", "value": 50},
                                 {"uuid": "b", "name": "B", "value": 0},
                                 {"uuid": "c", "name": "C", "value": -12345}]}
            if path == "/spotlight":
                return {"trigger": None}
            return {"rows": [], "series": {}}

    data = run(collect(Fake(), load_recap_config({}), START, END))
    assert data["diggers"] == [("A", 50)]


def test_names_are_markdown_escaped_and_scope_labels():
    cfg = load_recap_config({})
    data = {"totals": {"cmps": [("minecraft:custom|minecraft:deaths", 3)]},
            "active": [("_under_", 72000), ("x_", 3600)], "diggers": [], "gains": [],
            "milestones": [], "firsts": [], "rivalries": [], "spotlight": None}
    embeds = recap_embeds(data, cfg, START, END)
    assert "**CMPs** · 3 deaths" in embeds[0].to_dict()["description"]
    assert r"1. \_under\_ · 1.0 h" in _section(embeds, "Most active")["description"]


def test_feed_cap_is_shown():
    class Endless:
        async def get(self, path, timeout_s=None, **params):
            if path == "/milestones":
                return {"rows": [{"at": END - 10, "uuid": "a", "name": "A", "category": "minecraft:mined",
                                  "key": "minecraft:stone", "threshold": 1000, "earliest_known": 0,
                                  "approximate": 0}] * 200, "next": "more"}
            if path == "/spotlight":
                return {"trigger": None}
            return {"rows": [], "series": {}, "next": None}

    cfg = load_recap_config({})
    data = run(collect(Endless(), cfg, START, END))
    assert data["milestones_capped"] is True
    assert _section(recap_embeds(data, cfg, START, END), "Milestones")["title"] == "Milestones this week (2000+)"


def test_spotlight_custom_stats():
    base = {"server_key": "smp", "uuid": "u", "name": "P", "category": "minecraft:custom",
            "key": "minecraft:play_time", "value": 720000}
    assert spotlight_text({**base, "trigger": "recent_milestone", "detail": {"threshold": 360000}}) == \
        "P passed 5.0 h of play time."
    assert spotlight_text({**base, "trigger": "outlier", "detail": {"ratio": 3.0}}) == \
        "P has 3× more play time than the average player."
    assert spotlight_text({**base, "trigger": "rare", "detail": {"holders": 2}}) == \
        "Only 2 players have any play time. P has 10.0 h."


def test_real_players_only_by_default():
    """Owner: 'most active only had CMP bots'. CMPs never filter bots, so the player lists
    (most active, biggest gains) and milestones, firsts, rivalries, spotlight read SMP,
    where bots are filtered. Server totals keep their own scopes."""
    seen = []

    class Fake:
        async def get(self, path, timeout_s=None, **params):
            seen.append((path, params.get("scope"), params.get("scopes")))
            if path == "/spotlight":
                return {"trigger": None}
            return {"rows": [], "series": {}, "next": None}

    run(collect(Fake(), load_recap_config({}), START, END))
    for path, scope, scopes in seen:
        if path == "/totals":
            assert scopes in ("smp", "cmps")
        else:
            assert scope == "smp", (path, scope)
    assert {p for p, _, _ in seen} >= {"/leaderboard", "/milestones", "/firsts", "/rivalries", "/spotlight"}


def test_rivalry_any_moment_now():
    cfg = load_recap_config({})
    riv = {"a": {"uuid": "a", "name": "A"}, "b": {"uuid": "b", "name": "B"},
           "category": "minecraft:dropped", "key": "minecraft:oak_leaves", "gap": 3, "overtake_days": 0.0}
    data = {"totals": {}, "active": [], "diggers": [], "gains": [], "milestones": [], "firsts": [],
            "rivalries": [riv], "spotlight": None}
    text = _section(recap_embeds(data, cfg, START, END), "Rivalries")["description"]
    assert "could pass any moment now" in text and "0.0 days" not in text
