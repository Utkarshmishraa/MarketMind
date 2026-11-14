"""T-3132: the tool builds the measured table from a read-only copy, and the research stress reads it with no assumed
figure and no double count. Old behaviour: alert_filter_lab added 1 % (stock) or 0.3 % (index) per side on top of every
fill, quoted or not, and a median of initial stops. SIMULATED fixtures only."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

import option_charges as oc
from backtest.tools import alert_filter_lab as lab
from backtest.tools import friction_table as ft

IST = timezone(timedelta(hours=5, minutes=30))
AT = datetime(2026, 11, 2, 10, 30, tzinfo=IST)


def copy_dir(tmp_path):
    """A small after-close copy: two tape sessions, a ledger, a chain store and the tracker's orders."""
    live = tmp_path / "replay-data" / "data" / "live_sessions"
    for day in ("2026-11-02", "2026-11-03"):
        folder = live / day
        folder.mkdir(parents=True)
        at = AT.replace(day=int(day[-2:]))
        lines = []
        for k, (symbol, under, bid, ask) in enumerate([("ABC26NOV100CE", "ABC", 19.0, 21.0), ("FAR26NOV200CE", "FAR", 10.0, 20.0),
                                                       ("NIFTY26NOV24000CE", "NIFTY", 199.0, 201.0)]):
            for minute in range(3):
                t = at + timedelta(minutes=minute, seconds=k)
                lines.append(json.dumps({"r": t.isoformat(), "q": {
                    "source": "KITE_LIVE", "timestamp": t.isoformat(), "tradingsymbol": symbol, "underlying": under,
                    "strike": 100.0, "option_type": "CE", "leg": {"bidprice": bid, "askPrice": ask}}}))
            lines.append(json.dumps({"r": (at + timedelta(seconds=5)).isoformat(), "q": {   # same minute: one reading only
                "source": "KITE_LIVE", "timestamp": at.isoformat(), "tradingsymbol": symbol, "underlying": under,
                "leg": {"bidprice": bid - 5, "askPrice": ask + 5}}}))
        lines.append(json.dumps({"r": at.isoformat(), "q": {"source": "KITE_REPLAY", "tradingsymbol": "ABC26NOV100CE",
                                                           "leg": {"bidprice": 1.0, "askPrice": 90.0}}}))
        (folder / "option_quotes.ndjson").write_text("\n".join(lines) + "\n", encoding="utf-8")
    jobs = tmp_path / "jobs-state" / "data"
    jobs.mkdir(parents=True)
    conn = sqlite3.connect(jobs / "orchestrator-paper-ledger.sqlite3")
    conn.execute("create table paper_ledger (session text, tradingsymbol text, kind text)")
    conn.executemany("insert into paper_ledger values (?,?, 'OPTION')", [("2026-11-02", "ABC26NOV100CE"), ("2026-11-03", "ABC26NOV100CE")])
    conn.commit()
    conn.close()
    insight = tmp_path / "insight-data-state" / "data"
    insight.mkdir(parents=True)
    conn = sqlite3.connect(insight / "snapshots.db")
    conn.executescript("create table chain_snapshots (id integer, captured_at text, symbol text, source text, spot real);"
                       "create table chain_rows (snapshot_id integer, strike real, side text, bid real, ask real);")
    conn.execute("insert into chain_snapshots values (1,?, 'FINNIFTY','KITE_LIVE',1000.0)", (AT.isoformat(),))
    conn.execute("insert into chain_snapshots values (2,?, 'FINNIFTY','KITE_STALE',1000.0)", (AT.isoformat(),))
    conn.executemany("insert into chain_rows values (?,?,?,?,?)",
                     [(1, 1000.0, "CE", 49.0, 51.0), (1, 1500.0, "CE", 2.0, 9.0), (2, 1000.0, "CE", 1.0, 99.0)])
    conn.commit()
    conn.close()
    tracker = tmp_path / "tracker-state" / "data"
    tracker.mkdir(parents=True)
    conn = sqlite3.connect(tracker / "tracker.sqlite3")
    conn.execute("create table broker_orders (session text, tradingsymbol text, transaction_type text, order_type text, "
                 "average_price real, exchange_placed_at text, placed_at text, status text)")
    conn.execute("insert into broker_orders values ('2026-11-02','NIFTY26NOV24000CE','BUY','MARKET',201.0,?,?, 'COMPLETE')",
                 ((AT + timedelta(seconds=30)).isoformat(), (AT + timedelta(seconds=30)).isoformat()))
    conn.commit()
    conn.close()
    return tmp_path


