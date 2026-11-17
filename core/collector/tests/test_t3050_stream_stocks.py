"""T-3050: the stocks without options that ideas' scan watches are on the one socket for tick tape and 1m bars only, inside a
configured ceiling, ranked by turnover; indices, F&O stocks and the lease room come first, and health gives one number against
Kite's limit. Fixture data only: no Kite, no network, no order API."""
import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import yaml

import fastapi  # noqa: F401

from collector import bars, collector as col, config as C, service, tiers, warmup
from collector.collector import Collector, GapEvent, Universe, load_universe
from collector.spool import SpoolWriter
from collector.types import Bar, Tick
from shared.contracts import evening_stream_list
from shared.observability.service_token import service_headers

try:
    from .test_collector import drain_now
    from .test_watch_ticks import WatchTicker
except ImportError:                                                     # pragma: no cover
    from test_collector import drain_now
    from test_watch_ticks import WatchTicker

IST = timezone(timedelta(hours=5, minutes=30))
UTC = timezone.utc
CAL = {"year": 2026, "sources": ["x"], "holidays": [], "special_sessions_pending_times": []}
DAY = date(2026, 10, 26)
MASTER_COLS = "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
SS = dict(enabled=True, max_stocks=500, lookback_sessions=20, min_sessions=60, min_price=50.0, min_avg_turnover_cr=5.0)
TOK = 5001


def at(h, m, s=0):
    return datetime(2026, 10, 26, h, m, s, tzinfo=IST)


def day_file(folder, symbol, close=100.0, volume=1_000_000, sessions=70, last=DAY):
    """A universe/day file: ``sessions`` daily candles ending ``last``."""
    candles = [[(last - timedelta(days=sessions - 1 - i)).isoformat() + "T00:00:00+0530", close, close, close, close, volume]
               for i in range(sessions)]
    (folder / f"{symbol}.json").write_text(json.dumps({"symbol": symbol, "interval": "day", "candles": candles}), encoding="utf-8")


def history_file(hist, symbol, token, kind="STOCK"):
    (hist / f"{symbol.replace(' ', '_')}.json").write_text(json.dumps(
        {"symbol": symbol, "kind": kind, "instrument_token": token, "to": "2026-10-23", "candles": []}), encoding="utf-8")


def tree(tmp_path, names):
    """History for two F&O stocks and an index, the NSE master with every name, the day files of ``names``."""
    hist = tmp_path / "hist"
    hist.mkdir()
    history_file(hist, "NIFTY 50", 256265, "INDEX")
    history_file(hist, "AAA", 11)
    history_file(hist, "BBB", 12)
    cache = tmp_path / "cache"
    cache.mkdir()
    rows = "".join(f"{TOK + i},0,{n},,0,,0,0.05,1,EQ,NSE,NSE\n" for i, n in enumerate(names))
    (cache / "instruments-NSE-2026-10-26.csv").write_text(MASTER_COLS + rows + "11,0,AAA,,0,,0,0.05,1,EQ,NSE,NSE\n", encoding="utf-8")
    return hist, cache


def cfg(ceiling=2700, watch_max=1000, **stream):
    return SimpleNamespace(universe=SimpleNamespace(indices=("NIFTY 50",), stocks="fno_all", max_symbols=300,
                                                    stream_stocks=SimpleNamespace(**{**SS, **stream})),
                           ws=SimpleNamespace(instrument_ceiling=ceiling, watch_max=watch_max))


@pytest.fixture
def world(tmp_path, monkeypatch):
    """(tmp_path, hist, cache, day-file folder) with the backtest data folder under tmp_path."""
    replay = tmp_path / "replay"
    monkeypatch.setattr(col.shared.data_dirs, "under", lambda root, path: replay)
    days = replay / "universe" / "day"
    days.mkdir(parents=True)
    names = ["LIQUID", "MIDDLE", "THIN", "PENNY", "NEWISSUE", "OLDFILE", "AAA"]
    hist, cache = tree(tmp_path, names)
    day_file(days, "LIQUID", volume=10_000_000)      # Rs 100 crore a day
    day_file(days, "MIDDLE", volume=2_000_000)       # Rs 20 crore
    day_file(days, "THIN", volume=100_000)           # Rs 1 crore: under the floor
    day_file(days, "PENNY", close=20.0, volume=50_000_000)   # under the price floor
    day_file(days, "NEWISSUE", volume=9_000_000, sessions=30)   # under min_sessions
    day_file(days, "OLDFILE", volume=9_000_000, last=date(2026, 9, 1))   # a delisted or renamed stock
    day_file(days, "AAA", volume=90_000_000)         # already on the stream as an F&O stock
    day_file(days, "NOTLISTED", volume=9_000_000)    # no token in today's master
    return tmp_path, hist, cache, days


