"""T-3302 (owner decision 12 Nov 2026: "keep only what is required, or discard after, the data that is not needed"): the raw
capture retention policy. Fixed data and fixed clocks; no network, no Kite.

Old behaviour these tests fail on: no rule ever removed a raw capture day (``raw/`` was kept whole forever: every packet
of every subscribed contract, 0.7 to 2.6 GB a day), no reduced copy (1-minute bars and a per-minute bid / ask / OI
summary) existed, nothing recorded which contracts were held for positions, ideas and picks, and no disk budget line said
how many days the disks still hold.
"""
from __future__ import annotations

import csv
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from collector import instruments as ins
from collector import raw_retention as rr
from collector.capture_pool import RawCapture
from collector.raw_capture import RawSpool, compact_day, raw_day_files
from shared.contracts.archive_copy import RECEIPT, RECEIPT_SCHEMA, sha256_file

try:
    from .fake_ticker import ist
    from .test_collector import make
except ImportError:                                                     # pragma: no cover
    from fake_ticker import ist
    from test_collector import make

UTC = timezone.utc
DAY = date(2026, 10, 26)                  # a Monday session, more than 10 sessions before TODAY
TODAY = date(2026, 11, 26)
RECENT = date(2026, 11, 25)
HEADER = ["instrument_token", "exchange_token", "tradingsymbol", "name", "last_price", "expiry", "strike", "tick_size",
          "lot_size", "instrument_type", "segment", "exchange"]
NFO = [[1001, 1, "NIFTY26NOVFUT", "NIFTY", 0, "2026-11-24", 0, 0.05, 75, "FUT", "NFO-FUT", "NFO"],
       [1002, 1, "NIFTY26NOV24000CE", "NIFTY", 0, "2026-11-24", 24000, 0.05, 75, "CE", "NFO-OPT", "NFO"],
       [1003, 1, "NIFTY26NOV27000CE", "NIFTY", 0, "2026-11-24", 27000, 0.05, 75, "CE", "NFO-OPT", "NFO"],
       [2001, 1, "RELIANCE26NOV1400CE", "RELIANCE", 0, "2026-11-24", 1400, 0.05, 500, "CE", "NFO-OPT", "NFO"],
       [2002, 1, "RELIANCE26NOV1500PE", "RELIANCE", 0, "2026-11-24", 1500, 0.05, 500, "PE", "NFO-OPT", "NFO"],
       [2003, 1, "TCS26NOV3000CE", "TCS", 0, "2026-11-24", 3000, 0.05, 175, "CE", "NFO-OPT", "NFO"]]
NSE = [[256265, 1, "NIFTY 50", "NIFTY 50", 0, "", 0, 0.05, 0, "EQ", "INDICES", "NSE"]]
PRICE = {1001: 24050.0, 1002: 120.0, 1003: 2.0, 2001: 15.0, 2002: 40.0, 2003: 22.0, 256265: 24010.0, 9999: 5.0}
# kept forever: the future, the near strike, the index, the leased contract (ledger), the position (named), the token the
# day's list does not know, and the packet with no token; reduced: the far index strike and the plain stock option
KEPT = {1001, 1002, 256265, 2002, 2003, 9999, None}
REDUCED = {1003, 2001}


def _csv(folder: Path, exchange: str, day: date, rows):
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / f"instruments-{exchange}-{day.isoformat()}.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(HEADER)
        w.writerows(rows)


