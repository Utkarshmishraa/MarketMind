"""The qualification matrix (backtest.sandbox.lane_matrix): rules scored offline from one per-trigger table. SYNTHETIC
rows. Fails on the code before it (no matrix module; qualify did not record the DI pair, so the DI gap could not be
re-scored without a replay per rule)."""
from __future__ import annotations

from backtest.sandbox import lane_matrix as lm


def _row(session="2026-10-27", side="CE", adx=25.0, plus=30.0, minus=20.0, result="T1", r=1.0, net=500.0, t="10:00",
         **agree):
    outcome = {"symbol": "X", "side": side, "family": "f", "source": "list", "contract": "X26NOV100CE", "lot_size": 50,
               "entry": 100.0, "stop": 90.0, "t1": 110.0, "result": result, "exit": 110.0, "r": r, "net_per_lot": net,
               "bar_close_at": f"{session}T{t}:00+05:30"}
    parts = {"adx": {"value": adx, "plus_di": plus, "minus_di": minus}, "market": {"agree": True, "value": 0.4}}
    parts.update({c: {"agree": v} for c, v in agree.items()})
    return lm.flat(session, outcome, parts, f"{session}T{t}:30+05:30")


def test_the_di_gap_is_signed_with_the_side_and_tightens_adx():
    ce, pe = _row(), _row(side="PE")
    assert ce["di_gap"] == 10.0 and pe["di_gap"] == -10.0
    assert lm.agrees(ce, "adx", 20, 0) and not lm.agrees(ce, "adx", 20, 10) and not lm.agrees(ce, "adx", 30, 0)
    assert not lm.agrees(pe, "adx", 20, 0)
    assert not lm.agrees(_row(adx=None), "adx", 0, 0)        # no data = no


def test_a_rule_counts_agreements_and_its_musts():
    row = _row(breakout=True, ema=False)                      # adx (25 > 20), breakout, market: 3 of 4
    assert lm.Rule("x", min_agree=3).passes(row) and not lm.Rule("x", min_agree=4).passes(row)
    assert not lm.Rule("x", min_agree=3, adx_min=30).passes(row)
    assert not lm.Rule("x", lm.FOUR + ("fisher",), 3, required=("fisher",)).passes(row)
    adaptive = next(r for r in lm.grid() if r.name.startswith("adaptive: ADX 25"))
    assert adaptive.adapt(row) == (20, 3) and adaptive.passes(row)      # NIFTY moved 0.4 % since the open: ADX 20
    flat_day = {**row, "nifty_move": 0.1}
    assert adaptive.adapt(flat_day) == (25, 3) and adaptive.passes(flat_day)   # ADX 25 still clears 25
    assert not adaptive.passes({**flat_day, "adx": 22.0})
    skip = next(r for r in lm.grid() if r.name == "regime: 3 of 4, ADX 20, no alert in a NIFTY downtrend")
    assert skip.passes({**row, "regime": "uptrend"}) and not skip.passes({**row, "regime": "downtrend"})


def test_stats_drawdown_streak_profit_factor_and_empty_days():
    rows = [_row(t="10:00", net=1000.0), _row(t="11:00", result="STOP", r=-1.0, net=-400.0),
            _row(t="12:00", result="STOP", r=-1.0, net=-300.0), _row(t="13:00", result="TIME", r=0.1, net=-20.0),
            _row(session="2026-10-28", t="10:00", result="NO_BARS", r=None, net=None)]
    s = lm.stats(rows, ["2026-10-27", "2026-10-28", "2026-10-29"])
    assert s["alerts"] == 5 and s["judged"] == 4 and s["a_min"] == 0 and s["a_max"] == 4
    assert s["total"] == 280.0 and s["max_dd"] == 720.0 and s["streak"] == 3
    assert s["pf"] == round(1000 / 720, 2) and s["win"] == 0.25 and s["pos_days"] == 1
    assert lm.method_notes(rows)[1].startswith("- Win rate counts only T1 hits. 1 of 4")


def test_the_grid_holds_every_setting_tried_and_the_live_rule():
    names = {r.name for r in lm.grid()}
    assert "3 of 4, ADX 20" in names and "4 of 4, ADX 40, DI gap 20, ADX must" in names
    assert len([n for n in names if n.startswith(("3 of 4", "4 of 4"))]) >= 80
    assert any("Fisher" in n for n in names) and any("Supertrend" in n for n in names)


def test_the_switching_rule_takes_each_regimes_best_and_nothing_where_every_rule_loses(monkeypatch):
    monkeypatch.setattr(lm, "MIN_REGIME_ALERTS", 1)
    strong, weak = lm.Rule("strong", min_agree=4, adx_min=30), lm.Rule("weak", min_agree=4, adx_min=20)
    rows = [{**_row(adx=35.0, breakout=True, ema=True, net=900.0), "regime": "uptrend"},
            {**_row(adx=25.0, breakout=True, ema=True, net=-500.0, t="11:00"), "regime": "uptrend"},
            {**_row(adx=25.0, breakout=True, ema=True, net=300.0, t="12:00"), "regime": "sideways"},
            {**_row(adx=35.0, breakout=True, ema=True, net=-800.0, t="13:00"), "regime": "downtrend"}]
    days = ["2026-10-27"]
    assert lm.best([strong, weak], rows, days, "uptrend") is strong
    assert lm.best([strong, weak], rows, days, "sideways") is weak
    assert lm.best([strong, weak], rows, days, "downtrend") is None             # both lose: take nothing
    sw, single = lm.switch([strong, weak], rows, days, "test")
    assert single is strong and [sw.passes(r) for r in rows] == [True, False, True, False]
    assert "downtrend: take nothing" in sw.name


def test_lane_check_passes_run_day_overrides_through():
    from pathlib import Path
    from types import SimpleNamespace

    from backtest.sandbox import lane_check
    args = SimpleNamespace(data_dir="d", orchestrator_db="o", memory_budget_mb=2048, start="09:15", end="15:45",
                           watchlist_ledger=None, allow_during_freeze=False,
                           override=["option_lane.qualification.min_agree=0"])
    cmd = lane_check.replay_command("2026-10-27", args, Path("/x"))
    assert cmd[-2:] == ["--override", "option_lane.qualification.min_agree=0"]