def load(world, config):
    tmp, hist, cache, _ = world
    return load_universe(config, tmp, cache, history_dir=hist, today=DAY)


def test_stream_stocks_ranked_by_turnover_above_the_floors_never_the_core_twice(world):
    u = load(world, cfg())
    assert list(u.stream_stocks) == ["LIQUID", "MIDDLE"]                 # turnover order; the rest left out, each for its reason
    assert set(u.tokens) == {"NIFTY 50", "AAA", "BBB"}                   # the core universe is unchanged
    assert set(u.stream_stocks.values()) <= set(u.subscribe_tokens())    # on the socket from connect
    assert u.token_symbols()[u.stream_stocks["LIQUID"]] == "LIQUID"      # so its ticks reach the spool (tick tape)
    assert u.stream_wanted == 2


def evening_file(tmp_path, names, target=DAY):
    evening_stream_list.write(tmp_path / "replay", {"target_session": target.isoformat(), "names": [
        {"symbol": n, "why": "On this evening's scan"} for n in names]})


def test_the_evening_list_for_today_replaces_the_turnover_rank_and_health_says_so(world):
    tmp_path, *_ = world
    # THIN is under the turnover floors and would never be ranked; AAA is F&O (on the stream already), NOTLISTED has no token
    evening_file(tmp_path, ["THIN", "AAA", "NOTLISTED", "MIDDLE"])
    u = load(world, cfg(evening_list=True))
    assert list(u.stream_stocks) == ["THIN", "MIDDLE"] and u.stream_wanted == 2
    assert set(u.tokens) == {"NIFTY 50", "AAA", "BBB"}                   # the core universe is unchanged
    assert u.stream_list == {"source": "evening", "for_day": DAY.isoformat(), "listed": 4}


def test_at_the_ceiling_the_end_of_the_evening_list_goes_first(world):
    tmp_path, *_ = world
    evening_file(tmp_path, ["THIN", "MIDDLE", "LIQUID"])
    u = load(world, cfg(ceiling=1004, evening_list=True))
    assert list(u.stream_stocks) == ["THIN"] and u.stream_wanted == 3


@pytest.mark.parametrize("why, make_file", [
    ("missing", lambda tmp: None),
    ("stale", lambda tmp: evening_file(tmp, ["THIN"], target=date(2026, 10, 23))),
    ("unreadable", lambda tmp: (tmp / "replay" / evening_stream_list.RELATIVE_PATH).write_text("{not json", encoding="utf-8")),
    ("empty", lambda tmp: evening_file(tmp, [])),
])
def test_a_missing_or_stale_evening_list_falls_back_to_the_turnover_rank_and_says_why(world, caplog, why, make_file):
    tmp_path, *_ = world
    make_file(tmp_path)
    u = load(world, cfg(evening_list=True))
    assert list(u.stream_stocks) == ["LIQUID", "MIDDLE"]
    assert u.stream_list["source"] == "turnover" and u.stream_list["evening_list"].startswith(why)
    assert "stream_list_fallback" in caplog.text


def test_the_switch_off_uses_the_turnover_rank_with_a_file_present(world, caplog):
    tmp_path, *_ = world
    evening_file(tmp_path, ["THIN"])
    u = load(world, cfg(evening_list=False))
    assert list(u.stream_stocks) == ["LIQUID", "MIDDLE"]
    assert u.stream_list["evening_list"] == "switched off" and "stream_list_fallback" not in caplog.text


def test_the_real_settings_switch_the_evening_list_on():
    assert C.load_config().universe.stream_stocks.evening_list is True


def test_at_the_ceiling_the_stream_stocks_go_first_lowest_turnover_first_and_the_core_and_lease_room_stay(world, caplog):
    # NIFTY 50, AAA, BBB pinned (3) + 1000 lease room: a ceiling of 1004 leaves one place
    u = load(world, cfg(ceiling=1004))
    assert list(u.stream_stocks) == ["LIQUID"] and u.stream_wanted == 2
    assert set(u.tokens) == {"NIFTY 50", "AAA", "BBB"}
    assert "stream_stocks_trimmed" in caplog.text                        # a warning, never a silent drop
    # no room at all: none of them, the core and the leases untouched
    none = load(world, cfg(ceiling=1000))
    assert none.stream_stocks == {} and none.stream_wanted == 2 and set(none.tokens) == {"NIFTY 50", "AAA", "BBB"}


