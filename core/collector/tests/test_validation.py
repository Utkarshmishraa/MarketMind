from datetime import date, datetime, timedelta

import pytest
import yaml

from collector import validation as v
from collector.bars import IST

COSTS = yaml.safe_load((v.CONFIG_DIR / "costs.yaml").read_text(encoding="utf-8"))
BLOCK = COSTS["equity_intraday"]


def sig(session="2026-10-01", side="CE", entry=100.0, r=1.0, g1=1.0, g15=1.5, out1="TARGET", out15="TARGET", status="OK"):
    ts = datetime.fromisoformat(f"{session}T10:00:00+05:30")
    return {"symbol": "AAA", "side": side, "session": session, "entry": entry, "close_ts": ts.isoformat(),
            "outcome": {"status": status, "r_price": r, "targets": {
                "1.0": {"outcome": out1, "r": g1, "minutes": 20.0, "ambiguous": False},
                "1.5": {"outcome": out15, "r": g15, "minutes": 30.0, "ambiguous": False}}}}


def test_cost_mirror_matches_the_backtest_engine():
    eng = pytest.importorskip("backtest.core.engine")
    for side in ("BUY", "SELL"):
        ours = v.equity_costs(2500.0, 2512.0, 40, side, BLOCK)
        theirs = eng.equity_costs(2500.0, 2512.0, 40, side, BLOCK)
        assert ours["total"] == pytest.approx(theirs["total"], abs=0.05)
        assert ours["stt"] == pytest.approx(theirs["stt"], abs=0.01)


def test_cost_in_r_is_positive_and_scales_inversely_with_r():
    a, rs, units = v.cost_in_r(1000.0, 5.0, 1.0, "CE", BLOCK, 100000.0)
    b, _, _ = v.cost_in_r(1000.0, 10.0, 1.0, "CE", BLOCK, 100000.0)
    assert units == 100 and a > 0 and rs > 0 and b == pytest.approx(a / 2, rel=0.05)
    short, _, _ = v.cost_in_r(1000.0, 5.0, -1.0, "PE", BLOCK, 100000.0)
    assert short > 0 and v.cost_in_r(1e9, 5.0, 1.0, "CE", BLOCK, 100000.0)[2] == 1      # at least one unit


def test_bs_matches_orchestrator_and_has_sane_limits():
    opt = pytest.importorskip("ideas.ideas.options")
    for side in ("CE", "PE"):
        assert v.bs_price(100, 102, 0.05, 0.3, 0.065, side) == pytest.approx(opt.bs_price(100, 102, 0.05, 0.3, 0.065, side))
    assert v.bs_price(110, 100, 0, 0.3, 0.06, "CE") == 10 and v.bs_price(110, 100, 0, 0.3, 0.06, "PE") == 0


def test_bootstrap_holm_bonferroni():
    rows = [(f"s{i % 10}", 1.0) for i in range(50)]
    b = v.bootstrap_mean(rows, "k", 300)
    assert b["lo"] == b["hi"] == 1.0 and b["p"] == pytest.approx(1 / 301)
    assert v.bootstrap_mean(rows, "k", 300) == b                                   # seeded: reproducible
    mixed = [(f"s{i}", (1.0 if i % 2 else -1.0)) for i in range(40)]
    m = v.bootstrap_mean(mixed, "k2", 500)
    assert m["lo"] < 0 < m["hi"] and 0.2 < m["p"] < 0.8
    assert v.bootstrap_mean([], "x") == {"lo": None, "hi": None, "p": None}
    h = v.holm({"a": 0.01, "b": 0.02, "c": 0.04, "d": None})
    assert h["a"][0] == pytest.approx(0.03) and h["a"][1] is True
    assert h["b"][0] == pytest.approx(0.04) and h["c"][0] == pytest.approx(0.04) and h["c"][1] is True
    h2 = v.holm({"a": 0.04, "b": 0.03})
    assert h2["b"][0] == pytest.approx(0.06) and h2["b"][1] is False and h2["a"][1] is False
    bon = v.bonferroni({"a": 0.01, "b": 0.5, "c": None})
    assert bon["a"][0] == pytest.approx(0.02) and bon["a"][1] is True and bon["b"] == (1.0, False) and "c" not in bon


