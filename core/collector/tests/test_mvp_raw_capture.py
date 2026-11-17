"""MVP-002 / 004..011 (owner 11 Nov 2026): raw capture of every Kite packet, canonical identity, coverage within Kite's
limits, capture health, retention forever, backup and restore, candles / VWAP / opening range from the stored raw data,
and quote checks with explicit reasons. Fixed data and fixed clocks; no network, no Kite.

Old behaviour these tests fail on: the collector stored only the engine universe's validated ticks with nine fields
(no OI, depth, OHLC, average price, buy/sell quantity, feed mode); a rejected packet, a pinned quote-only token and a
watch-only lease were never stored; nothing captured F&O contracts beyond the 400 leased ones; no record said what was
intended but not subscribed; /health could not tell a capture failure from a quiet market for those contracts.
"""
from __future__ import annotations

import asyncio
import csv
import json
import random
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from collector import instruments as ins
from collector.capture_pool import RawCapture
from collector.raw_capture import (CaptureHealth, RawSpool, SCHEMA, columns, compact_day, decode, normalise,
                                   raw_day_files, spool_days, spool_lines, to_packet)
from collector.raw_candles import candles_from_raw, missing_minutes, quote_check, research_sample, session_levels

try:
    from .test_collector import make, run_with, until
    from .fake_ticker import FakeTicker, ist, kite_tick
except ImportError:                                                     # pragma: no cover
    from test_collector import make, run_with, until
    from fake_ticker import FakeTicker, ist, kite_tick

UTC = timezone.utc
DAY = date(2026, 11, 10)
NEXT = date(2026, 11, 11)
HEADER = ["instrument_token", "exchange_token", "tradingsymbol", "name", "last_price", "expiry", "strike", "tick_size",
          "lot_size", "instrument_type", "segment", "exchange"]


def full_packet(token=5001, ltp=101.5, ts=None, volume=1200, oi=4500, levels=5):
    ts = ts or ist(2026, 11, 10, 9, 20, 1)
    return {"tradable": True, "mode": "full", "instrument_token": token, "last_price": ltp,
            "last_traded_quantity": 75, "average_traded_price": 100.25, "volume_traded": volume,
            "total_buy_quantity": 9000, "total_sell_quantity": 8100, "ohlc": {"open": 99.0, "high": 102.0,
                                                                             "low": 98.5, "close": 97.0},
            "change": 4.6, "last_trade_time": ts - timedelta(seconds=1), "oi": oi, "oi_day_high": 4600,
            "oi_day_low": 4000, "exchange_timestamp": ts,
            "depth": {"buy": [{"quantity": 75 * (n + 1), "price": ltp - 0.05 * (n + 1), "orders": n + 1}
                              for n in range(levels)],
                      "sell": [{"quantity": 75 * (n + 2), "price": ltp + 0.05 * (n + 1), "orders": n + 2}
                               for n in range(levels)]}}


def index_packet(token=256265, ts=None):
    ts = ts or ist(2026, 11, 10, 9, 20, 1)
    return {"tradable": False, "mode": "full", "instrument_token": token, "last_price": 24012.35,
            "ohlc": {"high": 24050.0, "low": 23980.1, "open": 24000.0, "close": 23990.0}, "change": 0.09,
            "exchange_timestamp": ts}


def roundtrip(packet):
    """What the spool keeps: the packet as JSON, its datetimes as UTC epoch microseconds."""
    from collector.raw_capture import _jsonable
    return json.loads(json.dumps(_jsonable(packet)))


def write_master(folder: Path, day: date, rows):
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / f"instruments-NFO-{day.isoformat()}.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(HEADER)
        for r in rows:
            w.writerow(r)


def opt(token, sym, name, expiry, strike, cp):
    return [token, 1, sym, name, 0, expiry, strike, 0.05, 75, cp, "NFO-OPT", "NFO"]


def fut(token, sym, name, expiry):
    return [token, 1, sym, name, 0, expiry, 0, 0.1, 75, "FUT", "NFO-FUT", "NFO"]


# --- MVP-005: the normalised row is lossless --------------------------------------------------------------------------
@pytest.mark.parametrize("packet", [
    full_packet(), index_packet(), {"tradable": True, "mode": "ltp", "instrument_token": 7, "last_price": 12.0},
    {"tradable": True, "mode": "quote", "instrument_token": 8, "last_price": 0, "volume_traded": None},
    {**full_packet(levels=5), "some_new_kite_field": [1, 2]},                       # a key this code does not know
    {**full_packet(), "depth": {"buy": [{"price": 1.0, "quantity": 1, "orders": 1}] * 6, "sell": []}},   # 6 levels
    {**full_packet(), "last_price": "101.5"},                                        # a value that fits no column
    {**full_packet(), "ohlc": {}}, {**full_packet(), "depth": {}},
    "not a packet", {"instrument_token": None, "last_price": 1.0},
])
def test_every_packet_shape_is_kept_whole_in_its_row(packet):
    raw = roundtrip(packet)
    row = normalise(1, 1_000, 0, raw)
    assert set(row) == {n for n, _t in columns()}
    assert to_packet(row) == raw