def test_max_stocks_and_the_switch_are_the_config(world):
    assert list(load(world, cfg(max_stocks=1)).stream_stocks) == ["LIQUID"]
    off = load(world, cfg(enabled=False))
    assert off.stream_stocks == {} and off.subscribe_tokens() == sorted(off.tokens.values())


def test_a_broken_day_file_or_missing_folder_leaves_the_core_stream_whole(world):
    tmp, hist, cache, days = world
    (days / "LIQUID.json").write_text("{not json", encoding="utf-8")
    assert list(load(world, cfg()).stream_stocks) == ["MIDDLE"]
    for f in days.glob("*.json"):
        f.unlink()
    days.rmdir()
    u = load(world, cfg())
    assert u.stream_stocks == {} and set(u.tokens) == {"NIFTY 50", "AAA", "BBB"}


def test_the_floors_equal_ideas_universe_and_the_ceiling_keeps_the_lease_room():
    cfg_ = C.load_config()
    ideas = yaml.safe_load((Path(C.DEFAULT_CONFIG).parent / "ideas.yaml").read_text(encoding="utf-8"))["universe"]
    ss = cfg_.universe.stream_stocks
    assert (ss.min_price, ss.min_avg_turnover_cr, ss.min_sessions) == (
        ideas["min_price"], ideas["min_avg_turnover_cr"], ideas["min_history_sessions"])
    assert cfg_.ws.instrument_ceiling <= col.KITE_INSTRUMENTS_PER_CONNECTION
    # today's core (about 230) + the most stream stocks + the whole lease room fits under the ceiling
    assert 300 + ss.max_stocks + cfg_.ws.watch_max <= cfg_.ws.instrument_ceiling


def test_capacity_number_warns_near_the_limit_and_on_a_trim():
    ok = tiers.instrument_capacity(core=228, stream_stocks=493, stream_wanted=493, watching=300, limit=3000, ceiling=2700,
                                   warn_pct=80)
    assert ok["used"] == 1021 and ok["free"] == 1979 and ok["used_pct"] == 34.0 and ok["level"] == "ok"
    near = tiers.instrument_capacity(core=228, stream_stocks=493, stream_wanted=493, watching=1700, limit=3000, ceiling=2700,
                                     warn_pct=80)
    assert near["level"] == "warn"
    cut = tiers.instrument_capacity(core=228, stream_stocks=100, stream_wanted=493, watching=0, limit=3000, ceiling=2700,
                                    warn_pct=80)
    assert cut["level"] == "warn" and cut["stream_stocks_trimmed"] == 393
    assert tiers.report(3, {}, 3000, {}, {}, stream_stocks=7)["used"] == 10


# --- the engine: bars-only runtime --------------------------------------------------------------------------------
STOCK, SYM = 7001, "LIQUID"


def make(tmp_path, now, fetch=None):
    raw = C.load_config().as_dict()
    raw["data"]["root"] = str(tmp_path / "data")
    clock = [now]
    eng = service.Engine(C.parse_config(raw), mia_root=tmp_path, now=lambda: clock[0], calendar=CAL, auto_backfill=True, fetch=fetch)
    eng._mods = {"bars": bars, "warmup": warmup}
    eng.warmup["state"] = "done"
    eng.universe = Universe({"AAA": 11}, {}, {"AAA": "STOCK"}, {}, {SYM: STOCK}, 1)
    eng.collector = Collector(eng.cfg, WatchTicker(), SpoolWriter(tmp_path / "spool", fsync_every_s=0), eng.universe,
                              clock=lambda: clock[0].timestamp(), in_session=lambda e: True)
    eng.collector._state = "connected"
    eng._new_stream_stocks()
    return eng, clock


def tick(ts, px, cum):
    t = ts.astimezone(UTC)
    return Tick(STOCK, SYM, t, t, px, cum, 1, 99.0)


def body(eng, token=STOCK):
    async def run():
        app = service.create_app(eng)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            return await c.get(f"/bars/{token}", headers=service_headers())
    reply = asyncio.run(run())
    return reply.status_code, reply.json()


