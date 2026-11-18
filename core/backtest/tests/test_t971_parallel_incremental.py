"""T-971: the nightly backtest runs symbols in parallel and computes only the new sessions, with results identical to
the serial full run. Synthetic data root (no live data); the real engines (MODELLED, REAL_OPTION, EQUITY) run on it."""
from __future__ import annotations

import copy
import gzip
import json
import random
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import pytest

import shared.session
from shared.session import IST
from backtest.core import cli, engine, incremental as inc, load_config

FO = ["AAA", "BBB"]
STOCKS = ["AAA", "BBB", "CCC", "DDD"]


def _sessions(n: int) -> list[date]:
    holidays = shared.session.load().holidays
    out, day = [], date(2026, 3, 2)
    while len(out) < n:
        if day.weekday() < 5 and day.isoformat() not in (holidays.get(day.year) or ()):
            out.append(day)
        day += timedelta(days=1)
    return out


def _stamp(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S+0530")


def _series(symbol: str, sessions: list[date]) -> tuple[list[list], list[list]]:
    """Deterministic random walk with trending days: 5-minute candles (09:15-15:25) and daily candles."""
    rng = random.Random(sum(map(ord, symbol)) * 7919)
    price = 100.0 + rng.random() * 400
    five, daily = [], []
    for s in sessions:
        kind = rng.choice([-1, 0, 1, 1, 2])
        drift = kind * price * 0.00008                           # per bar, mostly up: breakouts and pullbacks
        burst = 2.5 if kind == 2 else 1.0                        # strong days trade more (volume confirmation)
        o = price
        hi = lo = o
        vol_day = 0
        for k in range(75):
            start = datetime.combine(s, time(9, 15), IST) + timedelta(minutes=5 * k)
            step = drift + rng.gauss(0, price * 0.0025)
            c = max(1.0, price + step)
            h = max(price, c) + abs(rng.gauss(0, price * 0.001))
            l_ = min(price, c) - abs(rng.gauss(0, price * 0.001))
            v = int((1000 + rng.random() * 4000 + (3000 if k < 6 else 0)) * 20 * burst)   # > the 5 Cr turnover floor
            five.append([_stamp(start), round(price, 2), round(h, 2), round(l_, 2), round(c, 2), v])
            hi, lo, vol_day, price = max(hi, h), min(lo, l_), vol_day + v, c
        daily.append([_stamp(datetime.combine(s, time(0, 0), IST)), round(o, 2), round(hi, 2), round(lo, 2),
                      round(price, 2), vol_day])
    return five, daily


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _root(root: Path, sessions: list[date]) -> None:
    for symbol in sorted(set(STOCKS) | {"NIFTY 50"}):
        five, daily = _series(symbol, sessions)
        _write(root / "backtest" / "5minute" / f"{symbol.replace(' ', '_')}.json", {"candles": five})
        _write(root / "backtest" / "day" / f"{symbol.replace(' ', '_')}.json", {"candles": daily})
    rows = [{"tradingsymbol": f"{u}26DEC100CE", "instrument_token": 1000 + i, "name": u, "expiry": "2026-12-29",
             "strike": 100.0, "option_type": "CE", "lot_size": 50} for i, u in enumerate(FO)]
    _write(root / "catalogue" / "nfo_options.json", {"fetched_at": "2026-01-01T00:00:00+00:00", "rows": rows})
    _write(root / "catalogue" / "nifty_total_market.json",
           {"fetched_at": "2026-01-01T00:00:00+00:00",
            "rows": [{"symbol": s, "industry": "Test"} for s in STOCKS]})


def _config(**parallel) -> dict:
    config = copy.deepcopy(load_config())
    config["engine"]["underlying_intervals"] = ["5minute"]
    # the fixture's equity universe is its total-market catalogue (it holds no fo_eod store; T-4128 tests that one)
    config["engine"]["equity"]["universe"] = "total_market"
    config["parallel"] = {**(config.get("parallel") or {}), **parallel}
    return config


def _run(config: dict, root: Path, **kw):
    regime_rows, rejected, gaps, summary = [], [], [], {}
    trades = engine.run(config, root, None, None, None, None, regime_rows, rejected, gaps, summary=summary, **kw)
    canon = lambda rows: [json.dumps(r, sort_keys=False, separators=(",", ":"), default=str) for r in rows]
    return {"trades": canon(trades), "rejected": canon(rejected), "gaps": canon(gaps),
            "regime": canon(regime_rows)}, summary


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    sessions = _sessions(110)
    root = tmp_path_factory.mktemp("t971")
    _root(root, sessions)
    return root, sessions


@pytest.fixture(autouse=True)
def _universe(monkeypatch):
    """The fixture's F&O universe is the catalogue; the equity universe is the total-market catalogue."""
    monkeypatch.delenv(inc.WORKERS_ENV, raising=False)


def test_parallel_merge_is_byte_identical_to_the_serial_run(data):
    root, _ = data
    config = _config()
    serial, s1 = _run(config, root, workers=1, incremental=False)
    parallel, s2 = _run(config, root, workers=3, incremental=False)
    assert s1["workers"] == 1 and s2["workers"] == 3
    assert serial["trades"], "the fixture must produce trades, or the equality proves nothing"
    layers = {json.loads(t)["layer"] for t in serial["trades"]}
    assert {"MODELLED", "EQUITY"} <= layers
    assert parallel == serial
    # order is the serial order: F&O underlyings in universe order, then the stocks
    symbols = [(json.loads(t)["layer"] != "EQUITY", json.loads(t)["symbol"]) for t in serial["trades"]]
    fo_part = [s for is_fo, s in symbols if is_fo]
    assert fo_part == sorted(fo_part)


def test_incremental_after_one_new_session_equals_the_full_run_and_computes_only_the_tail(tmp_path, data):
    _, sessions = data
    root = tmp_path / "root"
    _root(root, sessions[:-1])                       # last night: the newest session is not fetched yet
    config = _config()
    _, first = _run(config, root, workers=2, incremental=True)
    assert first["subunits"].get("FULL:MISSING")       # first night: nothing stored, everything computed
    _root(root, sessions)                            # tonight's fetch appended one session
    tonight, second = _run(config, root, workers=2, incremental=True)
    full, third = _run(config, root, workers=1, incremental=True, full=True)
    assert tonight == full
    assert third["subunits"] == {"FULL:FULL_REQUESTED": len(FO) + len(STOCKS), "FULL:ALWAYS_FULL": len(FO)}
    resumed = second["subunits"].get("INCREMENTAL:RESUMED", 0)
    assert resumed == len(FO) + len(STOCKS)          # every MODELLED / EQUITY sub-unit resumed
    # only the tail was computed: a few sessions per sub-unit instead of all 110
    assert second["computed_sessions"] <= 6 * resumed
    assert third["computed_sessions"] == third["sessions"]


def test_a_code_or_settings_change_forces_a_full_recompute(tmp_path, data, monkeypatch):
    _, sessions = data
    root = tmp_path / "root"
    _root(root, sessions)
    config = _config()
    baseline, _ = _run(config, root, workers=1, incremental=True)
    real_key = inc.store_key
    # T-3481: a shared code or settings change (the shared part of the key) recomputes every sub-unit
    monkeypatch.setattr(inc, "store_key", lambda cfg: {**real_key(cfg), "key": "another-version",
                                                       "shared": "another-version"})
    again, summary = _run(config, root, workers=1, incremental=True)
    assert again == baseline
    assert set(summary["subunits"]) <= {"FULL:VERSION_CHANGED", "FULL:ALWAYS_FULL"}
    assert summary["subunits"]["FULL:VERSION_CHANGED"] == len(FO) + len(STOCKS)


def test_a_corrupt_store_record_is_a_full_recompute_of_that_symbol_only(tmp_path, data):
    _, sessions = data
    root = tmp_path / "root"
    _root(root, sessions)
    config = _config()
    baseline, _ = _run(config, root, workers=1, incremental=True)
    store = inc.UnitStore(inc.store_dir(root, config), inc.store_key(config))
    path = store.path("EQUITY", "15minute", "CCC")
    assert path.is_file()
    path.write_bytes(b"not gzip")
    again, summary = _run(config, root, workers=1, incremental=True)
    assert again == baseline
    assert summary["subunits"]["FULL:CORRUPT"] == 1
    with gzip.open(path, "rt", encoding="utf-8") as handle:     # rewritten, readable again
        assert json.load(handle)["unit"] == ["EQUITY", "15minute", "CCC"]


def test_changed_history_before_the_resume_point_recomputes_that_symbol(tmp_path, data):
    _, sessions = data
    root = tmp_path / "root"
    _root(root, sessions)
    config = _config()
    _run(config, root, workers=1, incremental=True)
    path = root / "backtest" / "5minute" / "DDD.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["candles"][10][2] = round(payload["candles"][10][2] * 1.2, 2)    # a backfill rewrote an old bar's high
    path.write_text(json.dumps(payload), encoding="utf-8")
    tonight, summary = _run(config, root, workers=1, incremental=True)
    full, _ = _run(config, root, workers=1, incremental=False)
    assert tonight == full
    assert summary["subunits"]["FULL:INPUTS_CHANGED"] == 1        # DDD's equity sub-unit only


def test_resume_point_waits_for_open_horizons_and_open_ideas():
    s = _sessions(6)
    iso = [d.isoformat() for d in s]
    trades = [{"horizon_end": iso[1], "horizon_complete": True},     # S0..S1: final from S2
              {"horizon_end": iso[4], "horizon_complete": True}]     # S3..S4: R in (S3, S4] is not allowed
    assert inc.resume_point(s, trades, [iso[0], iso[3]], []) == s[5]
    trades.append({"horizon_end": iso[5], "horizon_complete": False})   # S5 open: R <= S5
    assert inc.resume_point(s, trades, [iso[0], iso[3], iso[5]], []) == s[5]
    assert inc.resume_point(s, trades[:2], [iso[0], iso[3]], [(iso[2], None)]) == s[2]   # idea open since S2
    assert inc.resume_point(s, [], [], [(iso[0], iso[5])]) == s[0]       # open the whole time: keep nothing
    assert inc.resume_point([], [], [], []) is None


def test_worker_count_bounds(monkeypatch):
    weekend = datetime(2026, 10, 17, 18, 0, tzinfo=timezone.utc)
    market = datetime(2026, 10, 15, 5, 0, tzinfo=timezone.utc)          # Thursday 10:30 IST
    cfg = _config(workers=0, max_workers=4)
    assert inc.worker_count(cfg, weekend, cpus=4) == 3                  # min(4, CPUs - 1)
    assert inc.worker_count(cfg, weekend, cpus=16) == 4
    assert inc.worker_count(cfg, weekend, cpus=1) == 1
    assert inc.worker_count(cfg, weekend, cpus=4, requested=16) == 4     # never more than the CPUs
    assert inc.worker_count(cfg, market, cpus=4) == 2                   # half the CPUs in market hours
    assert inc.worker_count(cfg, market, cpus=16, requested=12) == 8
    monkeypatch.setenv(inc.WORKERS_ENV, "2")
    assert inc.worker_count(cfg, weekend, cpus=8) == 2
    assert inc.worker_count(_config(workers=5), weekend, cpus=8) == 2    # env wins over the config
    monkeypatch.delenv(inc.WORKERS_ENV)
    assert inc.worker_count(_config(workers=5), weekend, cpus=8) == 5


def test_effective_cpus_follows_the_container_quota(tmp_path):
    (tmp_path / "cpu.max").write_text("400000 100000\n")
    assert inc.effective_cpus(cgroup_root=tmp_path, available=16) == 4
    (tmp_path / "cpu.max").write_text("max 100000\n")
    assert inc.effective_cpus(cgroup_root=tmp_path, available=16) == 16
    assert inc.effective_cpus(cgroup_root=tmp_path / "missing", available=3) == 3


def test_rejected_candidates_stream_per_symbol_never_as_one_all_symbols_list(tmp_path, data):
    root, _ = data
    config = _config()
    calls = []

    class Sink:
        def extend_serialized(self, lines):
            calls.append(list(lines))

    trades = engine.run(config, root, None, None, None, None, [], Sink(), [], workers=2, incremental=False)
    assert trades
    assert len(calls) == len(FO) + len(STOCKS)        # one hand-over per symbol unit, in order
    with cli.RejectedWriter(tmp_path / "rejected.jsonl") as writer:
        for lines in calls:
            writer.extend_serialized(lines)
    written = (tmp_path / "rejected.jsonl").read_text(encoding="utf-8").splitlines()
    assert written == [line for lines in calls for line in lines]


def test_cli_run_streams_the_artifacts_and_reports_the_compute(tmp_path, data, monkeypatch):
    _, sessions = data
    root = tmp_path / "root"
    _root(root, sessions)
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(root))
    monkeypatch.setenv("BATCH_RESULT_FILE", str(tmp_path / "result.json"))
    assert cli.main(["run", "--workers", "2"]) == 0
    first = (root / "backtest" / "rejected_candidates.jsonl").read_bytes()
    trades = (root / "backtest" / "trades.jsonl").read_bytes()
    assert trades and not (root / "backtest" / "rejected_candidates.jsonl.tmp").exists()
    detail = json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))["detail"]
    assert "compute" in detail and "2 worker(s)" in detail and "FULL:MISSING" in detail
    assert cli.main(["run", "--workers", "1"]) == 0                 # the next night: resumed, same artifacts
    assert (root / "backtest" / "rejected_candidates.jsonl").read_bytes() == first
    assert (root / "backtest" / "trades.jsonl").read_bytes() == trades
    assert "INCREMENTAL:RESUMED" in json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))["detail"]


