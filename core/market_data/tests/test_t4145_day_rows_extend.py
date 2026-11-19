"""T-4145 (19 Nov 2026 perf triage: Option chain history reads of all 9 indexes 2-5 s in session).

Root cause: a day's held option rows (SnapshotStore._day_reads, T-2191) are answered only under the snapshot version
they were read with, and in session that version changes every recorded minute. So the first history read of each
minute per symbol (history_api._load: build-up timeline and strikes, price vs positions, the positions trend; and the
signal model's own strike range) read EVERY option row of the day from SQLite again, ~30,000 rows per index by the
close. The timeline got an ``extend`` for this on 12 Nov (T-2995); the option rows had none, and the 5 Nov stale drop
removed the held rows as soon as the day's headers were read under the new version, so there was nothing to extend.

Now: a read under a newer version reads only the snapshots recorded after the held ones and adds them; held option rows
are exempt from the stale drop (every other read still is); they count in the one row bound (DAY_READ_MAX_ROWS, the
memory budget's snapshot_day_rows) and leave least recently used first; a day the bound cannot hold is read whole each
time, as before. Every chain is SIMULATED; no Kite; fixed clock; answers are compared with a fresh store.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from market_data import history_api, memory_budget, snapshots
from market_data.options import IST
from market_data.snapshots import SnapshotStore

DAY = "2026-11-18"
EARLIER = "2026-11-17"
FRONT, NEXT = "2026-11-24", "2026-12-01"
NOW = datetime(2026, 11, 18, 15, 29, 30, tzinfo=IST)
LEGS = 21 * 2                                   # one snapshot's option-leg rows (21 strikes, both sides)


def _chain(symbol: str, expiry: str, minute: int) -> dict:
    def side(k):
        return {"lastPrice": 100.0 + minute + k, "bidprice": 99.0, "askPrice": 101.0, "openInterest": 1000 + 7 * minute + k,
                "changeinOpenInterest": minute, "totalTradedVolume": 10.0 * minute, "impliedVolatility": 12.0}
    return {"symbol": symbol, "expiry": expiry, "source": "KITE_LIVE", "spot_price": 25000.0 + minute,
            "atm_strike": 25000.0, "timestamp": None,
            "strikes": [{"strikePrice": 25000.0 + 50 * k, "CE": side(k), "PE": side(-k)} for k in range(-10, 11)]}


def _record(store: SnapshotStore, minute: int, symbol: str = "NIFTY", day: str = DAY) -> None:
    at = datetime.fromisoformat(f"{day}T09:15:00+05:30") + timedelta(minutes=minute)
    for expiry in (FRONT, NEXT):                 # the recorder keeps the two nearest expiries every minute
        store.save_chain(at, _chain(symbol, expiry, minute))


@pytest.fixture()
def read_from_sqlite(monkeypatch):
    """Every option-row read the store ran against SQLite: (the ``id >`` bound or None for a whole read, snapshots read)."""
    seen: list[tuple[int | None, int]] = []
    real = SnapshotStore._select_rows

    def counted(conn, symbol, ids, days, expiry, strikes, after=None):
        out = real(conn, symbol, ids, days, expiry, strikes, after)
        seen.append((after, len(out)))
        return out
    monkeypatch.setattr(SnapshotStore, "_select_rows", staticmethod(counted))
    return seen


def _fresh(path, **kw) -> dict:
    return SnapshotStore(path).chain_rows("NIFTY", days=[DAY], **kw)


def test_a_second_read_in_a_new_minute_reads_only_the_new_snapshots(tmp_path, read_from_sqlite):
    path = tmp_path / "s.db"
    store = SnapshotStore(path, clock=lambda: NOW)
    for m in range(30):
        _record(store, m)
    first = store.chain_rows("NIFTY", days=[DAY], expiry=FRONT)
    assert read_from_sqlite == [(None, 30)] and len(first) == 30
    read_from_sqlite.clear()
    _record(store, 30)                                             # the next recorded minute
    again = store.chain_rows("NIFTY", days=[DAY], expiry=FRONT)
    assert len(read_from_sqlite) == 1
    bound, snapshots_read = read_from_sqlite[0]
    assert bound == 2 * 30 and snapshots_read == 1, "old: all 31 snapshots of the day were read again"   # 60: the newest held id
    assert store.day_read_counts["extends"] == 1 and store.day_read_counts["reads"] == 1
    assert again == _fresh(path, expiry=FRONT) and len(again) == 31   # the same answer as a whole read
    assert store._day_rows == 31 * LEGS
    read_from_sqlite.clear()
    assert store.chain_rows("NIFTY", days=[DAY], expiry=FRONT) == again and read_from_sqlite == []   # same minute: held


def test_the_held_rows_are_never_changed_in_place(tmp_path):
    store = SnapshotStore(tmp_path / "s.db", clock=lambda: NOW)
    for m in range(5):
        _record(store, m)
    store.chain_rows("NIFTY", days=[DAY], expiry=FRONT)
    key = ("rows", "NIFTY", DAY, FRONT, None)
    held = store._day_reads[key][1]                                 # the dict a reader of the older minute may still walk
    _record(store, 5)
    assert len(store.chain_rows("NIFTY", days=[DAY], expiry=FRONT)) == 6
    assert len(held) == 5 and store._day_reads[key][1] is not held and len(store._day_reads[key][1]) == 6


def test_a_history_view_in_a_new_minute_reads_only_the_new_snapshots(tmp_path, read_from_sqlite):
    """The path that defeated the first attempt: the view reads the day's headers first, under the new version, and that
    read dropped every held read of the older version, the option rows with them."""
    path = tmp_path / "s.db"
    store = SnapshotStore(path, clock=lambda: NOW)
    for m in range(30):
        _record(store, m)
    history_api.price_vs_oi(store, "NIFTY", None, DAY, 1)
    history_api.smart_oi(store, "NIFTY", 5, DAY, "ALL")
    assert read_from_sqlite == [(None, 30)]                         # both views share the one whole-day read
    read_from_sqlite.clear()
    _record(store, 30)
    body = history_api.price_vs_oi(store, "NIFTY", None, DAY, 1)
    trend = history_api.smart_oi(store, "NIFTY", 5, DAY, "ALL")
    assert [n for _, n in read_from_sqlite] == [1], f"old: the whole day again ({read_from_sqlite})"
    assert read_from_sqlite[0][0] is not None
    fresh = SnapshotStore(path)
    assert body["series"] == history_api.price_vs_oi(fresh, "NIFTY", None, DAY, 1)["series"] and len(body["series"]) == 31
    assert trend["candles"] == history_api.smart_oi(fresh, "NIFTY", 5, DAY, "ALL")["candles"]


def test_a_strike_range_read_over_two_days_extends_today_and_keeps_the_earlier_day(tmp_path, read_from_sqlite):
    """The signal model's read: warm-up day + today, one expiry, the strikes around the price."""
    path = tmp_path / "s.db"
    store = SnapshotStore(path, clock=lambda: NOW)
    for m in range(20):
        _record(store, m, day=EARLIER)
        _record(store, m)
    ask = {"days": [EARLIER, DAY], "expiry": FRONT, "strikes": (24900.0, 25100.0)}
    store.chain_rows("NIFTY", **ask)
    read_from_sqlite.clear()
    _record(store, 20)
    again = store.chain_rows("NIFTY", **ask)
    assert [n for _, n in read_from_sqlite] == [1]                  # the earlier day held, today's new minute alone
    assert again == SnapshotStore(path).chain_rows("NIFTY", **ask)
    assert {k for legs in again.values() for k in legs} == {24900.0, 24950.0, 25000.0, 25050.0, 25100.0}


