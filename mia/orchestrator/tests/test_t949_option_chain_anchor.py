"""T-949 (17 Oct 2026): the NIFTY pipeline judged the option chain's freshness against the cycle's START time.

Live, 15-16 Oct: the chain is fetched after the 5m/15m candles and breadth, 5-20 s into the cycle, and Kite stamps it
with the latest quote time. option_metrics allows a stamp at most 5 s ahead of ``now`` (clock skew), so a chain stamped
more than 5 s after the cycle started was rejected as "timestamp is missing, stale or invalid" and the four
OPTION_*_UNAVAILABLE codes fired although the chain was fresh (212 of 213 directional cycles with a fresh chain; all 47
cycles that kept option evidence had a stamp <= 5 s after the start). Same wrong anchor as the 15 Oct integrity defect
(test_t409_nifty_context.test_chain_fetched_after_the_cycle_started_is_judged_at_check_time). The freshness limit
(settings.freshness_seconds) and the -5 s skew allowance are unchanged; only the reference time is corrected.
SIMULATED values only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from orchestrator import pipeline as pl
from orchestrator.tests.test_t409_nifty_context import _run_pipeline

OPTION_CODES = {"OPTION_PREMIUM_UNAVAILABLE", "OPTION_SPREAD_UNAVAILABLE", "OPTION_VOLUME_UNAVAILABLE",
                "OPTION_OI_UNAVAILABLE"}


def _run_with_cycle_clock(tmp_path, monkeypatch, chain_offset_s: float, elapsed_s: float = 20.0):
    """The cycle starts at real ``now``; every later clock read inside the pipeline is ``elapsed_s`` later (the chain
    and the checks happen after the candle fetches). The chain is stamped ``chain_offset_s`` after the start."""
    start = datetime.now(timezone.utc)
    reads = {"n": 0}

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            reads["n"] += 1
            moment = start if reads["n"] == 1 else start + timedelta(seconds=elapsed_s)
            return moment.astimezone(tz) if tz else moment.replace(tzinfo=None)

    monkeypatch.setattr(pl, "datetime", Clock)
    state = {"state": "SINGLE_SOURCE", "keys": ["ZERODHA"], "label": "Single live source: Kite",
             "latest": {"ZERODHA": {"observed_at": (start + timedelta(seconds=elapsed_s - 1)).isoformat(),
                                    "price": 25090.0}}}

    def stamp(payload, _atm):
        payload["timestamp"] = (start + timedelta(seconds=chain_offset_s)).isoformat()
    return _run_pipeline(tmp_path, monkeypatch, source_state=state, payload_mutator=stamp)


def test_chain_stamped_mid_cycle_keeps_option_evidence(tmp_path, monkeypatch):
    # Old code: stamp 14 s after the cycle start is "-14 s old" against the start -> UNAVAILABLE, 4 option codes.
    result = _run_with_cycle_clock(tmp_path, monkeypatch, chain_offset_s=14)
    evidence = result["insight_option_evidence"]
    assert evidence["status"] == "VALID", evidence
    assert not OPTION_CODES & set(result["risk"]["blocks"]), result["risk"]["blocks"]
    # The integrity check's own anchor is covered by test_t409_nifty_context (it needs a session-day clock).


@pytest.mark.parametrize("offset", [-50, 30])
def test_freshness_limit_and_skew_allowance_are_unchanged(tmp_path, monkeypatch, offset):
    # -50 s after start = 70 s old when fetched (limit 60 s); +30 s = 10 s in the future of the fetch (allowance 5 s).
    result = _run_with_cycle_clock(tmp_path, monkeypatch, chain_offset_s=offset)
    evidence = result["insight_option_evidence"]
    assert evidence["status"] == "UNAVAILABLE"
    assert "timestamp is missing, stale or invalid" in evidence["reason"]
    assert OPTION_CODES <= set(result["risk"]["blocks"])
