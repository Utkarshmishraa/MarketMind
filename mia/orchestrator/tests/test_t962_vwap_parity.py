"""T-962 (audit T-912 row 9): one session VWAP.

orchestrator/ideas/series.py session_vwap owns it: typical price (H+L+C)/3 x volume, cumulative, reset at each IST
session date, None while the session volume is 0. The shared fixture mia/tests/fixtures/vwap_parity.json holds its
values on SIMULATED candles spanning two sessions; every copy is held to the same numbers:
  * ideas/early_exit.py now calls session_vwap (its own vwap_series never reset by session);
  * orchestrator/indicators.py vwap / vwap_bands and signal_engine/scanner.py vwap_from_bars return ONE value over the
    candles they are given and do not reset themselves -- their callers pass one session (pipeline/replay pass
    session_candles; the scanner passes today's 1m bars), so each is checked per session;
  * Athena chart_history_service.session_vwap and chart-v2 sessionVwap are checked in their own suites.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from orchestrator.candles import Candle
from orchestrator.ideas import early_exit, series
from orchestrator.ideas.series import IST, Bar, session_vwap
from orchestrator.indicators import vwap, vwap_bands
from signal_engine.scanner import vwap_from_bars
from signal_engine.types import Bar as EngineBar

FIXTURE = json.loads((Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "vwap_parity.json").read_text(encoding="utf-8"))
ROWS, EXPECTED = FIXTURE["candles"], FIXTURE["expected"]


def _bars(rows=ROWS) -> list[Bar]:
    return [Bar(datetime.fromtimestamp(r["time"], timezone.utc), r["open"], r["high"], r["low"], r["close"], r["volume"])
            for r in rows]


def _sessions() -> list[list[int]]:
    out: dict = {}
    for i, b in enumerate(_bars()):
        out.setdefault(b.session, []).append(i)
    return list(out.values())


def _close(a, b):
    return (a is None and b is None) or (a is not None and b is not None and abs(a - b) < 1e-6)


def test_fixture_is_pinned_to_the_owner_and_spans_two_sessions():
    assert len(_sessions()) == 2
    got = session_vwap(_bars())
    assert all(_close(g, e) for g, e in zip(got, EXPECTED)), (got, EXPECTED)
    first_of_second = _sessions()[1][0]
    assert EXPECTED[first_of_second] is None          # reset: the new session has traded no volume yet


def test_early_exit_uses_the_one_session_vwap():
    assert early_exit.session_vwap is series.session_vwap
    assert not hasattr(early_exit, "vwap_series")     # the non-resetting copy is gone


def test_early_exit_vwap_cause_resets_at_the_session_boundary():
    """A long entered on day 2. Day-1 bars at ~100 on huge volume would drag a non-resetting VWAP to ~100, so day 2's
    close of 199 would sit far above it and nothing would fire. With the session reset, day-2 VWAP is ~200.5 and the
    199 close is back below it after a close above -> the VWAP cause fires (and only VWAP: the EMA is still low)."""
    d1 = datetime(2026, 10, 1, 9, 15, tzinfo=IST)
    d2 = datetime(2026, 10, 5, 9, 15, tzinfo=IST)
    step = timedelta(minutes=5)
    day1 = [Bar(d1 + i * step, 100, 100, 100, 100, 1_000_000) for i in range(20)]
    day2 = [Bar(d2 + i * step, p, p, p, p, 1_000) for i, p in enumerate((200, 201, 202, 199))]
    trade = {"sign": 1, "entry_at": d2 - timedelta(minutes=1)}
    ctx = {"cfg": {"vwap_ema": {"min_bars": 4, "ema_period": 20}}, "bars": day1 + day2, "step": step}
    out = early_exit._cause_vwap_ema(trade, None, ctx)
    assert isinstance(out, dict), out
    assert [h["level"] for h in out["evidence"]["levels"]] == ["VWAP"]
    assert out["evidence"]["levels"][0]["value"] == 200.5


def test_early_exit_callers_pass_one_session_today():
    """closed_session_bars (the only source of early_exit's bars) keeps one IST date, so the switch changes no live
    verdict today; the reset only matters if a caller ever passes more than one session."""
    bars = _bars()
    now = datetime.fromtimestamp(ROWS[-1]["time"], timezone.utc) + timedelta(hours=1)
    kept = early_exit.closed_session_bars(bars, bars[-1].session, now, 5)
    assert {b.session for b in kept} == {bars[-1].session}


@pytest.mark.parametrize("which", [0, 1])
def test_orchestrator_indicators_vwap_matches_per_session(which):
    idx = _sessions()[which]
    for end in range(1, len(idx) + 1):
        rows = [ROWS[i] for i in idx[:end]]
        candles = [Candle(datetime.fromtimestamp(r["time"], timezone.utc), datetime.fromtimestamp(r["time"] + 300, timezone.utc),
                          r["open"], r["high"], r["low"], r["close"], r["volume"], True, "5m") for r in rows]
        exp = EXPECTED[idx[end - 1]]
        assert _close(vwap(candles), exp)
        assert _close(vwap_bands(candles)["vwap"], exp)


@pytest.mark.parametrize("which", [0, 1])
def test_signal_engine_scanner_vwap_matches_per_session(which):
    idx = _sessions()[which]
    for end in range(1, len(idx) + 1):
        bars = [EngineBar("NIFTY", "5m", datetime.fromtimestamp(ROWS[i]["time"], IST), ROWS[i]["open"], ROWS[i]["high"],
                          ROWS[i]["low"], ROWS[i]["close"], ROWS[i]["volume"], "HIST") for i in idx[:end]]
        assert _close(vwap_from_bars(bars), EXPECTED[idx[end - 1]])
