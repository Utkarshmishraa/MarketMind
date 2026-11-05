"""T-2801: direct tests of the backtest re-entry rules.

- MODELLED and REAL_OPTION intraday option paths (``engine.modelled_trades`` / ``engine.real_option_trades``): one
  trade at a time per underlying; a signal before the previous trade's first touch (or, with no touch, before the end
  of its labelling horizon) is rejected BUSY_UNTIL, also on a later session; a signal after it trades.
- EQUITY (``simulate_equity``, the live engine the EQUITY layer replays): one active FLASH idea per stock at a time.

The signal finder, contract chooser, premium builders and the labeller are stubbed (fixture data, no network), the
way ``test_backtest_rejections.py`` stubs the engine, so only the re-entry bookkeeping is under test.
"""
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pytest

from backtest.core import engine
from ideas.ideas import simulate
from ideas.ideas.options import Contract
from ideas.ideas.series import Bar, IST

S1, S2, S3 = date(2026, 10, 5), date(2026, 10, 6), date(2026, 10, 7)   # Mon-Wed, NSE trading days
CONTRACT = Contract("TEST26OCT100CE", 1, "TEST", date(2026, 10, 27), 100, "CE", 50)


def at(day: date, hh: int, mm: int) -> datetime:
    return datetime.combine(day, time(hh, mm), IST)


def session_bars(day: date, minutes: int) -> list[Bar]:
    start, end, out = at(day, 9, 15), at(day, 15, 30), []
    while start < end:
        out.append(Bar(start, 100, 101, 99, 100, 1000))
        start += timedelta(minutes=minutes)
    return out


def daily_bars() -> list[Bar]:
    return [Bar(at(S1 - timedelta(days=i), 15, 30), 100, 101, 99, 100, 1) for i in range(40, 0, -1)] + \
        [Bar(at(d, 15, 30), 100, 101, 99, 100, 1) for d in (S1, S2, S3)]


def signal(when: datetime):
    bar = Bar(when - timedelta(minutes=5), 100, 101, 99, 100, 1000)
    return SimpleNamespace(side="CE", confirmed_at=when, spot=100.0, invalidation=99.0, opening_high=101.0,
                           opening_low=99.0, prev_high=101.0, prev_low=99.0, vwap=100.0, volume_ratio=2.0,
                           reasons=["fixture"], bar=bar)


def stub_option_rules(monkeypatch, signals: dict, touches: dict) -> list:
    """Stub everything but the re-entry bookkeeping; ``signals`` / ``touches``: session -> signal time / first touch."""
    made = []

    def fake_trade(layer, interval, symbol, family, side, session, entry_at, *args, **kwargs):
        row = {"layer": layer, "session": session.isoformat(), "entry_at": entry_at.isoformat(),
               "first_touch_at": touches.get(session) and touches[session].isoformat()}
        made.append(row)
        return row

    class Profiles:
        def __init__(self, *args, **kwargs):
            pass

        def profile(self, session):
            return None

    monkeypatch.setattr(engine, "nse_symbol", lambda underlying, config: underlying)
    monkeypatch.setattr(engine, "daily_contexts", lambda symbol, bars: [
        SimpleNamespace(session=b.session, atr=1.0) for b in bars])
    monkeypatch.setattr(engine, "previous_held", lambda held, session: True)
    monkeypatch.setattr(engine, "intraday_untestable", lambda bars, session: None)
    monkeypatch.setattr(engine, "SessionProfiles", Profiles)
    monkeypatch.setattr(engine, "fo_member", lambda ctx, underlying, session: (True, "FIXTURE"))
    monkeypatch.setattr(engine, "iv_inputs", lambda ctx, session: ([], []))
    monkeypatch.setattr(engine, "modelled_iv", lambda *args: (0.2, "FIXTURE"))
    monkeypatch.setattr(engine, "strike_step", lambda *args: (50.0, "FIXTURE"))
    monkeypatch.setattr(engine, "modelled_contracts", lambda *args: [CONTRACT])
    monkeypatch.setattr(engine, "dated_lot", lambda *args: (50, "FIXTURE"))
    monkeypatch.setattr(engine, "premium_bars", lambda bars, *args: [Bar(b.ts, 10, 11, 9, 10, 1) for b in bars])
    monkeypatch.setattr(engine, "find_intraday_signal",
                        lambda prev, five, params, profile=None: signal(signals[five[0].session])
                        if five and five[0].session in signals else None)
    monkeypatch.setattr(engine, "choose_contract", lambda contracts, spot, side, session, params: CONTRACT)
    monkeypatch.setattr(engine, "premium_levels",
                        lambda *args: SimpleNamespace(entry=10.0, stop=8.0, targets=[14.0]))
    monkeypatch.setattr(engine, "expiry_week_cut", lambda bars, contract, session, minutes: (bars, {}))
    monkeypatch.setattr(engine, "_trade", fake_trade)
    return made


