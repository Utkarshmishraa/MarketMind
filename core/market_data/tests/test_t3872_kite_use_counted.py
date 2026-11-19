"""T-3872 (Logs sweep 17 Nov 2026; 19 Nov 10:04 IST: about 7,800 rows an hour): market-data wrote one Operations row
per Kite call and one per Kite-backed read, flooding the Logs store. No code reads those rows (the System page's
Kite-use counts come from the shared limiter); they are read by hand after an incident. Now they are counted and
written once per group when a window ends, with what those reads show; a call Kite did not answer 200 and a failed
read still get their own row at once. Fixed clock; no Kite; no sleeps."""
from __future__ import annotations

from market_data.kite_use import KiteUse
from shared.observability.repeats import WINDOW_S


class Sink:
    def __init__(self):
        self.rows: list[tuple[str, dict]] = []

    def emit(self, event, **fields):
        self.rows.append((event, fields))


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def _use():
    sink, clock = Sink(), Clock()
    return KiteUse(sink.emit, clock=clock), sink, clock


def test_a_hundred_answered_calls_are_one_row_per_caller_when_the_window_ends():
    use, sink, clock = _use()
    for n in range(100):                                   # old: 100 rows
        clock.t += 1.0
        use.request(family="historical", status=200, duration_ms=40.0 + n % 3, caller="signal-engine", lane="urgent",
                    queue_wait_ms=float(n % 5))
        use.request(family="quote", status=200, duration_ms=80.0, caller="insight-recorder", lane="urgent",
                    queue_wait_ms=1200.0 if n == 7 else 2.0)
    assert sink.rows == [], "old: one kite_market_request row per call"
    clock.t = 1000.0 + WINDOW_S + 1                        # the first call after the window ends writes it
    use.request(family="quote", status=200, duration_ms=80.0, caller="insight-recorder", lane="urgent", queue_wait_ms=2.0)
    assert [e for e, _ in sink.rows] == ["kite_market_request_window"] * 2
    by_caller = {f["caller"]: f for _, f in sink.rows}
    engine, recorder = by_caller["signal-engine"], by_caller["insight-recorder"]
    assert (engine["endpoint_family"], engine["lane"], engine["calls"], engine["statuses"]) == ("historical", "urgent", 100, {"200": 100})
    assert engine["duration_ms_max"] == 42.0 and engine["queue_wait_ms_max"] == 4.0
    assert engine["window_seconds"] == WINDOW_S            # from the first call (t 1001) to the call that closed it
    assert recorder["calls"] == 100 and recorder["queue_wait_ms_max"] == 1200.0     # the one long wait is not averaged away
    assert recorder["queue_wait_ms_avg"] == round((1200.0 + 99 * 2.0) / 100, 1)
    sink.rows.clear()
    use.flush()                                            # the call that closed the window opened the next one
    assert [(e, f["calls"]) for e, f in sink.rows] == [("kite_market_request_window", 1)]


def test_a_call_kite_refused_keeps_its_own_row_at_once_and_is_counted():
    use, sink, _clock = _use()
    use.request(family="quote", status=403, duration_ms=12.0, caller="orchestrator", lane="urgent", queue_wait_ms=3.0,
                error_type="TokenException")
    use.request(family="historical", status=0, duration_ms=15000.0, caller="jobs", lane="bulk", queue_wait_ms=1.0)   # no answer
    assert sink.rows == [
        ("kite_market_request", {"endpoint_family": "quote", "status": 403, "duration_ms": 12.0, "caller": "orchestrator",
                                 "error_type": "TokenException", "lane": "urgent", "queue_wait_ms": 3.0}),
        ("kite_market_request", {"endpoint_family": "historical", "status": 0, "duration_ms": 15000.0, "caller": "jobs",
                                 "lane": "bulk", "queue_wait_ms": 1.0})]
    sink.rows.clear()
    use.flush()
    assert {f["caller"]: f["statuses"] for _, f in sink.rows} == {"orchestrator": {"403": 1}, "jobs": {"0": 1}}


def test_reads_are_counted_by_caller_and_outcome_and_a_failed_read_keeps_its_row():
    use, sink, _clock = _use()
    for outcome, age in (("hit", 30.0), ("hit", 45.0), ("miss", 0.0), ("joined", 0.0)):
        use.upstream(caller="orchestrator-candles", family="historical", key="historical:1:minute", outcome=outcome,
                     queue_wait_ms=0.0 if outcome == "hit" else 700.0, data_age_s=age, duration_ms=5.0)
    assert sink.rows == [], "old: one market_data_upstream row per read"
    failed = dict(caller="trades", family="quote", key="quote:NSE:SBIN", outcome="error", queue_wait_ms=0.0,
                  data_age_s=None, duration_ms=9.0)
    use.upstream(**failed)
    assert sink.rows == [("market_data_upstream", failed)]         # which read failed: unchanged, at once
    sink.rows.clear()
    use.flush()
    rows = {(f["caller"], f["outcome"]): f for e, f in sink.rows if e == "market_data_upstream_window"}
    assert set(rows) == {("orchestrator-candles", "hit"), ("orchestrator-candles", "miss"),
                         ("orchestrator-candles", "joined"), ("trades", "error")}
    hits = rows[("orchestrator-candles", "hit")]
    assert hits["reads"] == 2 and hits["data_age_s_max"] == 45.0 and hits["family"] == "historical"
    assert rows[("orchestrator-candles", "miss")]["queue_wait_ms_max"] == 700.0
    assert all("duration_ms" not in f and "status" not in f for f in rows.values())   # never read as one call's row


def test_a_failing_sink_or_a_bad_field_never_reaches_the_read():
    def broken(_event, **_fields):
        raise RuntimeError("telemetry unavailable")
    use = KiteUse(broken, clock=Clock())
    use.request(family="quote", status=500, duration_ms=1.0)       # its own row fails to write: swallowed
    use.upstream(caller="x", family="quote", key="k", outcome="error", duration_ms="not a number")
    use.flush()                                                     # nor the service's stop
