"""T-3291 (owner 10 Nov 2026: "make sure we never ever miss storing those details going forward, so the backtest can be
done successfully"): the options lane's contracts are captured. SYNTHETIC fixtures; a fake Kite client, no network.
Fails on the code before T-3291:

1. the live lane follows every contract it picked or watches and reads their quotes again at every close (taped);
2. the after-close signal_contracts job also fetches the lane's own picks (option_lane_log), and a coverage check names
   any contract Kite could still serve that is not stored (one System warning);
   the watch_band job stores the band of contracts the lane COULD have picked (chooser's expiry, the day's low-high
   plus 3 strikes each side, CE and PE), once per contract for all its sessions, skipping stored and expired ones;
3. the nightly volume backup keeps universe/options_minute whole and no retention rule prunes it.
"""
from __future__ import annotations

import asyncio
import gzip
import json
import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import yaml

import shared.session
from backtest.tools import fetch_signal_contracts as signal_tool
from backtest.tools import fetch_watch_band as band_tool
from ideas.clock import IST
from ideas.ideas import liquidity
from ideas.ideas.option_lane.live import LiveLane
from shared.contracts.ideas_params import load_params
from ideas.ideas.store import IdeaStore
from jobs.jobs import load_settings

CORE = Path(__file__).resolve().parents[2]
REPO = CORE.parent
SESSION = date(2026, 11, 6)
CANDLES = [[f"2026-11-06T09:{15 + i}:00+0530", 5, 5.2, 4.9, 5.1, 100] for i in range(3)]


class Client:
    def __init__(self):
        self.asked = []

    async def get(self, url, headers=None, params=None):
        self.asked.append((int(url.split("/historical/")[1].split("/")[0]), dict(params or {})))
        return httpx.Response(200, json={"provider": "KITE", "candles": CANDLES}, request=httpx.Request("GET", url))

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


# ------------------------------------------------------------------------------------------- 1. live: taped all session
def test_the_live_lane_follows_its_picked_and_watched_contracts_and_reads_them_at_every_close(monkeypatch):
    asked = []

    async def prefetch(contracts, background=False, **_):
        asked.append(([c["tradingsymbol"] for c in contracts], background))
        return {}
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", prefetch)
    now = datetime(2026, 11, 6, 10, 0, tzinfo=IST)
    lane = LiveLane(SimpleNamespace(clock=lambda: now, state={}))

    async def two_closes():
        lane.follow([{"tradingsymbol": "NIFTY26N1025500CE"}, {"tradingsymbol": "TCS26NOV3000PE"}])
        lane.follow([{"tradingsymbol": "NIFTY26N1025500CE"}])          # once only
        await lane.keep_taped()
        await lane.keep_taped()
    asyncio.run(two_closes())
    assert asked == [(["NIFTY26N1025500CE", "TCS26NOV3000PE"], True)] * 2
    lane.service = SimpleNamespace(clock=lambda: now + timedelta(days=1), state={})
    lane.follow([{"tradingsymbol": "INFY26NOV1500CE"}])                 # a new day starts a new list
    assert [k[1] for k in lane.followed] == ["INFY26NOV1500CE"]


# ------------------------------------------------------------------------------------------- 2a. signal_contracts + lane
def _lane_db(tmp_path: Path) -> Path:
    db = tmp_path / "orchestrator.sqlite3"
    store = IdeaStore(db, "LIVE")
    store.initialize()
    with store.connect() as conn:
        for i, (name, state, day) in enumerate([("RELIANCE26NOV1520CE", "REFUSED", "2026-11-06"),
                                                ("TCS26NOV3000PE", "RETRY", "2026-11-06"),
                                                ("INFY26NOV1500CE", "ALERTED", "2026-11-05")]):
            conn.execute("INSERT INTO option_lane_log (mode, session, trigger_id, state, failed_check, words, source,"
                         " family, symbol, side, level, bar_close_at, fired_at, delay_s, tradingsymbol) VALUES"
                         " ('LIVE',?,?,?,NULL,'w','my_strategy','F','X','CE',NULL,?,?,1.0,?)",
                         (day, f"t{i}", state, f"{day}T10:00:00+05:30", f"{day}T10:00:05+05:30", name))
    return db