def packet(token, ltp, ts, n):
    p = {"tradable": True, "mode": "full", "instrument_token": token, "last_price": ltp + n * 0.05,
         "last_traded_quantity": 75, "average_traded_price": ltp, "volume_traded": 1000 + 75 * n,
         "total_buy_quantity": 9000 + n, "total_sell_quantity": 8000, "oi": 4500 + n, "oi_day_high": 4600,
         "oi_day_low": 4000, "exchange_timestamp": ts, "last_trade_time": ts - timedelta(seconds=1),
         "ohlc": {"open": ltp, "high": ltp + 1, "low": ltp - 1, "close": ltp},
         "depth": {"buy": [{"quantity": 75, "price": ltp - 0.05 * (k + 1), "orders": 1} for k in range(5)],
                   "sell": [{"quantity": 75, "price": ltp + 0.05 * (k + 1), "orders": 1} for k in range(5)]}}
    if token == 256265:
        p = {"tradable": False, "mode": "full", "instrument_token": token, "last_price": ltp + n,
             "ohlc": {"open": ltp, "high": ltp + 5, "low": ltp - 5, "close": ltp}, "change": 0.1, "exchange_timestamp": ts}
    return p


def raw_day(tmp_path: Path, day: date = DAY):
    """A compacted raw day: 3 minutes x 4 packets of each token, plus one packet with no token."""
    cache, root = tmp_path / "insight", tmp_path / "market_minds"
    _csv(cache, "NFO", day, NFO)
    _csv(cache, "NSE", day, NSE)
    start = ist(day.year, day.month, day.day, 9, 20, 5)
    spool = RawSpool(root, clock=lambda: start.timestamp())
    for minute in range(3):
        for n in range(4):
            at = start + timedelta(minutes=minute, seconds=10 * n)
            spool.append(at.timestamp(), 0, [packet(t, p, at, minute * 4 + n) for t, p in PRICE.items()])
    spool.append(start.timestamp() + 1, 1, [{"bad": True}])
    spool.close()
    compact_day(root, day, ins.IdentityBook.for_day(cache, day, ("NSE", "NFO")))
    return cache, root


def ledger(root: Path, day: date = DAY, tokens=None):
    keep = rr.KeepLedger(root, clock=lambda: ist(day.year, day.month, day.day, 10, 0).timestamp())
    keep.note(tokens if tokens is not None else [2002], "C")
    keep.flush()


def named(_day):
    return {"TCS26NOV3000CE"}, None


def rows_by_token(files):
    out = {}
    for f in files:
        for r in pq.read_table(f).to_pylist():
            out.setdefault(r["token"], []).append(r)
    return {t: sorted(v, key=lambda r: r["seq"]) for t, v in out.items()}


def mirror(outbox: Path, day: date = DAY):
    """What Mirror-Archive.ps1 writes after the external copy verified: the receipt naming this manifest."""
    folder = outbox / f"date={day.isoformat()}"
    (folder / RECEIPT).write_text(json.dumps({"schema": RECEIPT_SCHEMA, "verified": True,
                                              "manifest_sha256": sha256_file(folder / "manifest.json")}),
                                  encoding="utf-8")


