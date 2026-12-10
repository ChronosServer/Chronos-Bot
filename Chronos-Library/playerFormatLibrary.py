"""Labels, units, badge names and the /player embeds, from stats API responses.

Units and badge names follow docs/STATS_API.md (Units, Badges)."""
import re

import discord

FOOTER = 'Chronos™'
EMPTY = '—'
FIELD_LIMIT = 1024
DESCRIPTION_LIMIT = 4096

TICK_KEYS = {'minecraft:play_time', 'minecraft:total_world_time', 'minecraft:time_since_death',
             'minecraft:time_since_rest', 'minecraft:sneak_time'}

TIER_NAMES = {
    'firsts': ('firsts', ['Trailblazer', 'Pioneer', 'Founder'], 'Firsts'),
    'top1': ('top1', ['Champion', 'Dominator', 'Legend'], 'Champion'),
    'milestone': ('big_numbers', ['Millionaire', 'Ten-Millionaire'], 'Big numbers'),
}
FIXED_BADGES = {'veteran': 'Veteran', 'regular': 'Regular',
                'night_owl': 'Night Owl', 'overtaker': 'Overtaker'}
CATEGORY_NOUNS = {
    'minecraft:mined': 'Miner', 'minecraft:used': 'Builder', 'minecraft:crafted': 'Crafter',
    'minecraft:broken': 'Toolbreaker', 'minecraft:picked_up': 'Collector',
    'minecraft:dropped': 'Dropper', 'minecraft:killed': 'Hunter', 'minecraft:killed_by': 'Victim',
}
ROMAN = {1: 'I', 2: 'II', 3: 'III'}


def _bare(id_):
    return id_.split(':', 1)[1] if ':' in id_ else id_


def _words(id_):
    text = _bare(id_).replace('_', ' ')
    return text[:1].upper() + text[1:]


def _clip(text, limit):
    return text if len(text) <= limit else text[:limit - 1] + '…'


def display_name(name, uuid):
    return name or uuid[:8]


def escape_md(text):
    """Escape Discord markdown in a name for descriptions / field values: MC names may
    hold `_`, and `Under_score_` would otherwise render as Under + italic score."""
    return re.sub(r'([*_~`|>\\])', lambda m: '\\' + m.group(1), text)


def stat_label(category, key):
    if category == 'scoreboard':
        return f'Scoreboard · {key}'
    if category == 'minecraft:custom':
        return _words(key)
    return f'{_words(category)} · {_words(key)}'


def key_label(stat):
    """'category|key' -> label."""
    category, key = stat.split('|', 1)
    return stat_label(category, key)


def format_value(category, key, value):
    if category == 'minecraft:custom':
        if key.endswith('_one_cm'):
            if abs(value) >= 100000:
                return f'{value / 100000:,.1f} km'
            return f'{value / 100:,.1f} m'
        if key in TICK_KEYS:
            return f'{value / 72000:,.1f} h'
        if _bare(key).startswith('damage_'):
            return f'{value / 10:,.1f}'
    return f'{value:,}'


def parse_stat_arg(text):
    """'mined stone', 'mined|stone', 'minecraft:mined|minecraft:stone', 'scoreboard digs'
    -> 'category|key' with the minecraft: namespace added (not for scoreboards)."""
    text = (text or '').strip()
    if '|' in text:
        category, key = (p.strip() for p in text.split('|', 1))
    else:
        parts = text.split(None, 1)
        if len(parts) != 2:
            raise ValueError(text)
        category, key = parts[0], parts[1].strip().replace(' ', '_')
    if not category or not key:
        raise ValueError(text)
    if category == 'scoreboard':
        return f'scoreboard|{key}'
    if ':' not in category:
        category = f'minecraft:{category}'
    if ':' not in key:
        key = f'minecraft:{key}'
    return f'{category}|{key}'


def badge_name(badge_key, badge_settings):
    if badge_key in FIXED_BADGES:
        return FIXED_BADGES[badge_key]
    family, _, rest = badge_key.partition(':')
    if family in TIER_NAMES:
        settings_key, names, generic = TIER_NAMES[family]
        tiers = list((badge_settings or {}).get(settings_key) or [])
        try:
            index = tiers.index(int(rest))
        except ValueError:
            return generic
        return names[index] if index < len(names) else generic
    if family == 'cat':
        category, _, tier = rest.rpartition(':')
        noun = CATEGORY_NOUNS.get(category, _words(category))
        return f'{noun} {ROMAN.get(int(tier), tier)}' if tier.isdigit() else noun
    return badge_key


def when_text(at, earliest_known, approximate):
    if earliest_known:
        return 'before tracking'
    if approximate:
        return f'by <t:{at}:d>'
    return f'<t:{at}:R>'


def _embed(title, description=None):
    e = discord.Embed(title=_clip(title, 256),
                      description=_clip(description, DESCRIPTION_LIMIT) if description else None)
    e.set_footer(text=FOOTER)
    return e