def test_a_full_packet_has_every_kite_field_in_its_own_column():
    row = normalise(5, 1_000, 2, roundtrip(full_packet()))
    assert (row["ltp"], row["ltq"], row["atp"], row["volume"], row["oi"], row["oi_day_high"]) == \
           (101.5, 75, 100.25, 1200, 4500, 4600)
    assert (row["buy_qty"], row["sell_qty"], row["open"], row["close"], row["mode"]) == (9000, 8100, 99.0, 97.0, "full")
    assert row["bid_px_1"] == pytest.approx(101.45) and row["ask_qty_5"] == 75 * 6 and row["bid_orders_5"] == 5
    assert row["exchange_ts"] == int(ist(2026, 11, 10, 9, 20, 1).timestamp() * 1_000_000)
    assert "depth.buy" in row["fields"] and "ohlc.close" in row["fields"] and row["extra"] is None
    assert row["reject_reason"] is None and row["conn"] == 2


# --- MVP-004: every packet of the engine's connection is stored raw, before validation -----------------------------------
def test_the_collector_stores_every_received_packet_raw_including_rejected_and_quote_only(tmp_path):
    raw = RawCapture(tmp_path / "data", clock=lambda: ist(2026, 11, 10, 9, 20, 5).timestamp())
    c, fake, _spool = make(tmp_path, raw=raw)
    got = []
    t = ist(2026, 11, 10, 9, 20)
    packets = [kite_tick(11, t, 100.0, 10), kite_tick(11, t, 0.0, 11),          # a bad_ltp packet the engine rejects
               kite_tick(555, t, 5.0, 1), index_packet(99, t)]                 # an unknown token, an index

    async def drive():
        assert await until(lambda: fake.running)
        fake.push(packets)
        assert await until(lambda: raw.spool.appended == 4)

    asyncio.run(run_with(c, got.append, drive))
    lines = [decode(x) for f in sorted((tmp_path / "data" / "raw_spool").rglob("*.ndjson.gz"))
             for x, _cut in spool_lines(f) if x]
    assert [p["instrument_token"] for _s, _r, _c, p in lines] == [11, 11, 555, 99]
    assert [conn for _s, _r, conn, _p in lines] == [0, 0, 0, 0]
    seqs = [s for s, *_ in lines]
    assert seqs == sorted(seqs) and len(set(seqs)) == 4
    assert len(got) == 2                                    # the engine path is unchanged: AAA and the index
    assert c.stats()["raw_capture"]["updates"]["today"] == 4


def test_a_raw_write_failure_never_stops_the_engine_capture(tmp_path):
    raw = RawCapture(tmp_path / "data")

    def boom(*_a, **_k):
        raise OSError("disk gone")
    raw.spool._open = boom
    c, fake, spool = make(tmp_path, raw=raw)
    got = []

    async def drive():
        assert await until(lambda: fake.running)
        fake.push([kite_tick(11, ist(2026, 11, 10, 9, 20), 100.0, 10)])
        assert await until(lambda: len(got) == 1)

    asyncio.run(run_with(c, got.append, drive))
    assert raw.spool.write_failures == 1 and spool.appended == 1


# --- MVP-002 / 006: canonical identity, point in time --------------------------------------------------------------------
def test_identity_is_exchange_tradingsymbol_and_a_reused_token_resolves_per_day(tmp_path):
    cache = tmp_path / "insight"
    write_master(cache, DAY, [opt(5001, "NIFTY26NOV24000CE", "NIFTY", "2026-11-10", 24000, "CE")])
    write_master(cache, NEXT, [opt(5001, "NIFTY26DEC25000PE", "NIFTY", "2026-12-29", 25000, "PE")])
    a = ins.IdentityBook.for_day(cache, DAY, ("NFO",)).get(5001)
    b = ins.IdentityBook.for_day(cache, NEXT, ("NFO",)).get(5001)
    assert (a.instrument_id, a.expiry, a.strike, a.option_type) == ("NFO:NIFTY26NOV24000CE", "2026-11-10", 24000.0, "CE")
    assert (b.instrument_id, b.expiry, b.option_type) == ("NFO:NIFTY26DEC25000PE", "2026-12-29", "PE")
    later = ins.IdentityBook.for_day(cache, date(2026, 11, 12), ("NFO", "BFO"))
    assert later.source == {"NFO": "earlier_day:2026-11-11"} and later.missing == ["BFO"]
    # the day's own list is never rewritten by a later one: both files are still there, unchanged
    assert sorted(p.name for p in cache.iterdir()) == ["instruments-NFO-2026-11-10.csv", "instruments-NFO-2026-11-11.csv"]


# --- MVP-004: the plan stays inside Kite's limits and names the gap ------------------------------------------------------
def _universe(day=DAY):
    rows = [fut(9000 + n, f"S{n}26NOVFUT", f"S{n}", "2026-11-24") for n in range(3)]
    tok = 1000
    for name, spot in (("NIFTY", 24000), ("BANKNIFTY", 52000)):
        for expiry in ("2026-11-17", "2026-11-24"):
            for k in range(-5, 6):
                for cp in ("CE", "PE"):
                    tok += 1
                    rows.append(opt(tok, f"{name}{expiry}{spot + 100 * k}{cp}", name, expiry, spot + 100 * k, cp))
    rows.append(opt(1, "OLD", "NIFTY", "2026-11-03", 24000, "CE"))             # expired: not intended
    return [ins.from_master_row(dict(zip(HEADER, map(str, r)))) for r in rows]


RULES = ins.PlanRules(index_expiries=2, index_strikes=2, stock_underlyings=3, stock_expiries=1, stock_strikes=1)


