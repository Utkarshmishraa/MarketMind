"""T-4238: the ChannelSource interface and its recorded source (replay of a file, tests). The live source is the owner's Chrome
extension through the ingest route (test_channel_watch_ingest.py); no Telegram login, bot or key exists in MarketMind."""
import json

from tests import channel_synth as s

from aiad.channel_watch import source
from aiad.channel_watch.contracts import Post


def test_the_recorded_source_replays_in_time_order_and_stops_when_asked():
    posts = list(reversed(s.day_posts()))
    got: list[str] = []
    source.RecordedSource(posts).run(lambda p: got.append(p.post_id), lambda: False)
    assert got == [p.post_id for p in s.day_posts()]
    few: list[str] = []
    source.RecordedSource(posts).run(lambda p: few.append(p.post_id) or None, lambda: len(few) >= 2)
    assert len(few) == 2


def test_a_recorded_file_loads_as_a_list_or_as_json_lines(tmp_path):
    rows = [p.to_dict() for p in s.day_posts()]
    (tmp_path / "a.json").write_text(json.dumps(rows), encoding="utf-8")
    (tmp_path / "b.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    assert [p.post_id for p in source.load_recorded(tmp_path / "a.json")] == [p.post_id for p in source.load_recorded(tmp_path / "b.jsonl")]
    posts = source.RecordedSource(tmp_path / "a.json").posts
    assert posts[1].reply_to is None and posts[2].reply_to == "101" and posts[1].has_image


def test_a_post_round_trips_and_a_naive_time_is_ist():
    p = Post.from_dict({"post_id": 7, "at": "2026-11-19T09:36:00", "text": "x", "reply_to": ""})
    assert p.at.utcoffset().total_seconds() == 19800 and p.post_id == "7" and p.reply_to is None
    assert Post.from_dict(p.to_dict()) == p
