"""Time-awareness audit G5 (docs/designs/time-awareness-audit.md): the Tracker's loops follow market_schedule.

* #5  the quote monitor read every tracked item's quote every 2 s around the clock; while the market is quiet
      (market_schedule.quiet_since) it now reads none and keeps the last observation, labelled "market closed".
* #12 the off-hours positions sync read Kite (positions + GTTs + fills) every 900 s all night and weekend; once a read
      succeeded after the positions became final it waits for the pre-open, and failures back off.
      market_open re-parsed market_calendar.json on every call; the parsed schedule is now kept per file version.
* #3  the order recorder stored the day's tape volume as FINAL at the end of the trading window (15:40), before the CM
      post-close session (to 16:00) ended; final now waits for bars_final_at(day_bars=True) (~16:05).
* #4  an INTRADAY equity idea ran to the calendar date change; it now ends at its day's CM_CAS close.

Calls per hour are counted on mocked upstreams (SIMULATED values, no live service). Every test fails on the code
before this change."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, time, timedelta, timezone

import httpx
import pytest

import market_schedule
from market_contracts.trades import EquityIdea, TrackedSetup
from trade_tracker import monitor
from trade_tracker import personal_trades as pt
from trade_tracker import personal_rules
from trade_tracker.personal_trades import IST, PersonalConfig, PersonalTracker
from trade_tracker.storage import TradeRepository

BASE = "http://localhost:8001"
FRI = date(2026, 10, 23)            # a trading day (CAS era)
SAT = date(2026, 10, 24)
ACCOUNT = ("/broker/kite/positions", "/broker/kite/gtts", "/broker/kite/trade-journal")


def ist(day: date, hhmm: str) -> datetime:
    return datetime.combine(day, time.fromisoformat(hhmm), IST)


def run(coro):
    return asyncio.run(coro)


# ── #5 quote monitor ──────────────────────────────────────────────────────────────────────────────────────────

class Counter:
    def __init__(self):
        self.calls = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        return httpx.Response(503, json={"detail": "Market session is not active"})


def _monitored(tmp_path, now):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    repo.accept_setup(TrackedSetup(
        trade_id="opt-1", forecast_id="f", decision_id="d", underlying="NIFTY", instrument_token="123",
        provider_symbol="NFO:SIMTESTCE", option_type="CE", strike=23000, expiry=now + timedelta(days=5),
        triggered_at=now - timedelta(hours=20), entry=100, stop=80, target_1=120, target_2=140,
        underlying_invalidation=22900, lot_size=1, mode="PAPER"))
    repo.accept_equity_idea(EquityIdea.model_validate({
        "idea_id": "eq-1", "symbol": "SIMTEST", "side": "BUY", "horizon": "SWING", "entry": 100.0, "stop": 95.0,
        "targets": [110.0], "triggered_at": now - timedelta(hours=20), "mode": "PAPER", "instrument_token": 4242,
        "reasons": ["SIMULATED"]}))
    return repo


def _quote_reads_per_hour(repo, now, passes=30) -> float:
    """Run ``passes`` monitor passes 2 s apart (the loop's cadence) and scale to one hour (1,800 passes)."""
    counter = Counter()
    cfg = PersonalConfig()

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(counter.handler)) as client:
            for i in range(passes):
                at = now + timedelta(seconds=2 * i)
                quiet = pt.quiet_since(at, cfg)
                await monitor.poll_once(repo, client, BASE, now=at, quiet=quiet)
                await monitor.poll_equity_once(repo, client, BASE, now=at, quiet=quiet)
    run(go())
    return counter.calls * 1800 / passes


def test_quote_monitor_reads_nothing_while_the_market_is_quiet(tmp_path):
    night = ist(SAT, "02:00")
    repo = _monitored(tmp_path, night)
    assert pt.quiet_since(night, PersonalConfig()) == ist(FRI, "15:40")
    # before: 2 items x 1,800 passes = 3,600 quote reads an hour, each marking the item DATA_DEGRADED
    assert _quote_reads_per_hour(repo, night) == 0
    assert {r["state"] for r in repo.tracked_trades()} == {"ACTIVE"}
    assert {r["state"] for r in repo.tracked_equity_setups()} == {"ACTIVE"}