def test_make_folds_are_contiguous_and_cover_everything():
    s = [f"2026-09-{d:02d}" for d in range(1, 11)]
    f = v.make_folds(s, 4)
    assert [len(x) for x in f] == [3, 3, 2, 2] and [d for x in f for d in x] == s
    assert len(v.make_folds(s[:2], 4)) == 2 and v.make_folds([], 3) == []


def test_build_trades_and_cell_stats_net_of_costs():
    rows = v.build_trades([sig(), sig("2026-10-02", out1="STOP", g1=-1.0, out15="STOP", g15=-1.0),
                           sig("2026-10-03", status="NO_BARS")], BLOCK, 100000.0)
    assert len(rows) == 2                                                          # unmeasurable signal excluded
    win, loss = rows[0]["t"]["1.0"], rows[1]["t"]["1.0"]
    assert win["hit"] and not loss["hit"] and win["cost_r"] > 0
    assert win["net_r"] == pytest.approx(1.0 - win["cost_r"]) and loss["net_r"] < -1.0   # costs always hurt
    st = v.cell_stats(rows, 1.0, "c", 200)
    assert st["n"] == 2 and st["hits"] == 1 and st["hit"] == 0.5 and st["sessions"] == 2
    assert st["net_r"] < 0 and st["gross_r"] == pytest.approx(0.0) and st["breakeven"] > 0.5
    assert st["wilson_lo"] < 0.5 < st["wilson_hi"] and st["ci_lo"] <= st["net_r"] <= st["ci_hi"]
    empty = v.cell_stats([], 1.0, "e", 50)
    assert empty["n"] == 0 and empty["hit"] is None and empty["net_r"] is None and empty["ci_lo"] is None


def test_local_mirrors_match_replay_lab_helpers():
    eng = pytest.importorskip("backtest.core.engine")
    out = pytest.importorskip("backtest.outcomes")
    spl = pytest.importorskip("backtest.splits")
    bt = yaml.safe_load((v.CONFIG_DIR / "backtest.yaml").read_text(encoding="utf-8"))
    model = bt["engine"]["modelled"]
    for d in (date(2026, 10, 1), date(2025, 8, 20), date(2024, 12, 30)):
        for u in ("NIFTY", "BANKNIFTY", "AAA"):
            assert v.modelled_expiries(u, d, model) == eng.modelled_expiries(u, d, model)
    assert all(v.nice_step(x) == eng.nice_step(x) for x in (0.7, 3.0, 12.0, 26.0, 480.0))
    closes = [100 + (i % 5) * 1.3 + i * 0.2 for i in range(30)]
    assert v.realised_vol(closes, model) == pytest.approx(eng.realised_vol([type("D", (), {"close": c}) for c in closes], model))
    flat = {**COSTS, "brokerage": {"per_executed_order_rupees": 0, "orders_per_round_trip": 2}}
    assert v.option_costs(50.0, 60.0, COSTS) == pytest.approx(pytest.importorskip("option_charges").costs_for(50.0, 60.0, 1, 1, flat)["total"], abs=0.02)
    assert v.load_costs()["config_version"] == pytest.importorskip("option_charges").load_costs()["config_version"]
    sess = [f"2026-07-{d:02d}" for d in range(1, 29)]
    assert v.chronological_split(sess, v.load_validation()) == spl.chronological_split(sess)


