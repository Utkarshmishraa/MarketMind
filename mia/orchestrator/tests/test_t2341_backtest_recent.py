"""T-2341 (owner 29 Oct: the Backtest cards "don't look to have changed since inception"): the families read adds the
long run by market regime, and (page route only) the last 20 / 60 tested sessions, the sessions since the previous
run, the loss-filter effect and the real-option sample, through replay_lab.backtest.regime_report.build. SIMULATED
trades on a fixed calendar; no clock."""
from __future__ import annotations

import json
from datetime import date, timedelta

from orchestrator import backtest_summary as bs
from replay_lab.backtest import gate_store

MIN = {"min_trades": 30, "min_sessions": 20}


def _sessions(n: int) -> list[str]:
    day, out = date(2026, 6, 1), []
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def _trade(session: str, net: float, layer: str = "MODELLED", interval: str = "5minute", family: str = "STAGED_BREAKOUT",
           outcome: str = "T1_BEFORE_STOP", **extra) -> dict:
    return {"family": family, "side": "CE", "layer": layer, "interval": interval, "session": session,
            "entry_at": f"{session}T10:00:00+05:30", "symbol": "NIFTY", "outcome": outcome, "net_rupees": net,
            "regime": "TREND_UP", **extra}


def _book(n_sessions: int = 70) -> tuple[list[dict], list[dict], list[str]]:
    days = _sessions(n_sessions)
    trades = [_trade(d, -100.0, outcome="STOP_FIRST") for d in days[:-20]] + [_trade(d, 50.0) for d in days[-20:]]
    trades += [_trade(d, 200.0, layer="REAL_OPTION", interval="minute") for d in days[-5:]]
    cf = [_trade(d, -300.0, outcome="STOP_FIRST", loss_filters_failed="cost_share") for d in days[-10:]]
    return trades, cf, days


def test_each_family_row_splits_the_long_run_by_market_trend():
    cells = [{"scope": "UNIVERSE", "family": "F", "side": "CE", "regime_key": key, "layer": "MODELLED|5minute", "n": n,
              "expectancy": e, "t1_rate": 0.5, "sessions": 40} for key, n, e in
             (("TREND_UP|LOW|ALIGNED", 30, -100.0), ("TREND_UP|HIGH|AGAINST", 10, 100.0), ("RANGE|LOW|ALIGNED", 20, 10.0),
              ("None|LOW|ALIGNED", 5, 1.0))]
    row = bs.summarize(cells, [])[0]
    assert [r["regime"] for r in row["by_regime"]] == ["TREND_UP", "RANGE", "unknown"]
    up = row["by_regime"][0]
    assert up["trades"] == 40 and up["expectancy_rs"] == -50.0
    assert row["trades"] == 65   # the family total is unchanged by the split


def test_recent_windows_show_what_the_newest_sessions_did_next_to_the_long_run():
    trades, cf, days = _book()
    out = bs.recent_report(trades, cf, days, days[-3], {}, MIN)
    assert out["state"] == "OK"
    assert out["windows"]["20"] == {"sessions": 20, "from_session": days[-20], "to_session": days[-1]}
    fam = out["families"]["STAGED_BREAKOUT|CE"]
    # last 20 sessions: 20 modelled +50 trades and 5 real-option +200 trades, trade-weighted like the long run
    assert fam["last_20"]["trades"] == 25 and fam["last_20"]["expectancy_rs"] == 80.0
    assert fam["last_60"]["trades"] == 65 and fam["last_60"]["expectancy_rs"] < fam["last_20"]["expectancy_rs"]
    assert fam["last_20"]["enough"] is False   # 25 trades < the certification minimum of 30
    # the newest run added two sessions after the previous run's covered day: their trades alone
    assert out["previous_run"] == {"covered_through": days[-3], "new_sessions": days[-2:]}
    assert fam["since_previous_run"]["trades"] == 4 and fam["since_previous_run"]["expectancy_rs"] == 125.0
    assert fam["real_option"] == {**fam["real_option"], "trades": 5, "expectancy_rs": 200.0}


def test_the_loss_filter_effect_compares_the_rule_in_force_with_the_old_rule_on_the_same_sessions():
    trades, cf, days = _book()
    lf = bs.recent_report(trades, cf, days, None, {}, MIN)["families"]["STAGED_BREAKOUT|CE"]["loss_filter"]
    assert lf["sessions"] == 60 and lf["filtered_trades"] == 10
    assert round(lf["filtered_expectancy_rs"]) == -300     # what the filtered trades would have made
    assert lf["old_rule"]["expectancy_rs"] < lf["kept"]["expectancy_rs"]


