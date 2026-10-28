"""T-1738 / T-1739 (audit 24 Oct, docs/designs/backtest-data-freshness.md P1 and P2).

T-1738: the Backtest page said "current (through Fri 23 Oct)" from the run's finish time while the index 5-minute bars
and the option ladder stopped at Thu 22 Oct and the index 1-minute bars of 23 Oct were short. Each gate run now records
which session each data layer holds (replay_lab.backtest.coverage) and the freshness read says PARTIAL with one line.

T-1739: a dead Kite login (market-data 503 TOKEN_EXPIRED / not logged in) or an unreachable market-data was counted as
one failure per symbol and the run ended COMPLETE (exit 0). Now the first such answer stops the run with one reason.

Fixture data only (SIMULATED candles in a temporary data root); no Kite, no network, no orders.
"""
from __future__ import annotations

import asyncio
import copy
import gzip
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from orchestrator.ideas.series import IST
from replay_lab.backtest import coverage, load_config
from replay_lab.backtest import data as bt_data

CONFIG = load_config()
THU, FRI = "2026-10-22", "2026-10-23"


def _bars(day: str, count: int, step_minutes: int) -> list[list]:
    start = datetime.fromisoformat(f"{day}T09:15:00+05:30")
    return [[(start + timedelta(minutes=i * step_minutes)).strftime("%Y-%m-%dT%H:%M:%S+0530"), 1, 2, 0.5, 1.5, 10]
            for i in range(count)]


def _plain(root: Path, rel: str, rows: list[list]) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"candles": rows}), encoding="utf-8")


def _partition(root: Path, rel_dir: str, rows: list[list]) -> None:
    path = root / rel_dir / "2026.json.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump({"year": 2026, "candles": rows}, handle)


def _config() -> dict:
    config = copy.deepcopy(CONFIG)
    config["fetch"]["universes"] = {"day": ["fo", "vix"], "5minute": ["fo"], "minute": ["fo"]}
    config["fetch"]["index_symbols"] = {"NIFTY": "NIFTY 50"}
    return config


def _catalogue(root: Path) -> None:
    rows = [{"tradingsymbol": f"{n}26OCT100CE", "instrument_token": i + 1, "name": n, "expiry": "2026-10-27",
             "strike": 100.0, "option_type": "CE", "lot_size": 50} for i, n in enumerate(("NIFTY", "AAA"))]
    (root / "catalogue").mkdir(parents=True)
    (root / "catalogue" / "nfo_options.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")


def fixture_23_oct(root: Path) -> None:
    """The 24 Oct morning on the live machine, in small: the evening Kite jobs brought Fri 23 Oct for stocks and daily
    bars, the night fetch failed, so the index 5-minute bars, INDIA VIX and the option ladder stop at Thu 22 Oct and the
    evening cache's index minutes of 23 Oct stop at 15:14 (360 bars, 375 on 22 Oct)."""
    _catalogue(root)
    for symbol in ("NIFTY 50", "AAA"):
        _plain(root, f"universe/day/{symbol}.json", _bars(THU, 1, 0) + _bars(FRI, 1, 0))
    _partition(root, "backtest/day/INDIA_VIX", _bars("2026-10-21", 1, 0) + _bars(THU, 1, 0))
    _partition(root, "backtest/5minute/NIFTY_50", _bars("2026-10-21", 75, 5) + _bars(THU, 75, 5))
    _plain(root, "universe/5minute/AAA.json", _bars(THU, 72, 5) + _bars(FRI, 72, 5))
    _partition(root, "backtest/minute/NIFTY_50", _bars("2026-10-21", 375, 1) + _bars(THU, 375, 1))
    _plain(root, "minute_history/minute/NIFTY_50.json", _bars(THU, 375, 1) + _bars(FRI, 360, 1))
    _plain(root, "minute_history/minute/AAA.json", _bars(THU, 360, 1) + _bars(FRI, 360, 1))
    _plain(root, "backtest/options_minute/NIFTY26OCT100CE.json", _bars(THU, 375, 1))
    _plain(root, "universe/options_minute/NIFTY26OCT105CE.json", _bars(FRI, 375, 1))


# ── T-1738: the record of which session each layer holds ──────────────────────────────────────────────────────────