def test_old_behaviour_was_404_now_bars_from_the_open_without_a_lease(tmp_path):
    eng, clock = make(tmp_path, at(9, 0, 30))
    eng.on_tick(tick(at(9, 0, 31), 100.0, 1000))                         # the pre-open snapshot: the stream was there before the open
    clock[0] = at(9, 15, 1)
    eng.on_tick(tick(at(9, 15, 1), 101.0, 1100))
    eng.on_tick(tick(at(9, 15, 30), 102.0, 1200))
    clock[0] = at(9, 16, 1)
    eng.on_tick(tick(at(9, 16, 1), 103.0, 1300))
    status, payload = body(eng)
    assert status == 200 and payload["kind"] == "STOCK" and payload["volume_source"] == "TRADED"
    assert [b["c"] for b in payload["bars"]] == [102.0]
    # the whole of today is claimed, so bar_source asks Kite nothing for today's part of the window
    assert datetime.fromisoformat(payload["covers_from"]) <= at(9, 15)
    assert eng.stream_stocks[STOCK].backfill == "not_needed"


def test_a_stream_stock_is_not_in_the_engine_universe_rules_scanner_or_instrument_health(tmp_path):
    eng, clock = make(tmp_path, at(10, 0))
    assert SYM not in eng.runtimes
    stats = eng.collector.stats()
    assert SYM not in stats["instruments"] and stats["symbols"]["subscribed"] == 1   # a quiet one never degrades /health
    assert stats["capacity"]["stream_stocks"] == 1 and stats["capacity"]["core"] == 1 and stats["capacity"]["level"] == "ok"
    assert "stream_list" in stats["capacity"]                            # stream health names the list in use
    assert stats["subscriptions"]["tiers"]["A"]["subscribed"] == 1
    assert eng.collector.watch_max == min(eng.cfg.ws.watch_max, 3000 - 2)   # the lease room stays


def test_late_first_tick_backfills_once_from_market_data_on_the_cash_session(tmp_path):
    calls = []

    async def fetch(token, symbol, start, end):
        calls.append((token, start, end))
        return [Bar(symbol, "1m", at(9, 15) + timedelta(minutes=i), 100, 101, 99, 100, 10, "HIST", 0) for i in range(16)]
    eng, clock = make(tmp_path, at(9, 30, 30), fetch)
    eng.on_tick(tick(at(9, 30, 31), 100.0, 1000))
    clock[0] = at(9, 31, 10)
    assert asyncio.run(eng.backfill_contracts()) == 1 and asyncio.run(eng.backfill_contracts()) == 0
    rt = eng.stream_stocks[STOCK]
    assert rt.backfill == "done" and rt.segment == "CM_NONCAS" and len(calls) == 1
    assert datetime.fromisoformat(body(eng)[1]["covers_from"]) <= at(9, 15)


def test_a_gap_makes_a_hole_and_a_new_session_starts_a_clean_series(tmp_path):
    eng, clock = make(tmp_path, at(9, 0, 30))
    eng.on_tick(tick(at(9, 0, 31), 100.0, 1000))
    clock[0] = at(10, 0)
    minutes = (at(9, 40), at(9, 41))
    eng._gap_contracts(GapEvent(at(9, 40), at(9, 41), 60.0, minutes=minutes, symbols=(SYM,), cause="ws_outage"))
    rt = eng.stream_stocks[STOCK]
    assert rt.bar_holes and rt.bar_holes[-1][1] == at(9, 42)
    before = rt
    eng._new_stream_stocks()
    assert eng.stream_stocks[STOCK] is not before and eng.contract_symbols[SYM] is eng.stream_stocks[STOCK]
    assert eng.stream_stocks[STOCK].first_tick_epoch is None


def test_close_writes_todays_bars_and_a_replayed_tick_never_feeds_them(tmp_path):
    from collector import store
    eng, clock = make(tmp_path, at(9, 0, 30))
    eng.parquet = store.ParquetStore(tmp_path / "pq")
    eng.on_tick(tick(at(9, 0, 31), 99.0, 900))
    eng.on_tick(tick(at(9, 15, 1), 100.0, 1000))
    eng.on_tick(tick(at(9, 16, 1), 101.0, 1100))
    eng.recovering = True
    n = eng.stream_stocks[STOCK].ticks
    eng.on_tick(tick(at(9, 16, 2), 200.0, 1200))
    assert eng.stream_stocks[STOCK].ticks == n
    eng.recovering = False
    eng._write_stream_stock_bars(DAY)
    assert [b.c for b in eng.parquet.read_bars(SYM, DAY)] == [100.0]


def test_the_data_collection_view_carries_the_capacity_number():
    from ideas.data_collection import ticks_block
    cap = {"used": 721, "limit": 3000, "level": "ok"}
    block = ticks_block({"ticks_today": {"session": "2026-10-26", "accepted": 1}, "instrument_capacity": cap}, None, "session", "2026-10-26")
    assert block["instrument_capacity"] == cap


