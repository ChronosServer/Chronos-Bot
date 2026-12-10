"""The weekly stats recap (commands/recapCommand.py): schedule, state, data, embeds.

Everything comes from the stats API (statsApiLibrary.StatsApi) with its defaults, so bots
are left out and slur-filtered players never appear. Design:
docs/superpowers/specs/2026-12-10-weekly-recap-design.md"""
import copy
import json
import os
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
    'active_scope': 'all',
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