def test_coverage_names_the_layers_that_stop_at_22_oct(tmp_path):
    fixture_23_oct(tmp_path)
    record = coverage.build(tmp_path, _config())
    layers = record["layers"]
    assert record["newest_session"] == FRI and record["as_of_session"] == THU
    assert layers["index_5minute"]["as_of_session"] == THU and layers["index_5minute"]["sources"]["backtest"][
        "source"] == coverage.KITE_HISTORICAL
    assert layers["stock_5minute"]["as_of_session"] == FRI
    assert layers["stock_5minute"]["sources"]["universe"]["source"] == coverage.KITE_REPLAY_CACHE
    assert layers["stock_15minute"]["as_of_session"] == FRI
    assert layers["index_day"]["as_of_session"] == FRI and layers["stock_day"]["as_of_session"] == FRI
    assert layers["vix_day"]["as_of_session"] == THU
    # the evening cache's index minutes of 23 Oct are short: 360 bars after 375
    assert layers["index_minute"]["as_of_session"] == FRI
    assert layers["index_minute"]["partial"]["series"] == [
        {"symbol": "NIFTY 50", "session": FRI, "bars": 360, "expected": 375}]
    assert layers["stock_5minute"]["partial"]["count"] == 0
    # options: the backtest's strike ladder holds 22 Oct; the evening idea contracts are a newer second source
    assert layers["options"]["as_of_session"] == THU and layers["options"]["newest_session"] == FRI
    assert layers["options"]["sources"]["universe"]["newest_session"] == FRI


def test_stock_layers_take_the_session_most_series_hold_and_list_the_ones_behind(tmp_path):
    root = tmp_path
    for symbol in ("AAA", "BBB", "CCC"):
        _plain(root, f"universe/5minute/{symbol}.json", _bars(THU, 72, 5))
    _plain(root, "universe/5minute/AAA.json", _bars(THU, 72, 5) + _bars(FRI, 72, 5))
    cache = bt_data.Cache(root, _config())
    summaries = {s: coverage._summary(coverage.series_sessions(cache, "5minute", s)) for s in ("AAA", "BBB", "CCC")}
    layer = coverage._layer("stock 5-minute bars", "5minute", "median", summaries, {})
    assert layer["newest_session"] == FRI and layer["as_of_session"] == THU
    assert layer["behind"] == {"count": 2, "names": ["BBB", "CCC"]}
    index = coverage._layer("index 5-minute bars", "5minute", "all", summaries, {})
    assert index["as_of_session"] == THU


def test_t2124_record_holds_each_layers_recent_sessions_and_first_session(tmp_path):
    """T-2124: System > Data collection finds a missing session in the last 20 from the record. Before, each series
    kept its newest two sessions only, so a hole on Tue 20 Oct (stock 5-minute bars of BBB and CCC) was invisible."""
    days = ["2026-10-15", "2026-10-16", "2026-10-19", "2026-10-20", "2026-10-21", THU, FRI]
    _plain(tmp_path, "universe/5minute/AAA.json", [r for d in days for r in _bars(d, 75, 5)])
    for symbol in ("BBB", "CCC"):
        _plain(tmp_path, f"universe/5minute/{symbol}.json", [r for d in days if d != "2026-10-20" for r in _bars(d, 75, 5)])
    _partition(tmp_path, "backtest/day/INDIA_VIX", [r for d in days for r in _bars(d, 1, 0)])
    _plain(tmp_path, "backtest/options_minute/NIFTY26OCT100CE.json", _bars(THU, 375, 1) + _bars(FRI, 375, 1))
    _catalogue(tmp_path)
    config = _config()
    config["fetch"]["universes"]["5minute"] = ["fo"]
    cache = bt_data.Cache(tmp_path, config)
    per = {s: coverage.series_sessions(cache, "5minute", s, coverage.RECENT_SESSIONS) for s in ("AAA", "BBB", "CCC")}
    recent = coverage._recent(per)
    assert recent["2026-10-20"] == 1 and recent["2026-10-21"] == 3 and recent["2026-10-15"] == 3
    assert coverage.series_first(cache, "5minute", "AAA") == "2026-10-15"
    record = coverage.build(tmp_path, config)
    vix = record["layers"]["vix_day"]
    assert vix["first_session"] == "2026-10-15" and sorted(vix["recent_sessions"]) == sorted(days)
    options = record["layers"]["options"]
    assert options["recent_sessions"] == {FRI: 1, THU: 1} and options["first_session"] == THU
    # the older reader (recorded.py, the newest-two rule) is unchanged
    assert [d for d, _ in coverage.series_sessions(cache, "5minute", "BBB")["universe"]] == [FRI, THU]


