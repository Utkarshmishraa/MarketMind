"""T-3553 left items: the day record keeps the BFO option master, and the expiry settles at the official index close.

Old behaviour this fails on: the after-close catalogue job archived only the NFO option master, so a BSE leg (SENSEX,
BANKEX, SENSEX50) of a replayed day was always NO_POINT_IN_TIME_MASTER; and the package exit settled every expiry at
the index's last recorded tick (a stand-in) even where the official closing value (the stored day candle) was there.
Mocked cache, stores and record; no Kite, no order.
"""
from __future__ import annotations

import csv
import json
from datetime import date, datetime, timedelta, timezone

from backtest.research import package_exit as pe
from backtest.sandbox import package_replay as pr
from backtest.sandbox import package_sources as ps
from backtest.sandbox.ports import ReplayCatalogue
from backtest.tools import catalogue
from ideas.storage import Repository

IST = timezone(timedelta(hours=5, minutes=30))
DAY = date(2026, 11, 12)
NOW = datetime(2026, 11, 12, 16, 5, tzinfo=IST)
BFO_EXPIRY = "2026-11-19"
COLUMNS = ["instrument_token", "exchange_token", "tradingsymbol", "name", "last_price", "expiry", "strike", "tick_size",
           "lot_size", "instrument_type", "segment", "exchange"]


def _dump(cache, day: date) -> None:
    rows = [[1, 1, "SENSEX26N1980000CE", "SENSEX", 0, BFO_EXPIRY, 80000, 0.05, 20, "CE", "BFO-OPT", "BFO"],
            [2, 2, "SENSEX26N1980500CE", "SENSEX", 0, BFO_EXPIRY, 80500, 0.05, 20, "CE", "BFO-OPT", "BFO"],
            [3, 3, "SENSEX26NOVFUT", "SENSEX", 0, BFO_EXPIRY, 0, 0.05, 20, "FUT", "BFO-FUT", "BFO"]]
    cache.mkdir(parents=True, exist_ok=True)
    with open(cache / f"instruments-BFO-{day.isoformat()}.csv", "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(COLUMNS)
        writer.writerows(rows)


def test_the_catalogue_job_archives_todays_cached_bfo_master_and_never_an_older_one(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setattr(catalogue, "SNAPSHOT_DIR", data / "catalogue" / "snapshots")
    cache = tmp_path / "insight"
    _dump(cache, DAY - timedelta(days=1))
    assert catalogue.archive_bfo(cache, NOW) is None                       # yesterday's list is not today's master
    _dump(cache, DAY)
    path = catalogue.archive_bfo(cache, NOW)
    assert path is not None and path.name.startswith("bfo_options_")
    rows = json.loads(path.read_text(encoding="utf-8"))["rows"]
    assert [r["tradingsymbol"] for r in rows] == ["SENSEX26N1980000CE", "SENSEX26N1980500CE"]   # options only
    got = ReplayCatalogue(data, DAY).bfo()
    assert {r["exchange"] for r in got} == {"BFO"} and got[0]["lot_size"] == 20 and got[0]["tick_size"] == 0.05


def _bfo_idea_store(tmp_path):
    repo = Repository(tmp_path / "live.sqlite3")
    legs = [{"side": "BUY", "type": "CE", "strike": 80000, "lots": 1, "lot_size": 20,
             "tradingsymbol": "SENSEX26N1980000CE", "exchange": "BFO"},
            {"side": "SELL", "type": "CE", "strike": 80500, "lots": 1, "lot_size": 20,
             "tradingsymbol": "SENSEX26N1980500CE", "exchange": "BFO"}]
    idea = {"template": "BULL_CALL_DEBIT", "underlying": "SENSEX", "expiry": BFO_EXPIRY, "legs": legs}
    at = datetime(2026, 11, 12, 10, 0, tzinfo=IST).isoformat()
    with repo.connect() as conn:
        conn.execute("CREATE TABLE alerts (alert_id TEXT, kind TEXT, session TEXT, first_fired_at TEXT, fired_at TEXT,"
                     " detail_json TEXT)")
        conn.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?)", ("b1", "STRATEGY_IDEA", DAY.isoformat(), at, at,
                                                                 json.dumps({"idea": idea})))
    return repo


