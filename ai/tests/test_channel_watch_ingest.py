"""T-4238: how posts arrive. The extension's message is processed only while the switch is on AND the session owner's window holds now
AND the message is new; anything else is kept raw as a flagged late read and never processed. The window question is the
extension's heartbeat; the after-day step runs once the day's bars are final."""
from datetime import date

import pytest
from tests import channel_synth as s
from tests.channel_synth import clock  # noqa: F401 (fixture)

from aiad.channel_watch import ingest, store, window


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("AIAD_CHANNEL_WATCH", "1")


def runtime(clock, tmp_path, now, **kw):
    return ingest.Runtime(readers=s.FakeReaders(clock), clock=clock, now=lambda: now[0], db=tmp_path / "w.sqlite3", **kw)


def raw(post, **over):
    return {"post_id": post.post_id, "at": post.at.isoformat(), "text": post.text, "reply_to": post.reply_to, **over}


def kinds(tmp_path):
    conn = store.connect(tmp_path / "w.sqlite3")
    return dict(conn.execute("SELECT post_id, kind FROM posts"))


def test_the_switch_is_off_by_default_and_nothing_is_kept(clock, tmp_path, monkeypatch):
    monkeypatch.delenv("AIAD_CHANNEL_WATCH", raising=False)
    rt = runtime(clock, tmp_path, [s.at(9, 40)])
    got = rt.ingest(raw(s.day_posts()[1]))
    assert got["accepted"] is False and got["state"] == "OFF" and kinds(tmp_path) == {}
    assert rt.window()["state"] == "OFF" and ingest.start_if_enabled() is None


def test_inside_the_window_a_new_post_goes_through_the_whole_chain(on, clock, tmp_path):
    now = [s.at(9, 37)]
    rt = runtime(clock, tmp_path, now)
    got = rt.ingest(raw(s.day_posts()[1], image_url="https://example.invalid/x.jpg"))
    assert got["accepted"] is True and got["kind"] == "idea" and got["evidence"] is True and got["trade_id"] == "C20261119-101"
    again = rt.ingest(raw(s.day_posts()[1]))
    assert again["accepted"] is False and again["kind"] == "duplicate"                     # de-duplicated by message id
    conn = store.connect(tmp_path / "w.sqlite3")
    assert conn.execute("SELECT has_image FROM posts WHERE post_id = '101'").fetchone()[0] == 1
    assert store.trades_of(conn, "2026-11-19")[0]["evidence"]["contract"]["tradingsymbol"] == "NIFTY26NOV23200CE"


def test_the_outside_the_window_line_is_in_plain_words():
    """T-4308 item 2 (live 20 Nov): 'Outside the watch window' was unexplained jargon on the Ideas card."""
    said = ingest.STATES["OUTSIDE_WINDOW"]
    assert said == "The channel watch is off outside market hours: nothing is read."
    assert "window" not in said


def test_outside_the_window_the_post_is_kept_raw_as_a_late_read_and_never_processed(on, clock, tmp_path):
    now = [s.at(9, 10)]
    rt = runtime(clock, tmp_path, now)
    early = rt.ingest(raw(s.day_posts()[1]))
    assert early["late"] is True and early["accepted"] is False and "outside the watch window" in early["reason"]
    now[0] = s.at(15, 26)
    assert rt.ingest(raw(s.day_posts()[4]))["late"] is True
    now[0] = s.at(10, 0, day=date(2026, 11, 10))                                          # a holiday at a window time
    assert rt.ingest(raw(s.day_posts()[8]))["late"] is True
    assert kinds(tmp_path) == {"101": "late read", "104": "late read", "108": "late read"}
    conn = store.connect(tmp_path / "w.sqlite3")
    assert conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0] == 0 and conn.execute("SELECT COUNT(*) FROM evidence").fetchone()[0] == 0
    assert conn.execute("SELECT text, flags FROM posts WHERE post_id = '101'").fetchone()[0] == s.IDEA_INDEX


def test_an_old_message_is_history_and_a_future_one_is_refused_even_inside_the_window(on, clock, tmp_path, monkeypatch):
    now = [s.at(10, 30)]
    rt = runtime(clock, tmp_path, now)
    old = rt.ingest(raw(s.day_posts()[1]))                                                # 09:36 seen at 10:30: 54 minutes old
    assert old["late"] is True and "54 minutes old" in old["reason"]
    future = rt.ingest(raw(s.day_posts()[8]))                                             # 12:00 seen at 10:30
    assert future["late"] is True and "future" in future["reason"]
    monkeypatch.setenv("AIAD_CHANNEL_MAX_POST_AGE_MINUTES", "60")
    assert rt.ingest(raw(s.day_posts()[1], post_id="201"))["accepted"] is True


