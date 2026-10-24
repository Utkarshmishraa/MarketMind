"""T-1741 (docs/designs/backtest-data-freshness.md 2.4 / P4): a session the backtest's own Kite cache lacks (the night
fetch failed, Fri 23 Oct) is filled from Kite data the evening jobs already wrote: Kite 1-minute resampled to 5-minute,
the EQUITY layer's Kite 15-minute bars, the INDIA VIX CSV. Only with a full bar count, labelled, replaced by the next
Kite fetch; and the minute-history job keeps index minutes to 15:29 (as the backtest's own Kite cache does).

Before: the 5-minute series joined EVERY 1-minute-only session whatever its length (23 Oct NIFTY: 360 of 375 minutes,
replayed without its last 15 minutes, unlabelled), 15-minute bars and the VIX CSV were never read, and the minute
archive refused the index's 15:15-15:29 minutes. Normal days (the Kite cache holds the session) must stay
byte-identical: the golden test compares the new series with the old inline formula.

Fixture data only (SIMULATED candles in a temporary data root); no Kite, no network, no orders."""
from __future__ import annotations

import copy
import json
from datetime import date, datetime, timedelta

from replay_lab.backtest import file_name, load_config
from replay_lab.backtest import data as bt_data
from replay_lab.backtest.data import KITE_EVENING_CACHE, KITE_RESAMPLED_1M, Cache, intraday_bars, resample
from replay_lab.backtest.engine import bar_fill

OLD, S1, S2, S3 = date(2026, 10, 14), date(2026, 10, 21), date(2026, 10, 22), date(2026, 10, 23)


def _candles(day: date, count: int, step: int, base: float = 100.0) -> list[list]:
    start = datetime(day.year, day.month, day.day, 9, 15)
    out = []
    for i in range(count):
        p = base + i * 0.1 + day.day
        out.append([(start + timedelta(minutes=i * step)).strftime("%Y-%m-%dT%H:%M:%S+0530"),
                    p, p + 0.5, p - 0.4, p + 0.2, 100 + i])
    return out


def _root(tmp_path, symbol="AAA", five=(S1, S2), five_bars=72, minutes=None, fifteen=None):
    config = copy.deepcopy(load_config())
    cache = Cache(tmp_path, config)
    rows = [c for d in five for c in _candles(d, five_bars, 5)]
    bt_data.write_partitioned(cache.partition_dir("5minute", symbol), rows, {"from": "x", "to": "y"})
    one = [c for d, n in (minutes or {}).items() for c in _candles(d, n, 1)]
    path = tmp_path / "minute_history" / "minute" / f"{file_name(symbol)}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"symbol": symbol, "candles": one}), encoding="utf-8")
    if fifteen:
        target = tmp_path / "universe" / "15minute" / f"{symbol}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({"candles": [c for d, n in fifteen.items() for c in _candles(d, n, 15)]}))
    return Cache(tmp_path, config)


def _old_formula(cache: Cache, interval: str, symbol: str):
    """engine.modelled_trades / equity_trades before T-1741 (inline, twice)."""
    raw = cache.bars(interval, symbol)
    have = {b.session for b in raw}
    step = bt_data.INTERVAL_MINUTES[interval]
    return sorted(raw + [b for b in resample(cache.bars("minute", symbol), step) if b.session not in have],
                  key=lambda b: b.ts)


# ── normal days stay identical ─────────────────────────────────────────────────────────────────────────────────

def test_normal_days_are_byte_identical_to_the_old_series(tmp_path):
    # the Kite cache holds every session up to the newest; an older 1-minute-only session (short) still joins as before
    cache = _root(tmp_path, minutes={OLD: 200, S1: 360, S2: 360})
    new, filled = intraday_bars(cache, "5minute", "AAA")
    assert repr(new) == repr(_old_formula(cache, "5minute", "AAA"))
    assert repr(intraday_bars(cache, "5minute", "AAA", coarse="15minute")) == repr((new, {}))   # no 15-minute file
    assert filled == {} and bar_fill(filled, [S1, S2]) == {}                        # no label on a normal trade


# ── a failed night: the session after the newest cached one ───────────────────────────────────────────────────

def test_a_full_one_minute_session_fills_the_missing_five_minute_session_labelled(tmp_path):
    cache = _root(tmp_path, minutes={S1: 360, S2: 360, S3: 360})
    bars, filled = intraday_bars(cache, "5minute", "AAA")
    s3 = [b for b in bars if b.session == S3]
    assert len(s3) == 72 and filled == {S3: KITE_RESAMPLED_1M}
    first = _candles(S3, 5, 1)
    assert (s3[0].open, s3[0].high, s3[0].close) == (first[0][1], max(c[2] for c in first), first[-1][4])
    label = bar_fill(filled, [S2, S3])
    assert label["bar_fill"]["sessions"] == [S3.isoformat()] and label["bar_fill"]["sources"] == [KITE_RESAMPLED_1M]


def test_a_short_index_session_is_refused_not_merged(tmp_path):
    # 23 Oct NIFTY: 360 minutes (09:15-15:14) against 75 five-minute bars (375 minutes) on 22 Oct
    cache = _root(tmp_path, symbol="NIFTY 50", five_bars=75, minutes={S3: 360})
    bars, filled = intraday_bars(cache, "5minute", "NIFTY 50")
    assert S3 not in {b.session for b in bars} and filled == {}
    full = _root(tmp_path / "full", symbol="NIFTY 50", five_bars=75, minutes={S3: 375})
    assert S3 in {b.session for b in intraday_bars(full, "5minute", "NIFTY 50")[0]}   # once kept to 15:29


