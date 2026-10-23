"""T-1596: a trade whose holding window has not closed is "still open", never a verdict figure.

After T-1581 a stock idea is labelled over its real holding period (Flash 10, Short Term 63 sessions). A trade entered
less than that before the end of the data is only marked at the last close (``horizon_complete: false``). The gate
cells already left those out (stats.known_as_of); the summaries (stats.summarise, stats.json, the card lookup) counted
them in n, T1 rate, expectancy, totals and drawdown. Now one helper (stats.horizon_closed) decides for both, and the
summaries count the open ones separately as ``still_open``.
"""
from replay_lab.backtest import load_config, lookup, stats

CONFIG = load_config()


def trade(session, net, outcome="T1_BEFORE_STOP", complete=True, symbol="AAA"):
    return {"layer": "MODELLED", "interval": "5minute", "symbol": symbol, "family": "STAGED_BREAKOUT", "side": "CE",
            "session": session, "entry_at": f"{session}T10:00:00+05:30", "outcome": outcome, "net_rupees": net,
            "time_to_t1_minutes": 12.0 if outcome == "T1_BEFORE_STOP" else None, "ambiguous": False,
            "regime": "TREND_UP", "contract": "AAA~MODEL", "horizon_complete": complete}


def test_summarise_leaves_open_windows_out_of_the_verdict_and_counts_them():
    closed = [trade("2026-01-01", 100), trade("2026-01-02", -300, "STOP_FIRST")]
    # marked at the last close: a big paper gain that must not lift the expectancy or the T1 rate
    still_open = [trade("2026-01-05", 5000, "T1_BEFORE_STOP", complete=False),
                  trade("2026-01-05", 0.0, "NEITHER", complete=False)]
    no_data = [{**trade("2026-01-03", None, "NO_DATA"), "net_rupees": None}]
    s = stats.summarise(closed + still_open + no_data)
    assert s["n"] == 2 and s["still_open"] == 2 and s["no_data"] == 1
    assert s["t1_rate"] == 0.5 and s["expectancy_rupees"] == -100 and s["total_rupees"] == -200
    assert s["to"] == "2026-01-02" and s["sessions"] == 2 and s["max_drawdown_rupees"] == 300
    assert s["baseline"]["n"] == 2


def test_summarise_with_only_open_trades_has_no_verdict_figures():
    s = stats.summarise([trade("2026-01-05", 900, complete=False)])
    assert s == {"n": 0, "still_open": 1, "no_data": 0}


def test_summary_and_gate_use_the_same_rule():
    rows = [trade("2026-01-01", 100), trade("2026-01-05", 900, complete=False), {**trade("2026-01-02", 50),
                                                                                 "horizon_complete": None}]
    for r in rows:
        assert stats.horizon_closed(r) == stats.known_as_of(r, None)
    legacy = trade("2026-01-01", 100)
    del legacy["horizon_complete"]                       # rows written before the field existed count as closed
    assert stats.horizon_closed(legacy) and stats.summarise([legacy])["n"] == 1


def test_card_lookup_shows_still_open_beside_n(tmp_path):
    rows = [trade(f"2026-11-{d:02d}", 10 * d) for d in range(1, 9)]
    rows += [trade("2026-11-04", 7000, complete=False)]        # development session, window not closed
    path = tmp_path / "stats.json"
    stats.write(stats.build(rows, CONFIG, holdout_fraction=0.25), path)
    lookup.reset_cache()
    got = lookup.backtest_for("AAA", "STAGED_BREAKOUT", "CE", "OPTION", config=CONFIG, stats_path=path)
    dev = got["layers"]["MODELLED|5minute"]["symbol"]["development"]
    assert dev["n"] == 4 and dev["still_open"] == 1
    assert dev["total_rupees"] == 100 and dev["expectancy_rupees"] == 25   # 10+20+30+40; the 7000 is left out
    lookup.reset_cache()
