"""The weekly stats recap (commands/recapCommand.py): schedule, state, data, embeds.

Everything comes from the stats API (statsApiLibrary.StatsApi) with its defaults, so bots
are left out and slur-filtered players never appear. Design:
docs/superpowers/specs/2026-12-10-weekly-recap-design.md"""
import copy
import json
import os
import re
from datetime import datetime, time as dtime, timedelta, timezone

DEFAULTS = {
    'channel_id': '1580528425033007144',
    'weekly_day': 'monday',
    'weekly_time_utc': '10:00',
    'state_path': 'recap_state.json',
    'totals_scopes': ['smp', 'cmps'],
    'totals_stats': [
        'minecraft:custom|minecraft:play_time',
        'minecraft:custom|minecraft:mob_kills',
        'minecraft:custom|minecraft:deaths',
    ],
    'active_stat': 'minecraft:custom|minecraft:play_time',
    # SMP: the only server that filters bots (CMPs never do, owner), so player lists stay real
    'active_scope': 'smp',
    # milestones, firsts, rivalries and the spotlight (owner, 2026-12-10: SMP only)
    'feed_scope': 'smp',
    'digging_objective': 'dig-all',
    'digging_scope': 'smp',
    'gain_stats': [
        'minecraft:custom|minecraft:mob_kills',
        'minecraft:custom|minecraft:aviate_one_cm',
        'minecraft:custom|minecraft:walk_one_cm',
        'minecraft:custom|minecraft:deaths',
    ],
    'top_n': 5,
    'feed_max': 8,
    'rivalries': 3,
    'scope_labels': {'smp': 'SMP', 'cmps': 'CMPs'},
}

DAYS = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
MAX_EMBEDS = 10
MAX_MESSAGE_CHARS = 6000


def load_recap_config(data):
    cfg = copy.deepcopy(DEFAULTS)
    cfg.update((data or {}).get('weekly_recap') or {})
    return cfg


# --- schedule + state -----------------------------------------------------------

def _slot(now, weekly_day, weekly_time_utc):
    """The latest <weekday> <HH:MM> UTC at or before `now`."""
    now = now.astimezone(timezone.utc)
    hh, mm = (int(x) for x in weekly_time_utc.split(':'))
    slot = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    slot -= timedelta(days=(now.weekday() - DAYS.index(weekly_day.lower())) % 7)
    if slot > now:
        slot -= timedelta(days=7)
    return slot


def week_bounds(now, weekly_day, weekly_time_utc):
    """(start, end) unix seconds of the week the latest slot reports on: the 7 days
    ending at midnight UTC of the slot's day."""
    slot = _slot(now, weekly_day, weekly_time_utc)
    end = datetime.combine(slot.date(), dtime(0, 0), tzinfo=timezone.utc)
    return int((end - timedelta(days=7)).timestamp()), int(end.timestamp())


def last_finished_week(now, weekly_day):
    """The latest full week (midnight to midnight UTC on `weekly_day`): what /recap
    and /recap post mean, also before the day's posting time."""
    return week_bounds(now, weekly_day, '00:00')


def load_state(path):
    try:
        with open(path, encoding='utf-8') as f:
            doc = json.load(f)
    except (OSError, ValueError):
        doc = {}
    v = doc.get('last_week_end') if isinstance(doc, dict) else None
    return {'last_week_end': int(v) if isinstance(v, (int, float)) else None}


def save_state(path, last_week_end):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump({'last_week_end': int(last_week_end)}, f)
    os.replace(tmp, path)


def is_due(state, now, weekly_day, weekly_time_utc):
    """(due, week_end): due when the latest slot's week wasn't posted yet."""
    _, end = week_bounds(now, weekly_day, weekly_time_utc)
    last = state.get('last_week_end')
    return (last is None or last < end), end


# --- message packing --------------------------------------------------------------

def pack_messages(embeds):
    """Split embeds into messages of <= 10 embeds and <= 6000 chars, order kept."""
    messages, current, size = [], [], 0
    for e in embeds:
        n = len(e)
        if current and (len(current) >= MAX_EMBEDS or size + n > MAX_MESSAGE_CHARS):
            messages.append(current)
            current, size = [], 0
        current.append(e)
        size += n
    if current:
        messages.append(current)
    return messages


# --- data ------------------------------------------------------------------------

from statsApiLibrary import StatsApiError  # noqa: E402
from playerFormatLibrary import (  # noqa: E402
    FOOTER, display_name, escape_md, format_value, key_label, overtake_text, stat_label,
)


_esc = escape_md


def _name(name, uuid):
    return _esc(display_name(name, uuid))

FEED_PAGE = 200
FEED_MAX_PAGES = 10


def _kind_params(stat):
    category, key = stat.split('|', 1)
    if category == 'scoreboard':
        return {'kind': 'scoreboard', 'key': key}
    return {'kind': 'stat', 'category': category, 'key': key}