def test_the_tail_read_equals_a_full_read(tmp_path):
    rows = _bars("2026-10-20", 375, 1) + _bars("2026-10-21", 375, 1) + _bars(THU, 375, 1) + _bars(FRI, 200, 1)
    _plain(tmp_path, "x.json", rows)
    assert coverage.tail_sessions(tmp_path / "x.json") == [(FRI, 200), (THU, 375)]
    assert coverage.tail_sessions(tmp_path / "x.json", keep=3) == [(FRI, 200), (THU, 375), ("2026-10-21", 375)]
    _partition(tmp_path, "p", rows)
    assert coverage.tail_sessions(tmp_path / "p" / "2026.json.gz") == [(FRI, 200), (THU, 375)]


# ── T-1738: the freshness read the Backtest page shows ────────────────────────────────────────────────────────────

def _run(started: str = "2026-10-23T20:30:00+00:00") -> dict:
    # a COMPLETE gate run of the night after Fri 23 Oct (02:00-03:00 IST on Sat 24 Oct)
    return {"run_id": "r1", "status": "COMPLETE", "started_at": started, "finished_at": "2026-10-23T21:30:00+00:00",
            "as_of": None}


def _record(root: Path) -> dict:
    record = coverage.build(root, _config())
    path = coverage.path(root, _config())
    coverage.write(record, path)
    # written when that run's gate cache was complete (fixed time: no wall clock in the comparison)
    return {**coverage.read(path), "written_at": "2026-10-23T21:31:00+00:00"}


def _assess(record, run=None):
    from orchestrator import backtest_freshness as bf
    now = datetime(2026, 10, 24, 14, 0, tzinfo=IST)
    return bf.assess(now=now, expected=date(2026, 10, 23), latest_complete=run or _run(), latest_any=None,
                     state={}, coverage=record)


def test_the_page_never_says_current_while_index_5minute_and_options_stop_at_22_oct(tmp_path):
    fixture_23_oct(tmp_path)
    v = _assess(_record(tmp_path))
    # before T-1738: state CURRENT, "Backtest results are current (through Fri 23 Oct 2026)."
    assert v["state"] == "PARTIAL" and v["stale"] is True
    assert v["covered_through"] == FRI
    line = v["data_coverage"]["line"]
    assert line.startswith("Fri 23 Oct for index daily bars, stock daily bars, stock 5-minute bars, stock 15-minute "
                           "bars and index 1-minute bars")
    assert "INDIA VIX, index 5-minute bars and option prices only to Thu 22 Oct" in line
    assert "index 1-minute bars of Fri 23 Oct are short (NIFTY 50 360 of 375 bars)" in line
    assert v["message"].startswith(f"Backtest results are partial: {line}.")
    assert "current" not in v["message"]
    behind = {row["layer"] for row in v["data_coverage"]["behind"]}
    assert behind == {"vix_day", "index_5minute", "options", "index_minute"}


def test_every_layer_holding_the_newest_session_in_full_is_current(tmp_path):
    fixture_23_oct(tmp_path)
    _partition(tmp_path, "backtest/day/INDIA_VIX", _bars(THU, 1, 0) + _bars(FRI, 1, 0))
    _partition(tmp_path, "backtest/5minute/NIFTY_50", _bars(THU, 75, 5) + _bars(FRI, 75, 5))
    _partition(tmp_path, "backtest/minute/NIFTY_50", _bars(THU, 375, 1) + _bars(FRI, 375, 1))
    _plain(tmp_path, "backtest/options_minute/NIFTY26OCT100CE.json", _bars(THU, 375, 1) + _bars(FRI, 375, 1))
    v = _assess(_record(tmp_path))
    assert v["state"] == "CURRENT" and v["stale"] is False and v["data_coverage"]["line"] is None
    assert v["message"] == "Backtest results are current (through Fri 23 Oct 2026)."