def _near_money_universe():
    """NIFTY (close 24010) and BANKNIFTY (close 51990): 3 expiries x 21 strikes; stocks A..E: 2 expiries x 9 strikes
    around 1000; one future each. Traded values rank C > A > E > B; D has none."""
    rows, tok = [], 1000
    for name, spot, step in (("NIFTY", 24000, 50), ("BANKNIFTY", 52000, 100)):
        rows.append(fut(9100 + len(rows), f"{name}26NOVFUT", name, "2026-11-24"))
        for expiry in ("2026-11-17", "2026-11-24", "2026-12-29"):
            for k in range(-10, 11):
                for cp in ("CE", "PE"):
                    tok += 1
                    rows.append(opt(tok, f"{name}{expiry}{spot + step * k}{cp}", name, expiry, spot + step * k, cp))
    for name in "ABCDE":
        rows.append(fut(9200 + ord(name), f"{name}26NOVFUT", name, "2026-11-24"))
        for expiry in ("2026-11-24", "2026-12-29"):
            for k in range(-4, 5):
                for cp in ("CE", "PE"):
                    tok += 1
                    rows.append(opt(tok, f"{name}{expiry}{1000 + 20 * k}{cp}", name, expiry, 1000 + 20 * k, cp))
    return ins.intended_universe([ins.from_master_row(dict(zip(HEADER, map(str, r)))) for r in rows], DAY)


SPOT = {"NIFTY": 24010, "BANKNIFTY": 51990, "A": 1001, "B": 1041, "C": 979, "D": 1000, "E": 1000}
VALUE = {"C": 9e9, "A": 5e9, "E": 2e9, "B": 1e9}


def test_the_plan_takes_index_options_near_the_money_then_the_most_traded_stocks_then_futures():
    """Owner 12 Nov 2026: near the money first. Old behaviour: every future first, then options by expiry."""
    uni = _near_money_universe()
    ranked = ins.tiers(uni, held={9100}, rules=RULES, spot=SPOT, traded_value=VALUE)
    idx, stk, futs, rest = (ranked[t] for t in ("index_near_atm", "stock_near_atm", "futures", "other_options"))
    assert ranked["positions"] == ranked["evaluating"] == ranked["wings"] == []   # T-3531: none given, no wing strikes
    # tier 1: 2 roots x 2 nearest expiries x 5 strikes (ATM +-2 listed) x CE/PE; the 3rd expiry is not in it
    assert len(idx) == 2 * 2 * 5 * 2 and {i.expiry for i in idx} == {"2026-11-17", "2026-11-24"}
    assert {i.strike for i in idx if i.underlying == "NIFTY"} == {23900.0, 23950.0, 24000.0, 24050.0, 24100.0}
    assert {i.strike for i in idx if i.underlying == "BANKNIFTY"} == {51800.0, 51900.0, 52000.0, 52100.0, 52200.0}
    # ring by ring: the at-the-money strike of every root and both expiries before any strike one away
    assert [(i.underlying, i.expiry, i.strike) for i in idx[:8:2]] == [
        ("NIFTY", "2026-11-17", 24000.0), ("BANKNIFTY", "2026-11-17", 52000.0),
        ("NIFTY", "2026-11-24", 24000.0), ("BANKNIFTY", "2026-11-24", 52000.0)]
    assert {i.option_type for i in idx[:2]} == {"CE", "PE"}
    # tier 2: the 3 most traded stocks (C, A, E; never B or D), nearest expiry, ATM +-1, ATM of each first in rank order
    assert len(stk) == 3 * 1 * 3 * 2 and {i.expiry for i in stk} == {"2026-11-24"}
    assert [i.underlying for i in stk[:6:2]] == ["C", "A", "E"]
    assert [i.strike for i in stk[:6:2]] == [980.0, 1000.0, 1000.0]
    assert {i.strike for i in stk if i.underlying == "B"} == set()
    # tier 3: futures (the engine's own future excluded); the rest of the options only after them
    assert {i.kind for i in futs} == {"FUT"} and len(futs) == 6 and 9100 not in {i.token for i in futs}
    assert {i.kind for i in rest} == {"OPT"}
    assert len(idx) + len(stk) + len(futs) + len(rest) == len(uni) - 1
    lists = ins.plan(uni, {9100}, 2, 1000, RULES, SPOT, VALUE)
    flat = [i for x in lists for i in x]
    assert flat[:40] == idx and flat[40:58] == stk and flat[58:64] == futs


def test_the_plan_stays_inside_the_configured_connections_and_kite_3000():
    uni = _near_money_universe()
    lists = ins.plan(uni, set(), 1, 50, RULES, SPOT, VALUE)          # staged: one extra connection
    assert [len(x) for x in lists] == [50]
    assert [i.kind for i in lists[0][:40]] == ["OPT"] * 40 and lists[0][40].underlying == "C"
    lists = ins.plan(uni, set(), 2, 30, RULES, SPOT, VALUE)
    assert [len(x) for x in lists] == [30, 30]
    lists = ins.plan(uni, set(), 5, 99999, RULES, SPOT, VALUE)       # never more than 2 extra, 3000 each
    assert len(lists) == 1 and len(lists[0]) == len(uni) <= 3000
    assert ins.plan(uni, set(), 0, 1000, RULES, SPOT, VALUE) == []