def test_a_day_is_reduced_and_its_originals_go_only_after_the_archive_holds_both_and_the_external_copy_verified(tmp_path):
    from backtest.tools import kite_archive as ka
    cache, root = raw_day(tmp_path)
    ledger(root)
    outbox = tmp_path / "outbox"
    lists = {p.name: p.read_bytes() for p in cache.iterdir()}
    originals = raw_day_files(root, DAY)
    before = rows_by_token(originals)
    # the day's 16:45 archive holds the original raw files (as kite_archive copies them)
    ka.write_day(DAY.isoformat(), outbox, data={"raw_ticks": originals}, expiring={})

    first = rr.apply(root, TODAY, 10, 2.0, named, outbox=outbox)
    assert first["reduced"] == [DAY.isoformat()] and first["removed"] == []
    assert "does not hold the reduced" in first["kept"][DAY.isoformat()]          # the archive has no reduced copy yet
    assert raw_day_files(root, DAY) == originals                                   # nothing deleted

    assert sorted(ka.add_reduced(DAY.isoformat(), outbox, root)) == ["raw_bars_1m", "raw_kept", "raw_minute_summary"]
    second = rr.apply(root, TODAY, 10, 2.0, named, outbox=outbox)
    assert "external-drive copy" in second["kept"][DAY.isoformat()] and raw_day_files(root, DAY) == originals

    mirror(outbox)
    third = rr.apply(root, TODAY, 10, 2.0, named, outbox=outbox)
    assert third["removed"] == [DAY.isoformat()] and raw_day_files(root, DAY) == []
    record = json.loads((root / "raw" / "retention.json").read_text(encoding="utf-8"))
    assert record["removed"] == [DAY.isoformat()] and record["ok"]

    # every keep-forever row is still there, byte for byte the same values; the reduced tokens' raw rows are gone
    kept = rows_by_token([root / "raw" / f"date={DAY}" / "reduced" / rr.KEPT_FILE])
    assert set(kept) == KEPT
    for token in KEPT:
        assert kept[token] == before[token]
    assert not set(kept) & REDUCED
    # 1-minute bars of EVERYTHING captured, the per-minute bid / ask / OI summary of everything
    bars = pq.read_table(root / "raw" / f"date={DAY}" / "reduced" / rr.BARS_FILE).to_pylist()
    assert {b["token"] for b in bars} == set(PRICE) and len(bars) == 3 * len(PRICE)
    summary = pq.read_table(root / "raw" / f"date={DAY}" / "reduced" / rr.SUMMARY_FILE).to_pylist()
    assert {s["token"] for s in summary} == set(PRICE) and all(s["packets"] == 4 for s in summary)
    far = [s for s in summary if s["token"] == 1003]
    assert far[0]["bid_px_1_last"] == pytest.approx(1.95) and far[0]["oi_last"] == 4503
    assert far[0]["ltp_last"] == pytest.approx(2.15) and far[0]["oi_min"] == 4500 and far[0]["oi_max"] == 4503
    assert far[0]["spread_min"] == pytest.approx(0.1)
    # the instrument-master snapshots are never touched
    assert {p.name: p.read_bytes() for p in cache.iterdir()} == lists

    # the D: copy of the originals retires behind the same receipt; the external drive keeps them
    assert ka.retire_raw(DAY.isoformat(), outbox, root) == len(originals)
    manifest = json.loads((outbox / f"date={DAY}" / "manifest.json").read_text(encoding="utf-8"))
    assert not [f for f in manifest["files"] if f["dataset"] == "raw_ticks"]
    assert {Path(f["file"]).name for f in manifest["external_only"]} == {p.name for p in originals}
    assert not (outbox / f"date={DAY}" / RECEIPT).exists()                       # Mirror copies the new manifest
    assert not list((outbox / f"date={DAY}" / "raw_ticks").glob("*.parquet"))
    # a later run changes nothing: the reduced copy stays (kept forever)
    rr.apply(root, TODAY, 10, 2.0, named, outbox=outbox)
    assert set(rows_by_token([root / "raw" / f"date={DAY}" / "reduced" / rr.KEPT_FILE])) == KEPT


def test_a_dry_run_reports_what_would_be_reduced_and_changes_nothing(tmp_path):
    _cache, root = raw_day(tmp_path)
    ledger(root)
    originals = raw_day_files(root, DAY)
    report = rr.apply(root, TODAY, 10, 2.0, named, outbox=tmp_path / "outbox", dry_run=True)
    row = report["would_reduce"][DAY.isoformat()]
    assert report["dry_run"] and report["would_remove"] == []
    assert row["kept_tokens"] == len(KEPT) and row["reduced_tokens"] == len(REDUCED) and row["reduced_rows"] == 2 * 12
    assert raw_day_files(root, DAY) == originals
    assert not (root / "raw" / "retention.json").exists()
    assert not (root / "raw" / f"date={DAY}" / "reduced").exists()


