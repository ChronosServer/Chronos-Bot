# commands/boltmapCommand.py
# The bolt network map: /boltscan (admin) and a weekly automatic scan. The work itself is in
# boltmap/ (plain Python, tested on the owner's litematic); this cog only runs it in a thread.
import asyncio
import json
import os
import time
import traceback
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from boltmap.config import load_bolt_config
from boltmap.scan import is_due, load_state, recover, run_scan, save_state

with open('config.json') as f:
    CFG = load_bolt_config(json.load(f))

STATE_FILE = 'boltmap_state.json'


def log(msg):
    print(f"[boltmap {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


def _embed(title, description=None, colour=None):
    e = discord.Embed(title=title, description=description, colour=colour)
    e.set_footer(text='Chronos™')
    return e


class boltmap(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.lock = asyncio.Lock()
        try:
            if recover(CFG.data_dir):   # a scan cut off by a restart: put the old map back
                log("restored the previous boltmap.json after an interrupted scan")
        except OSError as e:
            log(f"recover failed: {e!r}")
        self.scan_loop.start()

    def cog_unload(self):
        self.scan_loop.cancel()

    def _record(self, ok, seconds, err=''):
        health = getattr(self.bot, 'sync_health', None)
        if health is None:
            health = self.bot.sync_health = {}
        prev = health.get('boltmap', {})
        health['boltmap'] = {
            'ok': ok,
            'last_ok': time.time() if ok else prev.get('last_ok'),
            'seconds': round(seconds, 1),
            'error': err,
        }

    async def run(self):
        """One scan unless one is running (then None). Never raises (run_scan doesn't)."""
        if self.lock.locked():
            return None
        async with self.lock:
            log("scan starting")
            started = time.time()
            state = load_state(STATE_FILE)
            save_state(STATE_FILE, state['last_ok'], started)
            # the scan stops itself at its deadline (crawl + analysis) and restores the old
            # map; the lock is held until the thread has really finished, so two scans never
            # share boltmap.json.prev
            rep = await asyncio.to_thread(run_scan, CFG)
            self._record(rep.ok, rep.seconds, rep.error or '')
            if rep.ok:
                save_state(STATE_FILE, time.time(), started)
                log(f"scan ok: {rep.rails} rails, {rep.segments} segments, {rep.junctions} junctions, "
                    f"{rep.stations} stations, {rep.total_length} blocks, "
                    f"{rep.chunks_failed} chunks unreadable, {rep.seconds}s")
            else:
                log(f"scan FAILED: {rep.error}")
            return rep

    @tasks.loop(hours=1)
    async def scan_loop(self):
        state = load_state(STATE_FILE)
        if is_due(state['last_ok'], datetime.now(timezone.utc), CFG.weekly_day, CFG.weekly_time_utc,
                  last_attempt=state['last_attempt']):
            await self.run()

    @scan_loop.before_loop
    async def _before(self):
        await self.bot.wait_until_ready()

    @scan_loop.error
    async def _error(self, exc):
        log(f"scan_loop crashed: {exc!r}, restarting in 30s")
        traceback.print_exception(type(exc), exc, exc.__traceback__)
        asyncio.get_running_loop().call_later(30, lambda: self.scan_loop.is_running() or self.scan_loop.start())

    @commands.hybrid_command(
        name='boltscan',
        description='Scan the nether bolt network and update the website bolt map (admin only)',
        help='Scan the bolt network, Usage: `!!boltscan` (Admin Only)'
    )
    @app_commands.default_permissions(administrator=True)
    @commands.has_permissions(administrator=True)
    async def boltscan(self, ctx):
        await ctx.defer()

        async def reply(**kw):
            # a scan can outlive the 15-minute slash-command reply window
            try:
                await ctx.send(**kw)
            except discord.HTTPException:
                await ctx.channel.send(**kw)

        if self.lock.locked():
            await reply(embed=_embed('Bolt map', 'A scan is already running.'))
            return
        await reply(embed=_embed('Bolt map', 'Scanning the bolt network... this can take a few minutes.'))
        rep = await self.run()
        if rep is None:
            await reply(embed=_embed('Bolt map', 'Another scan started first; its result will show in `/sync_status`.'))
            return
        if not rep.ok:
            await reply(embed=_embed('Bolt map scan failed', f'{rep.error}\nThe old map is kept.',
                                     discord.Colour.red()))
            return
        e = _embed('Bolt map updated', colour=discord.Colour.green())
        e.add_field(name='Bolt', value=f'{rep.total_length:,} blocks in {rep.segments:,} segments')
        e.add_field(name='Junctions', value=f'{rep.junctions:,}')
        e.add_field(name='Stations', value=f'{rep.stations:,}')
        e.add_field(name='Rails', value=f'{rep.rails:,}')
        e.add_field(name='Time', value=f'{rep.seconds}s')
        if rep.chunks_failed:
            e.add_field(name='Unreadable chunks', value=f'{rep.chunks_failed} (skipped)')
        limit = ctx.guild.filesize_limit if ctx.guild else 10 * 1024 * 1024
        files, total = [], 0
        for path, name in ((rep.svg_path, 'boltmap.svg'), (rep.png_path, 'boltmap.png')):
            if not path or not os.path.exists(path):
                continue
            size = os.path.getsize(path)
            if total + size <= limit:   # the limit is per message
                files.append(discord.File(path, filename=name))
                total += size
            else:
                e.add_field(name=name, value=f'too big for Discord, on the server at `{path}`', inline=False)
        await reply(embed=e, files=files)


async def setup(bot):
    await bot.add_cog(boltmap(bot))
