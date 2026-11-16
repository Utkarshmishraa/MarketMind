"""T-2797 / T-2798 (5 Nov coverage report): the backtest's night Kite fetch.

T-2797: its meta.json took the evening caches' span as its own coverage, so the own store never fetched its holes
(2025-07-22 missing in 680 of 750 daily series; meta claimed 2016..2026-11-04 while the yearly files lacked
2025-07-22..2026-10-13). Now coverage is the exchange sessions the store itself asked of Kite, and a fetch asks
exactly the missing ones (resumable); the day after a hole never takes an older session as its previous one.

T-2798: the night fetch had no re-adjust detection (only the minute archive had T-820's), so after a split the own
store kept old prices and won the merge with the evening cache (CONCORDBIO 1382 vs 691, a fake -50 % overnight). Now
one shared detector (shared.contracts.kite_history.moved_closes) serves both fetchers; a move refetches the whole
stored span and the merge prefers the re-adjusted store.

Fixture data only (SIMULATED candles in a temporary data root, a fake market-data with a fixed clock); no Kite, no
network, no orders."""
from __future__ import annotations

import asyncio
import copy
import json
from datetime import date, datetime, time, timedelta

import shared.session
from shared.contracts import kite_history
from shared.session import IST
from backtest.core import load_config
from backtest.core import data as bt_data
from backtest.core import engine
from backtest.tools import fetch_minute_history as fmh

NOW = datetime(2026, 10, 27, 1, 30, tzinfo=IST)     # Tue night: Mon 26 Oct day bars are final
HOLE = date(2026, 10, 14)


def sessions(first: date, last: date) -> list[date]:
    """Days that are or may be sessions (shared.session), first..last."""
    schedule = shared.session.load()
    return [first + timedelta(days=i) for i in range((last - first).days + 1)
            if schedule.may_be_session(first + timedelta(days=i))]


def day_row(day: date, close: float) -> list:
    return [f"{day.isoformat()}T00:00:00+0530", close, close, close, close, 100]


class Answer:
    def __init__(self, body):
        self.status_code, self._body, self.headers = 200, body, {}

    def json(self):
        return self._body

    def raise_for_status(self):
        return None