def test_the_tool_builds_cells_with_samples_from_a_read_only_copy(tmp_path):
    data = copy_dir(tmp_path)
    before = (data / "jobs-state" / "data" / "orchestrator-paper-ledger.sqlite3").read_bytes()
    body = ft.build(data)
    assert (data / "jobs-state" / "data" / "orchestrator-paper-ledger.sqlite3").read_bytes() == before
    n, sessions, mean, median, p90 = body["cells"]["STOCK|*|*|*"]
    assert (n, sessions) == (6, 2)                      # the idea's contract only, one reading a minute, two sessions
    assert mean == 5.0 and median == 5.0 and p90 == 5.0  # (21-19)/2 of 20; the far contract is not charged
    assert body["classes"]["STOCK"]["all_quotes"]["readings"] == 12 and body["classes"]["STOCK"]["all_quotes"]["mean"] > mean
    assert body["cells"]["FINNIFTY|*|*|*"][0] == 1      # KITE_LIVE only, the far strike dropped
    assert body["classes"]["FINNIFTY"]["source"] == "CHAIN" and body["sessions"] == ["2026-11-02", "2026-11-03"]
    assert "Kite quotes" in body["label"] and "not independent" in body["label"] and "2 sessions" in body["label"]
    # the real order against the mid at the order: aggregates only, no price, order or quantity goes in the file
    group = body["execution_excess"]["groups"]["INDEX|MARKET"]
    assert group["n"] == 1 and group["cost_mean"] == 0.5 and group["excess_mean"] == group["cost_mean"] - group["quoted_half_mean"]
    assert set(group) == {"n", "sessions", "cost_mean", "quoted_half_mean", "excess_mean"}
    # T-3515: the report states the capture coverage of the contracts it used; no stored record = unknown, said so
    assert body["quote_coverage"].startswith("Quote coverage: ") and "no coverage record" in body["quote_coverage"]
    assert "never a claim of complete capture" in body["quote_coverage"]


def test_the_table_round_trips_through_the_one_lookup(tmp_path):
    body = ft.build(copy_dir(tmp_path))
    out = tmp_path / "friction.json"
    ft.write(body, out)
    table = oc.load_friction(out)
    assert table["cells"] == json.loads(json.dumps(body["cells"]))
    got = oc.friction_for("ABC26NOV100CE", 20.0, AT, table=table)
    assert got["cell"] == "STOCK|*|*|*" and got["sparse"] is True and got["pct"] == 5.0   # 6 readings: says it is sparse


ROW = {"lot": 100, "risk": 10.0, "kind": "OPTION", "fill": 100.0, "card": 100.0, "tradingsymbol": "ICICIBANK26NOV1530CE",
       "entry_at": AT, "is_index": False, "fill_basis": "TAPE"}


def test_stress_adds_nothing_on_a_quoted_side_and_no_assumed_percent():
    quoted = lab._stressed(ROW, {"net_rs": 500.0, "exit": 110.0, "exit_basis": "TAPE", "exit_type": "TIME_EXIT", "exit_at": AT}, 0.05)
    assert quoted["st_rs"] == 500.0                      # both fills crossed a recorded quote: the spread is already in them
    assert not hasattr(lab, "STRESS_EXTRA_PCT")