async def _section(coro, empty):
    """One section's API call: an API error (bad scope, unknown objective...) drops just
    that section; StatsApiUnavailable propagates (the whole recap waits an hour)."""
    try:
        return await coro
    except StatsApiError as e:
        print(f'[recap] section skipped: {e}')
        return empty


async def _top(api, stat, scope, start, end, limit):
    res = await api.get('/leaderboard', **_kind_params(stat), scope=scope, limit=limit,
                        **{'from': start, 'to': end})
    # scoreboard gains keep their sign (a reset is negative): only real gains are a top list
    return [(display_name(r.get('name'), r['uuid']), r['value']) for r in res.get('rows') or []
            if (r.get('value') or 0) > 0]


async def _totals(api, cfg, start, end):
    out = {}
    for scope in cfg['totals_scopes']:
        lines = []
        for stat in cfg['totals_stats']:
            res = await _section(api.get('/totals', **_kind_params(stat), scopes=scope,
                                         **{'from': start, 'to': end}), {})
            series = (res.get('series') or {}).get(scope) or []
            if len(series) >= 1:
                gain = series[-1][1] - series[0][1]
                if gain > 0:
                    lines.append((stat, gain))
        out[scope] = lines
    return out


async def _feed(api, path, start, end, extra):
    """Rows of a newest-first feed with start <= at < end, dated (not earliest_known),
    observed (not approximate: those are dated at a backup). Returns (rows, capped):
    capped = stopped at FEED_MAX_PAGES pages with more rows in the week."""
    rows, before = [], None
    for _ in range(FEED_MAX_PAGES):
        res = await api.get(path, limit=FEED_PAGE, before=before, **extra)
        page = res.get('rows') or []
        done = False
        for r in page:
            if r.get('earliest_known'):
                done = True  # dated rows come first; the rest have no date
                break
            at = r.get('at') or 0
            if at < start:
                done = True
                break
            if at < end and not r.get('approximate'):
                rows.append(r)
        before = res.get('next')
        if done or not before or not page:
            return rows, False
    print(f'[recap] {path}: stopped after {FEED_MAX_PAGES} pages, the count is a lower bound')
    return rows, True


async def collect(api, cfg, start, end):
    data = {'totals': await _totals(api, cfg, start, end)}
    n = cfg['top_n']
    data['active'] = await _section(_top(api, cfg['active_stat'], cfg['active_scope'], start, end, n), [])
    data['diggers'] = await _section(_top(api, f'scoreboard|{cfg["digging_objective"]}',
                                          cfg['digging_scope'], start, end, n), [])
    gains = []
    for stat in cfg['gain_stats']:
        top = await _section(_top(api, stat, cfg['active_scope'], start, end, 1), [])
        if top:
            gains.append((stat, top[0][0], top[0][1]))
    data['gains'] = gains
    data['milestones'], data['milestones_capped'] = await _section(
        _feed(api, '/milestones', start, end, {'scope': cfg['feed_scope']}), ([], False))
    data['firsts'], data['firsts_capped'] = await _section(
        _feed(api, '/firsts', start, end, {'order': 'newest', 'scope': cfg['feed_scope']}), ([], False))
    riv = await _section(api.get('/rivalries', scope=cfg['feed_scope'], limit=cfg['rivalries']), {})
    data['rivalries'] = riv.get('rows') or []
    spot = await _section(api.get('/spotlight', scope=cfg['feed_scope']), {})
    data['spotlight'] = spot if spot.get('trigger') else None
    return data


# --- text ------------------------------------------------------------------------

# category -> (past tense, infinitive), per docs/STATS_API.md's spotlight verbs
VERBS = {
    'minecraft:mined': ('mined', 'mine'), 'minecraft:used': ('used', 'use'),
    'minecraft:crafted': ('crafted', 'craft'), 'minecraft:broken': ('broken', 'break'),
    'minecraft:picked_up': ('picked up', 'pick up'), 'minecraft:dropped': ('dropped', 'drop'),
    'minecraft:killed': ('killed', 'kill'), 'minecraft:killed_by': ('been killed by', 'be killed by'),
}


def _thing(category, key):
    if category == 'scoreboard':
        return key
    return (key.split(':', 1)[-1]).replace('_', ' ')