def test_a_bse_leg_passes_the_point_in_time_check_on_the_recorded_bfo_master(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setattr(catalogue, "SNAPSHOT_DIR", data / "catalogue" / "snapshots")
    live = _bfo_idea_store(tmp_path)
    work = tmp_path / "work"
    work.mkdir()
    before = ps.read_day(DAY, data, live.database_path, None, work)
    assert [g["kind"] for g in before[0]["leg_gaps"]] == [ps.NO_MASTER, ps.NO_MASTER]   # no BFO master that day
    _dump(tmp_path / "insight", DAY)
    catalogue.archive_bfo(tmp_path / "insight", NOW)
    (pack,) = ps.read_day(DAY, data, live.database_path, None, work)
    assert "leg_gaps" not in pack and [leg.key for leg in pack["legs"]] == ["BFO:SENSEX26N1980000CE",
                                                                         "BFO:SENSEX26N1980500CE"]
    assert all(i["lot"] == 20 and i["expiry"] == BFO_EXPIRY and i["underlying"] == "SENSEX" for i in pack["leg_info"])


def test_a_leg_missing_from_a_recorded_master_is_unlisted_and_one_without_any_master_is_named_so():
    master = ps.master_index([{"tradingsymbol": "SENSEX26N1980000CE", "name": "SENSEX", "expiry": BFO_EXPIRY,
                               "strike": 80000, "lot_size": 20, "instrument_type": "CE", "exchange": "BFO"}])
    raw = {"legs": [{"instrument_id": "BFO:SENSEX26N1999999CE", "side": "BUY", "ratio": 1},
                    {"instrument_id": "NFO:NIFTY26NOV24000CE", "side": "SELL", "ratio": 1}]}
    out = ps.checked(raw, DAY, master, {}, None)
    assert [g["kind"] for g in out["leg_gaps"]] == [ps.NOT_LISTED, ps.NO_MASTER]


SPOT = {"index": True, "rule": "INDEX_CLOSE", "spot": "NSE:NIFTY 50"}


def test_settlement_takes_the_official_close_and_labels_the_stand_in_only_when_it_is_not_stored():
    value, basis = pe.settlement_value(SPOT, 24123.45, (24100.0, "the last tick"))
    assert value == 24123.45 and basis.startswith("INDEX_CLOSE")
    value, basis = pe.settlement_value(SPOT, None, (24100.0, "the last tick"))
    assert value == 24100.0 and basis.startswith("STAND_IN") and "day close" in basis
    later = {**SPOT, "rule": "INDEX_FROM_CONSTITUENT_VWAP_LAST_30_MIN_CTS"}
    value, basis = pe.settlement_value(later, 24123.45, (24100.0, "the last tick"))
    assert value == 24100.0 and basis.startswith("STAND_IN") and "VWAP" in basis   # a basis the record cannot compute
    assert pe.settlement_value(SPOT, None, None) is None


def test_the_replay_settles_an_expiry_at_the_stored_day_close_not_the_last_tick(tmp_path):
    expiry = date(2026, 11, 24)
    day = tmp_path / "universe" / "day"
    day.mkdir(parents=True)
    candles = [["2026-11-23T00:00:00+0530", 1, 1, 1, 23990.0, 0], ["2026-11-24T00:00:00+0530", 1, 1, 1, 24123.45, 0]]
    (day / "NIFTY_50.json").write_text(json.dumps({"symbol": "NIFTY 50", "candles": candles}), encoding="utf-8")

    def read(_root, key, _start, _end):
        return [{"last_price": 24100.0}] if key == "NSE:NIFTY 50" else []
    settle = pr._exit_reads(tmp_path / "market_minds", read, tmp_path)["settle"]
    value, basis = settle("NIFTY", expiry, "NSE")
    assert value == 24123.45 and basis.startswith("INDEX_CLOSE")
    value, basis = pr._exit_reads(tmp_path / "market_minds", read, tmp_path / "none")["settle"]("NIFTY", expiry, "NSE")
    assert value == 24100.0 and basis.startswith("STAND_IN")                  # no day candle stored: labelled stand-in