def test_a_removed_or_replaced_snapshot_is_a_whole_read(tmp_path, read_from_sqlite):
    path = tmp_path / "s.db"
    store = SnapshotStore(path, clock=lambda: NOW)
    for m in range(10):
        _record(store, m)
    held = store.chain_rows("NIFTY", days=[DAY], expiry=FRONT)
    with store.connect() as conn:                                   # one held snapshot leaves, two new ones arrive
        conn.execute("DELETE FROM chain_snapshots WHERE id = ?", (min(held),))
    _record(store, 10)
    read_from_sqlite.clear()
    again = store.chain_rows("NIFTY", days=[DAY], expiry=FRONT)
    assert read_from_sqlite == [(None, 10)] and store.day_read_counts["extends"] == 0
    assert min(held) not in again and again == _fresh(path, expiry=FRONT)


def test_only_option_rows_are_exempt_from_the_stale_drop(tmp_path):
    store = SnapshotStore(tmp_path / "s.db", clock=lambda: NOW)
    for m in range(10):
        _record(store, m)
    store.chain_rows("NIFTY", days=[DAY], expiry=FRONT)
    store.timeline("NIFTY", DAY, FRONT)
    store.chain_headers("NIFTY", [DAY])
    assert {k[0] for k in store._day_reads} == {"rows", "timeline", "headers"}
    _record(store, 10)
    store.chain_headers("NIFTY", [DAY])                             # a read under the new version
    assert [k[0] for k in store._day_reads] == ["rows", "headers"]  # the older timeline left; the rows wait for their extend
    assert store._day_rows == sum(v[2] for v in store._day_reads.values())


