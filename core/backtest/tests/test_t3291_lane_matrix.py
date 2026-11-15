"""The qualification matrix (backtest.sandbox.lane_matrix): rules scored offline from one per-trigger table. SYNTHETIC
rows. Fails on the code before it (no matrix module; qualify did not record the DI pair, so the DI gap could not be
re-scored without a replay per rule)."""
from __future__ import annotations

from backtest.sandbox import lane_matrix as lm


def _row(session="2026-10-27", side="CE", adx=25.0, plus=30.0, minus=20.0, result="T1", r=1.0, net=500.0, t="10:00",
         **agree):
    outcome = {"symbol": "X", "side": side, "family": "f", "source": "list", "contract": "X26NOV100CE", "lot_size": 50,
               "entry": 100.0, "stop": 90.0, "t1": 110.0, "result": result, "exit": 110.0, "r": r, "net_per_lot": net,
               "bar_close_at": f"{session}T{t}:00+05:30", "exit_at": f"{session}T{t}:20+05:30"}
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


def test_mvp_drawdown_is_one_definition_independent_of_the_order_of_simultaneous_alerts():
    """10 Nov: the matrix showed ₹50,073 and the portfolio ₹52,788 for the same trades (alerts of one second summed in
    file order vs symbol order). The one definition books at the exit minute: any tie order gives one figure, and the
    stats table and the portfolio table agree."""
    day = "2026-10-27"
    a = {**_at(day, "10:00", net=-300.0), "symbol": "A", "exit_at": f"{day}T10:30:00+05:30"}
    b = {**_at(day, "10:00", net=500.0), "symbol": "B", "exit_at": f"{day}T10:30:00+05:30"}
    c = {**_at(day, "10:00", net=-400.0), "symbol": "C", "exit_at": f"{day}T11:00:00+05:30"}
    one = lm.stats([a, b, c], [day])["max_dd"]
    assert one == lm.stats([b, a, c], [day])["max_dd"] == lm.stats([c, b, a], [day])["max_dd"] == 400.0
    assert lm.portfolio([c, a, b], [day], None)["max_dd"] == one


def test_mvp_table_takes_the_alerted_rows_time_not_a_later_pass(tmp_path, monkeypatch):
    """10 Nov: fired_at came from the LAST lane row of an idea (a later pass), 637 of 2458 rows."""
    import backtest.sandbox.lane_outcome as lo
    import backtest.sandbox.lane_pass as lp
    (tmp_path / "manifest.json").write_text('{"session": "2026-10-27"}', encoding="utf-8")
    lane = [{"idea_id": "i1", "state": "ALERTED", "fired_at": "2026-10-27T10:00:05+05:30", "quote": {}},
            {"idea_id": "i1", "state": "ALREADY_ALERTED", "fired_at": "2026-10-27T14:30:05+05:30"}]
    monkeypatch.setattr(lp, "read_lane", lambda run_dir: lane)
    outcome = {"idea_id": "i1", "symbol": "X", "side": "CE", "family": "f", "source": "list", "contract": "X26NOV100CE",
               "lot_size": 50, "entry": 100.0, "stop": 90.0, "t1": 110.0, "result": "T1", "exit": 110.0, "r": 1.0,
               "net_per_lot": 400.0, "bar_close_at": "2026-10-27T10:00:00+05:30"}
    monkeypatch.setattr(lo, "run_outcomes", lambda run_dir: [outcome])
    assert lm.table(tmp_path)[0]["fired_at"] == "2026-10-27T10:00:05+05:30"


def test_the_grid_holds_every_setting_tried_and_the_live_rule():
    names = {r.name for r in lm.grid()}
    assert "3 of 4, ADX 20" in names and "4 of 4, ADX 40, DI gap 20, ADX must" in names
    assert len([n for n in names if n.startswith(("3 of 4", "4 of 4"))]) >= 80
    assert any("Fisher" in n for n in names) and any("Supertrend" in n for n in names)