def test_the_lanes_own_picks_are_named_whatever_it_decided(tmp_path):
    named = signal_tool.named_contracts(_lane_db(tmp_path), SESSION)
    assert set(named) == {"RELIANCE26NOV1520CE", "TCS26NOV3000PE"}         # not the 5 Nov one


def test_the_coverage_check_names_what_kite_could_still_serve_and_warns_once(tmp_path, caplog):
    out = tmp_path / "o"
    out.mkdir()
    (out / "STORED26NOV100CE.json").write_text(json.dumps({"candles": [CANDLES[0]]}), encoding="utf-8")
    named = {"STORED26NOV100CE": {}, "LOST26NOV100CE": {}, "OLD26OCT100CE": {"expiry": "2026-10-28"}}
    left = signal_tool.missing(SESSION, named, out, {}, SESSION)
    assert left == ["LOST26NOV100CE"]                                     # stored and expired ones are not missing
    with caplog.at_level(logging.WARNING):
        signal_tool.warn_missing(SESSION, left, "signal_contracts")
        signal_tool.warn_missing(SESSION, [], "signal_contracts")
    warned = [r.getMessage() for r in caplog.records if "option_capture_missing" in r.getMessage()]
    assert warned == ["option_capture_missing session=2026-11-06 source=signal_contracts count=1 contracts=LOST26NOV100CE"]