def test_the_coverage_record_counts_each_tier_and_names_what_is_not_planned():
    uni = _near_money_universe()
    ranked = ins.tiers(uni, set(), RULES, SPOT, VALUE)
    lists = ins.cut(ranked, 1, 50)
    planned = {i.token for x in lists for i in x}
    held = {i.token for i in lists[0][:3]}
    cov = ins.coverage(uni, held, set(), DAY, len(planned), tier_map=ins.tier_tokens(ranked), planned_tokens=planned)
    t = cov["tiers"]
    assert (t["index_near_atm"]["candidates"], t["index_near_atm"]["planned"], t["index_near_atm"]["not_planned"]) \
        == (40, 40, 0)
    assert t["index_near_atm"]["subscribed"] == 3
    assert (t["stock_near_atm"]["planned"], t["stock_near_atm"]["not_planned"]) == (10, 8)
    # ring order: C, A, E at the money (6), then C one strike away (4); A and E one strike away are left out, named
    assert t["stock_near_atm"]["not_planned_underlyings"] == ["A", "E"]
    assert t["futures"] == {"candidates": 7, "planned": 0, "subscribed": 0, "not_planned": 7,
                            "not_planned_underlyings": ["A", "B", "BANKNIFTY", "C", "D", "E", "NIFTY"],
                            "not_planned_underlying_count": 7}
    assert cov["not_subscribed"] == len(uni) - 3


def test_coverage_counts_only_what_a_connected_port_holds_and_names_the_gap():
    uni = ins.intended_universe(_universe(), DAY)
    cov = ins.coverage(uni, subscribed={uni[0].token, uni[5].token, 424242}, received={uni[0].token}, day=DAY, planned=40)
    assert (cov["intended"], cov["planned"], cov["subscribed"], cov["received"]) == (91, 40, 2, 1)
    assert cov["not_subscribed"] == 89 and cov["gaps"][0]["not_subscribed"] == 22
    assert cov["exchanges"] == ["NFO"] and cov["unjudged"] == {}         # T-3515: BFO is intended when configured


# --- the extra connections -------------------------------------------------------------------------------------------
class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def _pool(tmp_path, clock, ports, **kw):
    made = []

    def factory():
        port = FakeTicker()
        made.append(port)
        ports.append(port)
        return port
    raw = RawCapture(tmp_path, extra_connections=kw.pop("extra", 2), per_connection=kw.pop("per", 10), clock=clock,
                     port_factory=factory, rand=lambda: 0.0, reconnect=(5.0, 60.0, 0.0), **kw)
    uni = ins.intended_universe(_universe(), DAY)
    raw.set_plan(DAY, uni, ins.plan(uni, set(), raw.extra_connections, raw.per_connection, RULES))
    return raw, made


def test_the_pool_runs_only_while_the_engine_connection_is_active(tmp_path):
    clock, ports = Clock(ist(2026, 11, 10, 9, 20).timestamp()), []
    raw, made = _pool(tmp_path, clock, ports)
    raw.step(clock(), "session_invalid", set())
    assert made == []                                       # an invalid Kite session: no extra handshakes
    raw.step(clock(), "connecting", set())
    assert made == []                                       # not before the engine's own connection proved the session
    raw.step(clock(), "connected", {11})
    assert len(made) == 2 and [len(p.tokens) for p in made] == [10, 10]
    raw.step(clock(), "connected", {11})
    assert [c.state for c in raw.conns] == ["connected", "connected"]
    assert len(raw.subscribed()) == 1        # FakeTicker has no ``subscribed``: nothing is claimed beyond the engine's
    raw.step(clock(), "disconnected", set())                # the engine reconnecting: the extra connections stay
    assert all(p.stopped == 0 for p in made)
    raw.step(clock(), "idle", set())
    assert all(p.stopped == 1 for p in made) and [c.state for c in raw.conns] == ["idle", "idle"]
    raw.step(clock(), "connecting", set())                  # the next morning: wait for the engine's connection again
    assert len(made) == 2


def test_a_broken_raw_health_block_never_fails_the_collector_stats(tmp_path):
    raw = RawCapture(tmp_path / "data")
    raw.stats = lambda now=None: 1 / 0
    c, _fake, _spool = make(tmp_path, raw=raw)
    assert c.stats()["raw_capture"]["word"] == "Unknown"


def test_a_dropped_extra_connection_reconnects_with_backoff_and_a_stale_callback_is_ignored(tmp_path):
    clock, ports = Clock(ist(2026, 11, 10, 9, 20).timestamp()), []
    raw, made = _pool(tmp_path, clock, ports, extra=1)
    raw.step(clock(), "connected", set())
    raw.step(clock(), "connected", set())
    first = made[0]
    first.drop()
    raw.step(clock(), "connected", set())
    assert raw.conns[0].state == "disconnected" and first.stopped == 1 and len(made) == 1
    first.drop("late close of the old socket")              # the stopped port's late callback
    clock.t += 5.1
    raw.step(clock(), "connected", set())
    assert len(made) == 2
    raw.step(clock(), "connected", set())
    assert raw.conns[0].state == "connected" and raw.conns[0].reconnects == 1


def test_extra_connection_packets_reach_only_the_raw_spool_and_an_overflow_is_a_data_failure(tmp_path):
    clock, ports = Clock(ist(2026, 11, 10, 9, 20).timestamp()), []
    raw, made = _pool(tmp_path, clock, ports, extra=1, max_pending=3)
    raw.step(clock(), "connected", set())
    made[0].push([full_packet(9001), full_packet(9002)])
    made[0].push([full_packet(9001), full_packet(9002)])      # over max_pending: dropped and counted
    raw.step(clock(), "connected", set())
    assert raw.spool.appended == 2 and raw.dropped == 2
    view = raw.stats(clock())
    assert view["level"] == "act" and "dropped" in view["text"]
    assert view["updates"]["by_connection"] == {1: 2}


