"""T-514: a stock SELL idea is a cash short and is INTRADAY only.

Primary source (D-004, read 10 Oct 2026): SEBI circular SEBI/HO/MRD/MRD-PoD-3/P/CIR/2024/1 dated 5 Jan 2024
("Framework for Short Selling"), Annexure 3 clause 3 -- naked short selling is not permitted and every investor must
deliver at settlement -- enclosed in NSE Clearing circular NCL/CMPL/60221 (11 Jan 2024),
https://nsearchives.nseindia.com/content/circulars/CMPL60221.pdf. MarketMind models no securities borrow, so a cash
short idea squares off the same session; the square-off time comes from config (session schedule + broker rules),
never a literal in code or in these tests.

Synthetic bars and contexts only (SIMULATED test data); nothing reaches Kite or places orders."""
from datetime import date, datetime, time, timedelta

import pytest

import market_schedule
from orchestrator.ideas import cash_short
from orchestrator.ideas import scan as scan_mod
from orchestrator.ideas import simulate as sim
from orchestrator.ideas.equity import DailyContext
from orchestrator.ideas.lifecycle import HORIZONS, close_session_equity, open_idea, positional_followup
from orchestrator.ideas.messages import render
from orchestrator.ideas.params import load_params
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.ranking import top_view

# T-871: the live Equity section offers no SELL (ideas.yaml equity.allow_sell false); the cash-short rules below still
# govern the research path (backtest, allow_sell True) and any SELL idea stored before T-871, so they run with it on
PARAMS = (lambda p: dict(p, equity=dict(p["equity"], allow_sell=True)))(load_params())
ON = dict(PARAMS, equity=dict(PARAMS["equity"], positional_followup_on_flash_stop=True))
D1, D2 = date(2026, 10, 8), date(2026, 10, 9)   # two CAS-era trading sessions (Thu, Fri)
ENTRY, STOP, TARGET = 500.0, 515.0, 485.0


def ctx(session=date(2026, 10, 7), **overrides) -> DailyContext:
    # daily downtrend (EMA20 < EMA50 < EMA200, price below EMA50 and HH20): a SELL positional follow-up would qualify
    base = dict(symbol="S", session=session, open=505, high=506, low=499, close=500, volume=1000, ema9=502,
                ema20=510, ema50=520, ema200=560, rsi=40, atr=8, macd_hist=-1, volume_ratio=1.0, avg_volume20=1000,
                turnover_cr=50, hh20=530, hh50=540, hh252=600, ll20=470, ll50=440, low3=495, high3=510, ret20=-0.05,
                sessions=300)
    base.update(overrides)
    return DailyContext(**base)


def bar(day: date, n: int, o, h, l, c) -> Bar:
    return Bar(datetime.combine(day, time(9, 15), IST) + timedelta(minutes=15 * n), o, h, l, c, 1)


