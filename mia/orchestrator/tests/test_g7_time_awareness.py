"""G7 (time-awareness audit, docs/designs/time-awareness-audit.md, 24 Oct 2026): ideas, context, plan, labels.

Every decision here reads the one session owner (market_schedule) on a fixed clock; each test fails on the old code:
  #15 the daily scan took today's day bar at the 15:35 official close, before the CM post-close (15:50-16:00) settled;
  #14 the NIFTY / BANKNIFTY context was STALE all weekend (age > 180 s), so staged NIFTY labels read UNAVAILABLE and the
      Desk said "Market Insight is stale", and every Desk read refetched Insight every 15 s off-market;
  #21 ACTIVE ideas got no exit tracking in the closing auction (15:15-15:40, F&O still trades);
  #25 Muhurat / weekend labels: staged opening range max() of [] raised, PRE_OPEN from a literal 08:00, the plan said
      "set at 09:30" on a Saturday, the recap showed from a 15:30 literal, Friday's bias was "not today" on Saturday;
   5  the U3 notice time was a time(15, 15) literal;
   6  batch health read an UNKNOWN calendar day as "not a trading day".
"""
from __future__ import annotations

import asyncio
import copy
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from orchestrator import clock as clk
from orchestrator.clock import IST

THU, FRI, SAT = date(2026, 10, 22), date(2026, 10, 23), date(2026, 10, 24)
MUHURAT = date(2026, 11, 8)
UTC = timezone.utc


def at(day: date, h: int, m: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, h, m, tzinfo=IST)


# ── #15 daily scan target ─────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("now,want", [
    (at(THU, 15, 36), date(2026, 10, 21)),   # old: THU (official close known 15:35) - the post-close still trades
    (at(THU, 16, 0), date(2026, 10, 21)),    # CM post-close ends 16:00; + 300 s settle
    (at(THU, 16, 6), THU),                   # day bar final
    (at(SAT, 10, 0), FRI),
])
def test_last_completed_session_waits_for_the_final_day_bar(now, want):
    from orchestrator.ideas.service import IdeasService
    from orchestrator.session import MarketSessionEngine
    assert IdeasService.last_completed_session(SimpleNamespace(sessions=MarketSessionEngine()), now) == want


# ── #14 market context off-market ─────────────────────────────────────────────────────────────────────────────────

def _analytics(stamp: datetime, source: str = "KITE_CLOSED") -> dict:
    return {"spot_price": 25000.0, "timestamp": stamp.isoformat(), "source": source, "atm_strike": 25000}


def test_last_session_data_is_the_last_close_not_stale_off_market():
    from orchestrator import market_context as mc
    cfg = copy.deepcopy(mc.DEFAULTS)
    weekend = mc.build_context("NIFTY", _analytics(at(FRI, 15, 30)), {}, None, None, None, cfg, now=at(SAT, 12))
    assert weekend["stale"] is False and weekend["market_closed"] is True and weekend["stale_reason"] is None
    assert weekend["closed_label"].startswith("Market closed: last close data")
    older = mc.build_context("NIFTY", _analytics(at(THU, 15, 30)), {}, None, None, None, cfg, now=at(SAT, 12))
    assert older["stale"] is True and older["market_closed"] is False          # not the last session's data
    in_session = mc.build_context("NIFTY", _analytics(at(FRI, 10, 0), "KITE_LIVE"), {}, None, None, None, cfg,
                                  now=at(FRI, 11, 0))
    assert in_session["stale"] is True and in_session["market_closed"] is False   # the age rule in session
    before_open = mc.build_context("NIFTY", _analytics(at(THU, 15, 30)), {}, None, None, None, cfg,
                                   now=at(FRI, 9, 5))
    assert before_open["stale"] is True                                          # pre-open: prices move again


def test_a_settled_answer_is_served_from_the_cache_without_a_new_insight_read():
    from orchestrator import market_context as mc
    cfg = copy.deepcopy(mc.DEFAULTS)
    cfg["cache_seconds"] = 15
    svc = mc.MarketContext(cfg, client_factory=lambda timeout: None)
    calls = []

    async def fetch(symbol):
        calls.append(symbol)
        return mc.build_context(symbol, _analytics(at(FRI, 15, 30)), {}, None, None, None, cfg, now=clk.now())
    svc._fetch = fetch

    async def run():
        first = await svc.get("NIFTY")
        svc._cache["NIFTY"] = (clk.monotonic() - 600, svc._cache["NIFTY"][1])    # far past cache_seconds
        again = await svc.get("NIFTY")
        quick = await svc.get("NIFTY", wait=False)
        return first, again, quick
    with clk.use(clk.ManualClock(at(SAT, 12))):
        first, again, quick = asyncio.run(run())
    assert calls == ["NIFTY"]                     # old: a second Insight read once cache_seconds passed
    assert again["market_closed"] is True and again["stale"] is False and "refreshing" not in quick


# ── #14 NIFTY context card labels and the Desk insight checks ────────────────────────────────────────────────────