def test_a_short_previous_session_cannot_make_an_incomplete_one_pass_as_full(tmp_path):
    """Batch 2 review (24 Oct): the full count was the newest cached session's own count, so after a short or special
    session (here 12 five-minute bars = 60 minutes) a 200-minute session joined as full. The count is the schedule's:
    23 Oct (CAS era) needs 360 stock minutes. Old code: joined and labelled KITE_RESAMPLED_1M."""
    cache = _root(tmp_path, five_bars=12, minutes={S3: 200})
    bars, filled = intraday_bars(cache, "5minute", "AAA")
    assert S3 not in {b.session for b in bars} and filled == {}
    assert bt_data.full_session_bars(S3, "5minute") == 72 and bt_data.full_session_bars(S3, "5minute", index=True) == 75


def test_the_equity_layer_takes_evening_kite_15_minute_bars_with_a_full_count(tmp_path):
    cache = _root(tmp_path, fifteen={S3: 24})                                        # 24 x 15 = 360 = 72 x 5
    bars, filled = intraday_bars(cache, "5minute", "AAA", coarse="15minute")
    assert len([b for b in bars if b.session == S3]) == 24 and filled == {S3: KITE_EVENING_CACHE}
    assert S3 not in {b.session for b in intraday_bars(cache, "5minute", "AAA")[0]}  # MODELLED: never 15-minute
    short = _root(tmp_path / "short", fifteen={S3: 23})
    assert S3 not in {b.session for b in intraday_bars(short, "5minute", "AAA", coarse="15minute")[0]}


def test_the_next_kite_fetch_replaces_a_filled_session(tmp_path):
    cache = _root(tmp_path, minutes={S2: 360, S3: 360})
    assert intraday_bars(cache, "5minute", "AAA")[1] == {S3: KITE_RESAMPLED_1M}
    kite = _candles(S3, 72, 5, base=200.0)
    bt_data.write_partitioned(cache.partition_dir("5minute", "AAA"), kite, {"from": "x", "to": "y"})
    bars, filled = intraday_bars(Cache(tmp_path, cache.config), "5minute", "AAA")
    s3 = [b for b in bars if b.session == S3]
    assert filled == {} and s3[0].open == kite[0][1]                                # Kite's bars, no label


def test_india_vix_takes_the_evening_csv_only_after_the_cached_sessions(tmp_path):
    config = copy.deepcopy(load_config())
    cache = Cache(tmp_path, config)
    own = [[f"{d}T00:00:00+0530", 15.0, 16.0, 14.5, close, 0] for d, close in (("2026-10-21", 15.5),
                                                                               ("2026-10-22", 15.76))]
    bt_data.write_partitioned(cache.partition_dir("day", "INDIA VIX"), own, {"from": "x", "to": "y"})
    (tmp_path / "vix").mkdir()
    (tmp_path / "vix" / "india_vix_day.csv").write_text(
        "ts_ist,open,high,low,close\n2026-10-22T00:00:00+05:30,15.0,16.0,14.5,15.73\n"
        "2026-10-23T00:00:00+05:30,15.7,16.4,15.1,16.02\n", encoding="utf-8")
    rows = cache.candles("day", "INDIA VIX")
    assert [r[0] for r in rows] == ["2026-10-21T00:00:00+0530", "2026-10-22T00:00:00+0530",
                                    "2026-10-23T00:00:00+0530"]
    assert rows[1][4] == 15.76 and rows[2][4] == 16.02           # the cached (night) close wins; 23 Oct is filled
    assert cache.filled == {("day", "INDIA VIX"): {S3: KITE_EVENING_CACHE}}
    empty = Cache(tmp_path / "none", config)
    (tmp_path / "none" / "vix").mkdir(parents=True)
    (tmp_path / "none" / "vix" / "india_vix_day.csv").write_text(
        (tmp_path / "vix" / "india_vix_day.csv").read_text(encoding="utf-8"), encoding="utf-8")
    assert empty.candles("day", "INDIA VIX") == []                # never a whole series from the fill


# ── the minute-history job keeps index minutes to 15:29 ────────────────────────────────────────────────────────

def test_index_minutes_are_kept_to_1529_in_the_minute_archive():
    from data_quality import split_valid
    from replay_lab.tools.fetch_minute_history import keep_index_tail
    rows = _candles(S3, 376, 1)                                    # 09:15-15:30
    kept, refused = split_valid(rows, kind="INDEX")
    assert len(kept) == 360                                       # the INDEX window of the CAS era ends at 15:15
    tail, still = keep_index_tail(refused, "INDEX")
    assert len(tail) == 15 and tail[0][0].endswith("T15:15:00+0530") and tail[-1][0].endswith("T15:29:00+0530")
    assert [item["row"][0][11:16] for item in still] == ["15:30"]  # past the CM non-CAS close: still refused
    broken = [[rows[361][0], 100.0, 99.0, 101.0, 100.0, 0]]       # 15:16 with high < low: never re-admitted
    assert keep_index_tail(split_valid(broken, kind="INDEX")[1], "INDEX")[0] == []
    assert keep_index_tail(refused, "STOCK") == ([], refused)     # stocks: unchanged