def test_the_switching_rule_takes_each_regimes_best_and_nothing_where_every_rule_loses():
    strong, weak = lm.Rule("strong", min_agree=4, adx_min=30), lm.Rule("weak", min_agree=4, adx_min=20)
    rows = [{**_row(adx=35.0, breakout=True, ema=True, net=900.0), "regime": "uptrend"},
            {**_row(adx=25.0, breakout=True, ema=True, net=-500.0, t="11:00"), "regime": "uptrend"},
            {**_row(adx=25.0, breakout=True, ema=True, net=300.0, t="12:00"), "regime": "sideways"},
            {**_row(adx=35.0, breakout=True, ema=True, net=-800.0, t="13:00"), "regime": "downtrend"}]
    days = ["2026-10-27"]
    assert lm.best([strong, weak], rows, days, "uptrend", 1) is strong
    assert lm.best([strong, weak], rows, days, "sideways", 1) is weak
    assert lm.best([strong, weak], rows, days, "downtrend", 1) is None             # both lose: take nothing
    sw, single = lm.switch([strong, weak], rows, days, "test", 1)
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


# ---------------------------------------------------------------------------------------------------- T-3291 router
def _at(session, hhmm, **over):
    row = _row(session=session, t=hhmm, breakout=True, ema=True, **over)
    h, m = map(int, hhmm.split(":"))
    row["exit_at"] = f"{session}T{h + (m + 30) // 60:02d}:{(m + 30) % 60:02d}:00+05:30"   # held 30 minutes
    return row


def test_the_router_is_the_configured_rule_per_regime_and_unknown_takes_nothing():
    route = lm.router()
    row = _row(breakout=True, ema=True)                        # ADX 25, DI gap 10; adx, breakout, ema, market agree
    assert route.by_regime["downtrend"] is not None and route.fallback is None   # owner 16 Nov 2026: a downtrend rule
    up = {**row, "regime": "uptrend", "ema": False}
    assert not route.passes(up)                                # ADX needs a DI gap above 10 there: 2 of 4
    assert route.passes({**up, "di_gap": 11.0})
    assert route.passes({**row, "regime": "sideways"})         # owner 16 Nov 2026: 3 of the 4, DI gap 0 there
    assert route.passes({**row, "regime": "sideways", "ema": False})
    assert not route.passes({**row, "regime": "sideways", "ema": False, "breakout": False})
    assert route.passes({**row, "regime": "downtrend", "di_gap": 30.0})
    assert not route.passes({**row, "regime": "downtrend", "ema": False})   # DI gap 10 is not above 10: 2 of 4
    assert not route.passes({**row, "regime": "unknown", "di_gap": 30.0})


def test_same_candle_counts_and_the_target_first_reading():
    rows = [_row(net=-400.0, result="STOP"), _row(t="11:00", net=-500.0, result="STOP"), _row(t="12:00", net=300.0)]
    rows[0].update(ambiguous=True, net_target_first=900.0)
    c = lm.same_candle(rows, ["2026-10-27"])
    assert (c["judged"], c["both"], c["stop_first"], c["target_first"]) == (3, 1, -600.0, 700.0)


def test_the_portfolio_cap_refuses_at_the_alerts_own_time_never_afterwards():
    day = "2026-10-27"
    rows = [_at(day, "10:00", net=100.0), _at(day, "10:05", net=-50.0), _at(day, "10:10", net=70.0),
            _at(day, "10:31", net=40.0)]                       # the 10:00 one has closed by 10:31
    free = lm.portfolio(rows, [day], None)
    assert (free["taken"], free["refused"], free["peak_open"], free["total"]) == (4, 0, 3, 160.0)
    two = lm.portfolio(rows, [day], 2)
    assert (two["taken"], two["refused"], two["total"]) == (3, 1, 90.0)   # 10:10 refused; 10:31 finds room
    assert two["peak_capital"] == 2 * 100.0 * 50 and two["avg_capital"] > 0
    assert lm.zero_days(rows, lm.Rule("x", min_agree=3), [day, "2026-10-28"]) == ["2026-10-28"]
