"""T-376: synthetic reconciliation cases for the read-only Console tradebook comparator."""
from __future__ import annotations

import csv
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from trades import fills_basis
from trades.console_compare import compare_tradebook, main, render_table

DAY = "2026-10-06"
IST = timezone(timedelta(hours=5, minutes=30))
SYMBOL = "NIFTY26O0725000CE"
EXCHANGE = "NFO"
HEADERS = ("symbol", "isin", "trade_date", "exchange", "segment", "series", "trade_type", "auction",
           "quantity", "price", "trade_id", "order_id", "order_execution_time")


@pytest.fixture
def tracker_db(tmp_path, monkeypatch):
    path = tmp_path / "tracker-fixture.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE personal_positions (id TEXT PRIMARY KEY, status TEXT, payload TEXT NOT NULL)")
    monkeypatch.setenv("TRACKER_DB_PATH", str(path))
    monkeypatch.delenv("DB_PATH", raising=False)
    return path


def fill(trade_id, order_id, side, qty, price, minute, product="NRML"):
    at = datetime(2026, 10, 6, 9, 30, tzinfo=IST) + timedelta(minutes=minute)
    return {"trade_id": trade_id, "order_id": order_id, "exchange": EXCHANGE, "symbol": SYMBOL,
            "product": product, "side": side, "quantity": qty, "price": price,
            "at": at.astimezone(timezone.utc).isoformat()}


def position_for(fills, product="NRML", order_values=None):
    leg = fills_basis.build_legs(fills)[f"{EXCHANGE}|{SYMBOL}|{product}"][0]
    return {**leg, "id": "fixture-position", "status": "CLOSED", "session_date": DAY,
            "first_seen": f"{DAY}T04:00:00+00:00", "closed_at": f"{DAY}T04:31:00+00:00",
            "exchange": EXCHANGE, "tradingsymbol": SYMBOL, "kind": "OPTION", "product": product,
            "realised": leg["realised"], "fill_list": leg["fill_list"],
            "order_values": order_values if order_values is not None else leg["order_values"]}


def store_positions(path, positions):
    with sqlite3.connect(path) as conn:
        for pos in positions:
            conn.execute("INSERT INTO personal_positions (id, status, payload) VALUES (?, ?, ?)",
                         (pos["id"], pos["status"], json.dumps(pos)))


def write_csv(path, fills, *, csv_product=None):
    headers = (*HEADERS, "product") if csv_product is not None else HEADERS
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=headers)
        writer.writeheader()
        for row in fills:
            at = datetime.fromisoformat(row["at"]).astimezone(IST)
            item = {"symbol": row["symbol"], "isin": "", "trade_date": DAY, "exchange": row["exchange"],
                    "segment": "NFO", "series": "", "trade_type": row["side"].lower(), "auction": "false",
                    "quantity": row["quantity"], "price": row["price"], "trade_id": row["trade_id"],
                    "order_id": row["order_id"], "order_execution_time": at.strftime("%Y-%m-%dT%H:%M:%S")}
            if csv_product is not None:
                item["product"] = csv_product
            writer.writerow(item)