def option_ctx(cache):
    return SimpleNamespace(cache=cache, model={}, config={}, staged={}, families=set(engine.INTRADAY.values()),
                           horizon=2, params={}, costs={}, labelling={}, lots=1, rate=0.0)


def run_modelled(monkeypatch, signals, touches):
    made = stub_option_rules(monkeypatch, signals, touches)
    raw = [b for d in (S1, S2, S3) for b in session_bars(d, 5)]
    monkeypatch.setattr(engine, "intraday_bars", lambda cache, interval, symbol: (raw, {}))

    class Cache:
        def daily(self, symbol):
            return daily_bars()

        def contracts(self, as_of=None):
            return {"TEST": [CONTRACT]}

    rejected = []
    trades = engine.modelled_trades(option_ctx(Cache()), "TEST", "5minute", lambda _: None, rejected)
    return trades, rejected, made


def run_real(monkeypatch, signals, touches):
    made = stub_option_rules(monkeypatch, signals, touches)
    monkeypatch.setattr(engine, "_has_file", lambda cache, tradingsymbol: True)

    class Cache:
        def bars(self, interval, symbol):
            return [b for d in (S1, S2, S3) for b in session_bars(d, 1)] if interval == "minute" else []

        def daily(self, symbol):
            return daily_bars()

        def contracts(self, as_of=None):
            return {"TEST": [CONTRACT]}

        def option_minutes(self, tradingsymbol):
            return [Bar(b.ts, 10, 11, 9, 10, 1) for d in (S1, S2, S3) for b in session_bars(d, 1)]

    rejected = []
    trades = engine.real_option_trades(option_ctx(Cache()), "TEST", lambda _: None, rejected)
    return trades, rejected, made


@pytest.mark.parametrize("run", [run_modelled, run_real], ids=["modelled", "real_option"])
def test_signal_before_previous_first_touch_is_busy_across_sessions(monkeypatch, run):
    # S1's trade first touches its stop/target on S2 at 11:00: S2's 10:30 signal is BUSY_UNTIL, S3's trades
    signals = {S1: at(S1, 10, 0), S2: at(S2, 10, 30), S3: at(S3, 10, 0)}
    trades, rejected, _ = run(monkeypatch, signals, {S1: at(S2, 11, 0)})
    assert [t["session"] for t in trades] == [S1.isoformat(), S3.isoformat()]
    busy = [r for r in rejected if r["reason_code"] == "BUSY_UNTIL"]
    assert [r["session"] for r in busy] == [S2.isoformat()]
    assert busy[0]["at"] == at(S2, 10, 30).isoformat()


@pytest.mark.parametrize("run", [run_modelled, run_real], ids=["modelled", "real_option"])
def test_signal_after_previous_first_touch_trades(monkeypatch, run):
    signals = {S1: at(S1, 10, 0), S2: at(S2, 11, 30)}
    trades, rejected, _ = run(monkeypatch, signals, {S1: at(S2, 11, 0)})
    assert [t["session"] for t in trades] == [S1.isoformat(), S2.isoformat()]
    assert not [r for r in rejected if r["reason_code"] == "BUSY_UNTIL"]


@pytest.mark.parametrize("run", [run_modelled, run_real], ids=["modelled", "real_option"])
def test_untouched_trade_is_busy_to_the_end_of_its_horizon(monkeypatch, run):
    # no touch: the trade stays active to the close of its last labelling session (horizon 2: S2), T-492
    signals = {S1: at(S1, 10, 0), S2: at(S2, 15, 0), S3: at(S3, 9, 30)}
    trades, rejected, _ = run(monkeypatch, signals, {})
    assert [t["session"] for t in trades] == [S1.isoformat(), S3.isoformat()]
    assert [r["session"] for r in rejected if r["reason_code"] == "BUSY_UNTIL"] == [S2.isoformat()]