def test_keep_forever_rows_are_never_deleted_whatever_the_policy_values(tmp_path):
    """Even with no near-the-money band at all and the shortest window, every listed keep-forever source survives."""
    _cache, root = raw_day(tmp_path)
    ledger(root)
    stats, ranges = rr.scan(raw_day_files(root, DAY))
    keep = rr.keep_reasons(stats, ranges, {2002: ["C"]}, {"TCS26NOV3000CE"}, 0.0)
    assert {1001, 256265, 2002, 2003, 9999, None} <= set(keep)
    assert 1002 not in keep and 1003 not in keep          # 0 %: the 24000 strike is outside the day's 24010-24051
    keep = rr.keep_reasons(stats, ranges, {2002: ["C"]}, {"TCS26NOV3000CE"}, 2.0)
    assert set(keep) == KEPT and keep[1002].startswith("index option within")
    assert keep[2002].startswith("leased") and keep[2003].startswith("named") and keep[256265] == "index"
    no_range = rr.keep_reasons({1003: stats[1003]}, {}, {}, set(), 2.0)
    assert 1003 in no_range                         # an index option with no underlying price that day is kept


def test_a_day_without_its_keep_list_or_an_unreadable_ideas_store_stays_whole(tmp_path):
    _cache, root = raw_day(tmp_path)
    originals = raw_day_files(root, DAY)
    out = rr.apply(root, TODAY, 10, 2.0, named, outbox=tmp_path / "outbox")
    assert "no keep ledger" in out["kept"][DAY.isoformat()] and out["reduced"] == []
    ledger(root)
    out = rr.apply(root, TODAY, 10, 2.0, lambda _d: (None, "the ideas store could not be read"), outbox=tmp_path / "o")
    assert "ideas store" in out["kept"][DAY.isoformat()] and out["reduced"] == []
    assert raw_day_files(root, DAY) == originals and not (root / "raw" / f"date={DAY}" / "reduced").exists()


def test_a_recent_day_or_keep_zero_is_never_touched(tmp_path):
    _cache, root = raw_day(tmp_path, RECENT)
    ledger(root, RECENT)
    files = raw_day_files(root, RECENT)
    assert rr.apply(root, TODAY, 10, 2.0, named)["reduced"] == []
    assert rr.apply(root, date(2027, 6, 1), 0, 2.0, named)["reduced"] == []      # 0 = keep everything whole
    assert raw_day_files(root, RECENT) == files and not (root / "raw" / f"date={RECENT}" / "reduced").exists()


def test_a_changed_reduced_copy_or_a_late_raw_file_keeps_the_originals(tmp_path):
    from backtest.tools import kite_archive as ka
    _cache, root = raw_day(tmp_path)
    ledger(root)
    outbox = tmp_path / "outbox"
    ka.write_day(DAY.isoformat(), outbox, data={"raw_ticks": raw_day_files(root, DAY)}, expiring={})
    rr.apply(root, TODAY, 10, 2.0, named, outbox=outbox)
    ka.add_reduced(DAY.isoformat(), outbox, root)
    mirror(outbox)
    bars = root / "raw" / f"date={DAY}" / "reduced" / rr.BARS_FILE
    good = bars.read_bytes()
    bars.write_bytes(good[:-1] + bytes([good[-1] ^ 1]))
    assert "does not match" in rr.reduced_blocker(root, DAY, rr.read_reduced(root, DAY))
    bars.write_bytes(good)
    # a raw file written after the reduction (a late compaction): the day is reduced again and the originals stay until
    # the archive holds that file too
    late = raw_day_files(root, DAY)[0].with_name("raw-23-g9.parquet")
    late.write_bytes(raw_day_files(root, DAY)[0].read_bytes())
    out = rr.apply(root, TODAY, 10, 2.0, named, outbox=outbox)
    assert out["removed"] == [] and late.is_file() and "raw-23-g9.parquet" in out["kept"][DAY.isoformat()]
    assert out["reduced"] == [DAY.isoformat()] and rr.reduced_blocker(root, DAY, rr.read_reduced(root, DAY)) is None