# --- MVP-008: health tells a data failure from a quiet market ----------------------------------------------------------
def test_health_quiet_contracts_are_information_but_no_connection_or_disk_floor_is_a_data_failure(tmp_path, monkeypatch):
    facts = tmp_path / "host-disk.json"   # the watchdog's fresh D: reading (without it the block says "check")
    facts.write_text(json.dumps({"at_epoch": ist(2026, 11, 10, 18, 0).timestamp(), "free_gb": 500.0}), encoding="utf-8")
    monkeypatch.setenv("MARKETMIND_HOST_DISK_FILE", str(facts))
    t0 = ist(2026, 11, 10, 9, 15).timestamp()
    clock = Clock(t0)
    in_session = lambda e: ist(2026, 11, 10, 9, 15).timestamp() <= e < ist(2026, 11, 10, 15, 30).timestamp()  # noqa
    raw = RawCapture(tmp_path, clock=clock, in_session=in_session, silent_after_s=600)
    for m in (0, 1, 3):                                      # minute 09:17 has no packet at all
        raw.record([(t0 + 60 * m + 1, [full_packet(11, ts=ist(2026, 11, 10, 9, 15 + m, 1))])])
    clock.t = t0 + 3 * 60 + 10                              # 09:18:10: the newest update is 9 s old
    raw.step(clock.t, "connected", {11, 22})
    view = raw.stats(clock.t)
    assert view["level"] == "check" and view["word"] == "Capturing"
    assert view["missing_minutes"] == {"count": 1, "sample": ["09:17"]}
    assert view["instruments"]["received"] == 1 and view["instruments"]["subscribed"] == 2
    raw.step(clock.t, "disconnected", set())
    assert raw.stats(clock.t)["level"] == "act"
    raw.step(clock.t, "connected", {11})
    raw.spool.min_free_mb, raw.spool._disk_checked = 10.0, -1e18
    raw.spool._free_mb = lambda _p: 5.0
    raw.record([(clock.t, [full_packet(11)])])
    view = raw.stats(clock.t)
    assert raw.spool.refused_disk == 1 and view["level"] == "act" and "free-space floor" in view["text"]
    off = raw.stats(ist(2026, 11, 10, 18, 0).timestamp())
    assert off["word"] == "Market closed" and off["level"] == "check"   # the morning's refusals stay visible
    assert any("free-space floor" in c for c in off["checks"])
    clean = RawCapture(tmp_path / "other", clock=clock, in_session=in_session)
    assert clean.stats(ist(2026, 11, 10, 18, 0).timestamp())["level"] == "ok"


def test_health_counts_duplicates_and_out_of_order_exchange_times():
    h = CaptureHealth()
    e = ist(2026, 11, 10, 9, 20).timestamp()
    p1 = full_packet(11, ts=ist(2026, 11, 10, 9, 20, 5))
    h.note(e, 0, [p1, dict(p1), full_packet(11, ts=ist(2026, 11, 10, 9, 20, 2), ltp=99.0)])
    assert (h.packets, h.duplicates, h.out_of_order) == (3, 1, 1)


# --- MVP-007: compaction, retention forever, backup and restore -------------------------------------------------------
def _spool_day(root: Path, day_ts: datetime, packets):
    spool = RawSpool(root, clock=lambda: day_ts.timestamp())
    for n, p in enumerate(packets):
        spool.append(day_ts.timestamp() + n, n % 2, [p])
    spool.close()
    return spool


def test_a_spool_day_becomes_an_identity_resolved_parquet_day_and_the_spool_goes_only_after_it_verifies(tmp_path):
    import pyarrow.parquet as pq
    cache = tmp_path / "insight"
    write_master(cache, DAY, [opt(5001, "NIFTY26NOV24000CE", "NIFTY", "2026-11-10", 24000, "CE")])
    root = tmp_path / "data"
    packets = [full_packet(5001, ltp=100 + n) for n in range(5)] + [index_packet(), {"bad": True}]
    crashed = RawSpool(root, clock=lambda: ist(2026, 11, 10, 9, 20).timestamp())
    for n, p in enumerate(packets):
        crashed.append(ist(2026, 11, 10, 9, 20).timestamp() + n, n % 2, [p])
    # the process dies here: the gzip file has every batch up to its last sync point but no trailer
    manifest = compact_day(root, DAY, ins.IdentityBook.for_day(cache, DAY, ("NFO",)))
    files = raw_day_files(root, DAY)
    assert len(files) == 1 and manifest["rows"] == 7 and manifest["files"][0]["corrupt"] == 1
    assert not list((root / "raw_spool" / DAY.isoformat()).glob("raw-*.ndjson.gz"))
    rows = pq.read_table(files[0]).to_pylist()
    assert rows[0]["instrument_id"] == "NFO:NIFTY26NOV24000CE" and rows[0]["strike"] == 24000.0
    assert rows[5]["instrument_id"] is None                   # the index token is not in the NFO list: never guessed
    assert [r["conn"] for r in rows[:2]] == [0, 1]
    for r, p in zip(rows, packets):
        r = {**r, **{k: int((v - datetime(1970, 1, 1, tzinfo=UTC)) / timedelta(microseconds=1))
                     for k, v in r.items() if isinstance(v, datetime)}}
        assert to_packet(r) == roundtrip(p)
    assert json.loads((root / "raw" / f"date={DAY}" / "_manifest.json").read_text())["retention"].startswith("T-3302")
    # a restarted writer continues the day's sequence after the compacted files
    spool = RawSpool(root, clock=lambda: ist(2026, 11, 10, 10, 0).timestamp())
    spool.append(ist(2026, 11, 10, 10, 0).timestamp(), 0, [full_packet()])
    spool.close()
    line = next(x for x, _c in spool_lines(next((root / "raw_spool" / DAY.isoformat()).glob("raw-*.ndjson.gz"))) if x)
    assert decode(line)[0] > manifest["files"][0]["last_seq"]


