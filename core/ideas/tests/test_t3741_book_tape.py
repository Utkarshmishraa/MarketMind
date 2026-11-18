"""T-3741: execution cost measured per alert, the book tape. A sent READY alert gets its contract's order book recorded at
fire time and +10 / +30 / +60 s (best bid and ask, spread, the depth-walk cost of the lots the alert shows), from quotes
the ideas service already holds, in the background, append-only. Fixed instants, SIMULATED contracts and quotes (a fake
held-quote read), a real ideas store (migrations included). Old code: no ideas.alerts.book_tape, no alert_book_tape table
and no liquidity.held_quote, so every test fails."""
from __future__ import annotations

import sqlite3
import threading
from datetime import date, datetime, timedelta

import pytest

from ideas.alerts import book_tape, lifecycle, service
from ideas.clock import IST
from ideas.ideas import desk_action, liquidity
from ideas.ideas.option_lane import check, fire, record
from ideas.ideas.store import IdeaStore
from shared.contracts.option_contract import Contract

SESSION = "2026-11-16"
CLOSE = datetime(2026, 11, 16, 10, 1, tzinfo=IST)
CFG = {"confirm_passes": 2, "confirm_seconds": 10.0, "confirm_lane": True, "error": None}
SBIN = Contract("SBIN26NOV800CE", 7777, "SBIN", date(2026, 11, 24), 800.0, "CE", 750, 0.05, "NFO")
IDEA = record.stable_id("option_lane", "idea", "t-sbin-ce-1001")
LIMIT_S = 5.0   # the quote age limit these tests pass (the gate's config value is read in production)


def at(hhmmss: str) -> datetime:
    h, m, s = (int(x) for x in hhmmss.split(":"))
    return datetime(2026, 11, 16, h, m, s, tzinfo=IST)


def lv(price, qty):
    return {"price": price, "quantity": qty, "orders": 3}


def rest_quote(now: datetime, age_s: float = 1.0, bid: float = 10.00) -> dict:
    """A SIMULATED market-data REST option quote with Kite's five-level depth (the shape liquidity holds)."""
    ask = round(bid + 0.10, 2)
    return {"tradingsymbol": SBIN.tradingsymbol, "source": "KITE_LIVE",
            "timestamp": (now - timedelta(seconds=age_s)).isoformat(),
            "leg": {"bidprice": bid, "askPrice": ask, "lastPrice": bid + 0.05},
            "depth": {"buy": [lv(bid, 300), lv(bid - 0.05, 300), lv(bid - 0.10, 750), lv(0, 0), lv(0, 0)],
                      "sell": [lv(ask, 300), lv(ask + 0.05, 300), lv(ask + 0.10, 750), lv(0, 0), lv(0, 0)]}}


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    monkeypatch.setattr(service, "lifecycle_config", lambda: CFG)
    monkeypatch.setattr(lifecycle, "load", lambda path=None: CFG)


def _ready(store) -> dict:
    """A lane alert confirmed over two Desk passes (READY sent at 10:02:12); returns its sent message."""
    trigger = fire.Trigger("t-sbin-ce-1001", "SBIN", "CE", "MY_EMA_9_20_30_BREAKOUT", fire.MY_STRATEGY, None, CLOSE,
                           805.0, 790.0, "No edge")
    verdict = check.Verdict(True, None, True, "Alert sent", {"ask": 10.0, "oi_lots": 2300, "half_spread_pct": 0.3})
    d = record.Decision(trigger, record.ALERTED, "Alert sent", CLOSE + timedelta(seconds=8), 0.1, contract=SBIN,
                        verdict=verdict, entry=10.0, stop=8.0, targets=(13.0,), window_end=at("11:00:00"))
    ev = record.record(store, d)["event_id"]
    for now, ltp in ((at("10:02:00"), 10.2), (at("10:02:12"), 10.3)):
        item = store.inbox.get(ev)
        item.update(liquidity={"verdict": "OK", "bid": ltp - 0.1, "ask": ltp + 0.1, "ltp": ltp, "spread_pct": 2.0,
                               "as_of": (now - timedelta(seconds=1)).isoformat(), "source": "KITE"},
                    risk_gate={"checks": [{"name": "premium_chase", "status": "PASS", "reason": "within 20 %"}]})
        seen: list = []
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr("ideas.clock.now", lambda tz=None, now=now: now)
            desk_action.stamp({"items": [item]}, {}, seen=seen)
            with store.connect() as conn:
                moved = service.lifecycle_in(conn, seen, now)
    assert moved == {"READY": 1}
    with store.connect() as conn:
        [msg] = service.sent_messages(conn, session=SESSION, idea_id=IDEA)
    return msg


