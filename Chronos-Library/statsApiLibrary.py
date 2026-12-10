"""Async client for the stats API (api/, served on 127.0.0.1:8765), used by /player.

The bot never reads the stats DB for /player: the API applies the bot, slur-filter,
merge and rename rules exactly as the website sees them."""
import copy
import time

import aiohttp

DEFAULTS = {
    'api_url': 'http://127.0.0.1:8765/api/stats',
    'site_url': 'https://www.chronosmc.com',
    'player_page_url': 'https://www.chronosmc.com/stats/player/?scope={scope}&p={name}',
    'links_path': 'player_links.json',
    'compare_default_stats': [
        'minecraft:custom|minecraft:play_time',
        'minecraft:custom|minecraft:deaths',
        'minecraft:custom|minecraft:mob_kills',
        'minecraft:custom|minecraft:walk_one_cm',
        'minecraft:custom|minecraft:jump',
    ],
    'timeout_s': 10,
}

META_TTL_S = 300


def load_player_config(data):
    """config.json's optional `player_command` block over DEFAULTS."""
    cfg = copy.deepcopy(DEFAULTS)
    cfg.update((data or {}).get('player_command') or {})
    return cfg


class StatsApiError(Exception):
    """The API answered with an error status (400 / 404 / 422 ...)."""

    def __init__(self, status, message):
        super().__init__(f'{status}: {message}')
        self.status = status
        self.message = message


class StatsApiUnavailable(Exception):
    """The API couldn't be reached, timed out or didn't answer JSON."""


def _encode(params):
    out = {}
    for k, v in params.items():
        if v is None:
            continue
        if isinstance(v, bool):
            v = 'true' if v else 'false'
        elif isinstance(v, (list, tuple)):
            v = ','.join(str(x) for x in v)
        out[k] = str(v)
    return out


class StatsApi:
    def __init__(self, base_url, timeout_s):
        self.base_url = base_url.rstrip('/')
        self.timeout = aiohttp.ClientTimeout(total=timeout_s)
        self._session = None
        self._meta = None
        self._meta_at = 0.0

    async def _get_session(self):
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=self.timeout)
        return self._session

    async def get(self, path, timeout_s=None, **params):
        """GET <base_url><path>?params -> the JSON object. `timeout_s` overrides the
        default for this call (autocomplete: Discord drops answers after ~3 s)."""
        session = await self._get_session()
        url = self.base_url + path
        # only pass `timeout` when overriding: timeout=None means "no timeout" to aiohttp
        extra = {'timeout': aiohttp.ClientTimeout(total=timeout_s)} if timeout_s is not None else {}
        try:
            async with session.get(url, params=_encode(params), **extra) as resp:
                try:
                    body = await resp.json(content_type=None)
                except ValueError as e:
                    raise StatsApiUnavailable(f'{url}: not JSON (HTTP {resp.status})') from e
                if resp.status >= 400:
                    raise StatsApiError(resp.status, _error_message(body, resp.status))
                if not isinstance(body, dict):
                    # every endpoint answers an object; anything else is a broken reply
                    raise StatsApiUnavailable(f'{url}: unexpected body (HTTP {resp.status})')
                return body
        except (aiohttp.ClientError, TimeoutError) as e:
            raise StatsApiUnavailable(f'{url}: {type(e).__name__}: {e}') from e

    async def meta(self, timeout_s=None):
        now = time.monotonic()
        if self._meta is None or now - self._meta_at > META_TTL_S:
            self._meta = await self.get('/meta', timeout_s=timeout_s)
            self._meta_at = now
        return self._meta

    async def close(self):
        if self._session is not None and not self._session.closed:
            await self._session.close()


def _error_message(body, status):
    if isinstance(body, dict):
        if body.get('error'):
            return str(body['error'])
        if body.get('detail'):
            return str(body['detail'])
    return f'HTTP {status}'