def test_no_clean_up_or_keep_rule_touches_raw_data(tmp_path):
    from collector.spool import clean_spool
    from collector.store import ParquetStore
    root = tmp_path / "data"
    _spool_day(root, ist(2026, 1, 5, 9, 20), [full_packet()])
    compact_day(root, date(2026, 1, 5))
    before = sorted(p.relative_to(root).as_posix() for p in (root / "raw").rglob("*"))
    clean_spool(root, date(2026, 11, 10), 3, lambda _d: None)
    store = ParquetStore(root, retention_days={"ticks": 1, "bars_1m": 1})
    store.prune(date(2026, 11, 10))
    store.prune_ticks_archived(date(2026, 11, 10), 5, outbox=tmp_path / "outbox")
    assert sorted(p.relative_to(root).as_posix() for p in (root / "raw").rglob("*")) == before and before


def test_the_nightly_backup_leaves_the_raw_originals_to_the_archive_and_restores_the_rest_exactly(tmp_path):
    # storage audit 16 Nov 2026 (P2): the whole raw originals (3.3 GB a session) reach the external drive through the Kite
    # archive (the next test), so the backup leaves them out; the day's manifest and coverage restore exactly
    import pyarrow.parquet as pq
    from data_backup import snapshot as sn
    data = tmp_path / "volumes" / "replay-data"
    root = data / "market_minds"
    _spool_day(root, ist(2026, 11, 10, 9, 20), [full_packet(5001, ltp=100 + n) for n in range(20)])
    compact_day(root, DAY)
    raw = RawCapture(root)
    raw.set_plan(DAY, [], [])
    raw.write_coverage(ist(2026, 11, 10, 16, 0).timestamp())
    manifest = sn.snapshot(tmp_path / "volumes", tmp_path / "snap")
    assert sn.verify(tmp_path / "snap")["ok"]
    drill = sn.drill(tmp_path / "snap", tmp_path / "scratch")
    assert drill["ok"]
    restored = tmp_path / "scratch" / "replay-data" / "market_minds"
    src_file = raw_day_files(root, DAY)[0]
    assert pq.read_table(src_file).num_rows == 20
    assert not (restored / "raw" / f"date={DAY}" / src_file.name).exists()
    assert not any(e["path"].endswith(src_file.name) for e in manifest["files"])
    assert "replay-data/market_minds/raw/date=*/raw-*.parquet" in manifest["excluded_patterns"]
    assert (restored / "capture" / "coverage-2026-11-10.json").is_file()


def test_the_archive_day_copies_the_raw_files_with_rows_and_checksums(tmp_path):
    from backtest.tools import kite_archive as ka
    root = tmp_path / "market_minds"
    _spool_day(root, ist(2026, 11, 10, 9, 20), [full_packet(5001, ltp=100 + n) for n in range(4)])
    compact_day(root, DAY)
    m = ka.write_day("2026-11-10", tmp_path / "outbox", data={"raw_ticks": raw_day_files(root, DAY)}, expiring={})
    entry = next(f for f in m["files"] if f["dataset"] == "raw_ticks")
    assert entry["rows"] == 4 and entry["file"].startswith("raw_ticks/") and m["core_ok"]
    assert (tmp_path / "outbox" / "date=2026-11-10" / entry["file"]).is_file()
    assert ka._dataset_rows({"files": [{"dataset": "raw_ticks", "rows": 2}, {"dataset": "raw_ticks", "rows": 3}]}) == \
           {"raw_ticks": 5}


# --- MVP-009 / 010: candles, VWAP and opening range from the stored raw rows -----------------------------------------------
def _rows(day_minute: datetime, prices_by_minute, token=5001, iid="NFO:X", start_seq=0, skip=()):
    rows, cum, seq = [], 0, start_seq
    for m, prices in enumerate(prices_by_minute):
        if m in skip:
            continue
        for k, p in enumerate(prices):
            cum += 10
            seq += 1
            ts = day_minute + timedelta(minutes=m, seconds=5 + 10 * k)
            row = normalise(seq, int(ts.timestamp() * 1e6), 0, roundtrip(full_packet(token, ltp=p, ts=ts, volume=cum)))
            row["instrument_id"] = iid
            rows.append(row)
    return rows


def test_candles_from_raw_are_reproducible_and_a_minute_without_packets_stays_missing():
    rows = _rows(ist(2026, 10, 7, 9, 20), [[100, 101, 99], [102, 103], [104], [105, 106]] + [[107]] * 11, skip=(2,))
    a = candles_from_raw(rows)
    shuffled = rows[:]
    random.Random(3).shuffle(shuffled)
    assert candles_from_raw(shuffled) == a
    one = a["NFO:X"]["1m"]
    assert [b.ts_open.astimezone(timezone(timedelta(hours=5, minutes=30))).strftime("%H:%M") for b in one[:3]] == \
           ["09:20", "09:21", "09:23"]
    assert (one[0].o, one[0].h, one[0].l, one[0].c) == (100, 101, 99, 99)
    assert [m.strftime("%H:%M") for m in missing_minutes(one, ist(2026, 10, 7, 9, 20), ist(2026, 10, 7, 9, 25))] == ["09:22"]
    five = a["NFO:X"]["5m"]
    assert five[0].ts_open == ist(2026, 10, 7, 9, 20) and five[0].h == 107 and five[0].complete is False
    assert five[1].complete is True                     # 09:25-09:29 has every minute
    assert sum(b.v for b in five) == sum(b.v for b in one)
    assert [b.complete for b in a["NFO:X"]["15m"]] == [False, False]   # 09:15-09:29 and 09:30-09:44 both have holes