def test_quote_monitor_still_reads_in_the_session(tmp_path):
    session = ist(FRI, "11:00")
    repo = _monitored(tmp_path, session)
    assert pt.quiet_since(session, PersonalConfig()) is None
    assert _quote_reads_per_hour(repo, session) == 3600   # unchanged: one read per item per pass


def test_tracked_items_carry_the_trackers_price_state_word():
    cfg = PersonalConfig()
    night = ist(SAT, "02:00")
    row = {"last_observed_at": ist(FRI, "15:39").isoformat()}
    assert monitor.price_state(row, night, pt.quiet_since(night, cfg)) == "market closed"
    session = ist(FRI, "11:00")
    fresh = {"last_observed_at": (session - timedelta(seconds=5)).isoformat()}
    assert monitor.price_state(fresh, session, None) == "live"
    assert monitor.price_state(row | {"last_observed_at": ist(FRI, "10:00").isoformat()}, session, None) == "delayed"


def test_active_routes_label_the_last_price(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from trade_tracker.api import create_app
    repo = _monitored(tmp_path, ist(SAT, "02:00"))
    monkeypatch.setattr(pt, "quiet_since", lambda now, cfg: ist(FRI, "15:40"))
    client = TestClient(create_app(repo))
    assert [i["price_state"] for i in client.get("/api/trades/active").json()["items"]] == ["market closed"]
    assert [i["price_state"] for i in client.get("/api/equity-ideas/active").json()["items"]] == ["market closed"]


# ── #4 INTRADAY ends at the close ─────────────────────────────────────────────────────────────────────────────

def test_intraday_equity_idea_ends_at_its_days_close_not_at_midnight():
    setup = EquityIdea.model_validate({
        "idea_id": "eq-2", "symbol": "SIMTEST", "side": "BUY", "horizon": "INTRADAY", "entry": 100.0, "stop": 95.0,
        "targets": [110.0], "triggered_at": ist(FRI, "10:00"), "mode": "PAPER", "instrument_token": 4242,
        "reasons": ["SIMULATED"]})
    sched = market_schedule.load()
    close = sched.at(FRI, sched.close_time(FRI, "CM_CAS"))
    assert monitor.equity_expired(setup, close - timedelta(seconds=1)) is None
    assert monitor.equity_expired(setup, close) == "INTRADAY_SESSION_ENDED"   # before: None until midnight
    assert monitor.equity_expired(setup, ist(FRI, "20:00")) == "INTRADAY_SESSION_ENDED"


# ── #12 off-hours positions sync ──────────────────────────────────────────────────────────────────────────────

class Account:
    """The server's account reads (positions, GTTs, fills) and the Orchestrator inbox; ``down`` = logged out."""

    def __init__(self):
        self.calls: list[str] = []
        self.down = False
        self.clock: datetime | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(path)
        if path == "/broker/kite/positions":
            if self.down:
                return httpx.Response(503, json={"detail": "Kite session not valid"})
            return httpx.Response(200, json={"status": "AVAILABLE", "as_of": self.clock.isoformat(),
                                             "open": [], "net": [], "day": []})
        if path in ("/broker/kite/gtts", "/broker/kite/trade-journal"):
            return httpx.Response(200, json={"status": "AVAILABLE", "items": [], "as_of": self.clock.isoformat()})
        return httpx.Response(404)

    def account_calls(self) -> int:
        return sum(1 for p in self.calls if p in ACCOUNT)


@pytest.fixture
def tracker(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    account = Account()
    cfg = PersonalConfig()
    cfg.inbox_path = "/api/orchestrator/inbox/personal-events"
    return PersonalTracker(repo, cfg, transport=httpx.MockTransport(account.handler)), account


def _worker_passes(tracker: PersonalTracker, account: Account, start: datetime, hours: float, step_s: int = 60):
    """The worker's off-hours branch, one pass every ``step_s`` seconds (it passes every 3 s; a read is due on a
    clock rule, so a coarser step gives the same read count)."""
    async def go():
        for i in range(int(hours * 3600 / step_s)):
            at = start + timedelta(seconds=i * step_s)
            assert not pt.market_open(at, tracker.cfg)[0]
            account.clock = at
            await tracker.offhours_pass(at)
    run(go())


def test_weekend_day_logged_in_reads_the_account_once(tracker):
    tr, account = tracker
    _worker_passes(tr, account, ist(SAT, "00:00"), 24)
    # before: a read every 900 s = 96 reads x 3 account calls = 288 calls on a weekend day (~12 an hour)
    assert account.account_calls() == 3          # the first read of this process only
    assert tr.state["offhours"].startswith("market closed")


def test_weekend_day_logged_out_backs_off(tracker):
    tr, account = tracker
    account.down = True
    _worker_passes(tr, account, ist(SAT, "00:00"), 24)
    # before: 96 failed position reads a day; now 900 s doubling to a 4 h ceiling: 0, 15 m, 45 m, 1 h 45, 3 h 45,
    # then every 4 h
    assert account.account_calls() == 10
    assert tr._offhours_failures == 10


def test_after_the_close_reads_until_positions_are_final_then_stops(tracker):
    tr, account = tracker
    _worker_passes(tr, account, ist(FRI, "15:41"), 4)   # 15:41 to 19:41
    final = pt.positions_final_at(ist(FRI, "17:00"), tr.cfg)
    assert final == ist(FRI, "16:05")
    reads = [c for c in account.calls if c == "/broker/kite/positions"]
    assert len(reads) == 3                              # 15:41, 15:56, 16:11 (the first read after final)
    assert personal_rules._parse(tr.state["last_ok_sync_at"]) >= final


def test_a_requested_read_runs_while_quiet(tracker):
    tr, account = tracker
    _worker_passes(tr, account, ist(SAT, "10:00"), 1)
    before = account.account_calls()
    account.clock = ist(SAT, "11:30")
    run(tr.offhours_pass(ist(SAT, "11:30"), requested=True))
    assert account.account_calls() == before + 3


def test_pre_open_reads_again(tracker):
    tr, account = tracker
    mon = date(2026, 10, 26)
    _worker_passes(tr, account, ist(SAT, "12:00"), 1)
    calls = account.account_calls()
    account.clock = ist(mon, "08:59")
    run(tr.offhours_pass(ist(mon, "08:59")))
    assert account.account_calls() == calls             # before the pre-open: still quiet, nothing to read
    account.clock = ist(mon, "09:00")
    run(tr.offhours_pass(ist(mon, "09:00")))
    assert account.account_calls() == calls + 3         # the pre-open read shows a carried position before 09:15


def test_market_open_parses_the_calendar_once_per_file_version(tmp_path, monkeypatch):
    cfg = PersonalConfig()
    cfg.calendar_path = tmp_path / "cal.json"
    cfg.calendar_path.write_text(json.dumps({"year": 2026, "sources": ["nse"], "holidays": ["2026-10-02"]}))
    loads = []
    real = json.loads
    monkeypatch.setattr(pt.json, "loads", lambda text, *a, **k: loads.append(1) or real(text, *a, **k))
    for _ in range(100):
        assert pt.market_open(ist(FRI, "11:00"), cfg) == (True, "OPEN")
    assert len(loads) == 1                               # before: 100 calendar parses
    cfg.calendar_path.write_text(json.dumps({"year": 2026, "sources": ["nse"],
                                             "holidays": ["2026-10-02", "2026-10-23"]}))
    assert pt.market_open(ist(FRI, "11:00"), cfg)[1] == "MARKET_CLOSED_TODAY"   # an edited calendar is read again
    cfg.calendar_path.unlink()
    assert pt.market_open(ist(FRI, "11:00"), cfg) == (False, "CALENDAR_UNAVAILABLE")
