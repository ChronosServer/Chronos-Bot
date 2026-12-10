"""/player: stats cards, comparisons and Discord <-> Minecraft account links.

Everything comes from the stats API (Chronos-Library/statsApiLibrary.py), so bots,
the slur filter, merged alts and former names behave exactly as on the website.
info / me / compare are open to everyone; link is for members only. Nothing depends on
being linked: it only saves typing your name in /player me."""
import json
import os
import sys
import time
from typing import Optional
from urllib.parse import quote

import discord
from discord import app_commands
from discord.ext import commands

sys.path.append('./Chronos-Library/')
from statsApiLibrary import StatsApi, StatsApiError, StatsApiUnavailable, load_player_config
from playerLinkLibrary import LinkStore, LinkTaken
from playerFormatLibrary import (DESCRIPTION_LIMIT, FOOTER, compare_embed, display_name,
                                 parse_stat_arg, player_card, stat_label)

with open('config.json') as f:
    data = json.load(f)
CFG = load_player_config(data)
WEBSITE_PATH = data['server'].get('website_path', '')
MEMBER_ROLES = {int(data['bot']['member_role']), int(data['bot']['trial_member_role']),
                int(data['bot']['inactive_member_role'])}

UNAVAILABLE = 'Stats are unavailable right now. Try again in a few minutes.'
NOT_FOUND = 'Player not found.'
AUTOCOMPLETE_TIMEOUT_S = 2.5  # Discord drops an autocomplete answer after ~3 s


def _reply(text):
    if len(text) > DESCRIPTION_LIMIT:
        text = text[:DESCRIPTION_LIMIT - 1] + '…'
    return discord.Embed(description=text).set_footer(text=FOOTER)


def _choices(pairs, limit=25):
    """(name, value) pairs -> app_commands choices, within Discord's 100-char limits."""
    out = []
    seen = set()
    for name, value in pairs:
        if value in seen or len(value) > 100:
            continue
        seen.add(value)
        out.append(app_commands.Choice(name=name[:100], value=value))
        if len(out) >= limit:
            break
    return out


def _error_text(e):
    if e.status == 404:
        return NOT_FOUND
    if e.status == 422:  # FastAPI's validation detail is a list repr, not for people
        return 'Invalid input.'
    return e.message


