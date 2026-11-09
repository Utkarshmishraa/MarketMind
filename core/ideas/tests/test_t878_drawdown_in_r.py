"""T-878: the backtest gate's drawdown threshold is in R (each trade's own initial risk), not rupees tied to the
removed personal daily budget (T-882), and enforce_mode fails closed on an unreadable risk.yaml.

Synthetic cells and trades only (SIMULATED test data). Nothing reaches Kite or any network, nothing places orders.
"""
import logging
import sqlite3

import pytest

from ideas.ideas import backtest_gate
from backtest.core import gate_rules
from ideas.tests.test_backtest_gate import (CONFIG, EVENT, bundle, codes, good_cell, idea, live_store,  # noqa: F401
                                                   regime, subject)
from backtest.core import gate_store
from backtest.core.stats import cell_metrics


# ── (a) threshold from risk.yaml, no daily budget needed ──────────────────────────────────────────────────────

def committed_gate() -> dict:
    """The committed risk.yaml backtest_gate exactly as the live gate loads it (no Kite, no daily budget exists)."""
    return backtest_gate.load_settings()["gate"]


def test_committed_drawdown_threshold_is_nine_r_and_never_threshold_missing():
    gate = committed_gate()
    assert gate["max_drawdown_r"] == 9 and "max_drawdown_daily_budgets" not in gate
    assert "max_drawdown_r" in backtest_gate.REQUIRED and "max_drawdown_daily_budgets" not in backtest_gate.REQUIRED
    over = gate_rules.threshold_reasons(good_cell(max_dd_r=12.0), gate, 30)
    assert ("DRAWDOWN_EXCEEDED", "max_dd_r 12.00 > 9.00") in over
    assert not [c for c, d in over if c == "THRESHOLD_MISSING"], over
    under = {c for c, _ in gate_rules.threshold_reasons(good_cell(max_dd_r=5.0), gate, 30)}
    assert not under & {"DRAWDOWN_EXCEEDED", "THRESHOLD_MISSING", "MISSING_STAT"}, under
    # the rupee drawdown is information only: a huge rupee figure with a small R drawdown is not a breach
    rupees = {c for c, _ in gate_rules.threshold_reasons(good_cell(max_dd=10_000_000.0, max_dd_r=5.0), gate, 30)}
    assert "DRAWDOWN_EXCEEDED" not in rupees


def judged(**gate) -> dict:
    """CONFIG with the subject's kind in applies_to: the drawdown rule is the same for every kind it judges."""
    return {**CONFIG, "gate": {**CONFIG["gate"], "applies_to": [subject()["kind"]], **gate}}


def test_verdict_uses_max_dd_r_against_the_committed_threshold():
    config = judged(max_drawdown_r=committed_gate()["max_drawdown_r"])
    held = backtest_gate.evaluate(subject(), EVENT, regime(), bundle(own=good_cell(max_dd_r=12.0)), config)
    assert held["verdict"] == "HOLD" and codes(held) == {"DRAWDOWN_EXCEEDED"} and held["max_dd_r"] == 12.0
    ok = backtest_gate.evaluate(subject(), EVENT, regime(), bundle(own=good_cell(max_dd_r=5.0)), config)
    assert ok["verdict"] == "ELIGIBLE", ok["reasons"]
    assert ok["cell"]["own"]["max_dd_r"] == 5.0          # shown with the cell (_cell_view)


# ── (b) old cache rows without max_dd_r fail closed ───────────────────────────────────────────────────────────

def test_cell_without_max_dd_r_holds_missing_stat():
    row = good_cell()
    row.pop("max_dd_r")
    result = backtest_gate.evaluate(subject(), EVENT, regime(), bundle(own=row), judged())
    assert result["verdict"] == "HOLD" and "MISSING_STAT" in codes(result)
    assert any(r["detail"] == "max_dd_r missing" for r in result["reasons"])


# ── (c) statistic ─────────────────────────────────────────────────────────────────────────────────────────────

def rows(r_values, risks):
    out = []
    for n, (r, risk) in enumerate(zip(r_values, risks)):
        session = f"2026-03-{n + 2:02d}"
        out.append({"session": session, "entry_at": f"{session}T10:00:00+05:30", "symbol": "X",
                    "outcome": "T1_BEFORE_STOP" if r > 0 else "STOP_FIRST",
                    "net_rupees": None if risk is None else r * risk, "risk_rupees": risk})
    return out


def test_max_dd_r_is_the_peak_to_trough_of_cumulative_r_in_entry_order():
    # R: +1 +2 -1 -3 +1 -2 +4 -> cumulative 1 3 2 -1 0 -2 2: peak 3, trough -2 -> 5 R. Risks differ, so the rupee
    # drawdown (300 -> -700 = 1,000) is not 5 x any one risk: the R figure is per trade's own risk.
    r_values = [1, 2, -1, -3, 1, -2, 4]
    risks = [100.0, 100.0, 300.0, 200.0, 100.0, 100.0, 100.0]
    stats = cell_metrics(rows(r_values, risks), {}, "T878", [])
    assert stats["max_dd_r"] == 5.0 and stats["max_dd"] == 1000.0