def test_no_previous_run_or_no_new_session_is_stated_not_zero():
    trades, cf, days = _book()
    assert bs.recent_report(trades, cf, days, None, {}, MIN)["families"]["STAGED_BREAKOUT|CE"]["since_previous_run"] is None
    same = bs.recent_report(trades, cf, days, days[-1], {}, MIN)
    assert same["previous_run"]["new_sessions"] == [] and same["families"]["STAGED_BREAKOUT|CE"]["since_previous_run"] is None
    assert bs.recent_report([], [], [], None, {}, MIN)["state"] == "UNAVAILABLE"


def _files(tmp_path, trades, cf):
    t, r = tmp_path / "trades.jsonl", tmp_path / "rejected.jsonl"
    t.write_text("".join(json.dumps(x, separators=(",", ":")) + "\n" for x in trades), encoding="utf-8")
    r.write_text("".join(json.dumps({"reason_code": "LOSS_FILTER", "counterfactual": c}, separators=(",", ":")) + "\n"
                         for c in cf) + json.dumps({"reason_code": "OTHER"}) + "\n", encoding="utf-8")
    return t, r


def test_only_the_recent_and_real_option_rows_are_decoded(tmp_path, monkeypatch):
    trades, cf, days = _book(200)
    trades.append(_trade(days[0], 1.0, layer="REAL_OPTION", interval="minute"))   # an old real-option row is kept
    t, r = _files(tmp_path, trades, cf)
    decoded: list[int] = []
    real_loads = json.loads
    monkeypatch.setattr(bs.json, "loads", lambda s, *a, **k: decoded.append(1) or real_loads(s, *a, **k))
    got, got_cf, sessions = bs.read_recent_inputs(t, r, None)
    assert sessions == days and len(got_cf) == 10
    assert min(x["session"] for x in got if x["layer"] == "MODELLED") == days[-60]
    assert any(x["session"] == days[0] for x in got)
    assert len(decoded) < len(trades)   # the 140 older modelled rows stay text


def test_the_page_read_carries_recent_rows_and_the_submit_summary_does_not(tmp_path, monkeypatch):
    monkeypatch.setattr("orchestrator.backtest_freshness.current_cached", lambda now=None: {"state": "CURRENT", "stale": False})
    trades, cf, days = _book()
    t, r = _files(tmp_path, trades, cf)
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    for as_of in (days[-2], days[-1]):   # covered_through = the day before as_of
        run = store.begin_run("v1", as_of, inputs={})
        store.finish_run(run, "v1", [{"scope": "UNIVERSE", "symbol": "*", "family": "STAGED_BREAKOUT", "side": "CE",
                                      "regime_key": "TREND_UP|LOW|ALIGNED", "layer": "MODELLED|5minute", "n": 10,
                                      "expectancy": -1.0}], [], 1, as_of, samples=[])
    reader = gate_store.GateStore(store.path, read_only=True)
    summary = bs.build_summary(lambda: (reader, "v1"))
    assert "recent" not in summary and "recent" not in summary["families"][0]   # family_submit_allowed reads this
    out = bs.attach_recent(summary, reader, files=lambda: (t, r, {}), minimum=lambda: MIN)
    assert out["recent"]["state"] == "OK" and out["recent"]["previous_run"]["covered_through"] == (
        date.fromisoformat(days[-2]) - timedelta(days=1)).isoformat()
    assert out["families"][0]["recent"]["last_20"]["trades"] == 25
    assert out["families"][0]["by_regime"][0]["regime"] == "TREND_UP"


def test_an_unreadable_trades_file_is_stated_and_the_long_run_stays(tmp_path):
    summary = {"state": "OK", "families": [{"family": "F", "side": "CE", "trades": 3}], "run": {}}
    out = bs.attach_recent(summary, None, files=lambda: (tmp_path / "none.jsonl", tmp_path / "none2.jsonl", {}),
                           minimum=lambda: MIN)
    assert out["recent"]["state"] == "UNAVAILABLE" and "FileNotFoundError" in out["recent"]["reason"]
    assert out["families"][0] == {"family": "F", "side": "CE", "trades": 3, "recent": None}


def test_old_loss_filter_rows_are_never_decoded(tmp_path, monkeypatch):
    # 30 Oct 00:50 live: decoding every 10-year loss-filter row pinned decisions at 3.95 of 4 GB
    trades, cf, days = _book(200)
    old = [{**c, "session": days[0]} for c in cf] * 50
    t, r = _files(tmp_path, trades, cf + old)
    decoded: list[str] = []
    real_loads = json.loads
    monkeypatch.setattr(bs.json, "loads", lambda s, *a, **k: decoded.append(s) or real_loads(s, *a, **k))
    _got, got_cf, _sessions = bs.read_recent_inputs(t, r, None)
    assert len(got_cf) == 10
    assert not any(days[0] in s and "LOSS_FILTER" in s for s in decoded)
