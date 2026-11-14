"""T-3205 (owner 7 Nov 2026: alerts adjust by market type, up, down and sideways): the smallest safe step. Each My strategy row's
nightly backtest and live forward record split by market type, shown on the Backtest card as a labelled tilt (UNCALIBRATED). It is a label:
it never switches a setup off, ranks, sizes, gates or changes which alerts fire. Fails on the old code: no by-market split in the forward
record or the nightly figure, no ``market_tilt`` on the card. SIMULATED rows, fixed sessions; no clock, no Kite."""
from __future__ import annotations

from backtest import research_rules as rr
from ideas.ideas import my_strategies as my
from ideas.paper_ledger import PaperLedger
from ideas.tests.test_t3144_my_strategies import REAL, ledger_row


def _bt(n, mean, t):
    return {"n": n, "mean": mean, "t": t, "win_pct": 50.0}


def _view(market: dict, name="MY_TEST") -> dict:
    """A research rules view (rr._view_of's shape) with one row whose primary line is split by market type."""
    return {"state": "OK", "session": "2026-11-09", "built_at": "2026-11-09T20:00:00+05:30",
            "rules": [{"name": name, "state": "OK", "development": {"span": "2016-2026"},
                       "tiers": {"signal": {"tier": rr.NO_EDGE, "primary": _bt(200, 0.05, 1.0), "forward": {"n": 3}}},
                       "lines": {"signal": {"market": market, "years": {}, "halves": {}}}}]}


def test_the_forward_record_is_split_by_the_market_type_stored_at_entry():
    rows = [ledger_row(0.5, 500, regime_label="TREND_UP"), ledger_row(-1.0, -800, regime_label="TREND_UP"),
            ledger_row(0.2, 200, regime_label="RANGE"), ledger_row(0.1, 100, regime_label="TREND_DOWN"),
            ledger_row(0.3, 300, regime_label="UNMAPPED"), ledger_row(0.4, 400)]
    got = my.forward_results(rows)["MY_TEST"]["by_market"]
    assert got["up"] == {"trades": 2, "wins": 1, "mean_net_r": -0.25}
    assert got["sideways"]["trades"] == 1 and got["down"]["trades"] == 1
    assert got["unknown"]["trades"] == 2   # an unmapped or missing label is never guessed into a market type


def test_the_nightly_figure_carries_the_backtest_split_of_its_primary_line():
    view = _view({"TREND_UP": _bt(95, 0.159, 2.54), "RANGE": _bt(45, 0.141, 1.65), "TREND_DOWN": _bt(41, -0.135, -0.73)})   # T-3346: the library's regime labels
    got = my.nightly_of("MY_TEST", view)["by_market"]
    assert got["up"] == {"n": 95, "mean_net_pct": 0.159, "t": 2.54, "win_pct": 50.0}
    assert set(got) == {"up", "sideways", "down"}
    assert "by_market" not in my.nightly_of("MY_NONE", view)   # a row the library has not run says why, with no split


def test_the_tilt_reads_each_market_type_by_the_library_thresholds():
    nightly = {"by_market": {"up": {"n": 95, "mean_net_pct": 0.159, "t": 2.54}, "sideways": {"n": 45, "mean_net_pct": 0.141, "t": 1.65},
                             "down": {"n": rr.MIN_N, "mean_net_pct": -0.01, "t": -0.2}}}
    tilt = my.market_tilt(None, nightly)
    assert tilt["label"] == "UNCALIBRATED" and "never a gate" in tilt["basis"]
    assert [(c["market"], c["tilt"]) for c in tilt["cells"]] == [("up", my.TILT_HOLDS), ("sideways", my.TILT_UNCLEAR), ("down", my.TILT_LOSES)]
    assert tilt["line"].startswith("By market type (UNCALIBRATED, a label): up: holds up (backtest +0.159 % on 95, t 2.5; live none yet)")
    few = my.market_tilt(None, {"by_market": {"up": {"n": rr.MIN_N - 1, "mean_net_pct": 3.0, "t": 9.0}}})
    assert [c["tilt"] for c in few["cells"]] == [my.TILT_UNCLEAR] * 3   # too few trades, or no backtest: not clear, never a guess


def test_t3500_a_stock_row_graded_on_todays_fo_list_says_survivorship():
    """Review 13 Nov 2026: the tilt basis never said a stock row was graded on today's F&O list for every past date."""
    market = {"TREND_UP": _bt(95, 0.159, 2.54)}
    stock = _view(market)
    stock["rules"][0]["universe"] = ["FNO_STOCKS"]
    stock["fo_stock_universe"] = "TODAY'S F&O LIST for every date (survivorship: T-3448 switch off)"   # rr.run's words when off
    said = my.market_tilt(None, my.nightly_of("MY_TEST", stock))["basis"]
    assert "survivorship" in said and said.endswith(my.SURVIVORSHIP_WORDS)
    dated = {**stock, "fo_stock_universe": {"basis": "POINT_IN_TIME_FO_MEMBERSHIP", "coverage": {}, "events": {}}}
    assert "survivorship" not in my.market_tilt(None, my.nightly_of("MY_TEST", dated))["basis"]
    index = _view(market)
    index["rules"][0]["universe"] = ["NIFTY"]
    assert "survivorship" not in my.market_tilt(None, my.nightly_of("MY_TEST", index))["basis"]   # an index has no F&O list


def test_a_losing_live_record_lowers_the_tilt_one_step_and_never_raises_it():
    nightly = {"by_market": {"up": {"n": 95, "mean_net_pct": 0.159, "t": 2.54}, "down": {"n": 50, "mean_net_pct": -0.2, "t": -1.0}}}
    losing = {"by_market": {"up": {"trades": rr.MIN_N, "mean_net_r": -0.05}, "down": {"trades": rr.MIN_N, "mean_net_r": 0.4}}}
    cells = {c["market"]: c["tilt"] for c in my.market_tilt(losing, nightly)["cells"]}
    assert cells == {"up": my.TILT_UNCLEAR, "sideways": my.TILT_UNCLEAR, "down": my.TILT_LOSES}
    short = {"by_market": {"up": {"trades": rr.MIN_N - 1, "mean_net_r": -0.5}}}
    assert my.market_tilt(short, nightly)["cells"][0]["tilt"] == my.TILT_HOLDS   # under MIN_N live trades the backtest tilt stands


def test_the_card_carries_the_tilt_and_nothing_ranks_or_gates_on_it(tmp_path, monkeypatch):
    from ideas.backtest_view import my_view as view
    from ideas.ideas import idea_rank
    monkeypatch.setenv(my.CONFIG_ENV, str(REAL))
    body = view(PaperLedger(tmp_path / "none.sqlite3"), {})
    for row in body["strategies"]:
        assert row["market_tilt"]["label"] == "UNCALIBRATED" and len(row["market_tilt"]["cells"]) == 3, row["id"]
    assert not {"market_tilt", "by_market", "tilt"} & set(idea_rank.INPUTS)