# ── the one memory bound ─────────────────────────────────────────────────────────────────────────────────────────────
def test_held_rows_stay_inside_the_one_bound_and_leave_least_recently_used_first(tmp_path, monkeypatch, read_from_sqlite):
    path = tmp_path / "s.db"
    store = SnapshotStore(path, clock=lambda: NOW)
    symbols = ("NIFTY", "BANKNIFTY", "SENSEX")
    bound = 2 * 12 * LEGS                                           # two indexes' days of 12 minutes fit, the third does not
    monkeypatch.setattr(snapshots, "DAY_READ_MAX_ROWS", bound)
    for m in range(6):
        for s in symbols:
            _record(store, m, s)
    for m in range(6, 12):
        for s in symbols:                                           # each index read once a minute, in turn
            _record(store, m, s)
            got = store.chain_rows(s, days=[DAY], expiry=FRONT)
            assert got == SnapshotStore(path).chain_rows(s, days=[DAY], expiry=FRONT)
            assert store._day_rows <= bound, "the held rows went past the one bound"
            assert store._day_rows == sum(v[2] for v in store._day_reads.values())
    assert [k[1] for k in store._day_reads] == ["BANKNIFTY", "SENSEX"]   # the least recently read index left
    assert store.day_read_counts["evicted"] > 0
    read_from_sqlite.clear()
    _record(store, 12, "SENSEX")
    store.chain_rows("SENSEX", days=[DAY], expiry=FRONT)            # held: its new minute alone
    _record(store, 12, "NIFTY")
    store.chain_rows("NIFTY", days=[DAY], expiry=FRONT)             # pushed out: read whole, as before
    assert [(after is None, n) for after, n in read_from_sqlite] == [(False, 1), (True, 13)]


def test_a_day_the_bound_cannot_hold_is_read_whole_every_minute_and_never_held(tmp_path, monkeypatch, read_from_sqlite):
    path = tmp_path / "s.db"
    store = SnapshotStore(path, clock=lambda: NOW)
    for m in range(8):
        _record(store, m)
    monkeypatch.setattr(snapshots, "DAY_READ_MAX_ROWS", 8 * LEGS)   # holds 8 minutes of this index, not 9
    store.chain_rows("NIFTY", days=[DAY], expiry=FRONT)
    assert store._day_rows == 8 * LEGS
    _record(store, 8)                                               # the 9th minute: brought up to date, too big to hold
    assert len(store.chain_rows("NIFTY", days=[DAY], expiry=FRONT)) == 9
    assert store._day_rows == 0 and not store._day_reads
    for m in (9, 10):
        _record(store, m)
        fresh = _fresh(path, expiry=FRONT)
        read_from_sqlite.clear()
        got = store.chain_rows("NIFTY", days=[DAY], expiry=FRONT)
        assert got == fresh and len(got) == m + 1
        assert read_from_sqlite == [(None, m + 1)]                  # the whole day, as before T-4145
        assert store._day_rows == 0 and not store._day_reads        # nothing of it held past the bound


def test_the_held_rows_are_the_budgets_snapshot_day_rows(tmp_path):
    """T-4076: what T-4145 keeps is counted where /health and the fit test of the container limit read it."""
    store = SnapshotStore(tmp_path / "s.db", clock=lambda: NOW)
    for m in range(4):
        _record(store, m)
    store.chain_rows("NIFTY", days=[DAY], expiry=FRONT)
    _record(store, 4)
    store.chain_rows("NIFTY", days=[DAY], expiry=FRONT)
    assert store.memory_entries() == {"snapshot_day_rows": 5 * LEGS}
    assert memory_budget._caps()["snapshot_day_rows"] == snapshots.DAY_READ_MAX_ROWS