def _run(store, now, read, *, lots=1, quiet=False):
    with store.connect() as conn:
        return book_tape.sample_in(conn, SESSION, now, read=read, lots=lambda: lots, age_limit=lambda: LIMIT_S,
                                   quiet=lambda _now: quiet)


def _rows(store, aid):
    with store.connect() as conn:
        return book_tape.rows_of(conn, aid)


def test_the_book_is_recorded_at_fire_time_and_after_10_30_and_60_seconds_with_the_cost_of_the_lots_shown(store):
    msg = _ready(store)
    sent = datetime.fromisoformat(msg["sent_at"])
    assert sent == at("10:02:12")
    asked = []

    def read(symbol):
        asked.append(symbol)
        return rest_quote(now)
    for step, (secs, pending) in enumerate(((0.4, 3), (10.5, 2), (30.2, 1), (60.9, 0))):
        now = sent + timedelta(seconds=secs)
        counts = _run(store, now, read)
        assert counts == {"pending": pending, "OK": 1}, step
        assert _run(store, now, read) == {"pending": pending}   # each moment once (UNIQUE alert_id, offset_s)
    rows = _rows(store, msg["alert_id"])
    assert [r["offset_s"] for r in rows] == [0, 10, 30, 60] and {r["status"] for r in rows} == {"OK"}
    assert asked == [SBIN.tradingsymbol] * 4
    first = rows[0]
    assert first["due_at"] == sent.isoformat() and first["lag_s"] == pytest.approx(0.4)
    assert (first["bid"], first["ask"], first["spread"]) == (10.00, 10.10, pytest.approx(0.10))
    assert first["spread_ticks"] == pytest.approx(2.0) and first["book_basis"] == "DEPTH_5"
    assert (first["lots"], first["lot_size"], first["quantity"]) == (1, 750.0, 750.0)
    # buying 1 lot (750): 300 @ 10.10, 300 @ 10.15, 150 @ 10.20 -> avg 10.14, 0.09 a unit over the middle 10.05
    buy, sell = first["buy"], first["sell"]
    assert buy["levels_used"] == 3 and not buy["depth_exhausted"] and buy["avg_price"] == pytest.approx(10.14)
    assert buy["cost_vs_mid_rs"] == pytest.approx(0.09 * 750) and buy["cost_vs_mid_ticks"] == pytest.approx(1.8)
    assert buy["cost_vs_touch_rs"] == pytest.approx(0.04 * 750)
    assert sell["avg_price"] == pytest.approx(9.96) and sell["cost_vs_mid_rs"] == pytest.approx(0.09 * 750)
    assert "buying 1 lot (750) costs Rs 67.50 over the middle" in first["words"]


def test_a_moment_the_sampler_was_not_running_for_is_missed_never_a_late_book_under_its_time(store):
    msg = _ready(store)
    sent = datetime.fromisoformat(msg["sent_at"])
    counts = _run(store, sent + timedelta(seconds=35), lambda s: rest_quote(sent + timedelta(seconds=35)))
    assert counts == {"pending": 1, "MISSED": 2, "OK": 1}
    rows = _rows(store, msg["alert_id"])
    assert [(r["offset_s"], r["status"]) for r in rows] == [(0, "MISSED"), (10, "MISSED"), (30, "OK")]
    assert rows[0]["bid"] is None and rows[0]["buy"] == {} and "35 s late" in rows[0]["words"]


def test_a_stale_held_quote_a_stream_top_of_book_and_no_quote_are_each_labelled(store):
    msg = _ready(store)
    sent = datetime.fromisoformat(msg["sent_at"])
    now = sent + timedelta(seconds=1)
    _run(store, now, lambda s: rest_quote(now, age_s=40.0))            # 40 s old > the 5 s limit
    stream = {"source": "KITE_WS_LIVE", "timestamp": (now + timedelta(seconds=9)).isoformat(),
              "leg": {"bidprice": 10.0, "askPrice": 10.1, "bidQty": 300, "askQty": 450}}
    _run(store, sent + timedelta(seconds=10), lambda s: stream)
    _run(store, sent + timedelta(seconds=30), lambda s: None)
    stale, top, none = _rows(store, msg["alert_id"])
    assert stale["status"] == "STALE" and stale["quote_age_s"] == pytest.approx(40.0) and "40 s old" in stale["words"]
    assert top["status"] == "OK" and top["book_basis"] == "TOP_ONLY" and top["quote_source"] == "KITE_WS_LIVE"
    assert top["buy"]["status"] == "DEPTH_EXHAUSTED" and top["buy"]["filled_qty"] == 450   # one known level of 450
    assert "the known levels do not hold it" in top["words"]
    assert none["status"] == "NO_QUOTE" and none["book_basis"] == "NONE" and none["bid"] is None


