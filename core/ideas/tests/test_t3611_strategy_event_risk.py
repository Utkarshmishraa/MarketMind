"""T-3611 step 6 (owner 14 Nov 2026, market intelligence): event-aware risk context on every multi-leg strategy.

Each strategy lists the events before its nearest expiry kept apart as SCHEDULED (calendar, with a modelled gap scenario
from strategy_math.stress), BREAKING (linked news since entry, official vs reported), HISTORICAL (the underlying's
measured move on past same-type events from stored day bars, with its sample size) and MARKET-CONFIRMED (the move and
the ATM IV since an event already out). Never a block, never says a strategy benefits.

Fails on the old code: shared.contracts.event_risk and ideas.ideas.event_risk_read did not exist, the Desk strategy
card ignored an event risk and the trade ideas had no ``risk_of``. Every value is SIMULATED (fixture calendar, event
store, day bars, news and IV); fixed clock, no network, no Kite."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from ideas.ideas import event_risk_read as rd
from shared.contracts.bar import Bar
from ideas.ideas.strategy_ideas import card as card_mod, live
from shared.contracts import event_risk as er
from shared.contracts import strategy_math as sm
from shared.contracts.money import rupees

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 11, 13, 10, 30, tzinfo=IST)      # Fri, in session (fixed clock)
ENTRY = datetime(2026, 11, 12, 9, 30, tzinfo=IST)
EXPIRY = date(2026, 11, 24)
PAST_RBI = ("2026-04-08", "2026-06-05", "2026-08-06", "2026-10-01")
SPOT = 25100.0
CFG = sm.load_config()

CALENDAR = """schema_version: 1
events:
""" + "".join(f"""  - date: "{d}"
    kind: RBI_POLICY
    label: "RBI MPC policy decision (SIMULATED)"
    release: IN_RBI_MPC
    source: "https://example.invalid/rbi"
    retrieved: "2026-11-01"
""" for d in (*PAST_RBI, "2026-11-20")) + """  - date: "2026-11-12"
    kind: OTHER
    label: "India CPI inflation release (MoSPI, planned date)"
    release: IN_CPI
    source: "https://example.invalid/mospi"
    retrieved: "2026-11-01"