def test_exact_match_reports_fill_count_modelled_charges_and_realised_net(tmp_path, tracker_db):
    fills = [fill("t-buy", "o-buy", "BUY", 75, 100, 0), fill("t-sell", "o-sell", "SELL", 75, 110, 1)]
    store_positions(tracker_db, [position_for(fills)])
    path = tmp_path / "console.csv"
    write_csv(path, fills)

    rows = compare_tradebook(path, DAY)

    assert len(rows) == 1
    row = rows[0]
    assert row["status"] == "MATCH", row["reasons"]
    assert row["console_fills"] == row["tracker_fills"] == 2
    assert row["console_realised"] == row["tracker_realised"] == 750.0
    assert row["console_charges"] == row["tracker_charges"]
    assert row["console_net"] == row["tracker_net"] == round(750 - row["tracker_charges"], 2)
    assert "MATCH" in render_table(rows, DAY) and "charges¹" in render_table(rows, DAY)
    with sqlite3.connect(tracker_db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM personal_positions").fetchone()[0] == 1


def test_reads_the_trades_tracker_store_never_the_broker_database(tmp_path, tracker_db, monkeypatch):
    # T-3005: personal_positions lives in tracker.sqlite3 (trades); the broker's wealth database (DB_PATH) is not read
    decoy = tmp_path / "news.db"
    with sqlite3.connect(decoy) as conn:
        conn.execute("CREATE TABLE unrelated (x)")
    monkeypatch.setenv("DB_PATH", str(decoy))
    fills = [fill("t-buy", "o-buy", "BUY", 75, 100, 0), fill("t-sell", "o-sell", "SELL", 75, 110, 1)]
    store_positions(tracker_db, [position_for(fills)])
    path = tmp_path / "console.csv"
    write_csv(path, fills)
    assert compare_tradebook(path, DAY)[0]["status"] == "MATCH"


def test_missing_fill_is_reported_by_contract_and_day(tmp_path, tracker_db):
    fills = [fill("t-buy", "o-buy", "BUY", 75, 100, 0), fill("t-sell", "o-sell", "SELL", 75, 110, 1)]
    store_positions(tracker_db, [position_for(fills)])
    path = tmp_path / "console.csv"
    write_csv(path, fills[:1])

    row = compare_tradebook(path, DAY)[0]

    assert row["status"] == "MISMATCH"
    assert any("fill" in reason.lower() for reason in row["reasons"])
    assert "missing from Console" in render_table([row], DAY)


def test_partial_fill_quantity_is_not_aggregated_away(tmp_path, tracker_db):
    fills = [fill("t-buy", "o-buy", "BUY", 75, 100, 0), fill("t-sell", "o-sell", "SELL", 75, 110, 1)]
    store_positions(tracker_db, [position_for(fills)])
    path = tmp_path / "console.csv"
    write_csv(path, [fill("t-buy", "o-buy", "BUY", 50, 100, 0), fills[1]])

    row = compare_tradebook(path, DAY)[0]

    assert row["status"] == "MISMATCH"
    assert any("fill" in reason.lower() and ("quantity" in reason.lower() or "trade_id" in reason.lower())
               for reason in row["reasons"])


def test_mis_to_nrml_conversion_does_not_split_the_contract_day_comparison(tmp_path, tracker_db):
    fills = [fill("t-buy", "o-buy", "BUY", 75, 100, 0), fill("t-sell", "o-sell", "SELL", 75, 110, 1)]
    store_positions(tracker_db, [position_for(fills, product="NRML")])
    path = tmp_path / "console.csv"
    # Product is deliberately not part of Console's documented export schema; it may differ after Tracker conversion.
    write_csv(path, fills, csv_product="MIS")

    row = compare_tradebook(path, DAY)[0]

    assert row["status"] == "MATCH", row
    assert row["contract"] == f"{EXCHANGE}|{SYMBOL}"


def test_charge_model_difference_is_reported_even_when_fills_match(tmp_path, tracker_db):
    fills = [fill("t-buy", "o-buy", "BUY", 75, 100, 0), fill("t-sell", "o-sell", "SELL", 75, 110, 1)]
    # Tracker retained three order values, so its modelled brokerage differs from the two Console order IDs.
    store_positions(tracker_db, [position_for(fills, order_values=[7500, 8250, 1])])
    path = tmp_path / "console.csv"
    write_csv(path, fills)

    row = compare_tradebook(path, DAY)[0]

    assert row["status"] == "MISMATCH"
    assert row["console_fills"] == row["tracker_fills"]
    assert row["console_charges"] != row["tracker_charges"]
    assert any("charge" in reason.lower() for reason in row["reasons"])


def test_empty_day_renders_without_a_data_row():
    text = render_table([], DAY)
    assert f"No Console or Tracker fills for {DAY}." in text
    assert "Charges are estimated" in text


def test_module_command_prints_the_plain_contract_table(tmp_path, tracker_db, capsys):
    fills = [fill("t-buy", "o-buy", "BUY", 75, 100, 0), fill("t-sell", "o-sell", "SELL", 75, 110, 1)]
    store_positions(tracker_db, [position_for(fills)])
    path = tmp_path / "console.csv"
    write_csv(path, fills)

    assert main([str(path), "--day", DAY]) == 0
    output = capsys.readouterr().out
    assert "Console / Tracker fills" in output
    assert f"{EXCHANGE}|{SYMBOL}" in output
    assert "MATCH" in output