def test_modelled_tokens_are_stable_across_processes():
    a = engine.modelled_token("AAA26DEC100CE", date(2026, 10, 15))
    assert a == engine.modelled_token("AAA26DEC100CE", date(2026, 10, 15)) and 0 < a < 10 ** 9
    assert a != engine.modelled_token("AAA26DEC100CE", date(2026, 10, 16))


def test_snapshot_index_matches_the_reference_lookup(tmp_path):
    from backtest.core.data import snapshot_path_as_of
    from backtest.tools.catalogue import _snapshot_as_of
    folder = tmp_path / "catalogue"
    (folder / "snapshots").mkdir(parents=True)
    for stamp in ("2026-10-14T21:31:22+00:00", "2026-10-15T11:44:49+00:00"):
        name = f"nfo_options_{stamp[:10].replace('-', '')}.json"
        (folder / "snapshots" / name).write_text(json.dumps({"fetched_at": stamp, "rows": [{"n": stamp}]}))
    (folder / "nfo_options.json").write_text(json.dumps({"fetched_at": "2026-10-16T10:32:32+00:00", "rows": []}))
    (folder / "snapshots" / "nfo_options_broken.json").write_text("{")
    for cutoff in ("2026-10-14T09:15:00+05:30", "2026-10-15T09:15:00+05:30", "2026-10-16T09:15:00+05:30",
                   "2026-10-16T16:15:00+05:30", "2026-10-19T09:15:00+05:30"):
        at = datetime.fromisoformat(cutoff)
        path = snapshot_path_as_of(at, folder)
        expected = _snapshot_as_of(at, folder)
        assert (json.loads(path.read_text()) if path else None) == expected
