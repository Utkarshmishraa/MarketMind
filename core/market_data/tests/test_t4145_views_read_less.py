"""T-4145 follow-up (19 Nov 2026): the history views read less than the whole day's option rows.

Measured on 19 Nov: one index's whole day is ~30,750 option rows at the close, and the 62 MB bound holds nine indexes only
until ~11:30. The views need far less: price vs positions one strike's legs (2 rows a snapshot) and the last snapshot's
rows; the build-up strikes two snapshots (the one asked and the first); the positions trend the legs' totals per snapshot
(SQL sums, held per day and brought up to the new minute from the new snapshots alone). Their answers are those of the
whole-day reads they replace (checked against that read here). The build-up timeline still needs every row of the day:
each snapshot's own strike step and ATM decide its band. Synthetic SIMULATED chains, fixed clock, no Kite.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from market_data import history_api, signals as sg
from market_data.options import IST
from market_data.snapshots import SnapshotStore

DAY = "2026-11-18"
FRONT, NEXT = "2026-11-24", "2026-12-01"
NOW = datetime(2026, 11, 18, 15, 29, 30, tzinfo=IST)
LEGS = 21 * 2
MINUTES = 40
HEADERS = 2 * MINUTES                           # the day's snapshot headers (two expiries a minute), held as rows


def _chain(symbol: str, expiry: str, minute: int) -> dict:
    def side(k, vol):
        return {"lastPrice": 100.0 + minute + k, "bidprice": 99.0, "askPrice": 101.0, "openInterest": 1000 + 7 * minute + 3 * k,
                "changeinOpenInterest": minute, "totalTradedVolume": vol, "impliedVolatility": 12.0}
    return {"symbol": symbol, "expiry": expiry, "source": "KITE_LIVE", "spot_price": 25000.0 + 3 * minute,
            "atm_strike": 25000.0 + 50 * (minute // 20), "timestamp": None,
            "strikes": [{"strikePrice": 25000.0 + 50 * k, "CE": side(k, 10.0 * minute + k), "PE": side(-k, 20.0 * minute)}
                        for k in range(-10, 11)]}


def _record(store: SnapshotStore, minute: int, symbol: str = "NIFTY") -> None:
    at = datetime.fromisoformat(f"{DAY}T09:15:00+05:30") + timedelta(minutes=minute)
    for expiry in (FRONT, NEXT):
        store.save_chain(at, _chain(symbol, expiry, minute))


@pytest.fixture()
def store(tmp_path) -> SnapshotStore:
    s = SnapshotStore(tmp_path / "s.db", clock=lambda: NOW)
    for m in range(MINUTES):
        _record(s, m)
    return s


@pytest.fixture()
def legs_read(monkeypatch):
    """Every option-row read the store ran: how many snapshots and legs it returned."""
    seen: list[tuple[int, int]] = []
    real = SnapshotStore._select_rows

    def counted(conn, symbol, ids, days, expiry, strikes, after=None, **kwargs):
        out = real(conn, symbol, ids, days, expiry, strikes, after, **kwargs)
        seen.append((len(out), sum(len(sides) for legs in out.values() for sides in legs.values())))
        return out
    monkeypatch.setattr(SnapshotStore, "_select_rows", staticmethod(counted))
    return seen


def test_price_vs_positions_reads_one_strikes_legs_not_the_whole_day(store, legs_read):
    body = history_api.price_vs_oi(store, "NIFTY", None, DAY, 1)
    day, heads, rows, expiry, _ = history_api._load(SnapshotStore(store.path), "NIFTY", DAY)      # the old whole-day read
    k = body["strike"]
    old_series = [(h["at"], rows[h["id"]][k]) for h in heads if rows.get(h["id"], {}).get(k)]
    assert len(body["series"]) == len(old_series) == MINUTES
    assert [p["ce_price"] for p in body["series"]] == [r["CE"]["ltp"] for _, r in old_series]
    assert [p["pe_oi_chg"] for p in body["series"]] == [r["PE"]["oi"] - old_series[0][1]["PE"]["oi"] for _, r in old_series]
    assert body["available_strikes"] and body["status"] == "OK"
    legs = sum(n for _, n in legs_read[:2])                           # the last snapshot's rows and the one strike's legs
    assert legs <= LEGS + 2 * MINUTES, f"old: {LEGS * MINUTES} legs ({legs_read})"
    assert store._day_rows <= HEADERS + 2 * MINUTES                   # held: the day's headers and the strike's legs only


def test_buildup_strikes_read_the_two_snapshots_they_compare(store, legs_read):
    body = history_api.buildup_strikes(store, "NIFTY", 5, "09:45", DAY)
    assert legs_read == [(2, 2 * LEGS)], f"old: the whole day ({legs_read})"
    fresh = SnapshotStore(store.path)
    day, heads, rows, expiry, _ = history_api._load(fresh, "NIFTY", DAY)
    mat = history_api._materiality(fresh, "NIFTY", DAY, None)
    h = [x for x in heads if x["at"][11:16] <= "09:45"][-1]
    entries, skipped = history_api._entries(rows[h["id"]], rows[heads[0]["id"]], history_api._atm(h, rows[h["id"]]),
                                            history_api._step(rows[h["id"]]), 5, mat)
    assert body["strikes"] == entries and body["skipped_contracts"] == skipped and entries
    assert store._day_rows == HEADERS                                 # held: the headers only, no option rows


@pytest.mark.parametrize("range_mode", ["ALL", "3"])
def test_the_positions_trend_sums_in_sql_and_equals_the_totals_of_every_row(store, legs_read, range_mode):
    body = history_api.smart_oi(store, "NIFTY", 5, DAY, range_mode)
    assert legs_read == [(1, LEGS)], f"old: the whole day ({legs_read})"     # only the last snapshot's rows
    fresh = SnapshotStore(store.path)
    day, heads, rows, expiry, _ = history_api._load(fresh, "NIFTY", DAY)
    last = rows[heads[-1]["id"]]
    n = int(range_mode) if range_mode.isdigit() else None
    step, atm = history_api._step(last), history_api._atm(heads[-1], last)
    keep = (lambda k: True) if n is None else (lambda k: abs(k - atm) <= n * step + 1e-9)
    old = [(h, history_api._totals(rows.get(h["id"], {}), keep)) for h in heads]
    sums = store.chain_totals("NIFTY", DAY, expiry, None if n is None else (atm - n * step - 1e-6, atm + n * step + 1e-6))
    assert {h["id"]: t for h, t in old if t} == sums
    assert body["status"] == "OK" and body["candles"] and body["strike_bounds"]
    assert store._day_rows <= HEADERS + MINUTES                         # held: the headers and one small total per snapshot


def test_the_totals_of_a_new_minute_come_from_the_new_snapshots_alone(store):
    history_api.smart_oi(store, "NIFTY", 5, DAY, "ALL")
    assert store.day_read_counts["reads"] == 2 and store.day_read_counts["extends"] == 0       # the headers and the totals
    _record(store, MINUTES)
    body = history_api.smart_oi(store, "NIFTY", 5, DAY, "ALL")
    assert store.day_read_counts["extends"] == 1, "old: a whole read again"
    assert body["candles"] == history_api.smart_oi(SnapshotStore(store.path), "NIFTY", 5, DAY, "ALL")["candles"]
    assert sg._sum([1, None]) == 1                                      # the sum rule the SQL totals copy: empty legs add nothing