def test_stress_on_an_unquoted_side_is_its_cell_p90_over_its_mean():
    cell = oc.friction_for("ICICIBANK26NOV1530CE", 110.0, AT)
    got = lab._stressed(ROW, {"net_rs": 500.0, "exit": 110.0, "exit_basis": "CANDLE", "exit_type": "TIME_EXIT", "exit_at": AT}, 0.05)
    assert got["st_rs"] == round(500.0 - 110.0 * (cell["p90"] - cell["pct"]) / 100 * 100, 2)


def test_stress_charges_the_stop_overrun_only_when_the_stop_has_no_quote():
    candle = lab._stressed(ROW, {"net_rs": 0.0, "exit": 90.0, "exit_basis": "CANDLE", "exit_type": "TRAILING_STOP_HIT", "exit_at": AT}, 0.05)
    tape = lab._stressed(ROW, {"net_rs": 0.0, "exit": 90.0, "exit_basis": "TAPE", "exit_type": "TRAILING_STOP_HIT", "exit_at": AT}, 0.05)
    assert tape["st_rs"] == 0.0 and candle["st_rs"] < -0.05 * 10.0 * 100 + 0.001


def test_index_net_holds_the_measured_market_order_excess_and_the_stress_never_adds_it_again():
    """T-3370: the excess of real index market orders is in the net itself (backtest costs = paper_costs/4), so the stress
    on two quoted fills adds nothing more (old code: the stress added it on top of a net without it)."""
    index = {**ROW, "is_index": True, "tradingsymbol": "NIFTY26N1724500CE"}
    got = lab._stressed(index, {"net_rs": 0.0, "exit": 110.0, "exit_basis": "TAPE", "exit_type": "TIME_EXIT", "exit_at": AT}, 0.0)
    assert got["st_rs"] == 0.0
    excess = oc.execution_excess_pct(True)
    costs = oc.backtest_costs(oc.load_costs())
    led = {"entry_fill": 100.0, "exit_fill": 110.0, "lot_size": 100, "risk_points": 10.0, "entry_fill_basis": "TAPE",
           "exit_fill_basis": "TAPE", "tradingsymbol": "NIFTY26N1724500CE", "entry_at": AT.isoformat(), "exit_at": AT.isoformat()}
    without = {**costs, "slippage": {**costs["slippage"], "execution_excess": False}}
    assert excess > 0 and lab.recost(led, without)["net_rs"] - lab.recost(led, costs)["net_rs"] == \
        pytest.approx((100.0 + 110.0) * excess / 100 * 100, abs=0.02)


def test_the_stop_stress_is_the_mean_of_all_stops_not_the_median_of_initial_ones():
    ledger = {str(i): {"kind": "OPTION", "exit_fill_basis": "TAPE", "exit_type": t, "risk_points": 10.0, "stop": 50.0,
                       "exit_level": level, "exit_fill": level - over}
              for i, (t, level, over) in enumerate([("STOP_HIT", 50.0, 0.1), ("STOP_HIT", 50.0, 0.1),
                                                    ("TRAILING_STOP_HIT", 70.0, 9.0)])}
    assert round(lab.stop_overrun_mean(ledger), 4) == round((0.01 + 0.01 + 0.9) / 3, 4)   # the median would say 0.01


def test_recost_prices_every_session_on_one_basis_without_the_stored_figure():
    led = {"entry_fill": 100.0, "exit_fill": 110.0, "lot_size": 100, "risk_points": 10.0, "entry_fill_basis": "FALLBACK",
           "exit_fill_basis": "CANDLE", "tradingsymbol": "ICICIBANK26NOV1530CE", "entry_at": AT.isoformat(), "exit_at": AT.isoformat(),
           "net_r": 99.0}
    costs = oc.backtest_costs(oc.load_costs())
    got = lab.recost(led, costs)
    same = oc.trade_net(100.0, 110.0, 100, costs, risk=10.0, symbol=led["tradingsymbol"], at_entry=led["entry_at"], at_exit=led["exit_at"])
    assert got == {"net_r": same["net_r"], "net_rs": same["net_rupees"]} and got["net_r"] != 99.0
