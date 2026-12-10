"""Discord user -> Minecraft account links (/link, /unlink; /player with no name).

File shape: {"<discord id>": {"uuid": str, "name": str|None, "linked_at": unix int}}.
One account per Discord user and one Discord user per account. The file is read on
every call (tiny), written atomically, and a corrupt file raises instead of being
silently replaced by an empty one."""
import json
import os
import time

from playerFormatLibrary import escape_md


class LinkTaken(Exception):
    """Another Discord user already linked this account."""

    def __init__(self, discord_id):
        super().__init__(f'already linked by {discord_id}')
        self.discord_id = discord_id


class LinkStore:
    def __init__(self, path):
        self.path = path

    def _load(self):
        if not os.path.exists(self.path):
            return {}
        with open(self.path, encoding='utf-8') as f:
            return json.load(f)

    def _save(self, links):
        tmp = self.path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(links, f, indent=1)
        os.replace(tmp, self.path)

    def get(self, discord_id):
        return self._load().get(str(discord_id))

    def all(self):
        """Every link, {discord id: entry} (one read, for the members export)."""
        return self._load()

    @staticmethod
    def minecraft(links, discord_id):
        """members.json's `minecraft` value for a member: {'uuid', 'name'} or None."""
        entry = links.get(str(discord_id))
        return {'uuid': entry['uuid'], 'name': entry.get('name')} if entry else None

    def link(self, discord_id, uuid, name):
        discord_id = str(discord_id)
        links = self._load()
        for other, entry in links.items():
            if other != discord_id and entry.get('uuid') == uuid:
                raise LinkTaken(other)
        links[discord_id] = {'uuid': uuid, 'name': name, 'linked_at': int(time.time())}
        self._save(links)

    def unlink(self, discord_id):
        links = self._load()
        if links.pop(str(discord_id), None) is None:
            return False
        self._save(links)
        return True


# fetch_name's answer for "this one player errored, skip it" (e.g. an HTTP 500 for that uuid)
KEEP = object()


async def refresh_links(store, fetch_name, member_ids):
    """Hourly link check (members export): bring every link's name up to date and report
    problems. `fetch_name(uuid)` is async: the account's current name, None when the stats
    API doesn't know the uuid, raises when the API is unreachable (then nothing changes and
    the report says so). `member_ids`: Discord ids (str) holding a member / trial /
    inactive role, or None when the Discord member list was incomplete (then nobody is
    flagged as a non-member). Nothing is ever unlinked here (report only)."""
    links = store.all()
    report = {'linked': len(links), 'renamed': [], 'missing': [], 'skipped': [], 'api_ok': True,
              'not_member': [] if member_ids is None else
                            sorted((d for d in links if d not in member_ids), key=int),
              'checked_at': int(time.time())}
    names = {}
    try:
        for discord_id, entry in links.items():
            names[discord_id] = await fetch_name(entry['uuid'])
    except Exception:
        report['api_ok'] = False
        return report
    changed = {}
    for discord_id, entry in links.items():
        new = names[discord_id]
        if new is KEEP:
            report['skipped'].append(discord_id)
        elif new is None:
            report['missing'].append(discord_id)
        elif new != entry.get('name'):
            changed[discord_id] = (entry['uuid'], entry.get('name'), new)
    report['missing'].sort(key=int)
    report['skipped'].sort(key=int)
    if changed:
        # re-read: a /link or /unlink during the fetches wins over this pass
        current = store.all()
        for discord_id, (uuid, old, new) in changed.items():
            entry = current.get(discord_id)
            if entry and entry.get('uuid') == uuid:
                entry['name'] = new
                report['renamed'].append((discord_id, old, new))
        if report['renamed']:
            store._save(current)
    return report


def format_link_report(report, max_items=10):
    """/sync_status lines for the last link check (None = not run yet). <@id> never pings:
    the bot sends with AllowedMentions.none()."""
    if not report:
        return ['🔗 links: not checked since the bot started']
    linked_members = report['linked'] - len(report.get('not_member') or [])
    if report.get('members') is None:  # member list incomplete: no member count
        head = f"🔗 links: {report['linked']} linked"
    else:
        head = f"🔗 links: {linked_members} of {report['members']} members linked"
    lines = [f"{head}, checked <t:{report['checked_at']}:R>"]
    if not report.get('api_ok', True):
        lines.append('  ⚠️ stats API unavailable: names and accounts not checked')
    problems = [f'  ✏️ <@{d}>: {escape_md(old or "?")} → {escape_md(new)}'
                for d, old, new in report.get('renamed') or []]
    problems += [f'  ⚠️ <@{d}>: Minecraft account not found in the stats (unknown or hidden)' for d in report.get('missing') or []]
    problems += [f"  ⚠️ <@{d}>: couldn't check (stats API error for this account)" for d in report.get('skipped') or []]
    problems += [f'  ⚠️ <@{d}>: no member role (left or lost the role)' for d in report.get('not_member') or []]
    lines += problems[:max_items]
    if len(problems) > max_items:
        lines.append(f'  … and {len(problems) - max_items} more')
    return lines