def test_max_dd_r_is_none_when_any_trade_lacks_a_positive_risk():
    data = rows([1, -2, 1], [100.0, 100.0, 100.0])
    data[1]["risk_rupees"] = 0
    assert cell_metrics(data, {}, "T878", [])["max_dd_r"] is None
    data[1]["risk_rupees"] = None
    assert cell_metrics(data, {}, "T878", [])["max_dd_r"] is None


# ── (d) schema migration ──────────────────────────────────────────────────────────────────────────────────────

def test_old_schema_cache_gains_max_dd_r_without_losing_rows(tmp_path):
    path = tmp_path / "gate.sqlite3"
    old_schema = gate_store.SCHEMA.replace(" max_dd_r REAL,", "")
    conn = sqlite3.connect(path)
    conn.executescript(old_schema)
    assert "max_dd_r" not in {r[1] for r in conn.execute("PRAGMA table_info(cells)")}
    conn.execute("INSERT INTO cells (scope, symbol, family, side, regime_key, layer, config_version, n, max_dd, run_id, "
                 "generated_at) VALUES ('SYMBOL', 'X', 'F', 'PE', 'K', 'L', 'v1', 220, 1500.0, 'r1', 'now')")
    conn.commit()
    conn.close()
    store = gate_store.GateStore(path)
    store.initialize()
    store.initialize()                                     # idempotent
    with store.connect() as c:
        assert "max_dd_r" in {r[1] for r in c.execute("PRAGMA table_info(cells)")}
    row = gate_store.GateStore(path, read_only=True).cell("X", "F", "PE", "K", "L", "v1")
    assert row["n"] == 220 and row["max_dd"] == 1500.0 and row["max_dd_r"] is None
    view = backtest_gate._cell_view(row)
    assert "max_dd_r" not in view and view["n"] == 220   # a NULL statistic is shown as absent, then MISSING_STAT


def test_finish_run_stores_max_dd_r(tmp_path):
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    run_id = store.begin_run("v1")
    store.finish_run(run_id, "v1", [good_cell(scope="SYMBOL", max_dd_r=4.5)], [], 1)
    cell = store.cell("X", "INTRADAY_BREAKDOWN", "PE", good_cell()["regime_key"], good_cell()["layer"], "v1")
    assert cell["max_dd_r"] == 4.5


# ── (e) enforce_mode fails closed on an unreadable risk.yaml ──────────────────────────────────────────────────

@pytest.fixture
def fresh_mode(monkeypatch):
    monkeypatch.setattr(backtest_gate, "_last_mode", None, raising=False)


def _settings(mode):
    return lambda: {"gate": {"mode": mode}, "entry_events": []}


def _unreadable():
    raise OSError("SIMULATED unreadable risk.yaml")


def test_enforce_mode_unreadable_and_never_read_is_true(fresh_mode, monkeypatch, caplog):
    monkeypatch.setattr(backtest_gate, "load_settings", _unreadable)
    with caplog.at_level(logging.WARNING, logger=backtest_gate.__name__):
        assert backtest_gate.enforce_mode() is True
    assert any("backtest_gate_config_unreadable" in r.getMessage() for r in caplog.records)


def test_enforce_mode_unreadable_after_enforce_is_true(fresh_mode, monkeypatch):
    monkeypatch.setattr(backtest_gate, "load_settings", _settings("enforce"))
    assert backtest_gate.enforce_mode() is True
    monkeypatch.setattr(backtest_gate, "load_settings", _unreadable)
    assert backtest_gate.enforce_mode() is True


def test_enforce_mode_unreadable_after_advisory_is_false(fresh_mode, monkeypatch):
    monkeypatch.setattr(backtest_gate, "load_settings", _settings("advisory"))
    assert backtest_gate.enforce_mode() is False
    monkeypatch.setattr(backtest_gate, "load_settings", _unreadable)
    assert backtest_gate.enforce_mode() is False


def test_unreadable_config_records_no_verdict_and_the_store_screen_does_not_crash(fresh_mode, tmp_path, monkeypatch):
    """The service's enforce branch calls store.backtest_screen: with risk.yaml unreadable nothing raises or approves.
    T-889 (fails closed, was: held nothing): no mode was ever read, so new entry events are held, each with a HOLD
    verdict (never ELIGIBLE)."""
    monkeypatch.setattr(backtest_gate, "load_settings", _unreadable)
    store = live_store(tmp_path / "live.sqlite3")
    item = idea()
    screen = store.backtest_screen([item])
    assert screen.enforce is True and screen.held_ideas == {item.idea_id}
    assert screen.verdicts and all(v.get("verdict") != "ELIGIBLE" for v in screen.verdicts.values())