def test_the_keep_ledger_records_held_tiers_only_and_merges_with_an_earlier_process(tmp_path):
    at = ist(2026, 11, 12, 10, 0).timestamp()
    first = rr.KeepLedger(tmp_path, clock=lambda: at)
    first.note([11, "12"], "D")
    first.note([13], "V")                                    # a chart page's price read is not a hold
    first.flush()
    second = rr.KeepLedger(tmp_path, clock=lambda: at)       # a restarted collector, same day
    second.note([14], "P")
    second.note([11], "C")
    second.flush()
    held, why = rr.load_keep(tmp_path, date(2026, 11, 12))
    assert why is None and held == {11: ["C", "D"], 12: ["D"], 14: ["P"]}
    assert rr.load_keep(tmp_path, date(2026, 11, 13))[0] is None


def test_the_collectors_watch_lease_feeds_the_keep_ledger(tmp_path):
    clock = lambda: ist(2026, 11, 12, 10, 0).timestamp()   # noqa: E731
    raw = RawCapture(tmp_path / "mm", clock=clock)
    # the collector stamps the lease with its OWN clock (want -> keep.note(now)): it runs on the same fixed 12 Nov
    # clock as the capture, or the ledger files the lease under the real day and this read of 12 Nov finds nothing
    c, _fake, _spool = make(tmp_path, raw=raw, clock=clock)
    c.want([5551, 5552], tier="D")
    c.want([5553], tier="V")
    raw.keep.flush()
    held, _why = rr.load_keep(tmp_path / "mm", date(2026, 11, 12))
    assert set(held) == {5551, 5552}


def test_the_disk_budget_warns_on_system_before_the_disks_fill(tmp_path):
    _cache, root = raw_day(tmp_path)
    per_day = rr.day_bytes(root)
    assert per_day and per_day > 0
    outbox = tmp_path / "outbox"
    outbox.mkdir()
    (outbox / "mirror_status.json").write_text(json.dumps({"target_free_gb": 0.0, "at": "x"}), encoding="utf-8")
    mb = per_day / 1_048_576
    free = {str(root): 1000 + mb * 100, str(outbox): mb * 20}
    got = rr.disk_budget(root, outbox=outbox, keep_sessions=10, warn_days=30, act_days=7, floor_mb=1000,
                         free_mb=lambda p: free[str(p)])
    assert got["level"] == "act" and got["disks"]["data disk"]["days_left"] == 100
    assert got["disks"]["D: archive"]["days_left"] == 20 and got["disks"]["external drive"]["days_left"] == 0
    assert any("external drive holds only about 0" in line for line in got["lines"])
    assert any("D: archive holds about 20" in line for line in got["lines"])
    # the raw capture health on System carries it; a budget never hides a data failure
    raw = RawCapture(root, clock=lambda: ist(2026, 11, 12, 18, 0).timestamp(), free_mb=lambda p: free.get(str(p), 1e9),
                     budget={"keep_raw_sessions": 10, "warn_days": 30, "act_days": 7, "outbox": outbox})
    raw.set_plan(date(2026, 11, 12), [], [])
    view = raw.stats()
    assert view["disk_budget"]["level"] == "act" and view["level"] == "act" and view["word"] == "Disk nearly full"
    assert any("external drive" in line for line in view["checks"])


# -- T-4245 (live 19 Nov 2026: 'raw day 2026-11-13: 3 instruments with valid rows have no bar' every night; the day stayed whole
# and raw_retention FAILED): contracts whose only ticks lay at 15:16-15:39 had no bar because the offline rebuild put every
# instrument on the stock session (to 15:15), while the live collector builds a future or option on the FO session -------------

def raw_day_at(tmp_path: Path, times: dict, day: date = DAY):
    """A compacted raw day where each token's packets arrive only at the given (hour, minute) times."""
    cache, root = tmp_path / "insight", tmp_path / "market_minds"
    _csv(cache, "NFO", day, NFO)
    _csv(cache, "NSE", day, NSE)
    spool = RawSpool(root, clock=lambda: ist(day.year, day.month, day.day, 9, 20).timestamp())
    for n, (hh, mm) in enumerate(times.pop("steady")):
        at = ist(day.year, day.month, day.day, hh, mm, 5)
        spool.append(at.timestamp(), 0, [packet(1001, 24050.0, at, n)])
    for token, slots in times.items():
        for n, (hh, mm) in enumerate(slots):
            at = ist(day.year, day.month, day.day, hh, mm, 5)
            spool.append(at.timestamp(), 0, [packet(token, PRICE[token], at, n)])
    spool.close()
    compact_day(root, day, ins.IdentityBook.for_day(cache, day, ("NSE", "NFO")))
    return cache, root