class Market:
    """market-data in small: the instrument list, and a day candle for every session in the requested window, at
    ``price(day)`` (a split re-adjusted Kite answers the adjusted price for every past day)."""

    def __init__(self, price=lambda day: 100.0):
        self.windows, self.price = [], price

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, headers=None, params=None):
        if url.endswith("/api/market/instruments/NSE"):
            return Answer({"provider": "KITE", "exchange": "NSE", "instruments": [
                {"instrument_token": "10", "tradingsymbol": "AAA", "segment": "NSE"}]})
        lo = datetime.strptime(params["from"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        hi = datetime.strptime(params["to"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        self.windows.append((lo, hi))
        return Answer({"provider": "KITE", "candles": [day_row(d, self.price(d))
                                                       for d in sessions(lo.date(), hi.date())]})


def config(chunk_days: int = 100) -> dict:
    out = copy.deepcopy(load_config())
    out["data"]["storage"] = "gzip_yearly"
    out["fetch"].update({"rate_limit_per_second": 1000, "order": ["day"], "retries": 0, "universes": {"day": ["fo"]},
                         "intervals": {"day": {"days": 30, "chunk_days": chunk_days}}})
    return out


def root_with(tmp_path, own_days: list[date], own_close=lambda d: 100.0, meta: dict | None = None,
              evening: list[list] | None = None):
    rows = [{"tradingsymbol": "AAA26OCT100CE", "instrument_token": 1, "name": "AAA", "expiry": "2026-10-27",
             "strike": 100.0, "option_type": "CE", "lot_size": 50}]
    (tmp_path / "catalogue").mkdir(parents=True)
    (tmp_path / "catalogue" / "nfo_options.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")
    cache = bt_data.Cache(tmp_path, config())
    bt_data.write_partitioned(cache.partition_dir("day", "AAA"), [day_row(d, own_close(d)) for d in own_days],
                              meta if meta is not None else {"from": (NOW - timedelta(days=30)).isoformat(),
                                                             "to": NOW.isoformat()})
    if evening is not None:
        path = tmp_path / "universe" / "day" / "AAA.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"candles": evening}), encoding="utf-8")
    return cache


def run(tmp_path, market, now=NOW, chunk_days: int = 100, clock=None):
    return asyncio.run(bt_data.fetch(config(chunk_days), tmp_path, now=clock or (lambda: now),
                                     client_factory=lambda: market))


WINDOW = sessions(date(2026, 9, 27), date(2026, 10, 26))   # the 30-day want window's sessions


# ── T-2797: coverage is what the own store holds; the fetch asks exactly the missing sessions ──────────────────────

def test_a_hole_the_old_record_claimed_is_fetched_and_recorded(tmp_path):
    """Old code: meta.json from/to claimed the whole window (written from the evening caches' span), so the fetch made
    no request and 14 Oct stayed missing for good."""
    cache = root_with(tmp_path, [d for d in WINDOW if d != HOLE], evening=[day_row(d, 100.0) for d in WINDOW[-5:]])
    market = Market()
    result = run(tmp_path, market)
    assert result["status"] == "COMPLETE" and result["written"]["day"] == 1
    held = {r[0][:10] for r in bt_data._partition_rows(cache.partition_dir("day", "AAA"))}
    assert HOLE.isoformat() in held
    # one request: from the hole to the re-adjust overlap before the newest stored session, never the whole window
    held_to = WINDOW[-1]
    overlap = [d for d in WINDOW if held_to - timedelta(days=kite_history.READJUST_OVERLAP_DAYS) <= d < held_to]
    # in whole days (16 Nov 2026: market-data serves held days without a Kite call)
    assert market.windows == [(datetime.combine(HOLE, time.min, IST),
                               datetime.combine(overlap[-1], time(23, 59, 59), IST))]
    meta = cache.own_meta("day", "AAA")
    assert meta["asked"] == [[WINDOW[0].isoformat(), WINDOW[-1].isoformat()]] and meta["held_to"] == "2026-10-26"
    again = Market()
    assert run(tmp_path, again)["skipped"]["day"] == 1 and again.windows == []     # nothing left to ask


def test_an_empty_store_asks_the_whole_window_and_never_the_evening_span(tmp_path):
    """Old code: a store with no meta took the evening cache's from/to as covered and fetched only around it."""
    cache = root_with(tmp_path, [], meta={}, evening=[day_row(d, 100.0) for d in WINDOW])
    market = Market()
    run(tmp_path, market)
    asked = {d for lo, hi in market.windows for d in sessions(lo.date(), hi.date())}
    assert asked == set(WINDOW)
    assert len(bt_data._partition_rows(cache.partition_dir("day", "AAA"))) == len(WINDOW)


def test_windows_never_pass_the_kite_cap_and_a_stopped_run_resumes(tmp_path):
    cache = root_with(tmp_path, [], meta={})
    assert bt_data.chunk_cap("day", {"chunk_days": 5000}) == kite_history.HISTORY_MAX_DAYS["day"] - 1
    calls = {"n": 0}

    def clock():   # start, catalogue, 2 windows; the next Pacer check falls inside the blackout (Tue 09:00 IST)
        calls["n"] += 1
        return NOW if calls["n"] < 5 else datetime(2026, 10, 27, 9, 0, tzinfo=IST)

    first = Market()
    stopped = run(tmp_path, first, chunk_days=7, clock=clock)
    assert stopped["status"] == "STOPPED" and len(first.windows) == 2
    meta = cache.own_meta("day", "AAA")
    asked = bt_data._in_ranges(meta["asked"], WINDOW)
    done = {d for lo, hi in first.windows for d in sessions(lo.date(), hi.date())}
    assert asked == done and asked < set(WINDOW)
    rest = Market()
    run(tmp_path, rest, chunk_days=7)
    again = {d for lo, hi in rest.windows for d in sessions(lo.date(), hi.date())}
    overlap_from = date.fromisoformat(meta["held_to"]) - timedelta(days=kite_history.READJUST_OVERLAP_DAYS)
    assert again >= set(WINDOW) - done and all(d >= overlap_from for d in again & done)   # the rest (+ overlap)
    assert all((hi - lo).days < 7 for lo, hi in first.windows + rest.windows)


def test_the_day_after_a_hole_has_no_previous_session():
    """The engine took the newest held daily bar as "the previous session": after the 2025-07-22 hole, 21 Jul."""
    assert not engine.previous_held(date(2025, 7, 21), date(2025, 7, 23))
    assert engine.previous_held(date(2025, 7, 22), date(2025, 7, 23))
    assert engine.previous_held(date(2026, 10, 23), date(2026, 10, 26))                    # Fri -> Mon
    assert engine.previous_held(date(2024, 1, 20), date(2024, 1, 22))                      # a special Saturday held


# ── T-2798: one re-adjust detector; a moved close refetches the whole span; the merge prefers it ──────────────────

def test_the_minute_archive_uses_the_shared_detector():
    assert fmh.moved_closes is kite_history.moved_closes
    assert not hasattr(fmh, "OVERLAP_DAYS") and not hasattr(fmh, "READJUST_TOLERANCE")


def test_a_split_seen_in_the_overlap_refetches_the_whole_span(tmp_path):
    """Kite re-adjusted every past day to half; the own store holds the old prices. Old code: only the tail was
    fetched and merged, so old 200s stood beside new 100s (a fake -50 % jump)."""
    cache = root_with(tmp_path, WINDOW[:-1], own_close=lambda d: 200.0)
    market = Market(price=lambda d: 100.0)
    run(tmp_path, market)
    closes = [r[4] for r in cache.candles("day", "AAA")]
    assert closes == [100.0] * len(WINDOW)
    meta = cache.own_meta("day", "AAA")
    assert meta["readjusted"]["moved"] and meta["readjusted"]["detected_at"]
    assert cache.readjusted_symbols[("day", "AAA")] == meta["readjusted"]["detected_at"]
    assert not (cache.own / bt_data.READJUST_DIR / "day" / "AAA").exists()            # staging swapped in
    refetched = {d for lo, hi in market.windows[1:] for d in sessions(lo.date(), hi.date())}
    assert refetched == set(WINDOW)


def test_an_old_split_the_evening_cache_shows_is_asked_once_then_refetched(tmp_path):
    """CONCORDBIO since 14 Oct: the own store's days before the ex-date are unadjusted, its recent days adjusted, the
    evening cache adjusted; the overlap alone sees no move. The disagreeing session is asked of Kite again."""
    ex = date(2026, 10, 14)
    cache = root_with(tmp_path, WINDOW[:-1], own_close=lambda d: 1382.0 if d < ex else 691.0,
                      evening=[day_row(d, 691.0) for d in WINDOW if d >= date(2026, 10, 5)])
    old = cache.candles("day", "AAA")
    assert {r[4] for r in old} == {1382.0, 691.0}                                    # the mixed series before
    market = Market(price=lambda d: 691.0)
    run(tmp_path, market)
    assert {r[4] for r in cache.candles("day", "AAA")} == {691.0}
    assert cache.own_meta("day", "AAA")["readjusted"]["moved"]


def test_a_stale_evening_cache_is_asked_about_once_and_the_own_store_kept(tmp_path):
    """Kite agrees with the own store: the evening cache is the stale one; no refetch, and the same candle is not
    asked about again the next night."""
    cache = root_with(tmp_path, WINDOW[:-1], evening=[day_row(d, 50.0) for d in WINDOW[:5]])
    market = Market()
    run(tmp_path, market)
    meta = cache.own_meta("day", "AAA")
    assert "readjusted" not in meta and meta["store_checked"] == {"universe/day/AAA.json": day_row(WINDOW[4], 0)[0]}
    probe = datetime.combine(WINDOW[4], time.min, IST)                                # whole days (16 Nov 2026)
    assert market.windows[0][0] == probe                                             # the probe joined the request
    tonight = Market()
    run(tmp_path, tonight, now=NOW + timedelta(days=1))
    assert tonight.windows and all(lo > probe for lo, _ in tonight.windows)          # no older day asked about
