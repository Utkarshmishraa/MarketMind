"""T-2638: the ideas service's daily re-adjust check reads Kite FRESH through market-data once per symbol and session.

Found 1 Nov 2026: refresh_daily re-read its 10-session overlap through market-data's plain history read, which serves
held completed days without asking Kite, so once market-data held the days the check compared the cache with itself
and never saw Kite re-adjust a history (split / bonus). SIMULATED market-data only (a fake ``_history`` that serves its
held days on a plain read and Kite's fresh, re-adjusted days on a recheck), a fixed ManualClock and the real session
calendar (Fri 30 Oct 2026 and Mon 2 Nov 2026 are sessions; Sun 1 Nov belongs to Friday's session)."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta

import httpx
import shared.session

from ideas import candles as ideas_candles
from ideas import clock as clk
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.tests.test_t498_corporate_action import bars

FRIDAY = datetime(2026, 10, 30, 16, 0, tzinfo=IST)
SUNDAY = datetime(2026, 11, 1, 12, 0, tzinfo=IST)
MONDAY = datetime(2026, 11, 2, 10, 0, tzinfo=IST)


class SimulatedMarketData:
    """market-data in front of Kite: ``held`` days answer a plain read; a recheck reads Kite (``kite``) and, when a held
    close moved, drops the held days and says ``readjusted`` (HistoryDays.recheck, T-2636)."""

    def __init__(self, held: list[Bar], kite: list[Bar]):
        self.held, self.kite, self.calls = list(held), list(kite), []

    async def history(self, token, interval, start, end, recheck=None):
        self.calls.append(("recheck" if recheck else "plain", start.date(), end.date()))
        window = lambda series: [b for b in series if start.date() <= b.session <= end.date()]   # noqa: E731
        if recheck is not None:
            old = {b.session: b.close for b in self.held}
            moved = any(b.session in old and abs(b.close - old[b.session]) > 1e-4 * b.close for b in self.kite)
            if moved:
                self.held = []
            recheck(moved)
            return window(self.kite)
        held = {b.session for b in self.held}
        return window(self.held + [b for b in self.kite if b.session not in held])


def _split_case():
    stored = bars(date(2026, 6, 1), 100, lambda i: 1000.0 + i)        # ideas' stored series = market-data's held days
    target = date(2026, 10, 30)
    assert stored[-1].session < target
    kite = [Bar(b.ts, b.open / 2, b.high / 2, b.low / 2, b.close / 2, b.volume * 2) for b in stored]   # 1:2 split
    kite.append(Bar(datetime.combine(target, datetime.min.time(), IST), 551, 556, 545, 550, 2e5))
    return stored, target, kite


def _service(tmp_path, monkeypatch, stored, md: SimulatedMarketData):
    from ideas.tests.fake_kite import build_service
    service, _, _ = build_service(tmp_path, monkeypatch=monkeypatch, symbols=1, watch=1)
    service.store.replace_daily_bars("SPLITCO", stored)
    monkeypatch.setattr(service, "_history", md.history)
    return service


def test_held_days_hid_the_split_but_the_session_recheck_sees_it_and_resets_the_series(tmp_path, monkeypatch):
    stored, target, kite = _split_case()
    md = SimulatedMarketData(stored, kite)
    service = _service(tmp_path, monkeypatch, stored, md)
    service._prev[("SPLITCO", target)] = "context built on the unadjusted series"
    service._prev[("OTHER", target)] = "kept"
    with clk.use(clk.ManualClock(FRIDAY)):
        asyncio.run(service.refresh_daily(["SPLITCO"], {"SPLITCO": 1}, target))
    after = service.store.daily_bars("SPLITCO")
    # old behaviour: a plain overlap read of held days matched the store, so the unadjusted series stayed (~1000)
    assert md.calls[0][0] == "recheck"
    assert [b.close for b in after] == [b.close for b in kite]               # one consistent, adjusted series
    assert max(abs(after[i].close / after[i - 1].close - 1) for i in range(1, len(after))) < 0.05
    assert "SPLITCO" in service.state["daily_readjusted"]["symbols"]
    assert ("SPLITCO", target) not in service._prev and service._prev[("OTHER", target)] == "kept"


def test_market_data_reporting_readjusted_resets_even_when_no_overlap_close_moved_here(tmp_path, monkeypatch):
    stored, target, kite = _split_case()
    md = SimulatedMarketData(stored, stored + kite[-1:])

    async def history(token, interval, start, end, recheck=None):
        out = await SimulatedMarketData.history(md, token, interval, start, end, recheck)
        if recheck is not None:
            recheck(True)      # market-data saw a held close move (outside what ideas stores) and dropped the token
        return out
    from ideas.tests.fake_kite import build_service
    service, _, _ = build_service(tmp_path, monkeypatch=monkeypatch, symbols=1, watch=1)
    service.store.replace_daily_bars("SPLITCO", stored)
    monkeypatch.setattr(service, "_history", history)
    with clk.use(clk.ManualClock(FRIDAY)):
        asyncio.run(service.refresh_daily(["SPLITCO"], {"SPLITCO": 1}, target))
    assert [c[0] for c in md.calls] == ["recheck", "plain"]                  # the overlap, then the full refetch
    assert service.state["daily_readjusted"]["symbols"]["SPLITCO"] == "market-data re-adjusted"


def test_recheck_once_per_symbol_and_session_and_never_on_an_unverified_day(tmp_path, monkeypatch):
    stored, target, kite = _split_case()
    md = SimulatedMarketData(stored, stored)
    service = _service(tmp_path, monkeypatch, stored, md)
    start, end = datetime(2026, 10, 20, tzinfo=IST), datetime(2026, 10, 30, 15, 30, tzinfo=IST)

    def kinds(at):
        md.calls.clear()
        with clk.use(clk.ManualClock(at)):
            asyncio.run(service._daily_overlap("SPLITCO", 1, start, end))
        return [c[0] for c in md.calls]

    assert kinds(FRIDAY) == ["recheck"]
    assert kinds(FRIDAY + timedelta(hours=2)) == ["plain"]                    # same session
    assert kinds(SUNDAY) == ["plain"]                                         # a closed day belongs to Friday's session
    assert kinds(MONDAY) == ["recheck"]                                       # the next session re-reads once
    monkeypatch.setattr(shared.session, "session_of", lambda *_a, **_k: None)
    service._daily_rechecked.clear()
    assert kinds(MONDAY + timedelta(hours=1)) == ["plain"]                    # unverified day: plain read ...
    assert service._daily_rechecked == {}                                     # ... and nothing recorded


def test_index_symbols_keep_the_plain_read(tmp_path, monkeypatch):
    stored, target, kite = _split_case()
    md = SimulatedMarketData(stored, stored)
    service = _service(tmp_path, monkeypatch, stored, md)
    with clk.use(clk.ManualClock(FRIDAY)):
        asyncio.run(service.refresh_daily(["SPLITCO"], {"SPLITCO": 1}, target, recheck=set()))
    assert [c[0] for c in md.calls] == ["plain"]


def test_the_insight_client_asks_market_data_for_the_recheck_and_hands_back_its_flag():
    seen_params, flags = [], []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen_params.append(dict(request.url.params))
        return httpx.Response(200, json={"candles": [["2026-10-29T00:00:00+0530", 1, 2, 0.5, 1.5, 10]],
                                         "readjusted": True, "provider": "KITE", "mode": "MONITOR_ONLY"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            start, end = datetime(2026, 10, 20, tzinfo=IST), datetime(2026, 10, 30, 15, 30, tzinfo=IST)
            got = await ideas_candles.fetch_zerodha_candles(client, 5, "day", start, end, strict=True,
                                                             recheck=flags.append)
            plain = await ideas_candles.fetch_zerodha_candles(client, 5, "day", start, end, strict=True)
            return got, plain

    got, plain = asyncio.run(run())
    assert seen_params[0].get("recheck") == "true" and "recheck" not in seen_params[1]
    assert flags == [True] and len(got) == 1 and len(plain) == 1