def _staged_nifty(day: date) -> dict:
    return {"idea_id": "x", "status": "ACTIVE", "family": "STAGED_BREAKOUT", "symbol": "NIFTY",
            "contract": {"option_type": "CE", "underlying": "NIFTY"}, "opened_session": day.isoformat()}


def test_weekend_nifty_context_keeps_its_label_with_the_closed_market_basis():
    from orchestrator import nifty_context
    context = {"as_of": at(FRI, 15, 14).isoformat(), "integrity": {"status": "PASS"},
               "summary": {"bias": "BULLISH"}}
    out = nifty_context.assemble(context, [_staged_nifty(FRI)], None, at(SAT, 12), stale_after_seconds=60)
    assert out["stale"] is False and out["market_closed"] is True
    label = out["staged_nifty_ideas"][0]["context"]
    assert label["agreement"] == nifty_context.AGREES and "market closed" in label["why"]   # old: UNAVAILABLE, stale
    live = nifty_context.assemble(context, [_staged_nifty(FRI)], None, at(FRI, 15, 20), stale_after_seconds=60)
    assert live["stale"] is True and live["staged_nifty_ideas"][0]["context"]["agreement"] == nifty_context.UNAVAILABLE


def test_the_pre_break_notice_starts_at_the_schedule_index_freeze():
    from orchestrator import nifty_context
    assert nifty_context.pre_break_notice(at(FRI, 15, 14), 1) is None
    notice = nifty_context.pre_break_notice(at(FRI, 15, 16), 1)
    assert notice["kind"] == "PRE_WEEKEND" and notice["text"].startswith("15:15:")
    assert not hasattr(nifty_context, "PRE_BREAK_NOTICE_AT")                      # the literal is gone


def test_desk_insight_checks_use_the_last_close_data_labelled():
    from orchestrator import desk_watch
    ctx = {"available": True, "live": False, "stale": False, "market_closed": True, "source": "KITE_CLOSED",
           "closed_label": "Market closed: last close data (Fri 23 Oct 15:30 IST)", "as_of": at(FRI, 15, 30).isoformat(),
           "pcr": {"value": 1.2, "band": "BULLISH", "bias": "BULLISH"}}
    out = desk_watch.insight_checks(desk_watch.CALLS, ctx, None, None)
    assert out["items"] and out["closed_label"].startswith("Market closed")      # old: "not live ... not used"
    assert "reason" not in out


# ── #21 closing-auction exit tracking ────────────────────────────────────────────────────────────────────────────

def test_exits_only_keeps_stored_open_ideas_only():
    from orchestrator.ideas.service import exits_only
    ideas = [SimpleNamespace(idea_id="open"), SimpleNamespace(idea_id="new")]
    assert [i.idea_id for i in exits_only(ideas, frozenset({"open"}))] == ["open"]
    assert exits_only(ideas, None) == ideas


def _window_service(session: str):
    from orchestrator.ideas.service import IdeasService
    from orchestrator.ideas.pacing import PassTuning
    from orchestrator.session import MarketSessionEngine
    service = IdeasService.__new__(IdeasService)
    service.sessions = SimpleNamespace(current_session=lambda now: SimpleNamespace(value=session),
                                       schedule=MarketSessionEngine().schedule)
    service.tuning = PassTuning()
    return service


def test_the_exit_window_is_the_closing_auction_and_one_slow_interval_after_the_fo_close():
    assert _window_service("CLOSING_AUCTION")._exit_window(at(THU, 15, 20)) is True
    post = _window_service("POST_MARKET")
    assert post._exit_window(at(THU, 15, 41)) is True                              # the bar ending at 15:40 is read
    assert post._exit_window(at(THU, 15, 46)) is False
    assert _window_service("CLOSED")._exit_window(at(SAT, 12)) is False
    assert _window_service("ACTIVE")._exit_window(at(THU, 11)) is False            # live passes, not exits-only


