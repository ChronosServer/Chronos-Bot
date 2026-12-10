"""The weekly stats recap: posted every week to `weekly_recap.channel_id`, plus
/recap preview and /recap post (admin). The work is in Chronos-Library/recapLibrary.py.
Design: docs/superpowers/specs/2026-12-10-weekly-recap-design.md"""
import asyncio
import json
import sys
import time
import traceback
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

sys.path.append('./Chronos-Library/')
from statsApiLibrary import StatsApi, StatsApiUnavailable, load_player_config
from recapLibrary import (collect, is_due, last_finished_week, load_recap_config, load_state,
                          pack_messages, recap_embeds, save_state, week_bounds)
from playerFormatLibrary import FOOTER

with open('config.json') as f:
    data = json.load(f)
CFG = load_recap_config(data)
API_CFG = load_player_config(data)
NO_PINGS = discord.AllowedMentions.none()


def log(msg):
    print(f'[recap] {msg}')


def _reply(text):
    return discord.Embed(description=text).set_footer(text=FOOTER)


class recap(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.api = StatsApi(API_CFG['api_url'], API_CFG['timeout_s'])
        self.state_path = CFG['state_path']
        self.lock = asyncio.Lock()
        self.unloaded = False

    async def cog_load(self):
        self.recap_loop.start()

    async def cog_unload(self):
        self.unloaded = True
        self.recap_loop.cancel()
        await self.api.close()

    def _restart(self):
        # after !!reload this cog is gone: restarting its loop would post twice
        if not self.unloaded and not self.recap_loop.is_running():
            self.recap_loop.start()

    def _record(self, ok, seconds, err=''):
        health = getattr(self.bot, 'sync_health', None)
        if health is None:
            health = self.bot.sync_health = {}
        prev = health.get('recap', {})
        health['recap'] = {'ok': ok, 'last_ok': time.time() if ok else prev.get('last_ok'),
                           'seconds': round(seconds, 1), 'error': err}

    async def _channel(self):
        cid = int(CFG['channel_id'])
        ch = self.bot.get_channel(cid)
        if ch is None and hasattr(self.bot, 'fetch_channel'):
            try:
                ch = await self.bot.fetch_channel(cid)
            except discord.HTTPException as e:
                log(f"can't open channel {cid}: {e}")
        return ch

    async def build(self, start, end):
        """The recap's messages (lists of embeds). Raises StatsApiUnavailable."""
        week = await collect(self.api, CFG, start, end)
        return pack_messages(recap_embeds(week, CFG, start, end))

    async def send_week(self, channel, start, end):
        """Build, then send every message. Returns (messages sent, HTTPException or None).
        The whole recap is built before the first send, so an unreachable API sends nothing."""
        messages = await self.build(start, end)
        sent = 0
        for embeds in messages:
            try:
                await channel.send(embeds=embeds, allowed_mentions=NO_PINGS)
            except discord.HTTPException as e:
                return sent, e
            sent += 1
        return sent, None

    async def tick(self, now):
        """One hourly check: 'baseline' | 'not_due' | 'posted' | 'unavailable' |
        'send_failed' | 'no_channel' | 'error'. Never raises: the loop keeps its hourly pace
        (an exception would restart it every 30 s and could post the same week again)."""
        async with self.lock:
            started = time.time()
            try:
                return await self._tick(now, started)
            except Exception as e:
                log(f'recap failed: {e!r}')
                traceback.print_exception(type(e), e, e.__traceback__)
                self._record(False, time.time() - started, repr(e))
                return 'error'

    async def _tick(self, now, started):
        state = load_state(self.state_path)
        due, end = is_due(state, now, CFG['weekly_day'], CFG['weekly_time_utc'])
        if state['last_week_end'] is None:
            # first start: don't post at deploy time, wait for the next slot
            save_state(self.state_path, end)
            log(f'no state yet: first recap after the next {CFG["weekly_day"]} {CFG["weekly_time_utc"]} UTC')
            return 'baseline'
        if not due:
            return 'not_due'
        channel = await self._channel()
        if channel is None:
            self._record(False, time.time() - started, f'channel {CFG["channel_id"]} not found')
            return 'no_channel'
        start, end = week_bounds(now, CFG['weekly_day'], CFG['weekly_time_utc'])
        try:
            sent, error = await self.send_week(channel, start, end)
        except StatsApiUnavailable as e:
            log(f'stats API unavailable, retrying next hour: {e}')
            self._record(False, time.time() - started, f'stats API unavailable: {e}')
            return 'unavailable'
        if error is not None:
            log(f'Discord refused the recap after {sent} message(s): {error}')
            if sent:
                save_state(self.state_path, end)  # part of it is out: never repeat it
            self._record(False, time.time() - started, f'Discord: {error}')
            return 'send_failed'
        save_state(self.state_path, end)
        self._record(True, time.time() - started)
        log(f'posted the recap for the week ending {end}')
        return 'posted'

    @tasks.loop(hours=1)
    async def recap_loop(self):
        await self.tick(datetime.now(timezone.utc))

    @recap_loop.before_loop
    async def _before(self):
        await self.bot.wait_until_ready()

    @recap_loop.error
    async def _error(self, exc):
        log(f'recap_loop crashed: {exc!r}, restarting in 30s')
        traceback.print_exception(type(exc), exc, exc.__traceback__)
        asyncio.get_running_loop().call_later(30, self._restart)

    @commands.hybrid_group(name='recap', invoke_without_command=True,
                           description='Weekly stats recap (admin only)',
                           help='`!!recap preview` or `!!recap post` (Admin Only)')
    @app_commands.default_permissions(administrator=True)
    @commands.has_permissions(administrator=True)
    async def recap(self, ctx):
        await ctx.send(embed=_reply('Usage: `/recap preview` (only you see it) or `/recap post` (posts last week now)'))

    @recap.command(name='preview', description="Show last week's recap, only to you (admin only)",
                   help='`!!recap preview` (Admin Only)')
    @commands.has_permissions(administrator=True)
    async def preview(self, ctx):
        await ctx.defer(ephemeral=True)
        start, end = last_finished_week(datetime.now(timezone.utc), CFG['weekly_day'])
        try:
            messages = await self.build(start, end)
        except StatsApiUnavailable:
            await ctx.send(embed=_reply('Stats are unavailable right now. Try again in a few minutes.'))
            return
        for embeds in messages:
            await ctx.send(embeds=embeds, ephemeral=True)

    @recap.command(name='post', description="Post last week's recap to the recap channel now (admin only)",
                   help='`!!recap post [force]` (Admin Only); force posts a week that was already posted')
    @app_commands.describe(force='Post even if this week was already posted (default: off)')
    @commands.has_permissions(administrator=True)
    async def post(self, ctx, force: bool = False):
        await ctx.defer(ephemeral=True)
        await self.post_for(ctx, datetime.now(timezone.utc), force)

    async def post_for(self, ctx, now, force):
        start, end = last_finished_week(now, CFG['weekly_day'])
        async with self.lock:
            state = load_state(self.state_path)
            if not force and state['last_week_end'] is not None and state['last_week_end'] >= end:
                await ctx.send(embed=_reply('That week was already posted. Use `force` to post it again.'))
                return
            channel = await self._channel()
            if channel is None:
                await ctx.send(embed=_reply(f'Recap channel `{CFG["channel_id"]}` not found.'))
                return
            try:
                sent, error = await self.send_week(channel, start, end)
            except StatsApiUnavailable:
                await ctx.send(embed=_reply('Stats are unavailable right now. Try again in a few minutes.'))
                return
            if sent:
                save_state(self.state_path, max(end, state['last_week_end'] or 0))
            if error is not None:
                await ctx.send(embed=_reply(f'Discord refused the recap after {sent} message(s): {error}'))
                return
            self._record(True, 0)
        await ctx.send(embed=_reply(f'Posted the recap to <#{CFG["channel_id"]}>.'))


async def setup(bot):
    await bot.add_cog(recap(bot))
