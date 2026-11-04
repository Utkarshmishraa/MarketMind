"""T-2645 (mandate W3): the backtest coverage report and the stage-by-stage engine audit. SIMULATED bars, the
repository's config files, a temporary data root; no Kite, no cache, no clock.

A. ``backtest.tools.coverage_report``: per series first / last bar, sessions held against the shared.session
   calendar, gap ranges, duplicate and invalid bars, short sessions, adjustment status and provenance.
B. Audit items without a test before: signal time = bar close, warm-up (no ATR before 14 sessions, contexts use only
   earlier bars), no same-bar staged activation, a cash short gapping through its stop, overnight equity costs, and
   the three defects fixed here:
   1. EQUITY entries filled at the trigger bar's close (the price the card is computed from, known only once that
      bar closed); every option layer fills at the next bar's open since T-2496 / T-2735. Now MARKET: next bar open.
   2. A market order placed inside a bar (entry_at mid-bar) still had that bar in its labelling window, so a T1 or
      stop touch BEFORE the fill counted. The window now starts at the fill bar.
   3. An intraday cash short was labelled over its whole session, past the broker's square-off (the live lane exits
      it at the last bar ending by the square-off, simulate_equity T-514). Its bars now end there.
"""
from __future__ import annotations

import gzip
import json
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

from ideas.ideas.equity import daily_contexts
from ideas.ideas.options import IntradaySignal
from ideas.ideas.series import IST, Bar
from ideas.ideas.staged import first_activation
from backtest.core import engine, load_config
from backtest.core.data import Cache
from backtest.outcomes import label_option_trade
from backtest.tools import coverage_report as cr
from option_charges import load_costs

COSTS = load_costs()
LABELLING = {"ambiguous_bar_rule": "stop_first"}


def at(d: date, hh: int, mm: int) -> datetime:
    return datetime.combine(d, time(hh, mm), IST)


def k(d: date, hh: int = 0, mm: int = 0) -> str:
    """A Kite candle timestamp."""
    return at(d, hh, mm).strftime("%Y-%m-%dT%H:%M:%S%z")


MON, TUE, WED, THU, FRI, SAT = (date(2026, 10, 5) + timedelta(days=i) for i in range(6))   # verified 2026 calendar


# ── A. coverage report ────────────────────────────────────────────────────────────────────────────────────────

def test_series_stats_counts_gaps_duplicates_closed_days_and_invalid_bars():
    rows = [[k(MON), 100, 101, 99, 100, 1], [k(MON), 100, 101, 99, 100, 1],     # duplicate bar
            [k(TUE), 100, 101, 99, 100, 1],                                    # Wed + Thu missing
            [k(FRI), 100, 99, 101, 100, 1],                                    # high below low: invalid
            [k(SAT), 100, 101, 99, 100, 1]]                                    # a bar on a closed day
    s = cr.series_stats(rows, "day", False, cr.Calendar())
    assert (s["bars"], s["sessions_held"], s["exchange_sessions"]) == (4, 4, 5)
    assert s["missing_sessions"] == 2 and s["gap_ranges"] == 1
    assert s["largest_gaps"] == [{"from": WED.isoformat(), "to": THU.isoformat(), "sessions": 2}]
    assert s["duplicate_bars"] == 1 and s["invalid_bars"] == 1
    assert s["held_on_closed_days"] == 1 and s["closed_days_sample"] == [SAT.isoformat()]


def test_a_gap_range_is_not_split_by_a_weekend():
    days = [date(2026, 10, 9), date(2026, 10, 12)]   # Fri and the next Mon are one missing run
    assert cr._runs(days, cr.Calendar()) == [{"from": "2026-10-09", "to": "2026-10-12", "sessions": 2}]