def test_data_older_than_the_run_date_moves_the_covered_session_back(tmp_path):
    _catalogue(tmp_path)
    _plain(tmp_path, "universe/day/AAA.json", _bars(THU, 1, 0))
    v = _assess(_record(tmp_path))
    assert v["covered_through"] == THU and v["run_covered_through"] == FRI
    assert v["state"] == "STALE"
    assert v["message"].startswith("Backtest results hold data only to Thu 22 Oct 2026: the data for Fri 23 Oct 2026 "
                                   "did not reach the backtest")


def test_a_record_from_an_older_run_or_none_is_never_used_and_said_so(tmp_path):
    fixture_23_oct(tmp_path)
    record = _record(tmp_path)
    later_run = _run(started="2026-10-23T22:00:00+00:00")
    v = _assess(record, run=later_run)       # written before this run started: describes another run
    assert v["data_coverage"] is None and v["state"] == "CURRENT"
    assert "not recorded by this run" in v["message"]
    assert _assess(None)["data_coverage"] is None


def test_coverage_is_no_result_input_of_the_gate_version():
    from replay_lab.backtest import gate_store
    assert "replay_lab/backtest/coverage.py" in gate_store.NOT_RESULT_INPUTS
    assert "replay_lab/backtest/coverage.py" not in gate_store.IMPLEMENTATION_FILES


# ── T-1739: a dead login or a down market-data stops the fetch ────────────────────────────────────────────────────

class Answer:
    def __init__(self, status, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body, httpx.Headers(headers or {})

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            request = httpx.Request("GET", "http://market-data:8004/x")
            raise httpx.HTTPStatusError(str(self.status_code), request=request,
                                        response=httpx.Response(self.status_code, json=self._body, request=request))


class Client:
    """market-data in small: the instrument list, then ``history(symbol_token)`` per historical request."""

    def __init__(self, history, catalogue=None):
        self.calls, self.history, self.catalogue = [], history, catalogue

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, headers=None, params=None):
        self.calls.append(url)
        if url.endswith("/api/market/instruments/NSE"):
            if self.catalogue is not None:
                return self.catalogue()
            return Answer(200, {"provider": "KITE", "exchange": "NSE", "instruments": [
                {"instrument_token": str(10 + i), "tradingsymbol": s, "segment": "NSE"}
                for i, s in enumerate(("AAA", "BBB", "CCC"))]})
        return self.history(url)


def _ok(url):
    return Answer(200, {"provider": "KITE", "candles": _bars(THU, 1, 0)})


def _fetch_config() -> dict:
    config = copy.deepcopy(CONFIG)
    config["data"]["storage"] = "json"
    config["fetch"].update({"rate_limit_per_second": 1000, "order": ["day"], "retries": 1,
                            "retry_backoff_seconds": 0, "universes": {"day": ["fo"]},
                            "intervals": {"day": {"days": 30, "chunk_days": 1900}}})
    return config


def _root(tmp_path: Path) -> Path:
    rows = [{"tradingsymbol": f"{n}26OCT100CE", "instrument_token": i + 1, "name": n, "expiry": "2026-10-27",
             "strike": 100.0, "option_type": "CE", "lot_size": 50} for i, n in enumerate(("AAA", "BBB", "CCC"))]
    (tmp_path / "catalogue").mkdir(parents=True)
    (tmp_path / "catalogue" / "nfo_options.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")
    return tmp_path


def _go(tmp_path, client, session=FRI):
    night = lambda: datetime(2026, 10, 24, 1, 30, tzinfo=IST)   # noqa: E731 - Sat 01:30 IST, outside the blackout
    return asyncio.run(bt_data.fetch(_fetch_config(), tmp_path, now=night, client_factory=lambda: client,
                                     session=session))


@pytest.mark.parametrize("answer", [
    Answer(503, {"status": "TOKEN_EXPIRED", "message": "Kite session expired"},
           {"Retry-After": "60", "X-MarketMind-Unavailable": "kite-login"}),
    Answer(503, {"status": "UNCONFIGURED", "message": "Kite is not logged in (log in from MIA Settings)"},
           {"Retry-After": "60", "X-MarketMind-Unavailable": "kite-login"}),
    Answer(403, {"error_type": "TokenException"}),
], ids=["token-expired", "not-logged-in", "kite-403"])
def test_a_dead_login_stops_the_run_at_the_first_answer(tmp_path, answer):
    client = Client(lambda url: answer)
    result = _go(_root(tmp_path), client)
    # before T-1739: 3 symbols x (retries + 1) requests, failed 3, status COMPLETE, exit 0
    assert result["status"] == "SESSION_EXPIRED"
    assert result["requests"] == 2 and len(client.calls) == 2      # the instrument list + one historical request
    assert result["failed"] == {} and "log in" in result["detail"]
    assert result["missed"][FRI]["status"] == "SESSION_EXPIRED"
    progress = json.loads((tmp_path / "backtest" / "fetch_progress.json").read_text(encoding="utf-8"))
    assert progress["missed"][FRI]["detail"] == result["detail"]