"""
CPI_US = {"event_type": "MACRO_RELEASE", "symbol": None, "date": "2026-11-18", "time": "19:00",
          "title": "US CPI release (BLS) (Consumer Price Index for October 2026)",
          "source_url": "https://www.bls.gov/schedule/news_release/", "known_at": "2026-11-01T00:00:00+00:00",
          "details": {"release": "US_CPI"}}


def _bars() -> list[Bar]:
    """Weekday bars from 1 Apr 2026, flat, with a 1 % gap up (range 2 %) on each past RBI day."""
    out, price, day = [], 24000.0, date(2026, 4, 1)
    while day < NOW.date():
        if day.weekday() < 5:
            ts = datetime.combine(day, datetime.min.time(), IST)
            if day.isoformat() in PAST_RBI:
                out.append(Bar(ts, price * 1.01, price * 1.015, price * 0.995, price * 1.01, 1.0))
                price *= 1.01
            else:
                out.append(Bar(ts, price, price, price, price, 1.0))
        day += timedelta(days=1)
    return out


NEWS = {"store_status": "OK", "events": [
    {"event_type": "POLICY", "status": "DEVELOPING", "credibility": "REPORTED", "severity": "HIGH",
     "first_seen_at": "2026-11-13T04:15:00+00:00", "unverified_breaking": True,
     "evidence": [{"title": "Report: RBI may cut rates early", "url": "https://example.invalid/a"}]},
    {"event_type": "POLICY", "status": "CONFIRMED", "credibility": "OFFICIAL", "severity": "HIGH",
     "first_seen_at": "2026-11-13T03:00:00+00:00",
     "evidence": [{"title": "RBI press release on liquidity", "url": "https://example.invalid/b"}]},
    {"event_type": "OTHER", "status": "CONFIRMED", "credibility": "REPORTED", "severity": "LOW",
     "first_seen_at": "2026-11-10T03:00:00+00:00", "evidence": [{"title": "Old story before entry"}]}]}


@pytest.fixture()
def inputs(tmp_path):
    events_dir = tmp_path / "events"
    events_dir.mkdir()
    (events_dir / "bls_schedule.json").write_text(json.dumps({"source": "bls_schedule", "events": [CPI_US]}))
    cal = tmp_path / "event_calendar.yaml"
    cal.write_text(CALENDAR)
    seen_iv = []

    def iv_before(sym, day):
        seen_iv.append((sym, day))
        return 13.0
    body = rd.inputs(["NIFTY"], EXPIRY, ENTRY, NOW, daily_bars=lambda _s: _bars(), news=lambda _s: NEWS,
                     iv_before=iv_before, cfg=CFG, events_dir=events_dir, calendar_path=cal)
    return body, seen_iv


def _condor() -> list[sm.Leg]:
    at = NOW - timedelta(seconds=10)
    return [sm.Leg("PE", "SELL", 60.0, 75, 1, 24700.0, EXPIRY, quote=sm.Quote(60.0, at)),
            sm.Leg("PE", "BUY", 25.0, 75, 1, 24500.0, EXPIRY, quote=sm.Quote(25.0, at)),
            sm.Leg("CE", "SELL", 55.0, 75, 1, 25500.0, EXPIRY, quote=sm.Quote(55.0, at)),
            sm.Leg("CE", "BUY", 20.0, 75, 1, 25700.0, EXPIRY, quote=sm.Quote(20.0, at))]


def test_the_read_splits_scheduled_happened_history_and_news(inputs):
    body, seen_iv = inputs
    assert body["contract"] == er.CONTRACT and body["information_only"] is True
    nifty = body["symbols"]["NIFTY"]
    assert nifty["state"] == "OK" and nifty["unread"] == []
    assert [(e["date"], e["key"]) for e in nifty["scheduled"]] == [("2026-11-18", "US_CPI"), ("2026-11-20", "IN_RBI_MPC")]
    assert nifty["scheduled"][0]["time"] == "19:00"                       # the store row's release time is kept
    rbi = nifty["history"]["IN_RBI_MPC"]
    assert rbi["n"] == 4 and rbi["median_abs_gap_pct"] == 1.0 and rbi["median_range_pct"] == 2.0
    assert nifty["history"]["US_CPI"] == {"n": 0}                         # nothing measured: said as n 0, no figure
    [cpi] = nifty["happened"]
    assert cpi["key"] == "IN_CPI" and cpi["close_before"] == pytest.approx(24000 * 1.01 ** 4)
    assert cpi["atm_iv_before"] == 13.0 and seen_iv == [("NIFTY", date(2026, 11, 12))]
    assert [n["official"] for n in nifty["news"]["events"]] == [False, True, False]


def test_reaction_session_follows_the_release_time():
    days = [date(2026, 11, d) for d in (16, 17, 18, 19, 20)]
    close = datetime.strptime("15:30", "%H:%M").time()
    assert er.reaction(days, date(2026, 11, 18), datetime.strptime("10:00", "%H:%M").time(), close)[:2] == (1, [2])
    assert er.reaction(days, date(2026, 11, 18), datetime.strptime("19:00", "%H:%M").time(), close)[:2] == (2, [3])
    prev, window, basis = er.reaction(days, date(2026, 11, 18), None, close)
    assert (prev, window) == (1, [2, 3]) and "release time not stored" in basis


def test_each_strategy_gets_scheduled_breaking_historical_and_confirmed_lines(inputs):
    body, _ = inputs
    legs = _condor()
    quote = sm.Quote(SPOT, NOW - timedelta(seconds=5))
    out = er.context(what="iron condor", underlying="NIFTY", legs=legs, quote=quote, now=NOW, index=True,
                     entry_at=ENTRY, expiry=EXPIRY, inputs=body["symbols"]["NIFTY"], cfg=CFG, iv_now=14.2)
    assert out["state"] == "ok" and out["information_only"] is True
    us, rbi = out["scheduled"]
    assert (us["gap_pct"], us["gap_basis"]) == (1.5, "house size")
    assert (rbi["gap_pct"], rbi["gap_basis"]) == (1.0, "median of 4 past")
    want = sm.stress(legs, quote, NOW, index=True, moves_pct=[], iv_shifts_points=[], gaps_pct=[1.0, -1.0], cfg=CFG)
    by = {g["gap_pct"]: g["change"] for g in want["gaps"]}
    assert rbi["scenario"]["up"] == by[1.0] and rbi["scenario"]["down"] == by[-1.0]
    assert rbi["line"] == (f"RBI MPC policy decision 20 Nov: a 1% gap = {rupees(by[-1.0], signed=True)} down, "
                           f"{rupees(by[1.0], signed=True)} up on this iron condor (median of 4 past)")
    assert "modelled" in out["note"] and "never a block" in out["note"]
    [hist] = out["historical"]
    assert hist["n"] == 4 and "(4 events)" in hist["line"] and "median gap 1%" in hist["line"]
    words = [b["line"] for b in out["breaking"]]
    assert words == ["Reported, not confirmed: Report: RBI may cut rates early (seen 13 Nov 09:45)",
                     "Official: RBI press release on liquidity (seen 13 Nov 08:30)"]
    assert all("Old story" not in w for w in words)                       # before entry: not breaking for it
    assert out["breaking_scenario"]["line"].startswith("If this news moves it, a 1.5% gap = ")
    cpi = next(m for m in out["market_confirmed"] if m["name"] == "India CPI inflation release")
    assert cpi["move_pct"] == round((SPOT / (24000 * 1.01 ** 4) - 1) * 100, 2)
    assert "ATM IV 13.0% before, 14.2% now" in cpi["line"]
    text = " ".join(out["lines"]).lower()
    assert all(word not in text for word in ("benefit", "gain from", "helps", "profit from", "block"))


def test_an_unread_event_source_is_never_no_event():
    out = er.context(what="iron condor", underlying="NIFTY", legs=_condor(), quote=sm.Quote(SPOT, NOW), now=NOW,
                     index=True, entry_at=None, expiry=EXPIRY, inputs={"reason": "the event read could not be reached"},
                     cfg=CFG)
    assert out["state"] == "unavailable" and out["lines"] == [] and "could not be reached" in out["reason"]
    empty = er.context(what="iron condor", underlying="NIFTY", legs=_condor(), quote=sm.Quote(SPOT, NOW), now=NOW,
                       index=True, entry_at=None, expiry=EXPIRY, cfg=CFG,
                       inputs={"state": "PARTIAL", "unread": ["day bars: no stored day bars"], "scheduled": [],
                               "news": {"state": "UNAVAILABLE", "reason": "not set up", "events": []}})
    assert empty["lines"][0] == "No scheduled event in the sources read before the 24 Nov expiry (some sources were not read)"
    assert "news: not set up" in empty["unread"]


def test_the_desk_strategy_card_shows_the_event_risk_lines(inputs):
    body, _ = inputs
    idea = {"template": "IRON_CONDOR", "underlying": "NIFTY", "expiry": EXPIRY.isoformat(), "spot": SPOT, "iv": 0.142,
            "priced_at": (NOW - timedelta(seconds=10)).isoformat(), "_legs": _condor()}

    async def event_inputs(root, expiry):
        assert (root, expiry) == ("NIFTY", EXPIRY)
        return body["symbols"]["NIFTY"]
    risk = asyncio.run(live.risk_of(idea, NOW, event_inputs, CFG, None))
    assert risk["state"] == "ok" and any(s["key"] == "IN_RBI_MPC" for s in risk["scheduled"])
    assert all(" up on this iron condor (" in s["line"] for s in risk["scheduled"])
    lines = card_mod.event_lines({"event_risk": risk, "events": {"state": "EVENT_IN_WINDOW", "events": []}})
    assert lines and lines[0].startswith("US CPI release 18 Nov: a 1.5% gap = ") and lines[0].endswith("(house size)")
    # owner 16 Nov 2026 / T-4070: a long line is wrapped at a word onto the next line, never cut with an ellipsis
    wrapped = card_mod._flat(lines)
    assert all(len(x) <= card_mod.LINE_MAX for x in wrapped) and " ".join(wrapped) == " ".join(lines)
    assert not any("…" in x for x in wrapped)


def test_the_event_risk_route_reads_once_for_the_named_underlyings(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from ideas import forward_events_router as fr
    seen = {}

    def fake_inputs(names, end, start, at, **kw):
        seen.update(names=names, end=end, start=start, at=at, bars=kw["daily_bars"]("NIFTY 50"))
        return {"contract": er.CONTRACT, "symbols": {}}

    class Store:
        @staticmethod
        def daily_bars(key):
            return [key]
    monkeypatch.setattr(rd, "inputs", fake_inputs)
    monkeypatch.setattr(rd, "news_reader", lambda at: None)
    app = FastAPI()
    app.include_router(fr.build_router(None, idea_store=Store(), now=lambda: NOW))
    client = TestClient(app)
    ok = client.get("/api/ideas/event-risk", params={"symbols": "nifty,SBIN", "until": "2026-11-24",
                                                     "since": "2026-11-12T09:30:00+05:30"})
    assert ok.status_code == 200 and ok.json()["contract"] == er.CONTRACT
    assert seen == {"names": ["NIFTY", "SBIN"], "end": EXPIRY, "start": ENTRY, "at": NOW, "bars": ["NIFTY 50"]}
    naive = client.get("/api/ideas/event-risk", params={"until": "2026-11-24", "since": "2026-11-12T09:30:00"})
    assert naive.status_code == 400
