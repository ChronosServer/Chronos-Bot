"""playerLinkLibrary: Discord user -> Minecraft account links (/link, /player with no name)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Chronos-Library"))

from playerLinkLibrary import LinkStore, LinkTaken  # noqa: E402

U1 = "11111111-1111-4111-8111-111111111111"
U2 = "22222222-2222-4222-8222-222222222222"


def test_link_and_get(tmp_path):
    store = LinkStore(str(tmp_path / "links.json"))
    assert store.get(5) is None
    store.link(5, U1, "Chezloc")
    entry = store.get("5")
    assert entry["uuid"] == U1
    assert entry["name"] == "Chezloc"
    assert isinstance(entry["linked_at"], int)


def test_relink_self_replaces(tmp_path):
    store = LinkStore(str(tmp_path / "links.json"))
    store.link(5, U1, "A")
    store.link(5, U2, "B")
    assert store.get(5)["uuid"] == U2
    store.link(6, U1, "A")  # U1 is free again
    assert store.get(6)["uuid"] == U1


def test_link_taken_by_other(tmp_path):
    store = LinkStore(str(tmp_path / "links.json"))
    store.link(1, U1, "A")
    with pytest.raises(LinkTaken) as exc:
        store.link(2, U1, "A")
    assert exc.value.discord_id == "1"
    assert store.get(2) is None


def test_unlink_returns_false_when_absent(tmp_path):
    store = LinkStore(str(tmp_path / "links.json"))
    assert store.unlink(9) is False
    store.link(9, U1, "A")
    assert store.unlink(9) is True
    assert store.get(9) is None


def test_persists_across_instances(tmp_path):
    path = str(tmp_path / "links.json")
    LinkStore(path).link(7, U1, None)
    assert LinkStore(path).get(7) == {**LinkStore(path).get(7), "uuid": U1, "name": None}
    assert json.loads(Path(path).read_text())["7"]["uuid"] == U1
    assert not Path(path + ".tmp").exists()


def test_corrupt_file_raises(tmp_path):
    path = tmp_path / "links.json"
    path.write_text("{not json")
    with pytest.raises(json.JSONDecodeError):
        LinkStore(str(path)).get(1)
    assert path.read_text() == "{not json"


def test_all_for_the_members_export(tmp_path):
    """members.json gets each linked member's account: {'uuid', 'name'}; unlinked = None."""
    store = LinkStore(str(tmp_path / "links.json"))
    assert store.all() == {}
    store.link(5, U1, "Chezloc")
    links = store.all()
    assert LinkStore.minecraft(links, 5) == {"uuid": U1, "name": "Chezloc"}
    assert LinkStore.minecraft(links, 6) is None
