"""T-3593: per live stock family, its OWN trigger code on the live tick bars vs on Kite's candles ("fired live" vs "fires on
Kite bars"), and the nightly run that keeps it where the Backtest page reads. The case is the one measured 2-12 Nov
(T-3371): the stream missed the opening auction's low, so the live opening range is narrower and a later close fires a
breakdown live that Kite's bars never fire. SIMULATED bars, fixed dates; no Kite, no network, no orders."""
from __future__ import annotations

import json
from datetime import date, datetime

from backtest.tools import bar_parity as P

DAY = date(2026, 10, 6)    # a Tuesday session (the collector tests' day)


def _bars(first_low: float) -> dict:
    out = {}
    for i in range(80):
        minute = f"{9 + (15 + i) // 60:02d}:{(15 + i) % 60:02d}"
        c = 99.0 if 20 <= i < 25 else 100.0              # 09:35-09:39: closes at 99.00
        low = first_low if i == 0 else c - 0.5
        out[minute] = (minute, c, c + 0.5, low, c)
    return out


LIVE, KITE = _bars(99.5), _bars(98.0)                    # the first bar's low: 99.50 live, 98.00 at Kite


def test_each_family_fires_live_on_the_narrower_range_and_not_on_kites_bars():
    day = P.compare_day(KITE, LIVE, DAY.isoformat(), P.family_triggers())
    kite, live = day["families"]["S01_ORB"]
    assert live == {("09:40", "DOWN")} and kite == set()     # old code: no family triggers at all
    kite, live = day["families"]["SCANNER_ORB"]
    assert live == {("09:40", "DOWN")} and kite == set()
    same = P.compare_day(KITE, KITE, DAY.isoformat(), P.family_triggers())
    assert P.family_agreement([same])["S01_ORB"]["agreement"] is None   # nothing fired on either
    got = P.family_agreement([day])["S01_ORB"]
    assert (got["fired_live"], got["fires_on_kite"], got["both"], got["agreement"]) == (1, 0, 0, 0.0)


def _store(root, bars: dict, symbol="AAA"):
    import pyarrow as pa
    import pyarrow.parquet as pq
    from backtest.core.engine import IST
    folder = root / "market_minds" / "bars_1m" / f"symbol={symbol}" / f"date={DAY.isoformat()}"
    folder.mkdir(parents=True)
    rows = [{"ts_open": datetime(DAY.year, DAY.month, DAY.day, int(m[:2]), int(m[3:]), tzinfo=IST),
             "o": o, "h": h, "l": l, "c": c, "source": "TICKS"} for m, o, h, l, c in bars.values()]
    pq.write_table(pa.Table.from_pylist(rows), folder / "part.parquet")


def _history(root, bars: dict, symbol="AAA"):
    folder = root / "minute_history" / "minute"
    folder.mkdir(parents=True)
    candles = [[f"{DAY.isoformat()}T{m}:00+0530", o, h, l, c, 100] for m, o, h, l, c in bars.values()]
    (folder / f"{symbol}.json").write_text(json.dumps({"symbol": symbol, "candles": candles}), encoding="utf-8")


def test_the_night_run_keeps_the_session_and_the_backtest_read_shows_it(tmp_path):
    assert P.view(tmp_path)["state"] == "UNAVAILABLE"
    _store(tmp_path, LIVE)
    _history(tmp_path, KITE)
    latest = P.night(DAY, tmp_path, tmp_path / "market_minds", tmp_path)
    assert latest["sessions"] == [DAY.isoformat()] and latest["status"] == "RESEARCH"
    assert latest["families"]["S01_ORB"]["fired_live"] == 1 and latest["families"]["S01_ORB"]["fires_on_kite"] == 0
    assert latest["first_bar_off"][DAY.isoformat()] == 1.0             # the one stock-day's first bar is off
    shown = P.view(tmp_path)
    assert shown["state"] == "OK" and shown["label"].startswith("RESEARCH")
    assert (tmp_path / "backtest" / "bar_parity" / "sessions" / f"{DAY.isoformat()}.json").is_file()


def test_the_window_totals_keep_the_newest_window_of_sessions():
    body = {"instrument_days": 1, "families": {n: {"fired_live": 1, "fires_on_kite": 1, "both": 1} for n in P.FAMILY_WORDS}}
    bodies = [{**body, "session": f"2026-10-{d:02d}"} for d in range(1, P.NIGHT_WINDOW + 4)]
    got = P.window_totals(bodies)
    assert len(got["sessions"]) == P.NIGHT_WINDOW and got["sessions"][0] == "2026-10-04"
    assert got["families"]["S01_ORB"]["agreement"] == 1.0 and got["instrument_days"] == P.NIGHT_WINDOW
