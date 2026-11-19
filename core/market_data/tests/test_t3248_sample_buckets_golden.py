"""T-3248 golden: the per-minute option-chain SAMPLE buckets of market-data (signals.make_bars, the Smart OI candles, the
Price vs OI points and the Buildup timeline slots of history_api) are pinned before their bucketing moves onto the one
grid owner (shared.contracts.engine_bars.bucket_open, CLOCK anchor). The outputs below were taken from the old code
(run-length on the stamp's IST clock) and must not move. Fixed IST stamps with seconds, gaps, a sample that goes back
to an earlier bucket and a day change at the same clock minute; no network, no Kite."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from market_data import history_api as hv
from market_data import signals as sg
from market_data.options import IST

D1 = datetime(2026, 11, 6, 0, 0, tzinfo=IST)
D2 = datetime(2026, 11, 9, 0, 0, tzinfo=IST)


def t(day: datetime, hh: int, mm: int, ss: int = 0) -> datetime:
    return day.replace(hour=hh, minute=mm, second=ss)


# ── signals.make_bars ────────────────────────────────────────────────────────────────────────────────────────
POINTS = [
    (t(D1, 9, 15, 5), 100.0), (t(D1, 9, 16, 40), 103.0), (t(D1, 9, 19, 59), 99.0),   # 09:15 bucket
    (t(D1, 9, 20, 0), 101.0), (t(D1, 9, 21, 0), None), (t(D1, 9, 24, 59), 104.0),   # 09:20 (a None skipped)
    (t(D1, 9, 31, 10), 98.0),                                                        # 09:30 (09:25 has no sample)
    (t(D1, 9, 29, 0), 97.0),                                                         # back to 09:25: a new run
    (t(D1, 9, 33, 0), 96.0),                                                         # 09:30 again: a new run
    (t(D2, 9, 31, 0), 200.0), (t(D2, 9, 34, 0), 202.0),                              # next day, same clock bucket
]


@pytest.mark.parametrize("minutes, want", [
    (5, [[100.0, 103.0, 99.0, 99.0], [101.0, 104.0, 101.0, 104.0], [98.0, 98.0, 98.0, 98.0], [97.0, 97.0, 97.0, 97.0],
         [96.0, 96.0, 96.0, 96.0], [200.0, 202.0, 200.0, 202.0]]),
    (15, [[100.0, 104.0, 99.0, 104.0], [98.0, 98.0, 98.0, 98.0], [97.0, 97.0, 97.0, 97.0], [96.0, 96.0, 96.0, 96.0],
          [200.0, 202.0, 200.0, 202.0]]),
    (3, [[100.0, 103.0, 100.0, 103.0], [99.0, 101.0, 99.0, 101.0], [104.0, 104.0, 104.0, 104.0], [98.0, 98.0, 98.0, 98.0],
         [97.0, 97.0, 97.0, 97.0], [96.0, 96.0, 96.0, 96.0], [200.0, 200.0, 200.0, 200.0], [202.0, 202.0, 202.0, 202.0]]),
    (60, [[100.0, 104.0, 96.0, 96.0], [200.0, 202.0, 200.0, 202.0]]),
])
def test_make_bars_golden(minutes, want):
    assert sg.make_bars(POINTS, minutes) == want


def test_make_bars_golden_naive_stamps_read_on_their_own_clock():
    naive = [(at.replace(tzinfo=None), v) for at, v in POINTS]
    assert sg.make_bars(naive, 5) == sg.make_bars(POINTS, 5)
    assert sg.make_bars([], 5) == [] and sg.make_bars([(t(D1, 9, 15), None)], 5) == []


# ── history_api: Smart OI candles, Price vs OI points, Buildup timeline slots ────────────────────────────────────
STAMPS = [t(D1, 9, 15, 5), t(D1, 9, 16, 40), t(D1, 9, 19, 59), t(D1, 9, 20, 0), t(D1, 9, 24, 30), t(D1, 9, 31, 10),
          t(D1, 9, 45, 0), t(D1, 10, 2, 12)]
STRIKES = (24900.0, 24950.0, 25000.0)


class FakeStore:
    """The three reads history_api makes of the snapshot store, on fixed rows."""

    def __init__(self):
        self.heads, self.rows = [], {}
        for i, at in enumerate(STAMPS):
            self.heads.append({"id": i, "at": at.isoformat(), "spot": 24950.0 + 7 * i - (i % 3) * 11, "expiry": "2026-11-10",
                               "atm": 24950.0, "source": "KITE"})
            self.rows[i] = {k: {"CE": {"ltp": 50.0 + i + j, "oi": 1000 + 37 * i * (j + 1), "volume": 100 * i + j},
                                "PE": {"ltp": 60.0 - i + j, "oi": 900 + 29 * i * (j + 2), "volume": 90 * i + 2 * j}}
                            for j, k in enumerate(STRIKES)}

    def recorded_days(self, symbol, n):
        return ["2026-11-06"]

    def chain_headers(self, symbol, days):
        return list(self.heads)

    def chain_rows(self, symbol, days=None, expiry=None, strikes=None, ids=None):
        """The store's three shapes: explicit snapshot ids, whole days, an inclusive strike range."""
        out = {i: r for i, r in self.rows.items() if ids is None or i in ids}
        if strikes:
            out = {i: {k: v for k, v in r.items() if strikes[0] <= k <= strikes[1]} for i, r in out.items()}
        return out

    def chain_totals(self, symbol, day, expiry, strikes=None):
        """The SQL sums of SnapshotStore.chain_totals, computed from the same rows."""
        out = {}
        for i, rows in self.chain_rows(symbol, strikes=strikes).items():
            sums = {f"{s.lower()}_{f}": sum(v[s][f] for v in rows.values() if v.get(s) and v[s].get(f) is not None)
                    for s in ("CE", "PE") for f in ("oi", "volume")}
            out[i] = {"ce_oi": sums["ce_oi"], "pe_oi": sums["pe_oi"], "ce_vol": sums["ce_volume"], "pe_vol": sums["pe_volume"]}
        return out


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setattr(hv, "market_session", lambda now=None: {"is_market_open": False})
    monkeypatch.setattr(hv, "_materiality", lambda store, symbol, day, cfg: {})
    return FakeStore()