def test_capture_continuity_stream_stock_and_core_ticks_reach_spool_tape_and_bars_together(tmp_path):
    """Capture continuity (tests/impact-always.txt): packets off the socket go spool -> sink -> ack for both tiers, the
    close compacts both to the tick tape, and a core stock's path never goes through the bars-only runtime."""
    from collector import store
    eng, clock = make(tmp_path, at(9, 15, 30))
    c = eng.collector
    seen = []

    def sink(t):
        seen.append(t.symbol)
        eng.on_tick(t)
    raw = lambda tok, ts, px, vol: {"instrument_token": tok, "last_price": px, "exchange_timestamp": ts, "volume_traded": vol,   # noqa: E731
                                    "last_traded_quantity": 1, "ohlc": {"close": 99.0}, "last_trade_time": ts}
    eng.on_held_tick(tick(at(9, 0, 31), 99.0, 900))                       # the pre-open snapshot, while warm-up holds the bar path
    c._on_tick([raw(STOCK, at(9, 15, 30), 100.0, 1000), raw(11, at(9, 15, 30), 500.0, 7000)])
    drain_now(c, sink)
    clock[0] = at(9, 16, 1)
    c._on_tick([raw(STOCK, at(9, 16, 1), 101.0, 1100), raw(11, at(9, 16, 1), 501.0, 7100)])
    drain_now(c, sink)
    assert seen == [SYM, "AAA", SYM, "AAA"] and c.spool.last_seq == 4 and c.acked_seq == 4
    assert eng.stream_stocks[STOCK].ticks == 3 and c.dropped == 0
    assert [b.c for b in eng.stream_stocks[STOCK].stack.series("1m")] == [100.0]
    c.spool.sync()
    counts = store.ParquetStore(tmp_path / "pq").compact_ticks(DAY, spool_root=tmp_path / "spool")
    assert counts == {SYM: 2, "AAA": 2}

# --- owner log Sat 14 Nov 2026: the evening list is made for the NEXT session -----------------------------------------
@pytest.mark.parametrize("now, served", [
    (datetime(2026, 11, 14, 8, 6, tzinfo=IST), date(2026, 11, 16)),    # Saturday: Monday's session
    (datetime(2026, 11, 14, 15, 18, tzinfo=IST), date(2026, 11, 16)),
    (datetime(2026, 11, 10, 10, 0, tzinfo=IST), date(2026, 11, 11)),   # the 10 Nov holiday: the next day
    (datetime(2026, 11, 7, 12, 0, tzinfo=IST), date(2026, 11, 8)),     # Saturday before the Muhurat session (Sun 8 Nov)
    (datetime(2026, 11, 13, 8, 6, tzinfo=IST), date(2026, 11, 13)),    # a trading morning: today
    (datetime(2026, 11, 13, 15, 0, tzinfo=IST), date(2026, 11, 13)),   # in session: today
    (datetime(2026, 11, 13, 18, 0, tzinfo=IST), date(2026, 11, 16)),   # after the close: the coming session
])
def test_the_session_a_start_serves_is_the_coming_one_off_market(now, served):
    import shared.session
    assert shared.session.current_or_next_session(now) == served


def test_on_a_weekend_the_list_made_for_the_next_session_is_used_with_no_fallback_warning(world, caplog):
    tmp, hist, cache, _ = world
    evening_file(tmp, ["THIN", "MIDDLE"], target=date(2026, 11, 16))
    u = load_universe(cfg(evening_list=True), tmp, cache, history_dir=hist, today=date(2026, 11, 14),
                      now=datetime(2026, 11, 14, 8, 6, tzinfo=IST))
    # old code: "stale (made for 2026-11-16, today is 2026-11-14)", the turnover rank and a WARN
    assert list(u.stream_stocks) == ["THIN", "MIDDLE"]
    assert u.stream_list == {"source": "evening", "for_day": "2026-11-16", "listed": 2}
    assert "stream_list_fallback" not in caplog.text


def test_a_trading_morning_still_wants_the_list_made_for_today(world, caplog):
    tmp, hist, cache, _ = world
    evening_file(tmp, ["THIN"], target=date(2026, 10, 27))               # made for tomorrow: stale this morning
    u = load_universe(cfg(evening_list=True), tmp, cache, history_dir=hist, today=DAY,
                      now=datetime(2026, 10, 26, 8, 6, tzinfo=IST))
    assert u.stream_list["source"] == "turnover"
    assert u.stream_list["evening_list"] == "stale (made for 2026-10-27, wanted for 2026-10-26)"
    assert "stream_list_fallback" in caplog.text