def test_a_short_intraday_session_is_counted_against_the_schedule():
    rows = [[k(MON, 9 + (15 + 5 * i) // 60, (15 + 5 * i) % 60), 100, 101, 99, 100, 1] for i in range(10)]
    s = cr.series_stats(rows, "5minute", False, cr.Calendar())
    assert s["short_sessions"] == 1 and s["short_sample"][0]["bars"] == 10 and s["short_sample"][0]["full"] > 10


def test_a_split_sized_overnight_jump_is_flagged_and_an_index_is_not_applicable():
    rows = [[k(MON), 200, 202, 198, 200, 1], [k(TUE), 100, 101, 99, 100, 1]]   # a 1:2 split left unadjusted
    s = cr.series_stats(rows, "day", False, cr.Calendar(), jumps=True)
    assert s["jumps"] == [{"session": TUE.isoformat(), "previous_close": 200.0, "open": 100.0, "ratio": 0.5}]
    assert cr.adjustment(False, s, [], None) == cr.JUMP
    assert cr.adjustment(True, s, [], None) == cr.NOT_APPLICABLE
    calm = cr.series_stats([[k(MON), 200, 202, 198, 200, 1], [k(TUE), 204, 205, 199, 201, 1]], "day", False,
                           cr.Calendar(), jumps=True)
    assert calm["jumps"] == [] and cr.adjustment(False, calm, [], None) == cr.NO_JUMP


def _write_root(tmp_path):
    """One stock: the backtest's own yearly partition (unadjusted, pre-split prices) and the evening universe file
    (Kite-adjusted) overlapping on Tue."""
    own = tmp_path / "backtest" / "day" / "TEST"
    own.mkdir(parents=True)
    with gzip.open(own / "2026.json.gz", "wt", encoding="utf-8") as h:
        json.dump({"candles": [[k(MON), 200, 202, 198, 200, 5], [k(TUE), 201, 203, 199, 202, 5]]}, h)
    (own / "meta.json").write_text(json.dumps({"symbol": "TEST", "source": "KITE_HISTORICAL"}), encoding="utf-8")
    (tmp_path / "universe" / "day").mkdir(parents=True)
    (tmp_path / "universe" / "day" / "TEST.json").write_text(json.dumps(
        {"symbol": "TEST", "source": "KITE_HISTORICAL",
         "candles": [[k(TUE), 100.5, 101.5, 99.5, 101, 10], [k(WED), 101, 102, 100, 101, 10]]}), encoding="utf-8")
    config = load_config()
    return Cache(tmp_path, config), config


def test_store_rows_merged_row_and_mixed_adjustment(tmp_path):
    cache, _ = _write_root(tmp_path)
    rows = {r["dataset"]: r for r in cr.symbol_rows(cache, "TEST", ["day"], cr.Calendar())}
    assert set(rows) == {"backtest", "universe", cr.MERGED}
    assert rows["backtest"]["provenance"].startswith("KITE_HISTORICAL: night Kite fetch")
    assert rows["universe"]["provenance"].startswith("KITE_HISTORICAL: evening Kite job cache")
    merged = rows[cr.MERGED]
    assert merged["sessions_held"] == 3 and merged["first_bar"].startswith(MON.isoformat())
    assert merged["adjustment"] == cr.MIXED     # the two stores disagree on Tue: pre-split beside adjusted prices
    [conflict] = merged["store_conflicts"]
    assert conflict["stores"] == ["backtest", "universe"] and conflict["bars"] == 1


def test_the_report_is_written_as_json_and_text(tmp_path):
    cache, _ = _write_root(tmp_path)
    rows = cr.symbol_rows(cache, "TEST", ["day"], cr.Calendar())
    report = {"generated_at": "x", "data_root": str(tmp_path), "point_in_time": {"cm_bhavcopy_files": 0},
              "summary": cr.summarise(rows), "rows": rows}
    js, txt = cr.write(report, tmp_path / "out", "2026-11-05")
    assert js.name == "2026-11-05-backtest-coverage.json" and json.loads(js.read_text(encoding="utf-8"))["rows"]
    body = txt.read_text(encoding="utf-8")
    assert "TEST day merged" in body and cr.MIXED in body and "day|merged" in body


# ── B. engine audit ───────────────────────────────────────────────────────────────────────────────────────────

def test_an_intraday_signal_is_known_at_its_bar_close():
    bar = Bar(at(MON, 9, 30), 100, 101, 99, 100, 1)
    assert IntradaySignal.confirmed_at.fget(SimpleNamespace(bar=bar)) == at(MON, 9, 35)


def test_warm_up_no_atr_before_14_sessions_and_contexts_never_see_later_bars():
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(40)]
    bars = [Bar(at(d, 9, 15), 100 + i, 102 + i, 99 + i, 101 + i, 1000) for i, d in enumerate(days)]
    ctx = daily_contexts("WARMUP", bars, lookback=20, tick_size=0.05)
    assert all(c.atr is None for c in ctx[:13]) and ctx[13].atr is not None
    spiked = bars[:30] + [Bar(bars[30].ts, 500, 900, 1, 800, 10 ** 9)] + bars[31:]
    later = daily_contexts("WARMUP", spiked, lookback=20, tick_size=0.05)
    assert later[:30] == ctx[:30]     # a later bar changes no earlier context (the engine uses the previous one)


def test_a_staged_idea_never_activates_on_the_bar_it_was_posted_from():
    posted = at(MON, 10, 1)          # the 10:00 1-minute bar closed: the idea is posted at its close
    premium = [Bar(at(MON, 10, 0), 50, 60, 49, 55, 1), Bar(at(MON, 10, 1), 55, 56, 54, 55, 1),
               Bar(at(MON, 10, 2), 55, 61, 55, 60, 1)]
    hit = first_activation(premium, [], posted, at(MON, 15, 0), 58.0, "CE", 0.0, 10.0, 50, {})
    assert hit is premium[2]          # the 10:00 bar reached 58 too, but before the idea existed


def test_a_cash_short_gapping_through_its_stop_exits_at_the_open():
    bars = [Bar(at(MON, 9, 30), 100, 101, 99, 100, 1), Bar(at(MON, 9, 45), 115, 118, 114, 116, 1)]
    out = engine.label_equity("SELL", 100.0, 110.0, 90.0, 10, bars, at(MON, 9, 30), COSTS, LABELLING, 15)
    assert out["outcome"] == "STOP_FIRST" and out["exit_price"] == 115.0       # not the 110 stop
    assert out["gross_rupees"] == round((100 - 115) * 10, 2)


def test_an_overnight_equity_exit_pays_delivery_costs():
    same = [Bar(at(MON, 9, 30), 100, 101, 99, 100, 1), Bar(at(MON, 9, 45), 100, 106, 99, 105, 1)]
    over = [Bar(at(MON, 9, 30), 100, 101, 99, 100, 1), Bar(at(TUE, 9, 15), 100, 106, 99, 105, 1)]
    a = engine.label_equity("BUY", 100.0, 95.0, 105.0, 10, same, at(MON, 9, 30), COSTS, LABELLING, 15)
    b = engine.label_equity("BUY", 100.0, 95.0, 105.0, 10, over, at(MON, 9, 30), COSTS, LABELLING, 15)
    assert (a["cost_basis"], b["cost_basis"]) == ("equity_intraday", "equity_delivery")


def test_defect_an_equity_entry_fills_at_the_next_bar_open_not_the_signal_close():
    # the card: trigger bar 09:15-09:30 closed at 100 (entry_at 09:30); the next bar opens 102
    bars = [Bar(at(MON, 9, 30), 102, 104, 101, 103, 1), Bar(at(MON, 9, 45), 103, 106, 102, 105, 1)]
    out = engine.label_equity("BUY", 100.0, 95.0, 105.0, 10, bars, at(MON, 9, 30), COSTS, LABELLING, 15)
    assert out["entry"] == 102 and out["planned_entry"] == 100.0 and out["fill_basis"] == "NEXT_BAR_OPEN"
    assert out["gross_rupees"] == round((105 - 102) * 10, 2)                 # old code: (105 - 100) x 10
    short = engine.label_equity("SELL", 100.0, 105.0, 95.0, 10, [Bar(at(MON, 9, 30), 98, 99, 94, 95, 1)],
                                at(MON, 9, 30), COSTS, LABELLING, 15)
    assert short["entry"] == 98 and short["gross_rupees"] == round((98 - 95) * 10, 2)
    # the card's bar was the session's last: no fill that day, never the next morning
    late = engine.label_equity("BUY", 100.0, 95.0, 105.0, 10, [Bar(at(TUE, 9, 15), 101, 106, 100, 105, 1)],
                               at(MON, 15, 30), COSTS, LABELLING, 15)
    assert late["outcome"] == "NO_DATA" and late["entry"] == 100.0


def _equity_row(monkeypatch, bars: list[Bar], idea) -> dict:
    daily = [Bar(at(MON - timedelta(days=i), 15, 30), 100, 101, 99, 100, 1) for i in range(70, 0, -1)]

    class FakeCache:
        root = None

        def bars(self, interval, symbol):
            return bars if interval == "15minute" else []

        def daily(self, symbol):
            return daily

    monkeypatch.setattr(engine, "INTERVAL_MINUTES", {"15minute": 15})
    monkeypatch.setattr(engine, "resample", lambda b, m: b)
    monkeypatch.setattr(engine, "simulate_equity", lambda *a, **kw: [idea])
    ctx = SimpleNamespace(cache=FakeCache(), config={}, params=engine.load_params(), families={"BREAKOUT"},
                          costs=COSTS, labelling=LABELLING,
                          equity={"source_interval": "15minute", "bar_minutes": 15, "universe": "fo",
                                  "notional_rupees": 100000, "min_daily_sessions": 60})
    [row] = engine.equity_trades(ctx, "TEST", lambda s: None, [], {})
    return row


def test_defect_the_equity_trade_row_carries_the_fill(monkeypatch):
    bars = [Bar(at(MON, 9, 15), 100, 100.5, 99.5, 100, 10), Bar(at(MON, 9, 30), 101, 106, 100.5, 105, 10),
            Bar(at(TUE, 9, 15), 105, 106, 104, 105, 10)]
    idea = SimpleNamespace(family="BREAKOUT", side="BUY", horizon="FLASH", entry=100.0, stop=95.0, targets=[110.0],
                           opened_session=MON, entry_at=at(MON, 9, 30))
    row = _equity_row(monkeypatch, bars, idea)
    assert (row["entry"], row["planned_entry"], row["fill_basis"]) == (101, 100.0, "NEXT_BAR_OPEN")
    assert row["risk_rupees"] == round((101 - 95) * row["quantity"], 2)


def test_defect_a_cash_short_is_labelled_flat_by_its_square_off(monkeypatch):
    from ideas.ideas import cash_short
    square = cash_short.square_off_at(MON, engine.load_params())
    last = square - timedelta(minutes=15)                    # the last 15-minute bar ending by the square-off
    late = last + timedelta(minutes=15)                      # a bar ending after it
    bars = [Bar(at(MON, 9, 15), 100, 100.5, 99.5, 100, 10), Bar(at(MON, 9, 30), 100, 100.5, 99.5, 99, 10),
            Bar(last, 99, 99.5, 98, 98, 10), Bar(late, 98, 98, 90, 91, 10)]
    idea = SimpleNamespace(family="BREAKOUT", side="SELL", horizon=cash_short.HORIZON, entry=100.0, stop=105.0,
                           targets=[92.0], opened_session=MON, entry_at=at(MON, 9, 30))
    row = _equity_row(monkeypatch, bars, idea)
    # old code: the bar after the square-off reached T1 92 (a short the broker had already closed)
    assert row["outcome"] == "NEITHER" and row["gross_rupees"] == round((100 - 98) * row["quantity"], 2)


def test_defect_a_touch_before_a_mid_bar_market_fill_is_not_the_trades():
    # 5-minute premium bars; the order is placed at 09:32, inside the 09:30 bar, and fills at the 09:35 open.
    # The 09:30 bar reached T1 140 before the fill; the trade itself then hits the 80 stop.
    bars = [Bar(at(MON, 9, 30), 100, 141, 99, 120, 1), Bar(at(MON, 9, 35), 118, 119, 79, 80, 1)]
    out = label_option_trade(100.0, 85.0, [140.0], 50, bars, at(MON, 9, 32), COSTS,
                             {"bar_interval_minutes": 5, "entry_order": "MARKET"})
    assert out["entry"] == 118 and out["outcome"] == "STOP_FIRST"   # old code: T1_BEFORE_STOP from the 09:30 bar
    assert out["first_touch_at"] == at(MON, 9, 35).isoformat()