def test_option_model_modelled_leg():
    bt = yaml.safe_load((v.CONFIG_DIR / "backtest.yaml").read_text(encoding="utf-8"))
    om = v.OptionModel(bt, COSTS)
    closes = [100.0 + 0.8 * ((-1) ** i) + i * 0.1 for i in range(30)]
    ts = datetime(2026, 10, 1, 10, 0, tzinfo=IST)
    up = om.trade("AAA", date(2026, 10, 1), closes, ts, "CE", 100.0, 101.5, 30)
    dn = om.trade("AAA", date(2026, 10, 1), closes, ts, "CE", 100.0, 98.5, 30)
    assert up["p0"] > 0 and up["p1"] > up["p0"] > dn["p1"]
    assert up["net_pct"] < up["gross_pct"]                                          # costs reduce it
    assert om.trade("AAA", date(2026, 10, 1), closes[:2], ts, "CE", 100.0, 101.0, 30) is None   # no vol history
    assert om.underlying_name("NIFTY 50") == "NIFTY" and om.underlying_name("AAA") == "AAA"
    daily = {date(2026, 9, 1) + timedelta(days=i): c for i, c in enumerate(closes)}
    rows = v.build_trades([sig(entry=100.0, r=1.0)], BLOCK, 100000.0, om, "AAA", daily)
    assert rows[0]["t"]["1.0"]["opt"] is not None and rows[0]["t"]["1.5"]["opt"]["p1"] > rows[0]["t"]["1.0"]["opt"]["p1"]
    st = v.option_stats(rows, 1.0, "o", 100)
    assert st["n"] == 1 and st["net_pct"] == pytest.approx(rows[0]["t"]["1.0"]["opt"]["net_pct"])


def test_report_states_negative_expectancy_plainly():
    rows = [sig(f"2026-10-{d:02d}", out1="STOP", g1=-1.0, out15="STOP", g15=-1.0) for d in range(1, 9)]
    trades = v.build_trades(rows, BLOCK, 100000.0)
    variants = (("off", "pre-filter OFF", False, False), ("on", "ON", True, False), ("on_tag", "ON+tag", True, True))
    sessions = sorted({r["session"] for r in trades})
    periods = {"dev": set(sessions[:6]), "hold": set(sessions[6:]), "F1": set(sessions[:3]), "F2": set(sessions[3:6])}
    cells, optc, so = {}, {}, {}
    for name, *_ in variants:
        for per, ses in periods.items():
            for t in v.TARGETS_R:
                cells[(per, name, t)] = v.cell_stats([r for r in trades if r["session"] in ses], t, f"{per}{name}{t}", 100)
                optc[(per, name, t)] = v.option_stats([], t, "o", 10)
        for lab, per in (("development", "dev"), ("held out", "hold")):
            so[(lab, name)] = v.cell_stats([r for r in trades if r["session"] in periods[per]], 1.0, "s", 100)
    text = v.build_report(cells=cells, dev=sessions[:6], hold=sessions[6:], folds=[sessions[:3], sessions[3:6]], variants=variants,
                          costs_cfg=COSTS, notional=100000.0, n_symbols=1, n_signals={"off": 8, "on": 8, "on_tag": 8}, opt_stats=optc,
                          opt_available=False, opt_skipped={}, args_line="cmd", data_dir="d", data_fp="fp", yaml_sha="y",
                          costs_sha="c", cfg_hash="h", elapsed_s=1.0, samples=100, calibration=["2026-10-01"], stocks_only=so)
    assert "NEGATIVE" in text and "after-cost expectancy is negative" in text and "UNPROVEN" in text
    assert "MODELLED" in text and "Holm p" in text and "UNAVAILABLE" in text and "Wilson" in text
    assert "REJECTED (edge)" not in text and "\r" not in text


def test_t457_main_runs_and_refuses_when_no_symbol_is_selected(tmp_path):
    (tmp_path / "AAA.json").write_text("{}", encoding="utf-8")   # a readable data dir with one unrelated symbol
    with pytest.raises(SystemExit, match="no symbol files selected"):
        v.main(["--data-dir", str(tmp_path), "--symbols", "ZZZ", "--out", str(tmp_path / "out.md")])
