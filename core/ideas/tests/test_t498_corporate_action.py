"""T-498 (corporate actions): Kite re-adjusts past daily candles on a split / bonus ex-date, so the stored series must
not keep unadjusted bars next to adjusted new ones. Each daily refresh re-reads an overlap; a moved close means the
history was re-adjusted and the whole series is replaced in one transaction. SIMULATED bars only."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta

from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.service import IdeasService


def bars(first: date, n: int, price, skip_weekends=True) -> list[Bar]:
    out, d = [], first
    while len(out) < n:
        if not skip_weekends or d.weekday() < 5:
            p = price(len(out))
            out.append(Bar(datetime.combine(d, datetime.min.time(), IST), p, p * 1.01, p * 0.99, p, 1e5))
        d += timedelta(days=1)
    return out


def service_with(tmp_path, monkeypatch, stored: list[Bar], kite_series):
    from ideas.tests.fake_kite import build_service
    service, _, _ = build_service(tmp_path, monkeypatch=monkeypatch, symbols=1, watch=1)
    service.store.replace_daily_bars("SPLITCO", stored)
    calls = []

    async def history(token, interval, start, end, recheck=None, close_reread=False):
        calls.append((start.date(), end.date()))
        return [b for b in kite_series if start.date() <= b.session <= end.date()]
    monkeypatch.setattr(service, "_history", history)
    return service, calls


def test_readjusted_is_exact_and_ignores_new_days():
    s = bars(date(2026, 9, 1), 5, lambda i: 100.0 + i)
    same = [Bar(b.ts, b.open, b.high, b.low, b.close + 1e-9, b.volume) for b in s]
    assert IdeasService.readjusted(s, same) == []                               # float noise is not an adjustment
    halved = [Bar(b.ts, b.open / 2, b.high / 2, b.low / 2, b.close / 2, b.volume * 2) for b in s]
    assert len(IdeasService.readjusted(s, halved)) == 5
    assert IdeasService.readjusted(s, bars(date(2026, 10, 1), 3, lambda i: 50.0)) == []   # no overlap, nothing to say


def test_a_split_re_adjusts_the_whole_stored_series(tmp_path, monkeypatch):
    # stored before a 1:2 split (prices ~1000); Kite now serves the whole history halved, plus the new day
    stored = bars(date(2026, 5, 1), 100, lambda i: 1000.0 + i)
    target = stored[-1].session + timedelta(days=1)
    while target.weekday() >= 5:
        target += timedelta(days=1)
    kite = [Bar(b.ts, b.open / 2, b.high / 2, b.low / 2, b.close / 2, b.volume * 2) for b in stored]
    kite.append(Bar(datetime.combine(target, datetime.min.time(), IST), 551, 556, 545, 550, 2e5))
    service, calls = service_with(tmp_path, monkeypatch, stored, kite)
    asyncio.run(service.refresh_daily(["SPLITCO"], {"SPLITCO": 1}, target))
    after = service.store.daily_bars("SPLITCO")
    assert [b.close for b in after] == [b.close for b in kite]                  # one consistent, adjusted series
    assert max(abs(after[i].close / after[i - 1].close - 1) for i in range(1, len(after))) < 0.05   # no fake 50 % gap
    assert len(calls) == 2 and calls[1][0] <= stored[0].session              # overlap read, then the full refetch
    assert service.state["daily_readjusted"]["symbols"]["SPLITCO"].startswith(stored[-10].session.isoformat()[:4])


def test_no_corporate_action_only_appends(tmp_path, monkeypatch):
    stored = bars(date(2026, 5, 1), 60, lambda i: 200.0 + i)
    target = stored[-1].session + timedelta(days=1)
    while target.weekday() >= 5:
        target += timedelta(days=1)
    kite = stored + [Bar(datetime.combine(target, datetime.min.time(), IST), 261, 262, 259, 260.5, 1e5)]
    service, calls = service_with(tmp_path, monkeypatch, stored, kite)
    asyncio.run(service.refresh_daily(["SPLITCO"], {"SPLITCO": 1}, target))
    after = service.store.daily_bars("SPLITCO")
    assert len(after) == 61 and after[-1].close == 260.5 and after[0].close == stored[0].close
    assert len(calls) == 1 and calls[0][0] == stored[-1].session - timedelta(days=IdeasService.DAILY_OVERLAP_DAYS)
    assert service.state["daily_readjusted"]["symbols"] == {}