def test_market_data_not_reachable_mid_run_stops_the_run_as_dependency_down(tmp_path, capsys):
    from batch_scheduler import retry_policy
    from replay_lab.backtest import cli
    served = []

    def history(url):
        if served:
            raise httpx.ConnectError("[Errno -2] Name or service not known")
        served.append(url)
        return _ok(url)
    result = _go(_root(tmp_path), Client(history))
    assert result["status"] == "SOURCE_DOWN" and result["written"] == {}
    assert result["detail"].startswith("httpx.ConnectError: market-data not reachable at ")
    assert result["missed"][FRI]["status"] == "SOURCE_DOWN"
    code = cli._report_fetch(result, _fetch_config(), None)
    stderr = capsys.readouterr().err
    assert code == 1
    klass, why = retry_policy.classify(code, stderr, depends_on=("market-data",), env={})
    assert klass == retry_policy.DEPENDENCY_DOWN and "market-data" in why


def test_market_data_down_before_the_instrument_list_is_the_same_clear_stop(tmp_path):
    def down():
        raise httpx.ConnectError("[Errno 111] Connection refused")
    result = _go(_root(tmp_path), Client(_ok, catalogue=down))
    assert result["status"] == "SOURCE_DOWN" and result["requests"] == 1


def test_market_data_answering_503_after_the_retries_stops_the_run(tmp_path):
    client = Client(lambda url: Answer(503, {"status": "DISCONNECTED", "message": "Kite request failed"}))
    result = _go(_root(tmp_path), client)
    assert result["status"] == "SOURCE_DOWN"
    assert result["detail"] == "MarketDataUnavailableError: market-data answered HTTP 503 (DISCONNECTED) after 2 tries"
    assert len(client.calls) == 3          # instrument list + 2 tries of the first symbol, nothing for the others


def test_one_symbol_failing_stays_a_per_symbol_failure(tmp_path):
    client = Client(lambda url: Answer(500, {"status": "ERROR"}) if "/11/" in url else _ok(url))
    result = _go(_root(tmp_path), client)
    assert result["status"] == "COMPLETE" and result["failed"]["day"] == 1 and result["written"]["day"] == 2


def test_a_complete_run_clears_the_missed_sessions_up_to_its_own(tmp_path):
    root = _root(tmp_path)
    _go(root, Client(lambda url: Answer(403, {"error_type": "TokenException"})), session=THU)
    first = _go(root, Client(lambda url: Answer(403, {"error_type": "TokenException"})), session=FRI)
    assert set(first["missed"]) == {THU, FRI}
    again = _go(root, Client(lambda url: Answer(403, {"error_type": "TokenException"})), session=FRI)
    assert again["missed"][FRI]["first_failed_at"] == first["missed"][FRI]["first_failed_at"]
    done = _go(root, Client(_ok), session=FRI)
    assert done["status"] == "COMPLETE" and done["missed"] == {}


def test_a_dead_login_exits_77_one_reason(tmp_path, capsys):
    from replay_lab.backtest import cli
    from replay_lab.kite_session import EXIT_KITE_SESSION
    result = _go(_root(tmp_path), Client(lambda url: Answer(403, {"error_type": "TokenException"})))
    assert cli._report_fetch(result, _fetch_config(), None) == EXIT_KITE_SESSION
    assert capsys.readouterr().err.strip().splitlines()[-1] == result["detail"]


def test_the_night_job_passes_its_session_so_a_miss_is_recorded():
    from batch_scheduler.jobs import load_settings
    job = next(j for j in load_settings().jobs if j.name == "backtest_fetch")
    argv = job.argv(date(2026, 10, 23))
    assert argv[argv.index("--session") + 1] == FRI
    assert job.depends_on == ("market-data",)