def test_after_the_close_a_moment_is_market_closed_and_no_quote_is_read(store):
    msg = _ready(store)
    sent = datetime.fromisoformat(msg["sent_at"])

    def read(symbol):
        raise AssertionError("no read after the close")
    assert _run(store, sent + timedelta(seconds=1), read, quiet=True) == {"pending": 3, "MARKET_CLOSED": 1}


def test_an_unreadable_order_size_records_the_book_without_a_walk(store):
    msg = _ready(store)
    sent = datetime.fromisoformat(msg["sent_at"])
    now = sent + timedelta(seconds=1)
    _run(store, now, lambda s: rest_quote(now), lots=None)
    [row] = _rows(store, msg["alert_id"])
    assert row["status"] == "OK" and row["bid"] == 10.0 and row["quantity"] is None
    assert row["buy"]["status"] == "NO_SIZE" and row["sell"]["status"] == "NO_SIZE"


def test_the_book_tape_is_append_only(store):
    msg = _ready(store)
    sent = datetime.fromisoformat(msg["sent_at"])
    _run(store, sent + timedelta(seconds=1), lambda s: rest_quote(sent))
    with store.connect() as conn:
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute("UPDATE alert_book_tape SET bid=1")
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute("DELETE FROM alert_book_tape")


def test_kick_returns_at_once_and_samples_in_the_background_until_no_moment_is_due(store, monkeypatch):
    msg = _ready(store)
    sent = datetime.fromisoformat(msg["sent_at"])
    clock = {"now": sent + timedelta(seconds=0.5)}
    release = threading.Event()
    reads = []

    def read(symbol):
        release.wait(5)   # the Desk pass must not wait for this
        reads.append(clock["now"])
        return rest_quote(clock["now"])

    def pause():   # the next wake: the next moment, 0.5 s after it is due
        nxt = [sent + timedelta(seconds=o + 0.5) for o in book_tape.OFFSETS_S if sent + timedelta(seconds=o) > clock["now"]]
        clock["now"] = nxt[0]
        return False
    monkeypatch.setattr("ideas.clock.now", lambda tz=None: clock["now"])
    monkeypatch.setattr(book_tape, "_pause", pause)
    monkeypatch.setattr(book_tape, "order_lots", lambda: 1)
    monkeypatch.setattr(book_tape, "max_quote_age", lambda: LIMIT_S)
    monkeypatch.setattr(book_tape, "market_quiet", lambda now: False)
    assert book_tape.kick(store, read=read) is True
    assert not reads                                  # returned before any book was read
    assert book_tape.kick(store, read=read) is False  # never two samplers at once
    release.set()
    worker = next(t for t in threading.enumerate() if t.name == "alert-book-tape")
    worker.join(10)
    assert not worker.is_alive()
    assert [r["offset_s"] for r in _rows(store, msg["alert_id"])] == [0, 10, 30, 60]
    assert len(reads) == 4


def test_held_quote_reads_memory_only_and_prefers_the_newer_live_quote(monkeypatch):
    monkeypatch.setattr(liquidity, "CACHE", {})
    name = "SBIN26NOV800CE"
    older = {"source": "KITE_LIVE", "timestamp": at("10:02:00").isoformat(), "leg": {}}
    newer = {"source": "KITE_WS_LIVE", "timestamp": at("10:02:09").isoformat(), "leg": {}}
    assert liquidity.held_quote(name) == (None, None)
    liquidity.CACHE[liquidity._quote_key(name)] = (liquidity.clk.monotonic(), (older, None))
    assert liquidity.held_quote(name)[0] is older
    liquidity.CACHE[liquidity._live_key(name)] = (liquidity.clk.monotonic(), newer)
    assert liquidity.held_quote(name.lower())[0] is newer
