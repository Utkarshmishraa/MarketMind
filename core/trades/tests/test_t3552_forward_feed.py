"""T-3552: the strategies read asks the ideas forward event feed ONCE for every open strategy, over one horizon (the
longest open strategy's life and the next listed expiry); an unreachable feed is every source UNKNOWN. Fixed clock,
a feed double; no network (the failing read goes to a closed local port). Fails on the code before T-3552 (no feed
read, no common horizon)."""
from __future__ import annotations

from datetime import date, datetime

from shared.contracts import forward_events as fe
from trades import strategies

NOW = datetime(2026, 11, 16, 10, 0, tzinfo=strategies.shared.session.IST)
SHORT = [{"instrument_type": "OPTION", "option_right": "CE", "strike": 800.0, "expiry": "2026-11-24",
          "underlying": "SBIN", "transaction_side": "SELL", "tradingsymbol": "SBIN26NOV800CE"}]
LONG = [{"instrument_type": "OPTION", "option_right": "PE", "strike": 25000.0, "expiry": "2027-02-23",
         "underlying": "NIFTY", "transaction_side": "BUY", "tradingsymbol": "NIFTY27FEB25000PE"}]


def test_one_feed_read_for_every_open_strategy_over_the_longest_life():
    calls = []

    def read(symbols, until, contracts, now):
        calls.append((symbols, until, contracts))
        return fe.feed([fe.record("EXPIRY", symbol="NIFTY", effective_at="2026-11-18", title="NIFTY contracts expire",
                                  source="instrument_master", source_url="k")], [], as_of=now.isoformat(), until=None)

    feed, horizon = strategies.forward_inputs([SHORT, LONG], NOW, read)
    assert calls == [(["NIFTY", "SBIN"], date(2027, 2, 23), ["NIFTY27FEB25000PE", "SBIN26NOV800CE"])]
    assert horizon == date(2027, 2, 23) and feed["contract"] == fe.CONTRACT
    out = strategies.forward_of({"status": "ENTERED", "underlying": "SBIN"}, SHORT, NOW, feed=feed, horizon=horizon)
    assert out["horizon_end"] == "2027-02-23", "the short strategy is read over the common horizon"
    assert strategies.forward_inputs([SHORT], NOW, None) == (None, None), "no feed configured: the old view"


def test_an_unreachable_feed_is_every_source_unknown(monkeypatch):
    monkeypatch.setenv("ORCHESTRATOR_API_BASE_URL", "http://127.0.0.1:9")
    strategies._FEED_CACHE.clear()
    feed = strategies.ideas_feed(["SBIN"], date(2026, 11, 24), [], NOW)
    assert feed["events"] == [] and {s["status"] for s in feed["sources"]} == {fe.UNKNOWN}
    lines = strategies.forward_of({"status": "ENTERED"}, SHORT, NOW, feed=feed)["lines"]
    assert any("Corporate actions (NSE): UNKNOWN (the event read could not be reached" in line for line in lines)
    assert not strategies._FEED_CACHE, "a failed read is never reused"
