"""T-495: India VIX context on each card (annotation only, never a gate). SIMULATED bars, fixed clock."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from ideas.ideas import vix_context as vc
from shared.session import IST
from shared.contracts.bar import Bar


def series(closes, last=date(2026, 10, 14)):
    first = last - timedelta(days=len(closes) - 1)
    return [Bar(datetime.combine(first + timedelta(days=i), datetime.min.time(), IST), c, c, c, c, 0)
            for i, c in enumerate(closes)]


NOW = datetime(2026, 10, 15, 10, 0, tzinfo=IST)


def test_level_change_and_one_year_percentile():
    closes = [10.0 + (i % 10) for i in range(300)] + [14.0, 15.4]      # last close 15.4, prior 14.0
    out = vc.vix_context(series(closes), NOW)
    assert out["state"] == "OK" and out["close"] == 15.4 and out["session"] == "2026-10-14"
    assert out["change_pct"] == 10.0 and out["n"] == vc.PERCENTILE_SESSIONS
    window = closes[-vc.PERCENTILE_SESSIONS:]
    assert out["percentile_1y"] == round(100 * sum(c <= 15.4 for c in window) / len(window), 1)
    assert "context only" in out["label"] and "previous completed session" in out["basis"]


def test_unknown_is_never_a_number():
    empty = vc.vix_context([], NOW)
    assert empty["state"] == "UNAVAILABLE" and empty["percentile_1y"] is None and "no India VIX history" in empty["reason"]
    short = vc.vix_context(series([13.0] * 20), NOW)
    assert short["state"] == "UNAVAILABLE" and short["percentile_1y"] is None and short["close"] == 13.0
    assert "need 60" in short["reason"]
    stale = vc.vix_context(series([13.0] * 100, last=date(2026, 10, 1)), NOW)
    assert stale["state"] == "UNAVAILABLE" and "stale" in stale["reason"]


def test_the_daily_scan_stores_india_vix_with_the_index_series():
    import inspect
    from ideas.ideas import service
    src = inspect.getsource(service.IdeasService.scan)
    assert "vix_context.DAILY_KEY" in src and "vix_context.KITE_TOKEN" in src and vc.KITE_TOKEN == 264969


def test_t848_the_daily_scan_stores_india_vix_bars_that_the_card_reads(tmp_path, monkeypatch):
    """T-848: behavioural (the source check above only reads the code). The daily scan asks Kite for token 264969
    (NSE:INDIA VIX, INDICES) and stores its bars under INDIA_VIX in the idea store; the card's VIX reader then has
    history. Live check 17 Oct 2026: 306 INDIA_VIX sessions 2025-07-23..2026-10-16 stored by the 16 Oct scan."""
    import asyncio
    from types import SimpleNamespace

    from ideas.ideas import card_risk
    from ideas.tests.fake_kite import build_service
    service, _, _ = build_service(tmp_path, symbols=1, watch=1, monkeypatch=monkeypatch)
    target = service.last_completed_session()
    vix = series([12.0 + (i % 9) for i in range(300)], last=target)
    asked = []

    async def history(token, interval, start, end, recheck=None):   # T-2638: the daily scan may ask for a re-adjust read
        asked.append((token, interval))
        return [b for b in vix if start.date() <= b.session <= end.date()] if token == vc.KITE_TOKEN else []

    async def members():
        return {"S000": {"symbol": "S000"}}

    def stop(*_a, **_k):
        raise RuntimeError("stop after the daily refresh")
    monkeypatch.setattr(service, "_history", history)
    monkeypatch.setattr(service, "members", members)
    monkeypatch.setattr(service, "_scan_contexts", stop)
    try:
        asyncio.run(service.scan())
    except RuntimeError as exc:
        assert "stop after the daily refresh" in str(exc)
    assert (vc.KITE_TOKEN, "day") in asked
    stored = service.store.daily_bars(vc.DAILY_KEY)
    assert stored and stored[-1].session == target and stored[-1].close == vix[-1].close
    now = datetime.combine(target + timedelta(days=1), datetime.min.time(), IST).replace(hour=10)

    async def no_engine(symbol, timeout=3.0):
        return None
    monkeypatch.setattr(card_risk, "indicators", no_engine)
    monkeypatch.setenv("MARKET_EVENTS_DIR", str(tmp_path))
    facts = asyncio.run(card_risk.card_facts(
        SimpleNamespace(store=service.store), subject={"kind": "OPTION", "contract": {"underlying": "NIFTY"},
                                                       "entry": 100.0, "stop": 80.0},
        idea={"horizon": "OPTION"}, budget={"one_r": 1000}, cfg={}, og_cfg=None, day=None, positions=[],
        positions_reason=None, sizing=None, now=now))
    assert facts["vix"]["state"] == "OK" and facts["vix"]["session"] == target.isoformat()
