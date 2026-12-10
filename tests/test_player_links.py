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


def run(coro):
    import asyncio
    return asyncio.run(coro)


U3 = "33333333-3333-4333-8333-333333333333"


def _three_links(tmp_path):
    store = LinkStore(str(tmp_path / "links.json"))
    store.link(1, U1, "OldName")
    store.link(2, U2, "Gone")
    store.link(3, U3, "Same")
    return store


def test_refresh_links_renames_and_reports(tmp_path):
    from playerLinkLibrary import refresh_links
    store = _three_links(tmp_path)
    names = {U1: "NewName", U2: None, U3: "Same"}  # None = the API doesn't know the uuid

    async def fetch(uuid):
        return names[uuid]

    rep = run(refresh_links(store, fetch, member_ids={"1", "2"}))
    assert store.get(1)["name"] == "NewName"
    assert store.get(3)["name"] == "Same"
    assert store.get(2)["name"] == "Gone"  # unknown uuid: name kept, link kept
    assert rep["linked"] == 3 and rep["api_ok"] is True
    assert rep["renamed"] == [("1", "OldName", "NewName")]
    assert rep["missing"] == ["2"]
    assert rep["not_member"] == ["3"]
    assert isinstance(rep["checked_at"], int)


def test_refresh_links_api_down_keeps_names(tmp_path):
    from playerLinkLibrary import refresh_links
    store = _three_links(tmp_path)

    async def down(uuid):
        raise ConnectionError("api down")

    rep = run(refresh_links(store, down, member_ids={"1", "2", "3"}))
    assert rep["api_ok"] is False
    assert rep["renamed"] == [] and rep["missing"] == []
    assert store.get(1)["name"] == "OldName"


def test_refresh_does_not_overwrite_a_relink(tmp_path):
    """A /link that lands while the names are fetched must win."""
    from playerLinkLibrary import refresh_links
    store = _three_links(tmp_path)

    async def fetch(uuid):
        if uuid == U1:
            store.link(1, "44444444-4444-4444-8444-444444444444", "Other")  # user re-links meanwhile
            return "NewName"
        return {U2: "Gone", U3: "Same"}[uuid]

    run(refresh_links(store, fetch, member_ids={"1", "2", "3"}))
    assert store.get(1)["uuid"] == "44444444-4444-4444-8444-444444444444"
    assert store.get(1)["name"] == "Other"


def test_format_link_report():
    from playerLinkLibrary import format_link_report
    rep = {"linked": 3, "members": 88, "renamed": [("1", "a", "b")], "missing": ["2"],
           "not_member": ["3"], "checked_at": 1796905877, "api_ok": True}
    lines = format_link_report(rep)
    # 3 links, one held by a non-member: that one isn't a linked member
    assert lines[0] == "🔗 links: 2 of 88 members linked, checked <t:1796905877:R>"
    assert "  ⚠️ <@2>: Minecraft account not found in the stats (unknown or hidden)" in lines
    assert "  ⚠️ <@3>: no member role (left or lost the role)" in lines
    down = format_link_report({**rep, "api_ok": False, "missing": [], "renamed": []})
    assert any("stats API unavailable" in l for l in down)
    assert format_link_report(None) == ["🔗 links: not checked since the bot started"]


def test_format_link_report_caps_problem_lines():
    """/sync_status is one plain message (2000 chars): long problem lists are cut."""
    from playerLinkLibrary import format_link_report
    rep = {"linked": 40, "members": 88, "renamed": [], "missing": [str(i) for i in range(30)],
           "not_member": [], "checked_at": 1, "api_ok": True}
    lines = format_link_report(rep)
    assert len(lines) == 1 + 10 + 1
    assert lines[-1] == "  … and 20 more"


def test_refresh_one_failing_link_does_not_block_the_rest(tmp_path):
    """fetch_name returning KEEP (that one player errored, e.g. a 500): skipped, not missing,
    and the other links are still renamed."""
    from playerLinkLibrary import KEEP, refresh_links
    store = _three_links(tmp_path)

    async def fetch(uuid):
        return {U1: "NewName", U2: KEEP, U3: "Same"}[uuid]

    rep = run(refresh_links(store, fetch, member_ids={"1", "2", "3"}))
    assert rep["api_ok"] is True and rep["missing"] == []
    assert rep["skipped"] == ["2"]
    assert store.get(1)["name"] == "NewName"


def test_refresh_without_member_list_reports_no_role_problems(tmp_path):
    """member_ids None (the Discord member list was incomplete): nobody is flagged."""
    from playerLinkLibrary import format_link_report, refresh_links
    store = _three_links(tmp_path)

    async def fetch(uuid):
        return {U1: "OldName", U2: "Gone", U3: "Same"}[uuid]

    rep = run(refresh_links(store, fetch, member_ids=None))
    assert rep["not_member"] == []
    assert format_link_report(rep)[0].startswith("🔗 links: 3 linked, checked")


def test_split_message_keeps_every_chunk_under_the_limit():
    from playerFormatLibrary import split_message
    lines = ["x" * 300] * 20 + ["y" * 5000]
    chunks = split_message(lines, limit=2000)
    assert all(len(c) <= 2000 for c in chunks)
    assert chunks[0].startswith("x" * 300)
    assert "".join(chunks).count("x") == 300 * 20