def reduced_bars(root: Path, day: date = DAY):
    return pq.read_table(root / "raw" / f"date={day}" / "reduced" / rr.BARS_FILE).to_pylist()


def test_an_option_that_only_ticked_in_the_last_minutes_gets_bars_on_the_derivatives_session(tmp_path):
    """The root cause: 15:16-15:39 is inside the FO continuous session, so the contract has bars, none is lost."""
    _cache, root = raw_day_at(tmp_path, {"steady": [(10, 0), (10, 1)], 2001: [(15, 16), (15, 24), (15, 39)]})
    ledger(root)
    out = rr.apply(root, TODAY, 10, 2.0, named, outbox=tmp_path / "outbox")
    assert out["reduced"] == [DAY.isoformat()] and not out["failed"]
    bars = [b for b in reduced_bars(root) if b["token"] == 2001]
    assert [b["ts_open"].astimezone(ist(2026, 10, 26, 0, 0).tzinfo).strftime("%H:%M") for b in bars] == ["15:16", "15:24", "15:39"]
    record = rr.read_reduced(root, DAY)
    assert record["instruments"]["no_bar_by_design"] == 0


def test_a_contract_whose_valid_rows_are_all_outside_its_session_is_no_bar_by_design_and_does_not_stop_the_day(tmp_path):
    # RELIANCE option: only a 08:50 pre-open packet and a 15:55 after-close one; the future trades normally
    _cache, root = raw_day_at(tmp_path, {"steady": [(10, 0), (10, 1)], 2001: [(8, 50), (15, 55)]})
    ledger(root)
    originals = raw_day_files(root, DAY)
    out = rr.apply(root, TODAY, 10, 2.0, named, outbox=tmp_path / "outbox")
    assert out["reduced"] == [DAY.isoformat()] and not out["failed"]
    assert raw_day_files(root, DAY) == originals                  # nothing deleted without the archive and the external copy
    record = rr.read_reduced(root, DAY)
    assert record["instruments"]["no_bar_by_design"] == 1
    assert record["instruments"]["no_bar_by_design_sample"] == ["NFO:RELIANCE26NOV1400CE"]
    assert not [b for b in reduced_bars(root) if b["token"] == 2001]
    # it still has its per-minute summary and its raw rows are counted in the reduced copy
    summary = pq.read_table(root / "raw" / f"date={DAY}" / "reduced" / rr.SUMMARY_FILE).to_pylist()
    assert {s["token"] for s in summary if s["token"] == 2001} == {2001}


def raw_day_epoch_stamped(tmp_path: Path, token: int, slots, day: date = DAY):
    """A compacted raw day where one token's packets carry an exchange time of 1970-01-01 (BSE derivative quote packets have no
    exchange stamp) and arrive at the given (hour, minute) times; token 1001 ticks steadily with real stamps."""
    cache, root = tmp_path / "insight", tmp_path / "market_minds"
    _csv(cache, "NFO", day, NFO)
    _csv(cache, "NSE", day, NSE)
    spool = RawSpool(root, clock=lambda: ist(day.year, day.month, day.day, 9, 20).timestamp())
    for n, (hh, mm) in enumerate([(10, 0), (10, 1)]):
        at = ist(day.year, day.month, day.day, hh, mm, 5)
        spool.append(at.timestamp(), 0, [packet(1001, 24050.0, at, n)])
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    for n, (hh, mm) in enumerate(slots):
        at = ist(day.year, day.month, day.day, hh, mm, 5)
        pk = packet(token, PRICE[token], at, n)
        pk["exchange_timestamp"], pk["last_trade_time"] = epoch, epoch
        spool.append(at.timestamp(), 0, [pk])
    spool.close()
    compact_day(root, day, ins.IdentityBook.for_day(cache, day, ("NSE", "NFO")))
    return cache, root