# ------------------------------------------------------------------------------------------- 2b. the watch band
def _listing(state: Path, day: date, rows: list[tuple]) -> None:
    lines = ["instrument_token,tradingsymbol,name,expiry,strike,lot_size,instrument_type"]
    lines += [",".join(str(x) for x in r) for r in rows]
    with gzip.open(state / f"instruments-NFO-{day.isoformat()}.csv.gz", "wt", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def _nifty_day(data: Path, day: date, low: float, high: float) -> None:
    folder = data / "minute_history" / "minute"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "NIFTY_50.json"
    old = json.loads(path.read_text(encoding="utf-8"))["candles"] if path.exists() else []
    opened = shared.session.session_open_at(day)
    rows = [[(opened + timedelta(minutes=i)).isoformat(), p, p + 1, p - 1, p, 0]
            for i, p in enumerate((low + 1, high - 1, (low + high) / 2))]
    path.write_text(json.dumps({"candles": old + rows}), encoding="utf-8")


def _band_fixture(tmp_path: Path, days: list[date]):
    state, data, out = tmp_path / "insight", tmp_path / "data", tmp_path / "data" / "universe" / "options_minute"
    state.mkdir()
    out.mkdir(parents=True)
    rows = []
    for k, strike in enumerate(range(25000, 26050, 50)):
        for kind in ("CE", "PE"):
            rows.append((1000 + 2 * k + (kind == "PE"), f"NIFTY26NOV{strike}{kind}", "NIFTY", "2026-11-24", strike, 75, kind))
            rows.append((5000 + 2 * k + (kind == "PE"), f"NIFTY26N10{strike}{kind}", "NIFTY", "2026-11-10", strike, 75, kind))
    for day in days:
        _listing(state, day, rows)
        _nifty_day(data, day, 25410.0, 25540.0)
    params = {**load_params(), "option_lane": {**load_params()["option_lane"], "index_roots": ["NIFTY", "BANKNIFTY"]}}
    return state, data, out, params


def test_the_band_is_the_days_range_plus_three_listed_strikes_each_side():
    chain = [band_tool.Listed(f"X{s}", s, "X", SESSION, float(s), "CE", 1) for s in range(100, 200, 10)]
    got = sorted(c.strike for c in band_tool.band(chain, 131.0, 152.0, 3))
    assert got == [110.0, 120.0, 130.0, 140.0, 150.0, 160.0, 170.0, 180.0]
    between = sorted(c.strike for c in band_tool.band(chain, 141.0, 143.0, 1))   # moved between two strikes
    assert between == [130.0, 140.0, 150.0, 160.0]


def test_the_watch_band_plans_the_choosers_expiry_both_sides_and_skips_stored_and_expired(tmp_path):
    state, data, out, params = _band_fixture(tmp_path, [SESSION])
    (out / "NIFTY26NOV25500CE.json").write_text(json.dumps({"candles": [CANDLES[0]]}), encoding="utf-8")
    planned = band_tool.plan([SESSION], tmp_path / "none.sqlite3", out, SESSION, state=state, data_root=data,
                             my_strategies=False, params=params)
    names = set(planned["todo"])
    # the 10 Nov weekly has fewer than options.min_sessions_to_expiry sessions left on 6 Nov: the chooser takes 24 Nov
    assert all(n.startswith("NIFTY26NOV") for n in names)
    strikes = sorted({int(n[10:15]) for n in names})
    assert strikes == list(range(25300, 25700, 50))                   # 25410-25540 inside, 3 listed strikes each side
    assert {n[-2:] for n in names} == {"CE", "PE"} and "NIFTY26NOV25500CE" not in names
    assert planned["counts"]["already"] == 1 and "2026-11-06 BANKNIFTY: no listed option" in planned["notes"]
    later = band_tool.plan([SESSION], tmp_path / "none.sqlite3", out, date(2026, 11, 25), state=state, data_root=data,
                           my_strategies=False, params=params)
    assert later["todo"] == {} and later["counts"]["expired"] == later["counts"]["contracts"] > 0   # Kite has no history


def test_the_watch_band_asks_once_per_contract_for_all_its_sessions_labelled_after_the_session(tmp_path):
    second = date(2026, 11, 9)
    state, data, out, params = _band_fixture(tmp_path, [SESSION, second])
    planned = band_tool.plan([SESSION, second], tmp_path / "none.sqlite3", out, SESSION, state=state, data_root=data,
                             my_strategies=False, params=params)
    some = dict(list(sorted(planned["todo"].items()))[:2])
    assert all(item["sessions"] == ["2026-11-06", "2026-11-09"] for item in some.values())
    client = Client()
    asked_at = datetime(2026, 11, 10, 20, 0, tzinfo=IST)               # a fixed clock: 9 Nov has settled
    tally = asyncio.run(band_tool.fetch_all(some, out, client_factory=lambda: client, now=asked_at))
    assert tally == {"written": 2, "empty": 0, "failed": 0} and len(client.asked) == 2
    stored = json.loads((out / f"{sorted(some)[0]}.json").read_text(encoding="utf-8"))
    assert stored["capture"] == "FETCHED_AFTER_SESSION" and stored["from"] == "2026-11-06" and stored["to"] == "2026-11-09"
    # the fake candles cover 6 Nov only: asked before 9 Nov was final, 9 Nov is still missing and the coverage check
    # says so; once final, Kite's empty answer for it is recorded (history_gaps) and it is never asked again
    assert band_tool.still_missing(some, out, datetime(2026, 11, 9, 11, 0, tzinfo=IST)) == sorted(some)
    assert band_tool.still_missing(some, out, asked_at) == []


def test_watch_band_runs_in_the_after_close_chain_after_signal_contracts_before_the_archive():
    jobs = {j.name: j for j in load_settings(CORE / "config" / "batches.yaml").jobs}
    names = list(jobs)
    assert names.index("signal_contracts") < names.index("watch_band") < names.index("kite_archive")
    job = jobs["watch_band"]
    assert job.module == "backtest.tools.fetch_watch_band" and job.kite_heavy and job.require_output
    registry = yaml.safe_load((CORE / "config" / "settings_registry.yaml").read_text(encoding="utf-8"))
    declared = next(e for e in registry["settings"] if e.get("id") == "ops.batch_jobs")["default"]
    assert "watch_band" in [j["name"] for j in declared]


# ------------------------------------------------------------------------------------------- 3. kept
def test_the_backup_keeps_option_minute_bars_whole_and_nothing_prunes_them():
    volumes = json.loads((REPO / "deploy" / "docker" / "data-volumes.json").read_text(encoding="utf-8"))["volumes"]
    replay = next(v for v in volumes if v["key"] == "replay-data")
    assert replay.get("copy", True) is not False and not any("options_minute" in e or "universe" in e
                                                            for e in replay["exclude"])
    stores = json.loads((CORE / "config" / "storage_stores.json").read_text(encoding="utf-8"))["stores"]
    bars = next(s for s in stores if s["id"] == "option-minute-bars")
    assert "universe/options_minute/**" in bars["paths"] and bars["retention"]["kept"] == "forever"
    assert (bars.get("snapshot") or {}).get("excluded") is not True
    from data_backup.snapshot import SKIPPED_DIRS, cache_exclusions
    assert not any("options_minute" in p for p in cache_exclusions()) and "replay-data" not in SKIPPED_DIRS