def quiet_session(day: date, upto: int | None = None) -> list[Bar]:
    """15-minute bars over the whole continuous session that never reach the stop (515) or target (485)."""
    close = market_schedule.load().close_time(day, "CM_CAS")
    count = int((datetime.combine(day, close) - datetime.combine(day, time(9, 15))).total_seconds() // 900)
    bars = [bar(day, n, 500, 503, 497, 500 + (n % 3)) for n in range(count)]
    return bars[:upto] if upto is not None else bars


def expected_square_off(day: date) -> datetime:
    """Independent of the code under test: earliest of the schedule's CM_CAS close and the broker's CAS MIS time."""
    import yaml
    sched = market_schedule.load()
    rules = yaml.safe_load(cash_short.BROKER_RULES.read_text(encoding="utf-8"))
    mis = market_schedule.resolve_time(rules["zerodha"]["mis_square_off_ist"]["cas_stocks"], day, sched)
    return datetime.combine(day, min(sched.close_time(day, "CM_CAS"), mis), IST)


class SellSetup:
    side, family, reasons, score = "SELL", "BREAKOUT", ("r",), 70.0


class BuySetup:
    side, family, reasons, score = "BUY", "BREAKOUT", ("r",), 70.0


def run(bars, sessions, setups=(SellSetup,), trigger_index=1, params=PARAMS, contexts=None, notes=None):
    def trigger(setup, session_bars, p, minutes):
        if session_bars[0].session != sessions[0] or trigger_index >= len(session_bars):
            return None

        class Hit:
            entry, bar, level, volume_pace = ENTRY, session_bars[trigger_index], None, None
        return Hit()

    originals = (sim.find_setups, sim.find_trigger, sim.flash_levels)
    sim.find_setups = lambda prev, p: [s() for s in setups]
    sim.find_trigger = trigger
    sim.flash_levels = lambda side, entry, prev, p: ((TARGET, STOP) if side == "SELL" else (515.0, 485.0))
    try:
        return sim.simulate_equity("S", [], bars, 15, sessions, params, notes=notes,
                                   contexts=contexts if contexts is not None else [ctx(), ctx(D1), ctx(D2)])
    finally:
        sim.find_setups, sim.find_trigger, sim.flash_levels = originals


def test_sell_idea_is_intraday_and_squared_off_the_same_session():
    bars = quiet_session(D1) + quiet_session(D2)
    ideas = run(bars, [D1, D2])
    assert len(ideas) == 1
    idea = ideas[0]
    assert idea.horizon == "INTRADAY" and idea.horizon not in ("FLASH", "SHORT_TERM")
    assert idea.status == "CLOSED"                                  # old code: FLASH, still ACTIVE after D1 and D2
    last = idea.events[-1]
    square_off = expected_square_off(D1)
    assert last.type == "TIME_EXIT" and last.detail["reason"] == "INTRADAY_SQUARE_OFF"
    assert last.detail["late"] is False and last.detail["carried"] is False
    assert last.at <= square_off and last.at.date() == D1
    assert last.detail["square_off_at"] == square_off.isoformat()
    slot = [b for b in bars if b.ts + timedelta(minutes=15) <= square_off][-1]
    assert last.at == slot.ts + timedelta(minutes=15) and last.price == slot.close
    new = idea.events[0]
    assert new.detail["horizon"] == "INTRADAY" and new.detail["square_off_at"] == square_off.isoformat()
    assert new.detail["short_rule"]["circular"] == "SEBI/HO/MRD/MRD-PoD-3/P/CIR/2024/1"


def test_no_sell_idea_active_after_its_session_even_when_later_bars_hit_the_stop():
    square_off = expected_square_off(D1)
    bars = quiet_session(D1)
    # bars ending after the square-off trade through the stop: they must not move the closed cash short
    bars = [b if b.ts + timedelta(minutes=15) <= square_off else Bar(b.ts, 516, 520, 510, 518, 1) for b in bars]
    bars += [Bar(b.ts, 516, 530, 510, 525, 1) for b in quiet_session(D2)]
    idea = run(bars, [D1, D2])[0]
    assert [e.type for e in idea.events] == ["NEW_IDEA", "TIME_EXIT"]
    assert sim.active_at(idea, datetime.combine(D2, time(9, 30), IST)) is False
    assert sim.active_at(idea, square_off + timedelta(minutes=1)) is False


def test_mid_session_live_pass_keeps_the_short_open_until_its_square_off_bar():
    bars = quiet_session(D1, upto=8)          # live pass at ~11:15: the square-off bar does not exist yet
    idea = run(bars, [D1], contexts=[ctx()])[0]
    assert idea.horizon == "INTRADAY" and idea.status == "ACTIVE"
    assert [e.type for e in idea.events] == ["NEW_IDEA"]


def test_session_close_never_carries_an_intraday_short():
    # the square-off bar is missing (data ends at 11:15) but the day's daily context exists: closes late, not carried
    bars = quiet_session(D1, upto=8)
    idea = run(bars, [D1])[0]
    last = idea.events[-1]
    assert idea.status == "CLOSED" and last.detail["reason"] == "INTRADAY_SQUARE_OFF" and last.detail["late"] is True
    direct = open_idea(idea_id="x", kind="EQUITY", symbol="S", side="SELL", family="BREAKOUT", horizon="INTRADAY",
                       entry=ENTRY, entry_at=datetime.combine(D1, time(10, 0), IST), stop=STOP, targets=[TARGET],
                       reasons=["r"], opened_session=D1)
    events = close_session_equity(direct, ctx(D1, close=498.0), sim.session_close_at(D1), PARAMS)
    assert direct.status == "CLOSED" and events[0].detail["reason"] == "INTRADAY_SQUARE_OFF"
    assert direct.sessions_held == 0                              # no multi-session count for a cash short


def test_a_carried_cash_short_is_flagged_and_closed_at_the_next_open():
    # D1 has no daily context and its data stops at 11:15 (a gap): the short is found open on D2
    bars = quiet_session(D1, upto=8) + quiet_session(D2)
    idea = run(bars, [D1, D2], contexts=[ctx(), ctx(D2)])[0]
    last = idea.events[-1]
    assert idea.status == "CLOSED" and last.detail["carried"] is True and last.detail["flag"] == "CARRIED_CASH_SHORT"
    assert last.at == datetime.combine(D2, time(9, 15), IST) and last.price == quiet_session(D2)[0].open
    assert "CARRIED CASH SHORT" in render(idea, last)


def test_no_new_cash_short_at_or_after_the_square_off_bar():
    square_off = expected_square_off(D1)
    bars = quiet_session(D1)
    slot_index = max(i for i, b in enumerate(bars) if b.ts + timedelta(minutes=15) <= square_off)
    notes = []
    assert run(bars, [D1], trigger_index=slot_index, contexts=[ctx()], notes=notes) == []
    assert [n.code for n in notes] == ["CASH_SHORT_PAST_SQUARE_OFF"]
    # one bar earlier still leaves a bar to the square-off
    assert run(bars, [D1], trigger_index=slot_index - 1, contexts=[ctx()])[0].horizon == "INTRADAY"


def test_buy_ideas_keep_the_flash_horizon():
    ideas = run(quiet_session(D1) + quiet_session(D2), [D1, D2], setups=(BuySetup,))
    assert [(i.horizon, i.status) for i in ideas] == [("FLASH", "ACTIVE")]


def test_a_cash_short_never_gets_a_positional_followup():
    stopped = open_idea(idea_id="s1", kind="EQUITY", symbol="S", side="SELL", family="BREAKOUT", horizon="FLASH",
                        entry=ENTRY, entry_at=datetime.combine(D1, time(10, 0), IST), stop=STOP, targets=[TARGET],
                        reasons=["r"], opened_session=D1)
    stop_bar = bar(D1, 4, 512, 516, 505, 506)
    stopped.status = "CLOSED"
    stopped.emit("STOP_HIT", stop_bar.ts + timedelta(minutes=15), STOP, return_pct=-3.0, horizon="FLASH")
    assert positional_followup(stopped, stop_bar, 15, ctx(D1), ON) is None   # old code: a SHORT_TERM (1-3 month) short
    # and through the engine: a stop-hit cash short with the follow-up switch on stays a single intraday idea
    bars = quiet_session(D1)
    bars[3] = bar(D1, 3, 512, 516, 505, 506)
    ideas = run(bars, [D1], params=ON, contexts=[ctx()])
    assert [(i.horizon, i.events[-1].type) for i in ideas] == [("INTRADAY", "STOP_HIT")]


def test_labels_and_card_say_intraday_never_positional():
    label = HORIZONS["INTRADAY"]
    for word in ("POSITIONAL", "positional", "swing", "Swing", "Short Term", "carry allowed", "months", "days"):
        assert word not in label
    assert "Intraday" in label and "never carried overnight" in label
    idea = run(quiet_session(D1, upto=8), [D1], contexts=[ctx()])[0]
    text = render(idea, idea.events[0])
    hhmm = expected_square_off(D1).strftime("%H:%M")
    assert f"Square off by {hhmm} IST" in text and "never carried overnight" in text
    assert "POSITIONAL" not in text and "Flash Trade" not in text and "Short Term" not in text


def test_scan_sell_candidates_are_labelled_intraday(monkeypatch):
    class Setup:
        side, family, trigger, distance_atr, score, reasons = "SELL", "BREAKOUT", 495.0, 0.5, 60.0, ("r",)
    monkeypatch.setattr(scan_mod, "find_setups", lambda c, p: [Setup()])
    out = scan_mod.rank_universe({"S": ctx(D1)}, {}, PARAMS, lambda s: [])
    assert out["sell"][0]["horizon"] == HORIZONS["INTRADAY"]          # old code: "Flash Trade (POSITIONAL 0-10 days ...)"


def _row(idea_id, side, opened, status="ACTIVE", kind="EQUITY"):
    return {"idea_id": idea_id, "symbol": idea_id, "side": side, "kind": kind, "family": "BREAKOUT",
            "status": status, "score": 60.0, "entry": ENTRY, "stop": STOP, "targets": [TARGET],
            "horizon": "INTRADAY" if side == "SELL" else "FLASH", "reasons": ["r"], "opened_session": opened.isoformat(),
            "entry_at": f"{opened.isoformat()}T10:00:00+05:30", "contract": None,
            "events": [{"type": "NEW_IDEA", "detail": {"square_off_at": f"{opened.isoformat()}T15:12:00+05:30"}}]}


def test_top_view_flags_a_carried_cash_short():
    scan = {"as_of": D1.isoformat(), "buy": [], "sell": []}
    ideas = [_row("OLD", "SELL", D1), _row("NEW", "SELL", D2), _row("LONG", "BUY", D1)]
    view = top_view(scan, ideas, 10, today=D2, allow_sell=True)   # T-871: research / legacy rows
    sells = {r["idea_id"]: r for r in view["stocks"]["sell"]}
    assert sells["OLD"]["carried_cash_short"] is True and sells["OLD"]["flag"] == cash_short.CARRIED_FLAG
    assert "not carried overnight" in sells["OLD"]["warning"]
    assert sells["NEW"]["intraday_only"] is True and "carried_cash_short" not in sells["NEW"]
    assert sells["NEW"]["square_off_at"].startswith(D2.isoformat())
    longs = {r["idea_id"]: r for r in view["stocks"]["buy"]}
    assert "carried_cash_short" not in longs["LONG"] and "intraday_only" not in longs["LONG"]


def test_square_off_time_comes_from_config_and_takes_the_earliest():
    sched = market_schedule.load()
    close = sched.close_time(D1, "CM_CAS")
    assert cash_short.square_off_time(D1, PARAMS) == expected_square_off(D1).time()
    assert cash_short.square_off_time(D1, PARAMS) <= close
    early = dict(PARAMS, equity=dict(PARAMS["equity"], cash_short_square_off="CM_CAS.close-60m"))
    assert cash_short.square_off_time(D1, early) == sched.minutes_before_close(D1, "CM_CAS", 60)
    late = dict(PARAMS, equity=dict(PARAMS["equity"], cash_short_square_off="CM_CAS.official_close+5m"))
    assert cash_short.square_off_time(D1, late) == expected_square_off(D1).time()   # a later override never wins
    with pytest.raises(ValueError):
        cash_short.square_off_time(date(1999, 1, 4), PARAMS)                       # no schedule era: fail closed