def test_without_the_calendar_it_fails_closed(on, tmp_path, monkeypatch):
    def refuse():
        raise window.CalendarUnavailable("no shared")
    monkeypatch.setattr(ingest, "Clock", refuse)
    rt = ingest.Runtime(readers=s.FakeReaders(None), now=lambda: s.at(10, 0), db=tmp_path / "w.sqlite3")
    assert rt.window()["state"] == "NO_CALENDAR" and rt.window()["in_window"] is False
    got = rt.ingest(raw(s.day_posts()[1], at=s.at(10, 0).isoformat()))
    assert got["late"] is True and "calendar is not available" in got["reason"]


def test_the_window_answer_has_the_owners_edges_and_the_extensions_heartbeat_sets_waiting_or_reading(on, clock, tmp_path):
    now = [s.at(9, 10)]
    rt = runtime(clock, tmp_path, now)
    before = rt.window()
    assert before["in_window"] is False and before["state"] == "OUTSIDE_WINDOW" and before["start"] == "2026-11-19T09:20:00+05:30"
    assert before["end"] == "2026-11-19T15:25:00+05:30" and before["trading_day"] is True
    now[0] = s.at(9, 20)
    assert rt.window()["in_window"] is True
    assert rt.status()["state"] == "WAITING" and "web.telegram.org" in rt.status()["line"]    # in the window, no extension seen
    rt.window(heartbeat=True)
    assert rt.status()["state"] == "WATCHING"
    now[0] = s.at(9, 25)
    assert rt.status()["state"] == "WAITING"                                                 # two missed asks: the extension is gone
    now[0] = s.at(15, 25)
    assert rt.status()["state"] == "OUTSIDE_WINDOW"
    holiday = ingest.Runtime(readers=s.FakeReaders(clock), clock=clock, now=lambda: s.at(10, 0, day=date(2026, 11, 10)), db=tmp_path / "h.sqlite3")
    assert holiday.window()["trading_day"] is False and holiday.window()["in_window"] is False


def test_after_the_close_the_day_is_judged_and_reported_once(on, clock, tmp_path):
    now = [s.at(9, 37)]
    readers = s.FakeReaders(clock)
    rt = ingest.Runtime(readers=readers, clock=clock, now=lambda: now[0], db=tmp_path / "w.sqlite3")
    for post in s.day_posts():
        now[0] = post.at
        rt.ingest(raw(post))
    now[0] = s.at(15, 42)
    rt.tick()
    assert store.report_of(store.connect(tmp_path / "w.sqlite3")) is None                   # closed but not settled: wait
    now[0] = s.at(16, 30)
    rt.tick()
    report = store.report_of(store.connect(tmp_path / "w.sqlite3"), "2026-11-19")
    assert report["measured_on"] == 3 and report["our_bars"]["judged"] == 2
    calls = len(readers.calls)
    rt.tick()
    assert len(readers.calls) == calls                                                       # not again the same day


def test_the_after_day_loop_starts_only_when_switched_on(clock, tmp_path, monkeypatch):
    monkeypatch.delenv("AIAD_CHANNEL_WATCH", raising=False)
    assert ingest.AfterDayLoop(runtime(clock, tmp_path, [s.at(10, 0)])).start() is False


def test_an_edited_message_updates_the_post_the_trade_and_the_evidence_and_keeps_the_old_text(on, clock, tmp_path):
    now = [s.at(9, 37)]
    rt = runtime(clock, tmp_path, now)
    rt.ingest(raw(s.day_posts()[1]))
    now[0] = s.at(11, 0)                                                                       # much later: an edit is not history
    fixed = s.IDEA_INDEX.replace("@ 184", "@ 190")
    got = rt.ingest(raw(s.day_posts()[1], text=fixed, edited=True))
    assert got["accepted"] is True and got["kind"] == "edited" and got["evidence"] is True and got["late"] is False
    conn = store.connect(tmp_path / "w.sqlite3")
    t = store.trades_of(conn, "2026-11-19")[0]
    assert t["entry"] == 190.0 and "edited by the channel" in t["flags"]
    assert conn.execute("SELECT text FROM posts WHERE post_id = '101'").fetchone()[0] == fixed
    assert conn.execute("SELECT old_text FROM post_edits WHERE post_id = '101'").fetchone()[0] == s.IDEA_INDEX
    assert rt.ingest(raw(s.day_posts()[1], text=fixed, edited=True))["kind"] == "unchanged"
    assert rt.ingest(raw(s.day_posts()[4], edited=True))["kind"] == "edit_ignored"             # never kept: not turned into a new idea


def test_an_edit_outside_the_window_is_a_late_read_and_changes_nothing(on, clock, tmp_path):
    now = [s.at(9, 37)]
    rt = runtime(clock, tmp_path, now)
    rt.ingest(raw(s.day_posts()[1]))
    now[0] = s.at(15, 30)
    got = rt.ingest(raw(s.day_posts()[1], text="BUY NIFTY 23200 CE 25 NOV @ 1", edited=True))
    assert got["late"] is True
    assert store.trades_of(store.connect(tmp_path / "w.sqlite3"), "2026-11-19")[0]["entry"] == 184.0