# ── EQUITY: one active FLASH idea per stock ─────────────────────────────────────────────────────────────────────

def run_equity(monkeypatch, setups: dict, closes: dict):
    """``setups``: session -> list of (family, trigger bar index); ``closes``: idea family -> close time."""
    bars = {d: session_bars(d, 15) for d in (S1, S2, S3)}
    contexts = [SimpleNamespace(session=b.session, atr=1.0) for b in daily_bars()]

    def find_setups(prev, params):
        day = next(d for d in (S1, S2, S3) if d > prev.session)
        return [SimpleNamespace(side="BUY", family=f, reasons=[f], trigger=i, score=1.0) for f, i in setups.get(day, [])]

    def find_trigger(setup, day_bars, params, bar_minutes):
        bar = day_bars[setup.trigger]
        return SimpleNamespace(bar=bar, entry=100.0, volume_pace=None, level=None)

    def step_equity(idea, bar, bar_minutes, prev, params, can_convert=True):
        if bar.ts + timedelta(minutes=bar_minutes) >= closes.get(idea.family, at(S3, 23, 0)):
            idea.status = "CLOSED"
        return []

    monkeypatch.setattr(simulate, "find_setups", find_setups)
    monkeypatch.setattr(simulate, "find_trigger", find_trigger)
    monkeypatch.setattr(simulate, "flash_levels", lambda side, entry, prev, params: (110.0, 95.0))
    monkeypatch.setattr(simulate, "step_equity", step_equity)
    monkeypatch.setattr(simulate, "close_session_equity", lambda *args, **kwargs: [])
    monkeypatch.setattr(simulate, "session_close_at", lambda session: at(session, 15, 35))
    flat = [b for d in (S1, S2, S3) for b in bars[d]]
    return simulate.simulate_equity("TEST", [], flat, 15, [S1, S2, S3], {"equity": {}}, contexts=contexts,
                                    allow_sell=False)


def test_equity_one_active_flash_idea_blocks_a_second_while_it_is_open(monkeypatch):
    # S1 opens A (closes on S2 14:00); B the same session and C on S2 (A still open) are skipped; D on S3 opens
    ideas = run_equity(monkeypatch, {S1: [("A", 2), ("B", 5)], S2: [("C", 3)], S3: [("D", 10)]},
                       {"A": at(S2, 14, 0)})
    assert [(i.family, i.opened_session, i.horizon) for i in ideas] == [("A", S1, "FLASH"), ("D", S3, "FLASH")]


def test_equity_flash_closed_on_an_earlier_session_frees_the_next(monkeypatch):
    ideas = run_equity(monkeypatch, {S1: [("A", 2)], S2: [("B", 3)]}, {"A": at(S1, 11, 0)})
    assert [(i.family, i.opened_session) for i in ideas] == [("A", S1), ("B", S2)]


# ── T-2978: the one-active check is made at the trigger bar's close, after the open ideas are stepped to it ────────

def test_t2978_flash_closed_earlier_the_same_session_frees_a_later_trigger(monkeypatch):
    # 15-minute bars: A triggers on bar 2 (09:45, entry 10:00) and closes at 10:15; B triggers on bar 8 (11:15).
    # Before T-2978 the check ran before the session's bars were stepped, so the closed A still blocked B.
    ideas = run_equity(monkeypatch, {S1: [("A", 2), ("B", 8)]}, {"A": at(S1, 10, 15)})
    assert [(i.family, i.entry_at) for i in ideas] == [("A", at(S1, 10, 0)), ("B", at(S1, 11, 30))]


def test_t2978_flash_still_open_at_the_trigger_blocks_it(monkeypatch):
    # A closes at 12:00: B's 11:15 trigger is blocked, C's 12:15 trigger opens
    ideas = run_equity(monkeypatch, {S1: [("A", 2), ("B", 8), ("C", 12)]}, {"A": at(S1, 12, 0)})
    assert [i.family for i in ideas] == ["A", "C"]


def test_t2978_triggers_are_taken_in_bar_order_not_setup_order(monkeypatch):
    # the setup listed first (B) triggers later; A's earlier trigger opens and B, inside A's life, is blocked
    ideas = run_equity(monkeypatch, {S1: [("B", 8), ("A", 2)]}, {"A": at(S1, 12, 0)})
    assert [i.family for i in ideas] == ["A"]
