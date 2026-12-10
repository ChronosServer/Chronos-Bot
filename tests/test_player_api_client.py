"""statsApiLibrary: the /player commands' async client for the stats API."""
import asyncio
import socket
import sys
from pathlib import Path

import pytest
from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Chronos-Library"))

from statsApiLibrary import (  # noqa: E402
    StatsApi, StatsApiError, StatsApiUnavailable, load_player_config,
)


async def _serve(routes):
    app = web.Application()
    for path, handler in routes.items():
        app.router.add_get(path, handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    return runner, f"http://127.0.0.1:{port}/api/stats"


def _run(coro):
    return asyncio.run(coro)


def test_get_returns_json_and_encodes_params():
    async def echo(request):
        return web.json_response(dict(request.query))

    async def main():
        runner, base = await _serve({"/api/stats/x": echo})
        api = StatsApi(base, 5)
        try:
            return await api.get("/x", a=1, b=None, c=True, u=["p", "q"])
        finally:
            await api.close()
            await runner.cleanup()

    assert _run(main()) == {"a": "1", "c": "true", "u": "p,q"}


def _error_route(status, body):
    async def handler(request):
        return web.json_response(body, status=status)
    return handler


def _get_error(status, body):
    async def main():
        runner, base = await _serve({"/api/stats/e": _error_route(status, body)})
        api = StatsApi(base, 5)
        try:
            await api.get("/e")
        finally:
            await api.close()
            await runner.cleanup()

    with pytest.raises(StatsApiError) as exc:
        _run(main())
    return exc.value


def test_404_raises_api_error():
    err = _get_error(404, {"error": "player not found"})
    assert err.status == 404
    assert err.message == "player not found"


def test_400_carries_api_message():
    err = _get_error(400, {"error": "need at least 2 distinct players"})
    assert err.status == 400
    assert err.message == "need at least 2 distinct players"


def test_unavailable_on_connection_refused():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()

    async def main():
        api = StatsApi(f"http://127.0.0.1:{port}/api/stats", 2)
        try:
            await api.get("/meta")
        finally:
            await api.close()

    with pytest.raises(StatsApiUnavailable):
        _run(main())


def test_meta_is_cached():
    hits = []

    async def meta(request):
        hits.append(1)
        return web.json_response({"scopes": ["all"]})

    async def main():
        runner, base = await _serve({"/api/stats/meta": meta})
        api = StatsApi(base, 5)
        try:
            a = await api.meta()
            b = await api.meta()
            return a, b
        finally:
            await api.close()
            await runner.cleanup()

    a, b = _run(main())
    assert a == b == {"scopes": ["all"]}
    assert len(hits) == 1


def test_load_player_config_defaults_and_override():
    cfg = load_player_config({})
    assert cfg["api_url"] == "http://127.0.0.1:8765/api/stats"
    assert cfg["timeout_s"] == 10
    cfg = load_player_config({"player_command": {"timeout_s": 3}})
    assert cfg["timeout_s"] == 3
    assert cfg["site_url"] == "https://www.chronosmc.com"
    assert cfg["compare_default_stats"][0] == "minecraft:custom|minecraft:play_time"


def test_per_call_timeout_override():
    """Autocomplete passes a short timeout: Discord drops answers after ~3 s."""
    async def slow(request):
        await asyncio.sleep(2)
        return web.json_response({})

    async def main():
        runner, base = await _serve({"/api/stats/slow": slow})
        api = StatsApi(base, 30)
        try:
            await api.get("/slow", timeout_s=0.3)
        finally:
            await api.close()
            await runner.cleanup()

    with pytest.raises(StatsApiUnavailable):
        _run(main())


def test_empty_body_is_unavailable():
    async def empty(request):
        return web.Response(status=200, body=b"")

    async def main():
        runner, base = await _serve({"/api/stats/empty": empty})
        api = StatsApi(base, 5)
        try:
            await api.get("/empty")
        finally:
            await api.close()
            await runner.cleanup()

    with pytest.raises(StatsApiUnavailable):
        _run(main())


def test_default_timeout_still_applies():
    async def slow(request):
        await asyncio.sleep(2)
        return web.json_response({})

    async def main():
        runner, base = await _serve({"/api/stats/slow": slow})
        api = StatsApi(base, 0.3)
        try:
            await api.get("/slow")
        finally:
            await api.close()
            await runner.cleanup()

    with pytest.raises(StatsApiUnavailable):
        _run(main())