# ── T-1751: sessions filled from Kite data already on disk count as held ─────────────────────────────────────────────

def test_a_session_filled_from_the_1_minute_archive_or_the_evening_cache_counts(tmp_path):
    """Old code: the backtest read Fri 23 Oct from the full 1-minute archive (data.intraday_bars, T-1741) and the
    evening 15-minute cache, but coverage said index 5-minute and BBB stopped at Thu 22 Oct."""
    fixture_23_oct(tmp_path)
    _plain(tmp_path, "minute_history/minute/NIFTY_50.json", _bars(THU, 375, 1) + _bars(FRI, 375, 1))   # full now
    _plain(tmp_path, "universe/5minute/AAA.json", _bars(THU, 72, 5))             # AAA: 23 Oct only in the evening cache
    _plain(tmp_path, "minute_history/minute/AAA.json", _bars(THU, 360, 1))
    _plain(tmp_path, "universe/15minute/AAA.json", _bars(THU, 24, 15) + _bars(FRI, 24, 15))
    layers = coverage.build(tmp_path, _config())["layers"]
    index = layers["index_5minute"]
    assert index["as_of_session"] == FRI
    assert index["sources"][coverage.FILLED_1M]["source"] == bt_data.KITE_RESAMPLED_1M
    assert index["partial"]["count"] == 0
    equity = layers["stock_15minute"]
    assert equity["as_of_session"] == FRI and layers["stock_5minute"]["as_of_session"] == THU   # 5-minute: no fill
    assert equity["sources"][coverage.FILLED_EVENING]["source"] == bt_data.KITE_EVENING_CACHE


def test_a_short_session_on_disk_is_not_counted(tmp_path):
    fixture_23_oct(tmp_path)        # NIFTY 50 1-minute of 23 Oct: 360 of 375 bars (data.intraday_bars refuses it too)
    assert coverage.build(tmp_path, _config())["layers"]["index_5minute"]["as_of_session"] == THU


# ── T-2148: the after-close chain writes the record once the day's data jobs ended ─────────────────────────────────

def test_t2148_the_chain_writes_the_record_right_after_the_last_data_job():
    """28 Oct: the record was written only by backtest_run --gate, so after the chain System > Data collection read a
    record as old as the newest gate run ('Unknown gaps' for all 8 history layers). Before: no data_coverage job."""
    from batch_scheduler.jobs import load_settings
    jobs = load_settings().jobs
    names = [j.name for j in jobs]
    job = next(j for j in jobs if j.name == "data_coverage")
    assert job.module == "replay_lab.backtest.coverage" and not job.night_hold and job.require_output
    data_jobs = ("backtest_tail", "minute_history", "session_options", "traded_contracts", "vix_history",
                 "replay_universe", "kite_archive", "backtest_fetch")
    assert max(names.index(n) for n in data_jobs) < names.index("data_coverage") < names.index("backtest_run")


def test_t2148_the_job_writes_recent_sessions_as_a_data_jobs_record(tmp_path, monkeypatch):
    fixture_23_oct(tmp_path)
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("replay_lab.backtest.load_config", lambda path=None: _config())
    result = tmp_path / "result.json"
    monkeypatch.setenv("BATCH_RESULT_FILE", str(result))
    assert coverage.main([]) == 0
    record = coverage.read(coverage.path(tmp_path, _config()))
    assert record["source"] == coverage.SOURCE_DATA_JOBS and record["newest_session"] == FRI
    assert record["layers"]["stock_day"]["recent_sessions"] == {THU: 1, FRI: 1}
    assert record["layers"]["stock_day"]["first_session"] == THU
    reported = json.loads(result.read_text(encoding="utf-8"))
    assert reported["produced"] > 0 and "data coverage written" in reported["detail"]


def test_t2148_a_data_jobs_record_is_never_a_gate_runs_own_data_dates(tmp_path):
    fixture_23_oct(tmp_path)
    record = {**_record(tmp_path), "source": coverage.SOURCE_DATA_JOBS}
    v = _assess(record)
    assert v["data_coverage"] is None and "not recorded by this run" in v["message"]
    assert _assess({**record, "source": coverage.SOURCE_GATE_RUN})["data_coverage"] is not None
