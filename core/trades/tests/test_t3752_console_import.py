"""T-3752 slice: the owner's Console tradebook CSVs from an inbox folder paired into round trips. SIMULATED fixture rows in the
documented column order (no real trade); read-only; fails on the old code (there was no importer, only the one-day compare)."""
from __future__ import annotations

from trades import console_import as ci

HEADER = "symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,trade_id,order_id,order_execution_time\n"


def row(symbol, day, side, qty, price, tid, at, exchange="NFO"):
    return f"{symbol},,{day},{exchange},FO,,{side},false,{qty},{price},{tid},o{tid},{day}T{at}\n"


def write(folder, name, rows, header=HEADER):
    (folder / name).write_text(header + "".join(rows), encoding="utf-8")


def test_a_long_and_a_short_trip_pair_with_gross_pnl_and_hold_minutes(tmp_path):
    write(tmp_path, "sep.csv", [row("NIFTY25SEP24500CE", "2026-09-10", "buy", 75, 100.0, 1, "09:20:00"),
                                row("NIFTY25SEP24500CE", "2026-09-10", "sell", 75, 110.0, 2, "09:50:30"),
                                row("BANKNIFTY25SEP52000PE", "2026-09-10", "sell", 30, 200.0, 3, "10:00:00"),
                                row("BANKNIFTY25SEP52000PE", "2026-09-10", "buy", 30, 180.0, 4, "10:25:00")])
    out = ci.import_inbox(tmp_path)
    long_trip, short_trip = sorted(out["trips"], key=lambda t: t["symbol"])[::-1]
    assert (long_trip["side"], long_trip["gross_pnl"], long_trip["hold_minutes"]) == ("LONG", 750.0, 30.5)
    assert (short_trip["side"], short_trip["gross_pnl"], short_trip["hold_minutes"]) == ("SHORT", 600.0, 25.0)
    assert out["summary"] == {"fills": 4, "trips": 2, "open_lots": 0, "gross_pnl": 1350.0, "first_day": "2026-09-10",
                              "last_day": "2026-09-10"}
    assert "before charges" in out["basis"] and out["errors"] == []


def test_a_position_carried_overnight_pairs_with_its_later_exit_and_a_partial_exit_leaves_the_rest_open(tmp_path):
    write(tmp_path, "a.csv", [row("RELIANCE", "2026-09-10", "buy", 100, 1000.0, 1, "10:00:00", "NSE")])
    write(tmp_path, "b.csv", [row("RELIANCE", "2026-09-12", "sell", 40, 1010.0, 2, "11:00:00", "NSE")])
    out = ci.import_inbox(tmp_path)
    assert [(t["quantity"], t["gross_pnl"], t["entry_day"], t["exit_day"]) for t in out["trips"]] == [(40, 400.0, "2026-09-10", "2026-09-12")]
    assert [(o["symbol"], o["quantity"], o["side"]) for o in out["open"]] == [("RELIANCE", 60, "LONG")]


def test_one_sell_closes_several_lots_first_in_first_out(tmp_path):
    write(tmp_path, "a.csv", [row("X", "2026-09-10", "buy", 50, 100.0, 1, "09:30:00"), row("X", "2026-09-10", "buy", 50, 120.0, 2, "09:40:00"),
                              row("X", "2026-09-10", "sell", 80, 130.0, 3, "10:00:00")])
    trips = ci.import_inbox(tmp_path)["trips"]
    assert [(t["quantity"], t["entry_price"], t["gross_pnl"]) for t in trips] == [(50, 100.0, 1500.0), (30, 120.0, 300.0)]


def test_the_same_trade_in_two_files_counts_once(tmp_path):
    rows = [row("X", "2026-09-10", "buy", 10, 100.0, 1, "09:30:00"), row("X", "2026-09-10", "sell", 10, 101.0, 2, "09:40:00")]
    write(tmp_path, "a.csv", rows)
    write(tmp_path, "overlap.csv", rows)
    out = ci.import_inbox(tmp_path)
    assert out["summary"]["fills"] == 2 and len(out["trips"]) == 1
    assert [f["new_fills"] for f in out["files"]] == [2, 0]


def test_a_file_that_does_not_read_is_named_with_its_row_and_adds_nothing(tmp_path):
    write(tmp_path, "good.csv", [row("X", "2026-09-10", "buy", 10, 100.0, 1, "09:30:00")])
    write(tmp_path, "bad.csv", [row("Y", "2026-09-10", "buy", 10, 100.0, 5, "09:30:00"),
                                row("Y", "2026-09-10", "hold", 10, 100.0, 6, "09:31:00")])
    write(tmp_path, "nocols.csv", [], header="symbol,price\n")
    out = ci.import_inbox(tmp_path)
    assert {e["name"]: e["why"] for e in out["errors"]} == {"bad.csv": "row 3: unrecognized trade_type 'hold'",
                                                            "nocols.csv": "missing columns: trade_date, exchange, trade_type, quantity, trade_id, order_id, order_execution_time"}
    assert out["summary"]["fills"] == 1 and out["open"][0]["symbol"] == "X"   # old reader: no importer; never half a file
    assert ci.main([str(tmp_path)]) == 1


def test_the_command_writes_the_json_and_never_touches_the_inbox(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    write(inbox, "a.csv", [row("X", "2026-09-10", "buy", 10, 100.0, 1, "09:30:00"), row("X", "2026-09-10", "sell", 10, 99.0, 2, "09:40:00")])
    before = {p.name: p.read_bytes() for p in inbox.iterdir()}
    out = tmp_path / "trips.json"
    assert ci.main([str(inbox), "--out", str(out)]) == 0
    assert '"gross_pnl": -10.0' in out.read_text(encoding="utf-8")
    assert {p.name: p.read_bytes() for p in inbox.iterdir()} == before
    assert ci.main([str(tmp_path / "nope")]) == 2