def test_a_closing_auction_pass_tracks_only_open_staged_ideas(tmp_path, monkeypatch):
    from orchestrator.ban_list import BanListStore
    from orchestrator.ideas.pacing import PassTuning
    from orchestrator.tests.fake_kite import SESSION, at_ist, build_service
    from orchestrator.ideas import service as service_module
    service, kite, names = build_service(tmp_path, symbols=8, watch=4, scale=100.0, monkeypatch=monkeypatch)
    real = service_module.load_params()   # the lifecycle alone: the T-1006 loss filters have their own test
    monkeypatch.setattr(service_module, "load_params", lambda: {**real, "staged": {**real["staged"],
                                                                                   "loss_filters": {"mode": "off"}}})
    service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0, quote_screen=False)
    store = BanListStore(tmp_path / "ban.sqlite3")
    store.initialize()
    store.set_ban_list([], as_of=SESSION, source="NSE")
    service.ban_list = store
    kite.breakout = {1}
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:20").astimezone(UTC)))
    stored = service.store.ideas(None, 5000, SESSION.isoformat(), False, 0, "none")
    active = {i["symbol"] for i in stored if i["status"] == "ACTIVE"}
    assert active == {names[0]}, f"the fixture must leave one ACTIVE staged idea: {[(i['symbol'], i['status']) for i in stored]}"
    before = {i["idea_id"] for i in stored}
    kite.breakout = {1, 2}                       # another underlying moves: no new idea may come from it
    mark = kite.count
    service.sessions.session = "CLOSING_AUCTION"
    asyncio.run(service.fast_pass(at_ist(SESSION, "15:20").astimezone(UTC)))
    assert service.state["timeliness"]["fast_universe"] == 1                      # old: no pass at all (returned 0)
    asked = {r[0] for r in kite.requests[mark:] if r[0] < 100_000}
    assert asked == {1}
    after = {i["idea_id"] for i in service.store.ideas(None, 5000, SESSION.isoformat(), False, 0, "none")}
    assert after == before
    status = {i["idea_id"]: i["status"] for i in service.store.ideas(None, 5000, SESSION.isoformat(), False, 0, "none")}
    assert "ACTIVE" not in status.values()       # its exit was tracked in the closing auction (old: still ACTIVE)


# ── #25 Muhurat staged times, session mode, plan labels ──────────────────────────────────────────────────────────

def test_the_staged_opening_range_comes_from_the_schedule_and_never_raises():
    from orchestrator.ideas import staged
    from orchestrator.ideas.series import Bar
    assert staged.opening_range_end(THU) == at(THU, 9, 45)
    prev = SimpleNamespace(high=100.0, low=90.0)
    late = [Bar(at(THU, 10, 0) + timedelta(minutes=i), 101.0, 101.5, 100.8, 101.2, 1000) for i in range(30)]
    # gapped above the previous high with no bar in the opening range: old code max([]) -> ValueError
    assert staged.find_watch("S", prev, late, "CE", {**staged.staged_defaults(), "gap_level": "opening_range"}) is None
    assert staged.special_session_skip(MUHURAT) and staged.special_session_skip(THU) is None


def test_session_mode_pre_open_is_the_schedule_pre_open():
    from orchestrator import session_mode
    assert session_mode.mode(now=at(THU, 8, 30))["mode"] == "CLOSED"             # old: PRE_OPEN from 08:00
    assert session_mode.mode(now=at(THU, 9, 5))["mode"] == "PRE_OPEN"
    assert session_mode.mode(now=at(MUHURAT, 9, 30))["mode"] == "CLOSED"          # old: PRE_OPEN 08:00-14:05
    assert session_mode.mode(now=at(MUHURAT, 14, 10))["mode"] == "PRE_OPEN"


def test_plan_labels_follow_the_session_day():
    from orchestrator import premarket_plan as pp
    bias = {"as_of": at(FRI, 15, 0).isoformat(), "stale": False}
    weekend = pp.session_plan_block(bias, {"today": None, "history": []}, at(SAT, 10))
    assert weekend["bias"]["stale"] is False                                      # old: "from 2026-10-23, not today"
    assert weekend["reason"] == "no session today: no NIFTY plan"                 # old: "set at 09:30"
    monday = pp.session_plan_block(bias, {"today": None, "history": []}, at(date(2026, 10, 26), 8, 0))
    assert monday["bias"]["stale"] is True and "09:30" in monday["reason"]
    assert pp.no_plan_reason(MUHURAT).startswith("Special session")
    assert pp.recap_visible(at(THU, 15, 35)) is False                             # old: shown from 15:30
    assert pp.recap_visible(at(THU, 15, 41)) is True and pp.recap_visible(at(SAT, 10)) is True


# ── 6: an UNKNOWN calendar day is shown as unknown ───────────────────────────────────────────────────────────────

def test_batch_health_and_backtest_freshness_keep_unknown_days_unknown(tmp_path):
    from orchestrator import backtest_freshness, batch_health
    from orchestrator.tests import test_batch_health as tb
    s = tb.settings_for(tmp_path, [tb.job("market_events", "market_events.cli", max_retries=2)])
    snap = batch_health.build_snapshot(settings=s, state=tb.FAILED_STATE, events_config=tb.EVENTS_CONFIG,
                                       source_status=tb.SOURCES, ban_loaded=lambda d: False,
                                       is_trading_day=lambda d: None, today=tb.MONDAY, observed_at=tb.NOW)
    assert snap["ban_list"]["trading_day"] is None
    assert any(a["kind"] == "CALENDAR_UNVERIFIED" for a in snap["alerts"])
    (tmp_path / "run").mkdir()
    settings = tb.settings_for(tmp_path / "run", [tb.job(backtest_freshness.RUN_JOB, "m", timeout_seconds=60)])
    # Fri unknown, Thu a session: the newest expected run is Friday's (old: an unknown day was skipped)
    answer = {FRI: None, THU: True}
    got = backtest_freshness.expected_session(settings, at(SAT, 12), lambda d: answer.get(d, False))
    assert got == FRI