def test_vwap_and_the_opening_range_reset_every_session():
    d1 = _rows(ist(2026, 10, 6, 9, 15), [[100]] * 20)
    d2 = _rows(ist(2026, 10, 7, 9, 15), [[200, 210]] + [[205]] * 19, start_seq=1000)
    bars = candles_from_raw(d1 + d2)["NFO:X"]["1m"]
    levels = session_levels(bars, orb_minutes=15)
    assert set(levels) == {"2026-10-06", "2026-10-07"}
    assert levels["2026-10-06"]["vwap"] == pytest.approx(100.0)
    assert levels["2026-10-07"]["orb_high"] == 210 and levels["2026-10-07"]["orb_low"] == 200
    assert levels["2026-10-06"]["orb_high"] == 100
    assert 200 <= levels["2026-10-07"]["vwap"] <= 210        # nothing of the 100 day carries over


# --- MVP-011: quote checks with reasons; a small research sample is never a data failure ---------------------------------
def test_quote_checks_give_explicit_reasons_and_off_market_is_the_last_good_data():
    now = ist(2026, 11, 10, 10, 0)
    row = normalise(1, 0, 0, roundtrip(full_packet(ts=now - timedelta(seconds=3))))
    assert quote_check(row, now, in_session=True)["state"] == "FRESH"
    old = normalise(1, 0, 0, roundtrip(full_packet(ts=now - timedelta(minutes=5))))
    assert quote_check(old, now, in_session=True)["reasons"] == ["STALE"]
    assert quote_check(old, now, in_session=False)["state"] == "LAST_GOOD"
    crossed = dict(row, bid_px_1=105.0, ask_px_1=104.0)
    out = quote_check(crossed, now, in_session=True)
    assert out["state"] == "INVALID" and out["reasons"] == ["CROSSED_BOOK"] and out["words"]
    one_side = dict(row, ask_px_1=None, ask_qty_1=None)
    assert quote_check(one_side, now, in_session=True, need_book=True)["reasons"] == ["ONE_SIDED_BOOK"]
    ahead = normalise(1, 0, 0, roundtrip(full_packet(ts=now + timedelta(minutes=1))))
    assert "CLOCK_AHEAD" in quote_check(ahead, now, in_session=True)["reasons"]
    zero = normalise(1, 0, 0, roundtrip(full_packet(ltp=0)))
    assert set(quote_check(zero, now, in_session=True)["reasons"]) >= {"NO_PRICE", "REJECTED_PACKET"}


def test_an_insufficient_research_sample_is_never_a_data_quality_failure():
    small = research_sample(7, 30)
    assert small["reason"] == "INSUFFICIENT_SAMPLE" and small["category"] == "research"
    assert small["data_quality"] is False and research_sample(30, 30)["sufficient"]


