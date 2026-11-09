"""T-2665 (live 2 Nov 2026): ideas answered 451 HTTP 503 between 09:00 and 09:15 IST, every one a quote
read from the Tracker's quote monitor (then /api/ideas/equity-quote; T-1044 retired the equity monitor, and the option
monitor's /api/ideas/tracker-quote follows the same hold). shared.session.quiet_since ends at the pre-open (09:00), but the
ideas quote routes answer only in an active session (from the 09:15 open), so every 2 s pass read a 503 and marked the
item DATA_DEGRADED. The monitor's hold (quote_quiet_since) now also covers the pre-open. Mocked upstream, fixed clock.
Fails on the old code (no quote_quiet_since; quiet_since is None at 09:05)."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timedelta

import httpx

from shared.contracts.trades import TrackedSetup
from trades import monitor
from trades import personal_config
from trades import personal_trades as pt
from trades.personal_trades import IST, PersonalConfig
from trades.storage import TradeRepository

FRI = date(2026, 10, 23)   # a trading day (CAS era)


def ist(hhmm: str) -> datetime:
    return datetime.combine(FRI, time.fromisoformat(hhmm), IST)


def _reads(tmp_path, at: datetime) -> tuple[int, set]:
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    repo.accept_setup(TrackedSetup(
        trade_id="opt-1", forecast_id="f", decision_id="d", underlying="NIFTY", instrument_token="123",
        provider_symbol="NFO:SIMTESTCE", option_type="CE", strike=23000, expiry=at + timedelta(days=5),
        triggered_at=at - timedelta(hours=20), entry=100, stop=80, target_1=120, target_2=140,
        underlying_invalidation=22900, lot_size=1, mode="PAPER"))
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(503, json={"detail": "Market session is not active"})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await monitor.poll_once(repo, client, "http://localhost:8001", now=at,
                                    quiet=personal_config.quote_quiet_since(at, PersonalConfig()))
    asyncio.run(go())
    return len(calls), {r["state"] for r in repo.tracked_trades()}


def test_preopen_reads_no_quote_and_keeps_the_item_active(tmp_path):
    preopen = ist("09:05")
    assert personal_config.quiet_since(preopen, PersonalConfig()) is None   # prices move from the pre-open (unchanged rule)
    assert personal_config.quote_quiet_since(preopen, PersonalConfig()) == preopen
    assert _reads(tmp_path, preopen) == (0, {"ACTIVE"})


def test_session_still_reads_and_night_keeps_quiet_since():
    assert personal_config.quote_quiet_since(ist("09:15"), PersonalConfig()) is None
    assert personal_config.quote_quiet_since(ist("11:00"), PersonalConfig()) is None
    night = datetime.combine(FRI, time(2, 0), IST)
    assert personal_config.quote_quiet_since(night, PersonalConfig()) == personal_config.quiet_since(night, PersonalConfig())


def test_session_pass_reads_the_quote(tmp_path):
    assert _reads(tmp_path, ist("11:00"))[0] == 1