def spotlight_text(s):
    if not s or not s.get('trigger'):
        return None
    cat, key = s.get('category') or '', s.get('key') or ''
    name = _name(s.get('name'), s.get('uuid') or '?')
    d = s.get('detail') or {}
    value = format_value(cat, key, s.get('value') or 0)
    t = s['trigger']
    if cat not in VERBS:
        # custom stats and scoreboards: the stat name itself carries the meaning
        thing = stat_label(cat, key).lower() if cat == 'minecraft:custom' else _thing(cat, key)
        if t == 'outlier':
            return f'{name} has {d.get("ratio", 0):g}× more {thing} than the average player.'
        if t == 'rare':
            return f'Only {d.get("holders")} players have any {thing}. {name} has {value}.'
        if t == 'recent_milestone':
            return f'{name} passed {format_value(cat, key, d.get("threshold") or 0)} of {thing}.'
        if t == 'recent_first':
            return f'{name} was the first on {(s.get("server_key") or "").upper()} with any {thing}.'
        if t == 'mover':
            return (f'{name} went from {format_value(cat, key, d.get("from") or 0)} to {value} '
                    f'{thing} this week.')
        return None
    past, inf = VERBS[cat]
    thing = _thing(cat, key)
    if t == 'outlier':
        return f'{name} has {past} {d.get("ratio", 0):g}× more {thing} than the average player.'
    if t == 'rare':
        return f'Only {d.get("holders")} players have ever {past} {thing}. {name} has {value}.'
    if t == 'recent_milestone':
        return f'{name} passed {format_value(cat, key, d.get("threshold") or 0)} {thing} {past}.'
    if t == 'recent_first':
        return f'{name} was the first on {(s.get("server_key") or "").upper()} to {inf} {thing}.'
    if t == 'mover':
        return (f'{name} went from {format_value(cat, key, d.get("from") or 0)} to {value} '
                f'{thing} {past} this week.')
    return None


# --- embeds ------------------------------------------------------------------------

def _embed(title, lines):
    import discord
    text = '\n'.join(lines)
    if len(text) > 4096:
        text = text[:4095] + '…'
    return discord.Embed(title=title[:256], description=text).set_footer(text=FOOTER)


def _more(rows, limit):
    return f'+{len(rows) - limit} more' if len(rows) > limit else None


def recap_embeds(data, cfg, start, end):
    head = [f'<t:{start}:D> – <t:{end - 1}:D>']
    for scope, lines in (data.get('totals') or {}).items():
        if lines:
            parts = [f'{format_value(*s.split("|", 1), g)} {key_label(s).lower()}' for s, g in lines]
            label = (cfg.get('scope_labels') or {}).get(scope, scope.upper())
            head.append(f'**{label}** · ' + ' · '.join(parts))
    sections = []
    active_cat, active_key = cfg['active_stat'].split('|', 1)
    if data.get('active'):
        sections.append(_embed(f'Most active · {key_label(cfg["active_stat"])}', [
            f'{i}. {_esc(n)} · {format_value(active_cat, active_key, v)}'
            for i, (n, v) in enumerate(data['active'], 1)]))
    if data.get('diggers'):
        sections.append(_embed(f'Top diggers · {cfg["digging_objective"]}', [
            f'{i}. {_esc(n)} · {v:,}' for i, (n, v) in enumerate(data['diggers'], 1)]))
    if data.get('gains'):
        sections.append(_embed('Biggest gains', [
            f'{key_label(s)} · {_esc(n)} · {format_value(*s.split("|", 1), v)}' for s, n, v in data['gains']]))
    fm = cfg['feed_max']
    ms = data.get('milestones') or []
    if ms:
        lines = [f'{_name(m.get("name"), m["uuid"])} · '
                 f'{format_value(m["category"], m["key"], m["threshold"])} {stat_label(m["category"], m["key"])} · '
                 f'<t:{m["at"]}:R>' for m in ms[:fm]]
        count = f'{len(ms)}+' if data.get('milestones_capped') else len(ms)
        sections.append(_embed(f'Milestones this week ({count})', lines + [x for x in [_more(ms, fm)] if x]))
    fs = data.get('firsts') or []
    if fs:
        lines = [f'{_name(f.get("name"), f["uuid"])} · first on {f["server_key"].upper()} · '
                 f'{stat_label(f["category"], f["key"])} · <t:{f["at"]}:R>' for f in fs[:fm]]
        count = f'{len(fs)}+' if data.get('firsts_capped') else len(fs)
        sections.append(_embed(f'Firsts this week ({count})', lines + [x for x in [_more(fs, fm)] if x]))
    rv = data.get('rivalries') or []
    if rv:
        lines = []
        for r in rv:
            a = _name(r['a'].get('name'), r['a']['uuid'])
            b = _name(r['b'].get('name'), r['b']['uuid'])
            line = (f'{b} is {format_value(r["category"], r["key"], r["gap"])} behind {a} · '
                    f'{stat_label(r["category"], r["key"])}')
            if r.get('overtake_days') is not None:
                line += f' · could pass {overtake_text(r["overtake_days"])}'
            lines.append(line)
        sections.append(_embed('Rivalries to watch', lines))
    fact = spotlight_text(data.get('spotlight'))
    if fact:
        sections.append(_embed('Did you know?', [fact]))

    if len(head) == 1 and not sections:
        return [_embed('Weekly recap', head + ['Quiet week: nothing to report.'])]
    return [_embed('Weekly recap', head)] + sections