def test_smart_oi_candles_golden(store):
    five = hv.smart_oi(store, "NIFTY", 5, None, "all")
    assert [(c["time"], c["open"], c["high"], c["low"], c["close"], c["volume"], c["smart_oi"]) for c in five["candles"]] == [
        ("09:15", 24950.0, 24950.0, 24942.0, 24942.0, 1140, 78),
        ("09:20", 24971.0, 24971.0, 24967.0, 24967.0, 1140, 78),
        ("09:30", 24963.0, 24963.0, 24963.0, 24963.0, 570, 39),
        ("09:45", 24992.0, 24992.0, 24992.0, 24992.0, 570, 39),
        ("10:00", 24988.0, 24988.0, 24988.0, 24988.0, 570, 39)]
    assert [p["time"] for p in five["oi_trend"]] == [p["time"] for p in five["pcr_trend"]] == ["09:15", "09:20", "09:30", "09:45", "10:00"]
    fifteen = hv.smart_oi(store, "NIFTY", 15, None, "all")
    assert [(c["time"], c["open"], c["high"], c["low"], c["close"], c["volume"], c["smart_oi"]) for c in fifteen["candles"]] == [
        ("09:15", 24950.0, 24971.0, 24942.0, 24967.0, 2280, 156), ("09:30", 24963.0, 24963.0, 24963.0, 24963.0, 570, 39),
        ("09:45", 24992.0, 24992.0, 24992.0, 24992.0, 570, 39), ("10:00", 24988.0, 24988.0, 24988.0, 24988.0, 570, 39)]
    assert [p["time"] for p in fifteen["oi_trend"]] == ["09:15", "09:30", "09:45", "10:00"]
    sixty = hv.smart_oi(store, "NIFTY", 60, None, "all")
    assert [(c["time"], c["open"], c["high"], c["low"], c["close"], c["volume"], c["smart_oi"]) for c in sixty["candles"]] == [
        ("09:00", 24950.0, 24992.0, 24942.0, 24992.0, 3420, 234), ("10:00", 24988.0, 24988.0, 24988.0, 24988.0, 570, 39)]


def test_price_vs_oi_points_golden(store):
    five = hv.price_vs_oi(store, "NIFTY", 24950.0, None, 5)
    assert [(p["time"], p["ce_price"], p["pe_price"], p["ce_oi"]) for p in five["series"]] == [
        ("09:15", 53.0, 59.0, 1148), ("09:20", 55.0, 57.0, 1296), ("09:30", 56.0, 56.0, 1370),
        ("09:45", 57.0, 55.0, 1444), ("10:00", 58.0, 54.0, 1518)]
    fifteen = hv.price_vs_oi(store, "NIFTY", 24950.0, None, 15)
    assert [(p["time"], p["ce_price"], p["pe_price"], p["ce_oi"]) for p in fifteen["series"]] == [
        ("09:15", 55.0, 57.0, 1296), ("09:30", 56.0, 56.0, 1370), ("09:45", 57.0, 55.0, 1444), ("10:00", 58.0, 54.0, 1518)]


def test_buildup_timeline_slots_golden(store):
    assert [s["time"] for s in hv.buildup_timeline(store, "NIFTY", 1, None, 5)["timeline"]] == ["09:20", "09:45", "10:02"]
    assert [s["time"] for s in hv.buildup_timeline(store, "NIFTY", 1, None, 15)["timeline"]] == ["09:45", "10:02"]
    assert [s["time"] for s in hv.buildup_timeline(store, "NIFTY", 1, None, 1)["timeline"]] == \
        ["09:16", "09:19", "09:20", "09:24", "09:31", "09:45", "10:02"]
