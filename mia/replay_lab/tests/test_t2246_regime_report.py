"""T-2246: backtest verdicts per family x side x layer x regime, with the T-1006 loss-filter rule variants."""
import json
from datetime import datetime, timedelta, timezone

from replay_lab.backtest import regime_report as rr

GATE_CACHE = {"bootstrap": {"samples": 200, "ci_level": 0.9, "seed": 225, "min_trades": 5},
              "cost_stress_multiplier": 2.0}
MINIMUM = {"min_trades": 4, "min_sessions": 2}
IST = timezone(timedelta(hours=5, minutes=30))


def trade(session, net, outcome="T1_BEFORE_STOP", family="STAGED_BREAKOUT", side="CE", layer="MODELLED",
          interval="5minute", regime="TREND_UP", minute=30, **extra):
    at = datetime.fromisoformat(f"{session}T10:{minute:02d}:00+05:30")
    return {"family": family, "side": side, "layer": layer, "interval": interval, "session": session,
            "entry_at": at.isoformat(), "symbol": "TEST", "outcome": outcome, "net_rupees": net,
            "risk_rupees": 1000.0, "reward_rupees": 1500.0, "cost_rupees": 100.0, "slippage_rupees": 20.0,
            "regime": regime, **extra}


def cells(report, name):
    return {(c["family"], c["side"], c["layer"], c["regime"]): c for c in report["rule_sets"][name]}


def fixture():
    up = [trade(f"2026-10-0{d}", 500.0) for d in (1, 2)] + [trade(f"2026-10-0{d}", 400.0, minute=40) for d in (1, 2)]
    rng = [trade("2026-10-05", -800.0, "STOP_FIRST", regime="RANGE")]
    cf = [trade("2026-10-01", -1000.0, "STOP_FIRST", loss_filters_failed="market_agrees"),
          trade("2026-10-02", -900.0, "STOP_FIRST", loss_filters_failed="cost_share,late_cutoff")]
    other = [trade("2026-10-01", 50.0, family="INTRADAY_X", layer="REAL_OPTION", interval="minute")]
    still_open = [trade("2026-10-06", 9999.0, horizon_complete=False)]
    return up + rng + other + still_open, cf


def test_cells_by_regime_with_figures_and_too_few():
    trades, cf = fixture()
    report = rr.build(trades, cf, rr.daily_regime, GATE_CACHE, MINIMUM)
    cur = cells(report, rr.CURRENT)
    up = cur[("STAGED_BREAKOUT", "CE", "MODELLED|5minute", "TREND_UP")]
    assert up["n"] == 4 and up["sessions"] == 2 and up["expectancy"] == 450.0
    assert up["stressed_expectancy"] == 430.0                       # slippage 20 x (2 - 1) more
    assert up["t1_rate"] == 1.0 and up["break_even_t1_rate"] == round(1.1 / 2.5, 4)
    assert up["net_r"] == 0.45 and up["verdict"].startswith("positive")
    assert cur[("STAGED_BREAKOUT", "CE", "MODELLED|5minute", "RANGE")]["verdict"] == rr.TOO_FEW
    assert cur[("STAGED_BREAKOUT", "CE", "MODELLED|5minute", "ALL")]["n"] == 5   # still-open trade never counts
    assert ("INTRADAY_X", "CE", "REAL_OPTION|minute", "TREND_UP") in cur
    assert report["trades_by_regime"] == {"RANGE": 1, "TREND_UP": 5}


def test_loss_filter_rule_sets():
    trades, cf = fixture()
    report = rr.build(trades, cf, rr.daily_regime, GATE_CACHE, MINIMUM)
    key = ("STAGED_BREAKOUT", "CE", "MODELLED|5minute", "TREND_UP")
    assert cells(report, rr.OLD)[key]["n"] == 6                     # kept + both would-have-been rows
    assert cells(report, "market_agrees alone")[key]["n"] == 5      # drops only the market_agrees row
    assert cells(report, "cost_share alone")[key]["n"] == 5
    assert cells(report, "late_cutoff alone")[key]["n"] == 5
    assert cells(report, rr.OLD)[key]["expectancy"] < cells(report, rr.CURRENT)[key]["expectancy"]
    # families without LOSS_FILTER rows appear only in the rule in force
    assert not any(c["family"] == "INTRADAY_X" for c in report["rule_sets"][rr.OLD])
    assert report["loss_filter_rows"] == 2
    assert "too few to judge" in rr.markdown({**report, "regime_source": "daily", "regime_basis": "row"})


def test_since_filter_keeps_only_later_sessions():
    trades, cf = fixture()
    report = rr.build(trades, cf, rr.daily_regime, GATE_CACHE, MINIMUM, since="2026-10-02")
    assert cells(report, rr.CURRENT)[("STAGED_BREAKOUT", "CE", "MODELLED|5minute", "TREND_UP")]["n"] == 2


def test_counterfactuals_only_from_loss_filter_rows():
    rows = [{"reason_code": "LOSS_FILTER", "counterfactual": {"a": 1}}, {"reason_code": "NOT_ACTIVATED"},
            {"reason_code": "LOSS_FILTER"}]
    assert rr.counterfactuals(rows) == [{"a": 1}]


def test_intraday_regime_is_last_closed_bar_and_live_vocabulary():
    day = datetime(2026, 10, 1, tzinfo=IST)
    labels = [(day.replace(hour=15, minute=30) - timedelta(days=1), "TRENDING_BEARISH"),
              (day.replace(hour=9, minute=20), "BREAKOUT_FORMING"),
              (day.replace(hour=10, minute=0), "RANGE_BOUND"),
              (day.replace(hour=11, minute=0), "HIGH_VOLATILITY")]
    regime = rr.IntradayRegime(labels)
    at = lambda h, m: {"entry_at": day.replace(hour=h, minute=m).isoformat()}
    assert regime(at(9, 16)) == "TREND_DOWN"     # before 09:20: the previous session's last bar
    assert regime(at(9, 59)) == "TREND_UP"       # FORMING maps to its direction
    assert regime(at(10, 0)) == "RANGE"          # a bar closed at the entry instant counts
    assert regime(at(11, 5)) == "unknown"        # no trend equivalent
    assert rr.IntradayRegime([])(at(10, 0)) == "unknown"


def test_main_writes_json_and_markdown(tmp_path, capsys):
    trades, cf = fixture()
    bt = tmp_path / "backtest"
    bt.mkdir()
    (bt / "trades.jsonl").write_text("\n".join(json.dumps(t) for t in trades), encoding="utf-8")
    (bt / "rejected_candidates.jsonl").write_text(
        "\n".join(json.dumps({"reason_code": "LOSS_FILTER", "counterfactual": c}) for c in cf), encoding="utf-8")
    before = {p.name: p.read_bytes() for p in bt.iterdir()}
    assert rr.main(["--root", str(tmp_path), "--regime-source", "daily", "--out", str(tmp_path / "out"),
                    "--format", "json"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["regime_source"] == "daily" and printed["loss_filter_rows"] == 2
    assert (tmp_path / "out" / "regime_report.md").read_text(encoding="utf-8").startswith("# Backtest by market regime")
    assert {p.name: p.read_bytes() for p in bt.iterdir()} == before   # read-only on the cache