def test_a_contract_with_only_epoch_zero_exchange_times_gets_bars_at_its_receive_time(tmp_path):
    """T-4324 (live 20 Nov 2026: 'raw day 2026-11-16: 11 instruments with valid rows have no bar' for BSE option contracts whose
    only ticks carried an exchange time of 1970-01-01): that is no stamp, so the rebuild reads the receive time, finds the packet
    inside the FO session and builds its bar; a packet received before the open is still no bar by design."""
    _cache, root = raw_day_epoch_stamped(tmp_path, 2001, [(8, 50), (10, 21), (10, 22)])
    ledger(root)
    out = rr.apply(root, TODAY, 10, 2.0, named, outbox=tmp_path / "outbox")
    assert out["reduced"] == [DAY.isoformat()] and not out["failed"]
    bars = [b for b in reduced_bars(root) if b["token"] == 2001]
    assert [b["ts_open"].astimezone(ist(2026, 10, 26, 0, 0).tzinfo).strftime("%H:%M") for b in bars] == ["10:21", "10:22"]
    assert rr.read_reduced(root, DAY)["instruments"]["no_bar_by_design"] == 0


def test_a_contract_whose_epoch_zero_packets_all_arrive_before_the_open_is_no_bar_by_design(tmp_path):
    _cache, root = raw_day_epoch_stamped(tmp_path, 2001, [(8, 45), (8, 50)])
    ledger(root)
    out = rr.apply(root, TODAY, 10, 2.0, named, outbox=tmp_path / "outbox")
    assert out["reduced"] == [DAY.isoformat()] and not out["failed"]
    assert not [b for b in reduced_bars(root) if b["token"] == 2001]
    assert rr.read_reduced(root, DAY)["instruments"]["no_bar_by_design"] == 1


def test_an_instrument_that_traded_in_session_but_has_no_bar_still_fails_closed(tmp_path, monkeypatch):
    """A REAL missing bar: valid rows inside the session and no bar built stops the day, nothing is written."""
    from collector import raw_candles as rc
    _cache, root = raw_day_at(tmp_path, {"steady": [(10, 0), (10, 1)], 2001: [(10, 5), (10, 6)]})
    ledger(root)
    real = rc.candles_from_raw

    def lose_reliance(rows, tfs=("1m", "5m", "15m")):
        return {k: v for k, v in real(rows, tfs).items() if "RELIANCE" not in k}
    monkeypatch.setattr(rc, "candles_from_raw", lose_reliance)
    originals = raw_day_files(root, DAY)
    out = rr.apply(root, TODAY, 10, 2.0, named, outbox=tmp_path / "outbox")
    assert out["reduced"] == [] and "1 instruments with valid rows have no bar" in out["failed"][0]["error"]
    assert raw_day_files(root, DAY) == originals and not (root / "raw" / f"date={DAY}" / "reduced").exists()


def test_a_day_with_no_session_schedule_never_excuses_a_missing_bar(monkeypatch):
    from collector import raw_candles as rc
    from collector.types import Tick
    before_open = ist(2026, 10, 26, 8, 50).astimezone(UTC)
    tick = Tick(token=1, symbol="X", ts_exchange=before_open, ts_recv=before_open, ltp=1.0, volume_cum=0, ltq=0,
                prev_close=None, last_trade_time=None)
    assert rc.can_form_bar(tick, "FO") is False                 # a known day: a pre-open tick forms no bar
    monkeypatch.setattr(rc, "session_window", lambda day, segment="CM_CAS": None)
    assert rc.can_form_bar(tick, "FO") is True                  # no schedule for the day: the builder fails closed, so nothing is excused