class player(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.api = StatsApi(CFG['api_url'], CFG['timeout_s'])
        self.links = LinkStore(CFG['links_path'])

    async def cog_unload(self):
        await self.api.close()

    # --- helpers -------------------------------------------------------------

    async def _call(self, ctx, coro):
        """Await an API call; on failure reply and return None."""
        try:
            return await coro
        except StatsApiUnavailable as e:
            print(f'[player] stats API unavailable: {e}')
            await ctx.send(embed=_reply(UNAVAILABLE))
        except StatsApiError as e:
            await ctx.send(embed=_reply(_error_text(e)))
        return None

    async def _missing_player(self, names):
        """The first of `names` the API doesn't know (after a /compare 404), else None."""
        for name in names:
            try:
                await self.api.get(f'/player/{quote(name, safe="")}', include_bots=True)
            except StatsApiError as e:
                if e.status == 404:
                    return name
            except StatsApiUnavailable:
                return None
        return None

    def _head_url(self, uuid):
        if WEBSITE_PATH and os.path.isfile(os.path.join(WEBSITE_PATH, 'cache', 'heads', f'{uuid}.png')):
            return f'{CFG["site_url"].rstrip("/")}/cache/heads/{uuid}.png'
        return None

    def _page_url(self, p, scope):
        template = CFG.get('player_page_url') or ''
        if not template:
            return None
        return template.format(uuid=quote(p['uuid'], safe=''),
                               name=quote(p.get('name') or p['uuid'], safe=''),
                               scope=quote(scope, safe=''))

    async def _send_card(self, ctx, who, scope, include_bots):
        p = await self._call(ctx, self.api.get(f'/player/{quote(who, safe="")}',
                                               scope=scope, include_bots=include_bots))
        if p is None:
            return
        meta = await self._call(ctx, self.api.meta())
        if meta is None:
            return
        badges = (meta.get('settings') or {}).get('badges') or {}
        await ctx.send(embed=player_card(p, badges, self._head_url(p['uuid']), self._page_url(p, scope)))

    def _is_member(self, ctx):
        roles = getattr(ctx.author, 'roles', None) or []
        return bool({r.id for r in roles} & MEMBER_ROLES)

    # --- commands --------------------------------------------------------------

    @commands.hybrid_group(name='player', invoke_without_command=True,
                           description='Player stats cards, comparisons and account links',
                           help='`!!player info <name>`, `!!player me`, `!!player compare <p1> <p2> ...`, '
                                '`!!player link <name>` (members), `!!player unlink`')
    async def player(self, ctx):
        await ctx.send(embed=_reply(
            'Usage: `/player info <name>`, `/player me`, `/player compare <p1> <p2> [...]`, '
            '`/player link <minecraft name>` (members), `/player unlink`'))

    @player.command(name='info', description="A player's stats card", help='`!!player info <name> [scope] [include_bots]`')
    @app_commands.describe(name='Minecraft name (current or former) or uuid',
                           scope='all, smp, cmps or one server', include_bots='Count bots in ranks')
    async def info(self, ctx, name: str, scope: str = 'all', include_bots: bool = False):
        await ctx.defer()
        await self._send_card(ctx, name, scope, include_bots)

    @player.command(name='me', description='Your own stats card (needs /player link)', help='`!!player me [scope] [include_bots]`')
    @app_commands.describe(scope='all, smp, cmps or one server', include_bots='Count bots in ranks')
    async def me(self, ctx, scope: str = 'all', include_bots: bool = False):
        await ctx.defer()
        link = self.links.get(ctx.author.id)
        if link is None:
            await ctx.send(embed=_reply(
                "You haven't linked a Minecraft account. Members can link one with "
                '`/player link <minecraft name>`; anyone can use `/player info <name>`.'))
            return
        await self._send_card(ctx, link['uuid'], scope, include_bots)

    @player.command(name='compare', description='Compare 2-6 players', help=(
        '`!!player compare <p1> <p2> [p3..p6]` (default stats); '
        'use the slash command `/player compare` to pick stats, scope or range'))
    @app_commands.rename(time_range='range')
    @app_commands.describe(p1='Player', p2='Player', p3='Player', p4='Player', p5='Player', p6='Player',
                           stat1='Stat (empty = play time, deaths, mob kills, distance walked, jumps)',
                           stat2='Stat', stat3='Stat', stat4='Stat', stat5='Stat',
                           scope='all, smp, cmps or one server',
                           time_range='Show the gain over this period instead of totals (1w, 1m, all ...)',
                           include_bots='Count bots')
    async def compare(self, ctx, p1: str, p2: str, p3: Optional[str] = None, p4: Optional[str] = None,
                      p5: Optional[str] = None, p6: Optional[str] = None,
                      stat1: Optional[str] = None, stat2: Optional[str] = None, stat3: Optional[str] = None,
                      stat4: Optional[str] = None, stat5: Optional[str] = None,
                      scope: str = 'all', time_range: Optional[str] = None, include_bots: bool = False):
        await ctx.defer()
        names = [n for n in (p1, p2, p3, p4, p5, p6) if n]
        raw_stats = [s for s in (stat1, stat2, stat3, stat4, stat5) if s]
        keys = []
        for s in raw_stats:
            try:
                key = parse_stat_arg(s)
            except ValueError:
                await ctx.send(embed=_reply(f'Unknown stat `{s}`. Use e.g. `mined|stone` or `scoreboard|digs`.'))
                return
            if key not in keys:
                keys.append(key)
        keys = keys or list(CFG['compare_default_stats'])

        requested_from = None
        if time_range:
            if time_range == 'all':
                requested_from = 0
            else:
                meta = await self._call(ctx, self.api.meta())
                if meta is None:
                    return
                presets = (meta.get('settings') or {}).get('range_presets') or {}
                if time_range in presets:
                    requested_from = int(time.time()) - int(presets[time_range])

        try:
            c = await self.api.get('/compare', uuids=names, keys=keys, scope=scope,
                                   range=time_range, include_bots=include_bots)
        except StatsApiError as e:
            missing = await self._missing_player(names) if e.status == 404 else None
            await ctx.send(embed=_reply(f'Player `{missing}` not found.' if missing else _error_text(e)))
            return
        except StatsApiUnavailable as e:
            print(f'[player] stats API unavailable: {e}')
            await ctx.send(embed=_reply(UNAVAILABLE))
            return
        embed = compare_embed(c, keys, time_range, requested_from)
        bots = [display_name(pl.get('name'), pl['uuid']) for pl in c.get('players') or [] if pl.get('is_bot')]
        if bots and not include_bots:
            note = f'{", ".join(bots)}: bot, shown as 0 (set include_bots to count them).'
            embed.description = f'{embed.description}\n{note}' if embed.description else note
        await ctx.send(embed=embed)

    @player.command(name='link', description='Link your Minecraft account (members only)', help='`!!player link <minecraft name>` (Member/Trial/Inactive Only)')
    @app_commands.describe(name='Your Minecraft name')
    @commands.guild_only()
    async def link(self, ctx, name: str):
        await ctx.defer(ephemeral=True)
        if not self._is_member(ctx):
            await ctx.send(embed=_reply('Insufficient permission'))
            return
        p = await self._call(ctx, self.api.get(f'/player/{quote(name, safe="")}', include_bots=True))
        if p is None:
            return
        if p.get('is_fake'):
            await ctx.send(embed=_reply("That's a fake player, not a real account."))
            return
        shown = display_name(p.get('name'), p['uuid'])
        try:
            self.links.link(ctx.author.id, p['uuid'], p.get('name'))
        except LinkTaken as e:
            await ctx.send(embed=_reply(
                f'**{shown}** is already linked to <@{e.discord_id}>. Ask an admin to unlink it.'))
            return
        await ctx.send(embed=_reply(f'Linked to **{shown}**. `/player me` now shows your card.'))

    @player.command(name='unlink', description='Remove your account link (admins: anyone\'s)', help='`!!player unlink [user]` (user: Admin Only)')
    @app_commands.describe(user='Admins only: whose link to remove')
    @commands.guild_only()
    # not Optional[...]: in the text form a failed Optional converter silently gives None,
    # so `!!player unlink <typo>` would remove the caller's own link
    async def unlink(self, ctx, user: discord.Member = None):
        await ctx.defer(ephemeral=True)
        target = user or ctx.author
        if target.id != ctx.author.id and not ctx.author.guild_permissions.administrator:
            await ctx.send(embed=_reply('Insufficient permission'))
            return
        removed = self.links.unlink(target.id)
        whose = 'Your' if target.id == ctx.author.id else f"{target.display_name}'s"
        await ctx.send(embed=_reply(f'{whose} link was removed.' if removed else 'There was no link to remove.'))

    # --- autocomplete ------------------------------------------------------------

    async def _player_choices(self, current):
        if not current.strip():
            return []
        try:
            res = await self.api.get('/search', timeout_s=AUTOCOMPLETE_TIMEOUT_S, q=current, limit=25,
                                      include_bots=True)
        except Exception:
            return []
        return _choices((display_name(p.get('name'), p['uuid']), p.get('name') or p['uuid'])
                        for p in res.get('players') or [])

    @info.autocomplete('name')
    @link.autocomplete('name')
    async def name_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self._player_choices(current)

    @compare.autocomplete('p1')
    @compare.autocomplete('p2')
    @compare.autocomplete('p3')
    @compare.autocomplete('p4')
    @compare.autocomplete('p5')
    @compare.autocomplete('p6')
    async def compare_player_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self._player_choices(current)

    @compare.autocomplete('stat1')
    @compare.autocomplete('stat2')
    @compare.autocomplete('stat3')
    @compare.autocomplete('stat4')
    @compare.autocomplete('stat5')
    async def stat_autocomplete(self, interaction: discord.Interaction, current: str):
        if not current.strip():
            return []
        try:
            res = await self.api.get('/search', timeout_s=AUTOCOMPLETE_TIMEOUT_S, q=current, limit=25)
        except Exception:
            return []
        pairs = [(stat_label(s['category'], s['key']), f'{s["category"]}|{s["key"]}')
                 for s in res.get('stats') or []]
        pairs += [(stat_label('scoreboard', o['objective']), f'scoreboard|{o["objective"]}')
                  for o in res.get('objectives') or []]
        return _choices(pairs)

    @info.autocomplete('scope')
    @me.autocomplete('scope')
    @compare.autocomplete('scope')
    async def scope_autocomplete(self, interaction: discord.Interaction, current: str):
        try:
            scopes = (await self.api.meta(timeout_s=AUTOCOMPLETE_TIMEOUT_S)).get('scopes') or []
        except Exception:
            return []
        return _choices((s, s) for s in scopes if current.lower() in s.lower())

    @compare.autocomplete('time_range')
    async def range_autocomplete(self, interaction: discord.Interaction, current: str):
        try:
            presets = list(((await self.api.meta(timeout_s=AUTOCOMPLETE_TIMEOUT_S)).get('settings') or {}).get('range_presets') or {})
        except Exception:
            return []
        return _choices((r, r) for r in presets + ['all'] if current.lower() in r.lower())


async def setup(bot):
    await bot.add_cog(player(bot))
