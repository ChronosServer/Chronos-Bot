"""Discord user -> Minecraft account links (/link, /unlink; /player with no name).

File shape: {"<discord id>": {"uuid": str, "name": str|None, "linked_at": unix int}}.
One account per Discord user and one Discord user per account. The file is read on
every call (tiny), written atomically, and a corrupt file raises instead of being
silently replaced by an empty one."""
import json
import os
import time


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