# --- config ---------------------------------------------------------------------------------------------------------
def test_the_capture_block_is_validated_and_staged_for_the_first_session(tmp_path):
    from collector.config import ConfigError, DEFAULT_CONFIG, load_config
    import yaml
    cfg = load_config(DEFAULT_CONFIG)
    # owner 14 Nov 2026: medium capture (1 extra on the engine key, 2900 each)
    assert cfg.capture.raw is True and cfg.capture.extra_connections == 1 and cfg.capture.per_connection == 2900
    body = yaml.safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8"))
    body["capture"]["extra_connections"] = 3                 # Kite: 3 connections per key, the engine holds one
    path = tmp_path / "signal_engine.yaml"
    path.write_text(yaml.safe_dump(body), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


def test_raw_spool_days_are_listed_and_the_schema_is_named(tmp_path):
    _spool_day(tmp_path, ist(2026, 11, 10, 9, 20), [full_packet()])
    assert spool_days(tmp_path) == [DAY] and SCHEMA == "mm.raw_tick.v1"


def test_threaded_capture_writes_off_the_caller_and_close_flushes_everything(tmp_path):
    raw = RawCapture(tmp_path, threaded=True, max_pending=10)
    raw.step(ist(2026, 11, 10, 9, 20).timestamp(), "connected", set())      # starts the writer
    for n in range(4):
        raw.record([(ist(2026, 11, 10, 9, 20, n).timestamp(), [full_packet(11), full_packet(12)])])
    raw.record([(ist(2026, 11, 10, 9, 21).timestamp(), [full_packet(13)] * 20)])  # over max_pending: counted
    raw.close()
    assert raw.spool.appended == 8 and raw.dropped == 20 and raw._writer is None
    lines = [x for f in (tmp_path / "raw_spool").rglob("*.ndjson.gz") for x, _c in spool_lines(f) if x]
    assert len(lines) == 8


def test_the_engine_plans_the_day_from_the_cached_nfo_list(tmp_path):
    from collector.service import Engine
    from collector.collector import Universe
    cache = tmp_path / "insight"
    write_master(cache, DAY, [fut(9000, "NIFTY26NOVFUT", "NIFTY", "2026-11-24"),
                              opt(5001, "NIFTY26NOV24000CE", "NIFTY", "2026-11-17", 24000, "CE"),
                              opt(5002, "NIFTY26NOV24000PE", "NIFTY", "2026-11-17", 24000, "PE")])
    from collector.config import load_config
    engine = Engine.__new__(Engine)
    engine.insight_cache, engine.mia_root, engine.cfg = cache, tmp_path, load_config()
    engine.universe = Universe({"NIFTY 50": 256265}, {"NIFTY 50": 9000}, {"NIFTY 50": "INDEX"})
    raw = RawCapture(tmp_path / "data", extra_connections=1, per_connection=1)
    engine._plan_raw_capture(raw, DAY)
    assert len(raw.universe) == 3 and [c.tokens for c in raw.conns] == [[5001]]   # the FUT is on the engine's socket
    cov = raw.stats(ist(2026, 11, 10, 18, 0).timestamp())["coverage"]
    assert cov["planned"] == 1 and cov["tiers"]["index_near_atm"]["not_planned"] == 1
    empty = RawCapture(tmp_path / "data2", extra_connections=1, per_connection=10)
    engine._plan_raw_capture(empty, date(2026, 11, 5))     # no list on or before that day
    assert empty.conns == [] and "no NFO instrument list" in empty.plan_note


def test_the_morning_plan_uses_the_previous_close_and_the_day_list_and_never_moves_in_the_session(tmp_path):
    """The money and the stock ranking come from the last daily bar BEFORE the day: a bar of the day itself (a mid-session
    restart after the day file was updated) changes nothing; a new day's list and close replan the next morning."""
    from collector.service import Engine
    from collector.config import load_config
    import shared.data_dirs
    cache = tmp_path / "insight"
    rows = [opt(5000 + n, f"NIFTY{n}CE", "NIFTY", "2026-11-17", 23800 + 100 * n, "CE") for n in range(5)]
    rows += [opt(6000 + 10 * s + n, f"{stock}{n}CE", stock, "2026-11-24", 100 + 10 * n, "CE")
             for s, stock in enumerate(("AAA", "BBB")) for n in range(3)]
    write_master(cache, DAY, rows)
    write_master(cache, NEXT, rows)
    day_dir = shared.data_dirs.under(tmp_path, shared.data_dirs.BACKTEST_DATA_DIR) / "universe" / "day"
    day_dir.mkdir(parents=True)

    def day_file(name, bars):
        (day_dir / f"{name}.json").write_text(json.dumps({"symbol": name, "candles": bars}), encoding="utf-8")
    day_file("NIFTY_50", [["2026-11-09T00:00:00+05:30", 0, 0, 0, 24010, 0],
                          ["2026-11-10T00:00:00+05:30", 0, 0, 0, 23790, 0]])          # today's bar: never read
    day_file("AAA", [["2026-11-09T00:00:00+05:30", 0, 0, 0, 110, 1000], ["2026-11-10T00:00:00+05:30", 0, 0, 0, 110, 9e9]])
    day_file("BBB", [["2026-11-09T00:00:00+05:30", 0, 0, 0, 120, 5000]])
    engine = Engine.__new__(Engine)
    engine.insight_cache, engine.mia_root, engine.universe = cache, tmp_path, None
    engine.cfg = load_config()
    raw = RawCapture(tmp_path / "data", extra_connections=1, per_connection=2)
    engine._plan_raw_capture(raw, DAY)
    by_token = {i.token: i for i in raw.universe}
    assert [(by_token[t].underlying, by_token[t].strike) for t in raw.conns[0].tokens] == [("NIFTY", 24000.0),
                                                                                          ("NIFTY", 23900.0)]
    first = list(raw.conns[0].tokens)
    engine._plan_raw_capture(raw, DAY)                                   # a restart in the session: the same set
    assert raw.conns[0].tokens == first
    spot, value = engine._previous_session(raw.universe, DAY)
    assert spot["NIFTY"] == 24010 and value == {"AAA": 110 * 1000, "BBB": 120 * 5000}   # BBB ranks first
    spot, value = engine._previous_session(raw.universe, NEXT)          # the next morning reads that day's close
    assert spot["NIFTY"] == 23790 and value["AAA"] == 110 * 9e9


def test_the_pool_through_the_real_kite_port_subscribes_full_mode_and_counts_only_held_tokens(tmp_path):
    from collector.collector import KiteTickerAdapter
    try:
        from .test_collector import FakeKT
    except ImportError:                                                 # pragma: no cover
        from test_collector import FakeKT
    FakeKT.instances.clear()
    clock = Clock(ist(2026, 11, 10, 9, 20).timestamp())
    raw = RawCapture(tmp_path, extra_connections=1, per_connection=3, clock=clock, rand=lambda: 0.0,
                     port_factory=lambda: KiteTickerAdapter(credentials=lambda: ("k", "t"), mode="full",
                                                            ticker_factory=FakeKT))
    uni = ins.intended_universe(_universe(), DAY)
    raw.set_plan(DAY, uni, ins.plan(uni, set(), 1, 3, RULES))
    raw.step(clock(), "connected", set())
    kt = FakeKT.instances[-1]
    assert kt.args[2] == {"reconnect": False}
    planned = raw.conns[0].tokens
    assert raw.coverage(clock())["subscribed"] == 0                 # asked, not yet held: never claimed
    kt.on_connect(kt, {})
    assert ("subscribe", planned) in kt.calls and ("mode", "full", planned) in kt.calls
    raw.step(clock(), "connected", set())
    assert raw.coverage(clock())["subscribed"] == 3
    kt.on_ticks(kt, [full_packet(planned[0])])
    raw.step(clock(), "connected", set())
    assert raw.coverage(clock())["received"] == 1 and raw.spool.appended == 1
    raw.step(clock(), "idle", set())
    assert "close" in kt.calls and raw.coverage(clock())["subscribed"] == 0