def _field(embed, name, lines, inline=False):
    value = '\n'.join(lines) if lines else EMPTY
    embed.add_field(name=_clip(name, 256), value=_clip(value, FIELD_LIMIT), inline=inline)


def _best_ranks(p, n=5):
    rows = [(s['rank'], s['of'], s['category'], s['key'], s['value']) for s in p.get('stats') or []]
    rows += [(s['rank'], s['of'], 'scoreboard', s['objective'], s['value'])
             for s in p.get('scoreboards') or []]
    rows.sort(key=lambda r: (r[0] / r[1] if r[1] else 1, -r[1]))
    return [f'#{r}/{of} · {stat_label(c, k)} · {format_value(c, k, v)}'
            for r, of, c, k, v in rows[:n]]


def _dated_first(rows):
    # dated rows newest first, then the "before tracking" ones
    return sorted(rows, key=lambda r: (r.get('earliest_known', 0), -(r.get('at') or 0)))


EMBED_LIMIT = 6000


def _card_description(lines, link, limit):
    """The lines clipped to `limit`, the website link kept whole at the end."""
    text = '\n'.join(lines)
    if not link:
        return _clip(text, limit) if text else None
    text = _clip(text, max(limit - len(link) - 1, 0)) if text else ''
    return f'{text}\n{link}' if text else link


def player_card(p, badge_settings, head_url, page_url):
    title = display_name(p.get('name'), p['uuid'])
    if p.get('is_bot'):
        title += ' (bot)'
    lines = []
    if p.get('aka'):
        lines.append('also known as ' + ', '.join(escape_md(a) for a in p['aka']))
    if p.get('servers'):
        lines.append(' · '.join(s.upper() for s in p['servers']))
    link = f'[View on chronosmc.com]({page_url})' if page_url else None
    e = _embed(title)
    if head_url:
        e.set_thumbnail(url=head_url)

    _field(e, 'Best ranks', _best_ranks(p))
    badges = [f'{badge_name(b["badge_key"], badge_settings)}'
              + (f' ({b["server_key"].upper()})' if b.get('server_key') else '')
              for b in p.get('badges') or []]
    _field(e, 'Badges', [', '.join(badges)] if badges else [])

    milestones = [m for m in _dated_first(p.get('milestones') or []) if not m.get('earliest_known')][:5]
    _field(e, 'Milestones', [
        f'{format_value(m["category"], m["stat_key"], m["threshold"])} '
        f'{stat_label(m["category"], m["stat_key"])} · '
        f'{when_text(m["at"], m.get("earliest_known"), m.get("approximate"))}'
        for m in milestones])

    firsts = _dated_first(p.get('firsts') or [])
    first_lines = []
    if firsts:
        first_lines.append(f'{len(firsts)} total')
        first_lines += [f'{stat_label(f["category"], f["stat_key"])} · '
                        f'{when_text(f["at"], f.get("earliest_known"), f.get("approximate"))}'
                        for f in firsts[:3]]
    _field(e, 'Firsts', first_lines)

    rivals = sorted(p.get('rivals') or [], key=lambda r: r.get('gap') or 0)
    rival_lines = []
    if rivals:
        r = rivals[0]
        ahead = r.get('uuid_a') == p['uuid']
        other = escape_md(display_name(r.get('other_name'), r.get('other_uuid') or '?'))
        label = stat_label(r['category'], r['stat_key'])
        gap = format_value(r['category'], r['stat_key'], r['gap'])
        rival_lines.append(f'{other} · {label} · {gap} {"behind you" if ahead else "ahead"}')
        if r.get('overtake_days') is not None:
            who = f'{other} could pass you' if ahead else 'you could pass them'
            rival_lines.append(f'{who} in ~{r["overtake_days"]:.1f} days')
    _field(e, 'Rival', rival_lines)
    # Discord rejects an embed over 6000 chars in total: the description gives way
    room = min(DESCRIPTION_LIMIT, EMBED_LIMIT - len(e))
    e.description = _card_description(lines, link, room)
    return e


def compare_embed(c, keys, range_name, requested_from):
    title = f'Compare · gain over {range_name}' if range_name else 'Compare'
    description = None
    eff = c.get('effective_from')
    if requested_from is not None and eff is not None and eff > requested_from:
        description = f'since <t:{eff}:d>'
    e = _embed(title, description)
    players = c.get('players') or []
    values = c.get('values') or {}
    for stat in keys:
        category, key = stat.split('|', 1)
        per = values.get(stat) or {}
        nums = [per.get(pl['uuid'], 0) for pl in players]
        best = max(nums) if nums else 0
        lines = []
        for pl, v in zip(players, nums):
            line = f'{escape_md(display_name(pl.get("name"), pl["uuid"]))}: {format_value(category, key, v)}'
            lines.append(f'**{line}**' if v == best and any(nums) else line)
        if not range_name and players and not any(nums):
            lines.append('_nobody has this: check the spelling_')
        _field(e, stat_label(category, key), lines)
    return e
