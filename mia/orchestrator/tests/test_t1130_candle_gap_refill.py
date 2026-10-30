"""T-1130 (22 Oct 2026 live): a decisions restart mid-bar left a permanent hole in the NIFTY 5m series.

The incremental read asks only for bars after the last closed one; the signal engine's 1m answer lacked the minutes of
the 11:10 IST bucket (its covers_from did not report the gap), so the 11:10 bar was never read again and
CANDLE_CONTINUITY failed every NIFTY decision for the rest of the day. A missing closed bucket of today's session is now
refilled from Kite history (insight_data, mocked here), marked with its source, once per gap with a back-off; only a
failed refill leaves the check failing, with the reason. Fakes only, fixed clock, never Kite.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from orchestrator import data_integrity
from orchestrator import nifty_context_source as pipeline   # T-2144: the refill moved with the NIFTY context
from orchestrator.candles import IST, Candle, CandleManager, KiteHistoryError

UTC = timezone.utc
STEP = timedelta(minutes=5)
OPEN = datetime(2026, 10, 20, 9, 15, tzinfo=IST).astimezone(UTC)


def ist(hh: int, mm: int, ss: int = 0) -> datetime:
    return datetime(2026, 10, 20, hh, mm, ss, tzinfo=IST).astimezone(UTC)


def bar(open_utc: datetime, closed: bool = True, price: float = 22700.0) -> Candle:
    return Candle(open_utc, open_utc + STEP, price, price + 5, price - 5, price + 1, 0, closed, "5m")


def bars_between(first: datetime, last: datetime) -> list[Candle]:
    out, t = [], first
    while t <= last:
        out.append(bar(t))
        t += STEP
    return out


def run(coro):
    return asyncio.run(coro)


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def restarted_manager() -> CandleManager:
    """Restart at 11:10:16: the full read holds 09:15..11:05 closed and 11:10 forming; the next incremental read
    (engine bars without the 11:10 minutes) brought 11:15 only."""
    manager = CandleManager()
    manager.update(bars_between(OPEN, ist(11, 5)) + [bar(ist(11, 10), closed=False)], "5m")
    manager.update([bar(ist(11, 15))], "5m")
    return manager


def setup_function() -> None:
    pipeline._REFILL_STATE.clear()


def test_restart_mid_bar_gap_is_refilled_from_history_and_continuity_passes():
    manager, now = restarted_manager(), ist(11, 21)
    before = data_integrity.candle_continuity(manager.closed_history("5m"), OPEN, now)
    assert before["status"] == "FAIL" and "missing bucket(s) after" in before["detail"]   # the live defect
    assert pipeline.missing_session_buckets(manager.closed_history("5m"), OPEN, None, now) == [ist(11, 10)]

    fetch = AsyncMock(return_value=[bar(ist(11, 10), price=22749.25)])
    with patch("orchestrator.candles.fetch_zerodha_candles", fetch):
        out = run(pipeline.refill_session_gaps(manager, OPEN, ist(15, 15), now, http_client=None, clock=Clock()))
    assert fetch.await_count == 1
    kw = fetch.await_args.kwargs
    assert kw["interval"] == "5m" and kw["strict"] is True and kw["from_dt"] == ist(11, 10) and kw["to_dt"] == ist(11, 15)   # the whole bucket (from == to returned 0 bars live)
    assert out["refilled"] == [ist(11, 10)] and out["failed"] is None

    refilled = [c for c in manager.closed_history("5m") if c.open_time == ist(11, 10)]
    assert len(refilled) == 1 and refilled[0].is_closed and refilled[0].source == pipeline.REFILL_SOURCE
    after = data_integrity.candle_continuity(manager.closed_history("5m"), OPEN, now)
    assert after["status"] == "PASS", after

    integrity = {"checks": [dict(after)]}
    pipeline.annotate_refill(integrity, out)
    check = integrity["checks"][0]
    assert check["refilled"] == {"source": "KITE_HISTORY_REFILL", "buckets": [ist(11, 10).isoformat()]}
    assert "1 bar(s) refilled from Kite history" in check["detail"]


def test_no_gap_means_no_history_call():
    manager = CandleManager()
    manager.update(bars_between(OPEN, ist(11, 15)), "5m")
    fetch = AsyncMock()
    with patch("orchestrator.candles.fetch_zerodha_candles", fetch):
        out = run(pipeline.refill_session_gaps(manager, OPEN, ist(15, 15), ist(11, 21), http_client=None,
                                               clock=Clock()))
    assert fetch.await_count == 0 and out["missing"] == [] and out["refilled"] == []


def test_latest_closed_bucket_missing_is_refilled_too():
    """Second live mode (bcb0d901, 11:57 restart): the engine answer held no bar after 11:21, so the latest closed
    bucket was missing on every cycle."""
    manager, now = CandleManager(), ist(12, 0, 5)
    manager.update(bars_between(OPEN, ist(11, 50)), "5m")
    fetch = AsyncMock(return_value=[bar(ist(11, 55)), bar(ist(12, 0), closed=False)])
    with patch("orchestrator.candles.fetch_zerodha_candles", fetch):
        out = run(pipeline.refill_session_gaps(manager, OPEN, ist(15, 15), now, http_client=None, clock=Clock()))
    assert out["refilled"] == [ist(11, 55)]
    assert data_integrity.candle_continuity(manager.closed_history("5m"), OPEN, now)["status"] == "PASS"
    assert all(c.is_closed for c in manager.closed_history("5m"))      # the forming 12:00 bar was not taken
    kw = fetch.call_args.kwargs                                         # live 22 Oct: from == to returned 0 bars
    assert kw["to_dt"] - kw["from_dt"] >= timedelta(minutes=5), (kw["from_dt"], kw["to_dt"])


def test_refill_failure_keeps_the_check_failing_with_the_reason_and_backs_off():
    manager, now, clock = restarted_manager(), ist(11, 21), Clock()
    fetch = AsyncMock(side_effect=KiteHistoryError("HTTP 429 for token 256265 5m"))
    with patch("orchestrator.candles.fetch_zerodha_candles", fetch):
        out = run(pipeline.refill_session_gaps(manager, OPEN, ist(15, 15), now, http_client=None, clock=clock))
        assert fetch.await_count == 1 and out["refilled"] == []
        assert "KiteHistoryError" in out["failed"] and out["retry_in_s"] == pipeline.REFILL_BACKOFF_S[0]

        check = data_integrity.candle_continuity(manager.closed_history("5m"), OPEN, now)
        assert check["status"] == "FAIL"                                      # fails closed
        integrity = {"checks": [check]}
        pipeline.annotate_refill(integrity, out)
        assert "refill: Kite history refill failed (KiteHistoryError" in integrity["checks"][0]["detail"]
        assert integrity["checks"][0]["status"] == "FAIL"

        clock.t += 10                                                         # inside the back-off: no new call
        again = run(pipeline.refill_session_gaps(manager, OPEN, ist(15, 15), now, http_client=None, clock=clock))
        assert fetch.await_count == 1 and "back-off" in again["failed"]

        clock.t += pipeline.REFILL_BACKOFF_S[0]                               # after it: one retry, longer back-off
        third = run(pipeline.refill_session_gaps(manager, OPEN, ist(15, 15), now, http_client=None, clock=clock))
        assert fetch.await_count == 2 and third["retry_in_s"] == pipeline.REFILL_BACKOFF_S[1]


def test_history_without_the_bucket_is_a_failed_refill_not_a_pass():
    manager, now = restarted_manager(), ist(11, 21)
    with patch("orchestrator.candles.fetch_zerodha_candles", AsyncMock(return_value=[])):
        out = run(pipeline.refill_session_gaps(manager, OPEN, ist(15, 15), now, http_client=None, clock=Clock()))
    assert out["failed"] == "Kite history returned 0 of 1 missing bucket(s)"
    assert data_integrity.candle_continuity(manager.closed_history("5m"), OPEN, now)["status"] == "FAIL"


def test_buckets_after_the_session_close_are_not_expected():
    manager = CandleManager()
    manager.update(bars_between(OPEN, ist(15, 10)), "5m")
    assert pipeline.missing_session_buckets(manager.closed_history("5m"), OPEN, ist(15, 15), ist(15, 40)) == []
