"""T-1464: 'Idea stop watch degraded' logged 29 times in 66 min (decisions, 23 Oct 14:08-15:14 IST).

Root cause: IdeasService._stop_watch warned whenever the SET of STALE / UNAVAILABLE ideas changed, and stock option
quotes cross the 60 s freshness limit and back on nearly every pass (Kite stamps a quote with the exchange's last
packet time; illiquid contracts update every 40-95 s), so one long degradation became a warning per pass. The
verdicts themselves are correct (fail closed). Now one warning per incident, a periodic info summary and a recovery line.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from ideas.ideas import service as service_module
from ideas.ideas import stop_watch
from ideas.ideas.pacing import PassTuning

UTC = timezone.utc
T0 = datetime(2026, 10, 23, 8, 50, tzinfo=UTC)


def _service():
    service = service_module.IdeasService.__new__(service_module.IdeasService)
    service.tuning, service.state, service._stop_crossed = PassTuning(), {}, {}
    service._stop_watch_incidents = stop_watch.stop_watch_incidents()
    service._stop_watch_clean_since = None
    return service


def _ideas(n: int) -> list[dict]:
    return [{"idea_id": f"ID{i:02d}", "symbol": f"S{i:02d}", "status": "ACTIVE", "family": "INTRADAY_BREAKDOWN",
             "stop": 1.0, "contract": {"tradingsymbol": f"S{i:02d}26NOV100PE"}} for i in range(n)]


def _run_pass(service, ideas, now, stale: set[int], missing: set[int] = frozenset()):
    """One stop-watch pass where ideas in ``stale`` have a 75 s old quote, ``missing`` none, the rest a fresh one."""
    async def quotes(contracts):
        out = {}
        for i, c in enumerate(contracts):
            if i in missing:
                continue
            age = 75 if i in stale else 3
            out[c["tradingsymbol"]] = ({"source": "KITE_LIVE", "timestamp": (now - timedelta(seconds=age)).isoformat(),
                                        "leg": {"lastPrice": 5.0}}, None)
        return out
    service._option_quotes = quotes
    return asyncio.run(service._stop_watch(ideas, now))


def _lines(caplog, level=None, event="idea_stop_watch"):
    return [r for r in caplog.records if r.getMessage().startswith(event) and (level is None or r.levelno == level)]


def test_t1464_churning_stale_set_is_one_warning_per_incident_with_summary_and_recovery(caplog):
    service, ideas = _service(), _ideas(10)
    with caplog.at_level(logging.INFO, logger=stop_watch._log.name):
        for k in range(20):   # 20 passes ~90 s apart, a different stale subset on every pass (the live pattern)
            _run_pass(service, ideas, T0 + timedelta(seconds=90 * k), stale={k % 10, (k * 3) % 10})
        _run_pass(service, ideas, T0 + timedelta(seconds=90 * 20), stale=set())
        # T-1990: recovered once every idea stayed fresh for STOP_WATCH_RECOVER_S (300 s) after the first clean pass
        _run_pass(service, ideas, T0 + timedelta(seconds=90 * 20 + 300), stale=set())
    warnings = _lines(caplog, logging.WARNING)
    assert len(warnings) == 1   # old code: one warning per pass whose stale set changed (20 here)
    msg = warnings[0].getMessage()
    assert "limit_s=60" in msg and "the quote is Ns old (limit 60s)" in msg and "1-minute bar rule" in msg
    summaries = [r for r in _lines(caplog, logging.INFO) if "still_failing" in r.getMessage()]
    assert len(summaries) == 1   # passes at 0..1710 s: one summary at 900 s
    recovered = [r.getMessage() for r in _lines(caplog, logging.INFO) if "recovered" in r.getMessage()]
    # T-1834: the shared IncidentLog line (failures = passes while degraded)
    assert recovered == ["idea_stop_watch_degraded_recovered failures=20 over_s=2100"]
    assert service.state["timeliness"]["stop_watch"]["counts"]["STALE"] == 0   # the view still shows every pass


def test_t1464_quotes_going_missing_inside_an_incident_warn_again(caplog):
    service, ideas = _service(), _ideas(4)
    with caplog.at_level(logging.INFO, logger=stop_watch._log.name):
        _run_pass(service, ideas, T0, stale={0})
        _run_pass(service, ideas, T0 + timedelta(seconds=60), stale={1})          # churn only: no new warning
        _run_pass(service, ideas, T0 + timedelta(seconds=120), stale={1}, missing={2, 3})   # quotes gone: warn
        _run_pass(service, ideas, T0 + timedelta(seconds=180), stale=set(), missing={2, 3})  # still gone: quiet
    warnings = [r.getMessage() for r in _lines(caplog, logging.WARNING)]
    assert len(warnings) == 2
    assert "unavailable=2" in warnings[1] and "unavailable_ids=ID02,ID03" in warnings[1]


def test_t1990_a_short_clean_spell_is_the_same_incident_and_every_id_is_named_with_its_cause(caplog):
    """Live 26 Oct 10:33-11:05 (decisions): 9 WARN + 8 'recovered' in ~30 min. Old code: one clean pass closed the
    incident, so each degraded pass a minute later opened a new one (here 5 warnings and 4 recoveries)."""
    service, ideas = _service(), _ideas(6)
    with caplog.at_level(logging.INFO, logger=stop_watch._log.name):
        for k in range(10):   # degraded and clean passes alternate a minute apart
            _run_pass(service, ideas, T0 + timedelta(seconds=60 * k), stale={1} if k % 2 == 0 else set(),
                      missing={4, 5} if k % 2 == 0 else set())
    warnings = [r.getMessage() for r in _lines(caplog, logging.WARNING)]
    recovered = [r for r in _lines(caplog, logging.INFO) if "recovered" in r.getMessage()]
    assert len(warnings) == 1 and recovered == []
    assert "1 x the quote is Ns old (limit 60s) (ID01)" in warnings[0]
    assert "2 x no live quote came back for this contract in this pass (ID04,ID05)" in warnings[0]
    with caplog.at_level(logging.INFO, logger=stop_watch._log.name):
        _run_pass(service, ideas, T0 + timedelta(seconds=60 * 9 + 300), stale=set())   # clean since pass 9: 300 s
    assert len([r for r in _lines(caplog, logging.INFO) if "recovered" in r.getMessage()]) == 1
