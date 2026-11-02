"""T-2402 / T-1429 (owner 2 Nov 2026: "alerts reach half an hour or an hour later - we are losing daily").

Live 2 Nov (inbox, 500 rows): staged exits and activations of symbols already armed reached the Desk p50 7 s after their
bar close; the 5-minute option lane p50 11-21 s; but a staged symbol's FIRST sight (WATCHLIST / APPROACHING / IDEA /
ENTRY_MISSED) p50 70-128 s and p90 25-109 min (MARICO 178 min, HAVELLS 166 min: the whole morning replayed in one
second when the symbol finally got a contract). Causes fixed here, each test failing on the old code:

* the strike probe judged a screen symbol's strike on an EXPIRED cached copy of its last quote (a visit a minute after
  the quote landed: 'option chain is stale (61s old)'), refusing the liquid rule strike and flipping to a farther one or
  to none, pass after pass; and a quote still coming waited for the symbol's next visit, which found it expired again;
* the screen lane sorted an overdue symbol after every near one, so on a busy day it waited hours;
* nothing measured bar close -> Desk per alert across restarts; a late heads-up looked fresh.

Fixed clock, SIMULATED quotes and bars (fake_kite); no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timedelta, timezone

from ideas import clock as clk
from ideas import inbox as inbox_module
from ideas.ideas import liquidity
from ideas.ideas import staged as staged_mod
from ideas.ideas.lifecycle import Idea
from ideas.ideas.params import load_params
from ideas.ideas.pacing import PassTuning
from ideas.ideas.series import IST
from ideas.ideas.staged import NO_LIQUID_STRIKE, choose_staged_contract
from ideas.ideas.store import IdeaStore
from ideas.tests.fake_kite import SESSION, at_ist, build_service
from ideas.tests.test_t2013_strike_liquidity import LIMITS, MON_19, NOW, chain, quote

UTC = timezone.utc
REAL_REASON = liquidity.strike_liquidity_reason   # conftest stubs it per test; this module judges real quotes
BY = {c.tradingsymbol: c for c in chain()}


# ── the strike probe never decides on an expired copy ────────────────────────────────────────────────────────────────
def _probe(answers: dict, monkeypatch):
    from types import SimpleNamespace

    from ideas.ideas import monitor
    from ideas.ideas.service import IdeasService
    monkeypatch.setattr(liquidity, "strike_liquidity_reason", REAL_REASON)
    monkeypatch.setattr(monitor, "option_quality", lambda: LIMITS)
    real = liquidity.build_quote
    monkeypatch.setattr(liquidity, "build_quote", lambda c, k, limits, now=None: real(c, k, limits, NOW))

    async def option_quotes(contracts):
        return {c["tradingsymbol"]: answers[c["tradingsymbol"]] for c in contracts}
    fake = SimpleNamespace(_strike_quotes=option_quotes, state={}, clock=lambda: NOW)
    plans = [("SIMSTOCK", "SIMSTOCK", SimpleNamespace(atr=16.0), [], [("CE", 509.5)], None)]
    liq = asyncio.run(IdeasService._strike_liquidity(fake, plans, {"SIMSTOCK": chain()}, MON_19, load_params(), [],
                                                     frozenset()))
    pick = choose_staged_contract(chain(), 509.5, "CE", MON_19, 16.0, load_params()["staged"], False, liq["SIMSTOCK"])
    return pick, fake.state["strike_liquidity"]["refused"]


def _expired(c, age_s: float) -> tuple[dict, None]:
    body, _ = quote(c, age_s=age_s)
    return {**body, "cache_read": {"read": "STALE_CACHE", "age_s": age_s}}, None


def test_an_expired_copy_of_the_rule_strike_is_pending_not_a_flip_to_another_strike(monkeypatch):
    """HAVELLS 2 Nov: 1040 CE withdrawn and 1030 CE posted a minute apart, the morning replayed at 12:31. Here the rule
    strike's quote is a 61 s old cached copy (a fresh read is on its way), the next strike's a fresh read."""
    answers = {c.tradingsymbol: quote(c) for c in chain()}
    answers["SIMSTOCK26OCT510CE"] = _expired(BY["SIMSTOCK26OCT510CE"], 61)   # the rule strike
    pick, refused = _probe(answers, monkeypatch)
    assert pick is None                                          # old: SIMSTOCK26OCT500CE (refused 510 as 'stale')
    assert refused["SIMSTOCK CE"]["reason"] == staged_mod.QUOTE_PENDING != NO_LIQUID_STRIKE
    assert refused["SIMSTOCK CE"]["tried"] == [{"tradingsymbol": "SIMSTOCK26OCT510CE", "reason": "quote still coming"}]


def test_a_fresh_read_still_decides_and_a_thin_fresh_strike_still_walks(monkeypatch):
    answers = {c.tradingsymbol: quote(c) for c in chain()}
    assert _probe(answers, monkeypatch)[0].tradingsymbol == "SIMSTOCK26OCT510CE"
    answers["SIMSTOCK26OCT510CE"] = quote(BY["SIMSTOCK26OCT510CE"], oi_lots=86)   # fresh and thin: a real refusal, walk on
    assert _probe(answers, monkeypatch)[0].tradingsymbol == "SIMSTOCK26OCT500CE"
    assert liquidity.stale_copy(answers["SIMSTOCK26OCT500CE"]) is False and liquidity.stale_copy(None) is False


def test_await_background_waits_only_for_batches_in_flight_and_never_starts_one():
    async def run():
        liquidity._FLIGHTS.clear()
        assert await liquidity.await_background(["X26NOV100CE"], 1.0) == 0      # nothing in flight: no wait, no call
        done = asyncio.Event()

        async def load(flight):
            await done.wait()
            return {}
        tasks, _ = liquidity._FLIGHTS.join(["X26NOV100CE"], load)
        waiter = asyncio.create_task(liquidity.await_background(["x26nov100ce"], 5.0))
        await asyncio.sleep(0)
        assert not waiter.done()
        done.set()
        assert await waiter == 1 and tasks[0].done()
    asyncio.run(run())


# ── the second look: a pending strike is decided in the SAME pass ────────────────────────────────────────────────────
def test_a_quote_still_coming_is_decided_at_the_lane_end_of_the_same_pass(tmp_path, monkeypatch):
    service, kite, names = build_service(tmp_path, symbols=10, watch=2, scale=100.0, monkeypatch=monkeypatch)
    kite.breakout = {3}
    kite.prices = {names[2]: 101.5}                       # S002 beyond its previous-day high: in the screen lane
    service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0)
    asked, waited, landed = [], [], {"yes": False}

    async def strike_quotes(contracts):                    # the no-wait probe: 'coming' until its batch has landed
        asked.append(sorted(c["tradingsymbol"] for c in contracts))
        if landed["yes"]:
            return {}
        return {c["tradingsymbol"].upper(): (None, liquidity.QUOTE_COMING) for c in contracts}

    async def await_background(symbols, timeout):
        waited.append((sorted(symbols), timeout))
        landed["yes"] = True
        return 1
    service._strike_quotes = strike_quotes
    monkeypatch.setattr(liquidity, "await_background", await_background)
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    stored = service.store.ideas(None, 5000, SESSION.isoformat(), False, 0, "none")
    assert any(i["symbol"] == names[2] for i in stored), stored   # old: none this pass (QUOTE_PENDING, next visit)
    view = service.state["timeliness"]
    assert view["strike_second_look"] >= 1 and view["strike_second_look_resolved"] >= 1, view
    assert waited and all(0 < t <= 3.5 for _, t in waited)       # bounded by SECOND_LOOK_WAIT_S
    assert len(asked) >= 2                                        # judged again on the landed quote


def test_no_second_look_when_nothing_is_pending(tmp_path, monkeypatch):
    service, kite, names = build_service(tmp_path, symbols=10, watch=2, scale=100.0, monkeypatch=monkeypatch)
    kite.breakout = {3}
    kite.prices = {names[2]: 101.5}
    service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0)
    waited = []

    async def await_background(symbols, timeout):
        waited.append(symbols)
        return 0
    monkeypatch.setattr(liquidity, "await_background", await_background)
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert waited == [] and service.state["timeliness"]["strike_second_look"] == 0


# ── the screen lane bounds every symbol's wait ───────────────────────────────────────────────────────────────────────
def test_an_overdue_symbol_is_not_parked_behind_every_near_one(tmp_path, monkeypatch):
    service, _, names = build_service(tmp_path, symbols=8, watch=0, monkeypatch=monkeypatch)
    service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0)   # cold_refresh_s 900
    targets = [(n, i + 1, n) for i, n in enumerate(names)]
    now = clk.monotonic()
    service._staged_seen = {n: now - 20.0 for n in names}
    service._staged_seen["S007"] = now - 7200.0                  # far from its level, unchecked for 2 h
    distance = {n: (0.1 if n != "S007" else 3.0) for n in names}
    _, screen = service._fast_lanes(targets, [], distance, True)
    assert [t[0] for t in screen][0] == "S007"                   # old: last, after all seven near symbols
    assert len(screen) == 8
    service._staged_seen["S007"] = now - 60.0                    # checked a minute ago and far: not due
    _, screen = service._fast_lanes(targets, [], distance, True)
    assert "S007" not in [t[0] for t in screen]


# ── bar close -> Desk on every row, per group, across restarts ────────────────────────────────────────────────────────
DAY = date(2026, 11, 2)


def at2(hm: str, s: int = 0) -> datetime:
    return datetime.combine(DAY, time.fromisoformat(hm), IST) + timedelta(seconds=s)


def _row(store, event_id, kind, bar: datetime, got: datetime, category="OPTION_IDEA", idea_id=None, monkeypatch=None):
    monkeypatch.setattr(inbox_module, "_now", lambda: got.astimezone(UTC).isoformat())
    return store.inbox.accept(event_id=event_id, source="IDEAS", category=category, title=kind, message=kind,
                              payload={"event_type": kind, "idea_id": idea_id}, symbol="SIM", event_at=bar.isoformat(),
                              status="ALERT_ONLY")


def test_every_row_carries_its_latency_and_the_session_summary_survives_a_restart(tmp_path, monkeypatch):
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    with store.connect() as conn:
        conn.execute("INSERT INTO ideas (idea_id, mode, kind, symbol, side, family, status, payload_json)"
                     " VALUES ('i1','LIVE','OPTION','SIM','BUY','STAGED_BREAKOUT','ACTIVE','{}')")
    row = _row(store, "e1", "ACTIVATED", at2("10:00"), at2("10:00", 7), idea_id="i1", monkeypatch=monkeypatch)
    assert inbox_module.latency_seconds(row["received_at"], row["event_at"]) == 7.0   # the field /api/ideas/inbox adds
    _row(store, "e2", "WATCHLIST", at2("09:45"), at2("12:31", 20), category="WATCHLIST", idea_id="i1",
         monkeypatch=monkeypatch)                                       # HAVELLS-like: 166 min
    _row(store, "e3", "STOP_HIT", at2("11:00"), at2("11:00", 6), idea_id="i1", monkeypatch=monkeypatch)
    _row(store, "e4", "TRACKING_ENDED", at2("15:15"), at2("18:33"), idea_id="i1", monkeypatch=monkeypatch)
    _row(store, "e0", "ACTIVATED", at2("10:00") - timedelta(days=3), at2("10:00", 9) - timedelta(days=3),
         idea_id="i1", monkeypatch=monkeypatch)                          # an earlier session: not today's
    from types import SimpleNamespace

    from ideas.ideas.service import IdeasService
    fake = SimpleNamespace(store=store, sessions=None, tuning=PassTuning(), clock=lambda: at2("12:40"))
    view = IdeasService.alert_latency_view(fake, at2("12:40"))
    assert view["state"] == "OK" and view["session"] == "2026-11-02" and view["in_session"] is True
    assert view["all"]["events"] == 3                                   # the sweep row is left out
    assert view["groups"]["staged notice"]["max_seconds"] == 9980.0
    assert view["groups"]["staged entry"]["p50_seconds"] == 7.0 and view["groups"]["exit"]["events"] == 1
    assert view["worst"][0]["event_type"] == "WATCHLIST" and view["all"]["within_target_pct"] == 66.7
    night = IdeasService.alert_latency_view(fake, at2("21:00"))         # off-market: the same session, labelled
    assert night["session"] == "2026-11-02" and night["in_session"] is False and night["all"]["events"] == 3


def test_a_late_early_notice_says_how_late(tmp_path, monkeypatch):
    from ideas import aiad_validation
    monkeypatch.setattr(aiad_validation, "submit_idea", lambda *a, **k: None)
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()

    def watch(idea_id: str, hm: str) -> Idea:
        contract = {"tradingsymbol": f"{idea_id}26NOV100CE", "instrument_token": 7, "expiry": "2026-11-24",
                    "exchange": "NFO", "label": "SIM 100 CE", "display_name": "SIM 100 CE", "option_type": "CE",
                    "lot_size": 100, "strike": 100.0, "underlying": "SIM", "strike_display": "100",
                    "expiry_display": "24 Nov 2026"}
        idea = Idea(idea_id=idea_id, kind="OPTION", symbol=idea_id, side="BUY", family="STAGED_BREAKOUT",
                    horizon="OPTION", entry=0.0, entry_at=at2(hm), stop=0.0, targets=[], reasons=["SIMULATED"],
                    opened_session=DAY, contract=contract, status="WATCH_ONLY")
        idea.emit("WATCHLIST", at2(hm), None, level=100.0, spot=100.6, reasons=["above previous-day high (SIMULATED)"])
        return idea
    late, fresh = watch("LATE", "09:45"), watch("FRESH", "12:30")
    store.save_ideas([late, fresh], screen=None, detected_at=at2("12:31"), live_session=DAY)
    rows = {r["payload"]["idea_id"]: r for r in store.inbox.items(limit=50)}
    assert "LATE 166 min" in rows["LATE"]["title"]                     # old: shown like a fresh heads-up
    assert rows["LATE"]["payload"]["late_notice"]["minutes"] == 166.0
    assert "LATE" not in rows["FRESH"]["title"] and "late_notice" not in rows["FRESH"]["payload"]


def test_the_inbox_read_returns_each_rows_latency(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from ideas.api import create_app
    from ideas.tests.test_runtime import make_settings
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    _row(store, "e1", "STOP_HIT", at2("11:00"), at2("11:00", 6), monkeypatch=monkeypatch)
    with TestClient(create_app(settings)) as client:
        items = client.get("/api/ideas/inbox").json()["items"]
    assert [(i["event_id"], i["latency_s"]) for i in items] == [("e1", 6.0)]   # old: no latency on the row
