"""playerFormatLibrary: labels, units, badges and the /player embeds."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Chronos-Library"))

from playerFormatLibrary import (  # noqa: E402
    badge_name, compare_embed, display_name, format_value, parse_stat_arg,
    player_card, stat_label, when_text,
)

UUID = "0123abcd-1111-4111-8111-111111111111"
BADGES = {"firsts": [1, 10, 50], "top1": [1, 10, 50],
          "big_numbers": [1000000, 10000000],
          "category_tiers": [100000, 1000000, 10000000]}


def test_display_name():
    assert display_name("Chezloc", UUID) == "Chezloc"
    assert display_name(None, UUID) == "0123abcd"


def test_stat_label():
    assert stat_label("minecraft:mined", "minecraft:stone") == "Mined · Stone"
    assert stat_label("minecraft:picked_up", "minecraft:oak_log") == "Picked up · Oak log"
    assert stat_label("scoreboard", "digs") == "Scoreboard · digs"
    assert stat_label("minecraft:custom", "minecraft:play_time") == "Play time"


def test_format_value_units():
    assert format_value("minecraft:custom", "minecraft:walk_one_cm", 123456789) == "1,234.6 km"
    assert format_value("minecraft:custom", "minecraft:walk_one_cm", 12346) == "123.5 m"
    assert format_value("minecraft:custom", "minecraft:play_time", 720000) == "10.0 h"
    assert format_value("minecraft:custom", "minecraft:damage_dealt", 125) == "12.5"
    assert format_value("minecraft:mined", "minecraft:stone", 1234567) == "1,234,567"
    assert format_value("scoreboard", "digs", -5) == "-5"


def test_parse_stat_arg():
    assert parse_stat_arg("minecraft:mined|minecraft:stone") == "minecraft:mined|minecraft:stone"
    assert parse_stat_arg("mined|stone") == "minecraft:mined|minecraft:stone"
    assert parse_stat_arg("mined stone") == "minecraft:mined|minecraft:stone"
    assert parse_stat_arg("scoreboard digs") == "scoreboard|digs"
    assert parse_stat_arg("scoreboard|digs") == "scoreboard|digs"
    for bad in ("", "stone", "|", "mined|"):
        with pytest.raises(ValueError):
            parse_stat_arg(bad)


def test_badge_name():
    assert badge_name("firsts:10", BADGES) == "Pioneer"
    assert badge_name("firsts:1", BADGES) == "Trailblazer"
    assert badge_name("firsts:20", BADGES) == "Firsts"  # retired tier
    assert badge_name("top1:50", BADGES) == "Legend"
    assert badge_name("milestone:10000000", BADGES) == "Ten-Millionaire"
    assert badge_name("cat:minecraft:mined:2", BADGES) == "Miner II"
    assert badge_name("cat:minecraft:used:3", BADGES) == "Builder III"
    assert badge_name("veteran", BADGES) == "Veteran"
    assert badge_name("night_owl", BADGES) == "Night Owl"


def test_when_text():
    assert when_text(1795600000, 1, 0) == "before tracking"
    assert when_text(1795600000, 0, 1) == "by <t:1795600000:d>"
    assert when_text(1795600000, 0, 0) == "<t:1795600000:R>"


def _player(**over):
    p = {"uuid": UUID, "name": "Chezloc", "aka": [], "is_bot": False, "is_fake": False,
         "is_bot_on_smp": False, "servers": ["smp", "cmp"], "stats": [], "scoreboards": [],
         "badges": [], "milestones": [], "firsts": [], "rivals": []}
    p.update(over)
    return p


def _fields(embed):
    return {f["name"]: f["value"] for f in embed.to_dict()["fields"]}


def test_card_full():
    p = _player(
        aka=["Chez_old"],
        stats=[{"category": "minecraft:mined", "key": "minecraft:stone", "value": 5000, "rank": 4, "of": 800},
               {"category": "minecraft:crafted", "key": "minecraft:crafter", "value": 3, "rank": 1, "of": 50}],
        scoreboards=[{"objective": "digs", "value": 70, "rank": 30, "of": 40}],
        badges=[{"badge_key": "firsts:1", "server_key": "smp", "awarded_at": 1}],
        milestones=[{"at": 1795600000, "server_key": "smp", "category": "minecraft:mined",
                     "stat_key": "minecraft:stone", "threshold": 1000, "earliest_known": 0, "approximate": 0}],
        firsts=[{"at": 1795500000, "server_key": "smp", "category": "minecraft:crafted",
                 "stat_key": "minecraft:crafter", "earliest_known": 0, "approximate": 0}],
        rivals=[{"server_key": "smp", "category": "minecraft:mined", "stat_key": "minecraft:stone",
                 "uuid_a": "x", "uuid_b": UUID, "other_uuid": "x", "other_name": "PapiChase",
                 "gap": 339, "overtake_days": 5.2}],
    )
    e = player_card(p, BADGES, "https://h/head.png", "https://site/p")
    d = e.to_dict()
    assert d["title"] == "Chezloc"
    assert "also known as Chez\\_old" in d["description"]  # markdown-escaped
    assert "SMP · CMP" in d["description"]
    assert "(https://site/p)" in d["description"]
    assert d["thumbnail"]["url"] == "https://h/head.png"
    assert d["footer"]["text"] == "Chronos™"
    f = _fields(e)
    ranks = f["Best ranks"].splitlines()
    # best = lowest rank/of (API doc): #4 of 800 (0.5%) beats #1 of 50 (2%)
    assert ranks[0] == "#4/800 · Mined · Stone · 5,000"
    assert ranks[1].startswith("#1/50 · Crafted · Crafter")
    assert f["Badges"] == "Trailblazer (SMP)"
    assert "1,000 Mined · Stone · <t:1795600000:R>" in f["Milestones"]
    assert "Crafted · Crafter" in f["Firsts"]
    assert "PapiChase" in f["Rival"] and "339" in f["Rival"] and "5.2" in f["Rival"]


def test_card_null_name():
    e = player_card(_player(name=None, is_bot=True), BADGES, None, None)
    assert e.to_dict()["title"].startswith("0123abcd")
    assert "bot" in e.to_dict()["title"]


def test_card_empty_player():
    e = player_card(_player(servers=[]), BADGES, None, None)
    d = e.to_dict()
    assert "thumbnail" not in d
    assert all(v == "—" for v in _fields(e).values())


def test_card_truncates_long_fields():
    p = _player(aka=[f"old_name_{i}" for i in range(300)],
                badges=[{"badge_key": f"cat:minecraft:mined:{1 + i % 3}", "server_key": f"server{i}",
                         "awarded_at": i} for i in range(200)])
    d = player_card(p, BADGES, None, None).to_dict()
    assert len(d["description"]) <= 4096
    for field in d["fields"]:
        assert len(field["value"]) <= 1024
    assert _fields(player_card(p, BADGES, None, None))["Badges"].endswith("…")


def test_compare_bolds_leader_and_ties():
    c = {"players": [{"uuid": "a", "name": "A"}, {"uuid": "b", "name": None}, {"uuid": "c", "name": "C"}],
         "effective_from": 200, "to": 300,
         "values": {"minecraft:custom|minecraft:jump": {"a": 5, "b": 9, "c": 1},
                    "scoreboard|digs": {"a": 4, "b": 4, "c": 1},
                    "minecraft:mined|minecraft:stone": {"a": 0, "b": 0, "c": 0}}}
    keys = ["minecraft:custom|minecraft:jump", "scoreboard|digs", "minecraft:mined|minecraft:stone"]
    e = compare_embed(c, keys, None, None)
    f = _fields(e)
    assert list(f) == ["Jump", "Scoreboard · digs", "Mined · Stone"]
    assert f["Jump"].splitlines() == ["A: 5", "**b: 9**", "C: 1"]
    assert f["Scoreboard · digs"].splitlines() == ["**A: 4**", "**b: 4**", "C: 1"]
    assert "**" not in f["Mined · Stone"]
    assert e.to_dict()["title"] == "Compare"


def test_compare_range_title_and_since():
    c = {"players": [{"uuid": "a", "name": "A"}, {"uuid": "b", "name": "B"}],
         "effective_from": 500, "to": 900, "values": {}}
    d = compare_embed(c, ["minecraft:custom|minecraft:jump"], "1w", 100).to_dict()
    assert d["title"] == "Compare · gain over 1w"
    assert "since <t:500:d>" in d["description"]
    assert d["fields"][0]["value"].splitlines() == ["A: 0", "B: 0"]


def test_compare_clips_long_stat_names():
    key = "minecraft:mined|minecraft:" + "x" * 600
    c = {"players": [{"uuid": "a", "name": "A"}, {"uuid": "b", "name": "B"}], "values": {}}
    d = compare_embed(c, [key], None, None).to_dict()
    assert len(d["fields"][0]["name"]) <= 256


def test_compare_all_zero_totals_hint_spelling():
    c = {"players": [{"uuid": "a", "name": "A"}, {"uuid": "b", "name": "B"}], "values": {}}
    f = compare_embed(c, ["minecraft:mined|minecraft:stoen"], None, None).to_dict()["fields"][0]
    assert "nobody has this" in f["value"]
    # a gain of 0 over a range is normal, no hint there
    f = compare_embed(c, ["minecraft:mined|minecraft:stoen"], "1w", 0).to_dict()["fields"][0]
    assert "nobody has this" not in f["value"]


def test_card_total_under_6000():
    p = _player(aka=[f"n{i:04d}" for i in range(2000)],
                stats=[{"category": "minecraft:mined", "key": "minecraft:" + "s" * 300, "value": 1,
                        "rank": 1, "of": 2}] * 5,
                badges=[{"badge_key": "veteran", "server_key": f"s{i}", "awarded_at": 1} for i in range(300)],
                milestones=[{"at": 1, "server_key": "smp", "category": "minecraft:mined",
                             "stat_key": "minecraft:" + "m" * 300, "threshold": 1,
                             "earliest_known": 0, "approximate": 0}] * 5,
                firsts=[{"at": 1, "server_key": "smp", "category": "minecraft:mined",
                         "stat_key": "minecraft:" + "f" * 400, "earliest_known": 0, "approximate": 0}] * 3,
                rivals=[{"category": "minecraft:mined", "stat_key": "minecraft:" + "r" * 900, "uuid_a": "x",
                         "other_name": "R", "gap": 1, "overtake_days": None}])
    e = player_card(p, BADGES, None, "https://site/p")
    assert len(e) <= 6000
    assert e.to_dict()["description"].endswith("(https://site/p)")


def test_names_are_markdown_escaped():
    from playerFormatLibrary import escape_md
    assert escape_md("Under_score_") == r"Under\_score\_"
    assert escape_md("a*b~c`d|e>f\\") == r"a\*b\~c\`d\|e\>f" + "\\\\"
    c = {"players": [{"uuid": "a", "name": "Under_score_"}, {"uuid": "b", "name": "B"}],
         "values": {"minecraft:custom|minecraft:jump": {"a": 5, "b": 1}}}
    lines = compare_embed(c, ["minecraft:custom|minecraft:jump"], None, None).to_dict()["fields"][0]["value"]
    assert lines.splitlines()[0] == r"**Under\_score\_: 5**"
    p = _player(name="Top_dog_", aka=["old_name_"],
                rivals=[{"category": "minecraft:mined", "stat_key": "minecraft:stone", "uuid_a": "x",
                         "uuid_b": UUID, "other_name": "Riv_al_", "gap": 3, "overtake_days": None}])
    d = player_card(p, BADGES, None, None).to_dict()
    assert d["title"] == "Top_dog_"  # titles are shown as typed
    assert r"also known as old\_name\_" in d["description"]
    assert _fields(player_card(p, BADGES, None, None))["Rival"].startswith(r"Riv\_al\_")


def test_distance_labels():
    assert stat_label("minecraft:custom", "minecraft:walk_one_cm") == "Distance walked"
    assert stat_label("minecraft:custom", "minecraft:aviate_one_cm") == "Distance by elytra"
    assert stat_label("minecraft:custom", "minecraft:strider_one_cm") == "Distance by strider"
    assert stat_label("minecraft:custom", "minecraft:jump") == "Jump"


def test_badges_highest_tier_grouped_by_server():
    from playerFormatLibrary import badge_summary
    b = lambda key, server: {"badge_key": key, "server_key": server, "awarded_at": 1}
    badges = [b("cat:minecraft:crafted:1", "cmp"), b("cat:minecraft:crafted:1", "smp"),
              b("cat:minecraft:crafted:2", "smp"), b("cat:minecraft:crafted:3", "smp"),
              b("top1:1", "smp"), b("top1:10", "smp"), b("top1:1", "cmp"), b("top1:1", "building"),
              b("firsts:1", "smp"), b("firsts:10", "smp"), b("veteran", "smp"),
              b("milestone:1000000", "cmp"), b("milestone:1000000", "smp"), b("milestone:10000000", "smp")]
    order = ["smp", "cmp", "building"]
    assert badge_summary(badges, BADGES, order) == [
        "Crafter III (SMP)", "Crafter I (CMP)", "Dominator (SMP)", "Champion (CMP, BUILDING)",
        "Pioneer (SMP)", "Veteran (SMP)", "Ten-Millionaire (SMP)", "Millionaire (CMP)"]


def test_overtake_text():
    """'could pass in ~0.0 days' read oddly (owner): under ~1 hour it's 'any moment now'."""
    from playerFormatLibrary import overtake_text
    assert overtake_text(0.0) == "any moment now"
    assert overtake_text(0.04) == "any moment now"
    assert overtake_text(0.1) == "in ~0.1 days"
    assert overtake_text(4.2) == "in ~4.2 days"
