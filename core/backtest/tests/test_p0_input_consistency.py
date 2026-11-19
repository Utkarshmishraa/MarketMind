"""P0 data consistency (owner review brief 18 Nov 2026): 18 Nov a deploy's rebuild replayed 07:43:54-08:42:59 while the
morning settled-close re-read rewrote backtest/day and universe/day for 17 Nov (done 08:09:15). Now a writer of the input
stores and a replay never overlap (backtest.core.input_guard: one input lock, also for a run started by hand), a replay
waits for that session's re-read, and a run whose inputs changed while it ran publishes nothing and queues a clean run.

Fixed clocks, tmp data roots, SIMULATED market-data (httpx.MockTransport), a stand-in engine; no sleeps. Each test fails
on the old code (no input lock, no wait, no input check: the replay published whatever it read)."""
from __future__ import annotations

import asyncio
import gzip
import json
from datetime import datetime

import httpx
import pytest

import shared.session
from backtest.core import engine, incremental, input_guard, stale_check, stats
from backtest.tools import day_close_reread as reread

IST = shared.session.IST
SESSION = "2026-11-17"
WINDOW = datetime(2026, 11, 18, 8, 5, tzinfo=IST)          # the re-read of 17 Nov is due (from 08:03 to the pre-open)
INCIDENT = datetime(2026, 11, 18, 7, 43, 54, tzinfo=IST)   # the 18 Nov rebuild's start, 19 minutes before it
MIDDAY = datetime(2026, 11, 18, 12, 0, tzinfo=IST)
CONFIG = {"data": {"cache_dir": "backtest"}}


def row(day: str, close: float) -> list:
    return [f"{day}T00:00:00+0530", 3200.0, 3290.0, 3190.0, close, 100]


def _seed(root, symbol="ACC"):
    stored = [row("2026-11-16", 3250.0), row(SESSION, 3261.0)]
    part = root / "backtest" / "day" / symbol
    part.mkdir(parents=True)
    with gzip.open(part / "2026.json.gz", "wt", encoding="utf-8") as handle:
        json.dump({"year": 2026, "candles": stored}, handle)
    (part / "meta.json").write_text(json.dumps({"to": f"{SESSION}T09:15:00+05:30"}), encoding="utf-8")
    uni = root / "universe" / "day"
    uni.mkdir(parents=True, exist_ok=True)
    (uni / f"{symbol}.json").write_text(json.dumps({"symbol": symbol, "candles": stored}), encoding="utf-8")


def _record(root, state: str, session: str = SESSION) -> None:
    path = root / input_guard.REREAD_PROGRESS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"session": session, "state": state, "done": []}), encoding="utf-8")


def _reread(root, *, status=200, connect_error=False, seen=None, monkeypatch=None):
    async def fake_instruments(_client, _exchange):
        return [{"tradingsymbol": "ACC", "segment": "NSE", "instrument_token": 1}]
    monkeypatch.setattr(reread, "instruments", fake_instruments)

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request.url.path)
        if connect_error:
            raise httpx.ConnectError("market-data down", request=request)
        if status != 200:
            return httpx.Response(status, json={"detail": {"code": "TOKEN_EXPIRED" if status == 401 else "X"}})
        return httpx.Response(200, json={"provider": "KITE", "candles": [row(SESSION, 3287.2)]})
    factory = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))   # noqa: E731
    return asyncio.run(reread.run(root, CONFIG, now=lambda: WINDOW, client_factory=factory))


# ── the settled dependency ────────────────────────────────────────────────────────────────────────────────────────
def test_a_replay_waits_while_the_sessions_re_read_is_due_and_starts_once_it_is_complete(tmp_path):
    assert "not read in yet" in input_guard.replay_wait(tmp_path, WINDOW)
    _record(tmp_path, "RUNNING")
    assert "at running" in input_guard.replay_wait(tmp_path, WINDOW)
    _record(tmp_path, input_guard.REREAD_COMPLETE)
    assert input_guard.replay_wait(tmp_path, WINDOW) is None


def test_the_18_nov_start_twenty_minutes_before_the_re_read_waits_for_it(tmp_path):
    line = input_guard.replay_wait(tmp_path, INCIDENT)
    assert line and "from 08:03" in line
    assert input_guard.replay_wait(tmp_path, MIDDAY) is None   # a replay far from the re-read is not held


@pytest.mark.parametrize("state", ["RUNNING", "WINDOW_ENDED", "NO_LOGIN", "DOWN", "", "INTERRUPTED"])
def test_only_a_complete_record_of_that_session_counts(tmp_path, state):
    _record(tmp_path, state)
    assert not input_guard.reread_complete(tmp_path, datetime(2026, 11, 17).date())
    assert input_guard.replay_wait(tmp_path, WINDOW) is not None
    _record(tmp_path, input_guard.REREAD_COMPLETE, session="2026-11-16")   # another session's success is not this one's
    assert input_guard.replay_wait(tmp_path, WINDOW) is not None


def test_no_login_down_and_failed_reads_leave_the_record_incomplete_and_a_full_read_completes_it(tmp_path, monkeypatch):
    _seed(tmp_path)
    code, out = _reread(tmp_path, status=401, monkeypatch=monkeypatch)
    assert code == reread.NO_LOGIN and not input_guard.reread_complete(tmp_path, WINDOW.date().replace(day=17))
    code, out = _reread(tmp_path, connect_error=True, monkeypatch=monkeypatch)
    assert code == reread.DOWN and input_guard.replay_wait(tmp_path, WINDOW) is not None
    code, out = _reread(tmp_path, status=500, monkeypatch=monkeypatch)
    assert code == 1 and input_guard.replay_wait(tmp_path, WINDOW) is not None
    code, out = _reread(tmp_path, monkeypatch=monkeypatch)
    assert code == 0 and out["state"] == "COMPLETE" and input_guard.replay_wait(tmp_path, WINDOW) is None


# ── the input lock ────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_re_read_does_not_read_or_write_while_a_replay_holds_the_stores(tmp_path, monkeypatch):
    _seed(tmp_path)
    before = (tmp_path / "universe" / "day" / "ACC.json").read_bytes()
    replay = input_guard.take(tmp_path, exclusive=False, role=input_guard.READER)
    seen: list = []
    code, out = _reread(tmp_path, seen=seen, monkeypatch=monkeypatch)
    assert code == reread.INPUTS_BUSY and seen == []                    # no settled read spent
    assert "backtest replay" in out["holder"]
    assert (tmp_path / "universe" / "day" / "ACC.json").read_bytes() == before
    replay.close()                                                       # the replay ended: the next try reads
    code, out = _reread(tmp_path, monkeypatch=monkeypatch)
    assert code == 0 and out["closes_moved"] == 2


def test_a_replay_started_by_hand_cannot_start_while_the_re_read_writes(tmp_path):
    from backtest.core import cli
    _record(tmp_path, input_guard.REREAD_COMPLETE)
    writer = input_guard.take(tmp_path, exclusive=True, role=input_guard.WRITER)
    handle, refused, manifest = cli.replay_inputs(tmp_path, CONFIG, now=MIDDAY)
    assert handle is None and manifest is None and "settled close re-read" in refused
    writer.close()
    handle, refused, manifest = cli.replay_inputs(tmp_path, CONFIG, now=MIDDAY)
    assert refused is None and handle is not None and manifest is not None
    assert input_guard.holder(tmp_path)["role"] == input_guard.READER    # the run holds it for its whole run
    assert input_guard.take(tmp_path, exclusive=True, role=input_guard.WRITER) is None
    handle.close()
    assert input_guard.holder(tmp_path) is None                          # released with the run (or its process)


def test_cli_run_refuses_on_the_lock_before_any_replay(tmp_path, monkeypatch):
    from backtest.core import cli
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("BATCH_RESULT_FILE", str(tmp_path / "result.json"))
    replayed = []
    monkeypatch.setattr(engine, "run", lambda *a, **k: replayed.append(1) or [])
    writer = input_guard.take(tmp_path, exclusive=True, role=input_guard.WRITER)
    assert cli.main(["run", "--layers", "REAL_OPTION"]) == 1 and replayed == []
    writer.close()


# ── the end-of-run input check ────────────────────────────────────────────────────────────────────────────────────
def _changing_run(tmp_path, monkeypatch, *, change: bool):
    from backtest.core import cli
    _seed(tmp_path)
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("BATCH_RESULT_FILE", str(tmp_path / "result.json"))
    unit = incremental.UnitStore(tmp_path / "units", {"shared": "s", "parts": {}, "part_layers": {}, "part_symbols": {},
                                                     "gate_config_version": "v"})

    rejected = tmp_path / "backtest" / "rejected_candidates.jsonl"
    rejected.write_text('{"run": "the stored one"}\n', encoding="utf-8")   # T-4095: the last valid run's file

    def fake_run(config, root, symbols, intervals, layers, progress, regime_rows, rejected_candidates,
                 not_evaluated, **compute):
        rejected_candidates.extend([{"layer": "EQUITY", "family": "X", "reason_code": "THIS_RUN"}])
        unit.save("EQUITY", "day", "INFY", {"trades": [], "trade_days": [], "rejected": [], "rejected_days": [],
                                            "gaps": [], "spans": [], "digest": "d"})
        if change:   # a writer outside the lock (a fetch run by hand) corrects a close mid-run
            path = root / "universe" / "day" / "ACC.json"
            body = json.loads(path.read_text(encoding="utf-8"))
            body["candles"][-1][4] = 3287.2
            path.write_text(json.dumps(body), encoding="utf-8")
        return [{"layer": "EQUITY", "family": "X", "session": SESSION, "symbol": "ACC"}]

    written, gate, queued = {}, [], []
    monkeypatch.setattr(engine, "run", fake_run)
    monkeypatch.setattr(stats, "build", lambda trades, config, meta: {**meta, "layers": {}, "universe": {},
                                                                       "regime": {}, "symbols": {}})
    monkeypatch.setattr(stats, "write", lambda result, path: written.update(result))
    monkeypatch.setattr(cli, "write_gate_cache", lambda *a, **k: gate.append(1) or "gate written")
    monkeypatch.setattr(stale_check, "status", lambda: {"state": "STALE", "version": "v9", "reason": "x"})
    monkeypatch.setattr(stale_check, "request_rebuild", lambda root, s, by="deploy": queued.append((s["version"], by)))
    code = cli.main(["run", "--gate", "--layers", "EQUITY"])
    return code, written, gate, queued, unit


def test_a_file_changed_during_the_replay_invalidates_the_run_and_nothing_is_published(tmp_path, monkeypatch):
    code, written, gate, queued, unit = _changing_run(tmp_path, monkeypatch, change=True)
    assert code == 1
    assert written == {} and gate == [] and not (tmp_path / "backtest" / "trades.jsonl").exists()
    assert queued == [("v9", "inputs changed during the run")]              # a clean recompute is queued
    # T-4095: the rejected candidates of the invalid run are not published either (old code replaced the file while
    # the trades file stayed the earlier run's, and the regime report and the metrics pack read the two together)
    assert (tmp_path / "backtest" / "rejected_candidates.jsonl").read_text(encoding="utf-8") == '{"run": "the stored one"}\n'
    assert not (tmp_path / "backtest" / "rejected_candidates.jsonl.tmp").exists()
    record = json.loads((tmp_path / "backtest" / "run_invalidated.json").read_text(encoding="utf-8"))
    assert any("universe/day/ACC.json" in line for line in record["changed"])
    # the finished unit stays reusable: kept under its own input digest, never deleted by the invalidation
    assert unit.load("EQUITY", "day", "INFY")[1] == "OK"


def test_an_unchanged_run_publishes_as_before(tmp_path, monkeypatch):
    code, written, gate, queued, _ = _changing_run(tmp_path, monkeypatch, change=False)
    assert code == 0 and written and gate == [1] and queued == []
    assert not (tmp_path / "backtest" / "run_invalidated.json").exists()
    assert "THIS_RUN" in (tmp_path / "backtest" / "rejected_candidates.jsonl").read_text(encoding="utf-8")


def test_the_check_reuses_the_checkpoint_manifest(tmp_path):
    _seed(tmp_path)
    before = incremental.input_manifest(tmp_path, CONFIG)
    assert input_guard.changed_inputs(before, tmp_path, CONFIG) == []
    (tmp_path / "backtest" / "day" / "TCS").mkdir()
    (tmp_path / "backtest" / "day" / "TCS" / "meta.json").write_text("{}", encoding="utf-8")
    assert input_guard.changed_inputs(before, tmp_path, CONFIG) == ["new backtest/day/TCS/meta.json"]


# ── T-4136: a stand-in data root from an earlier test never reaches these runs ────────────────────────────────────
def test_the_runs_pass_after_the_rebuild_lock_test_in_the_same_process(tmp_path):
    """19 Nov 2026 (precheck part 2/10): test_13 of test_brief_1110 replaced backtest.core.data_root and imported cli for
    the first time under it, so cli kept test_13's folder and three tests here replayed it (FileNotFoundError on its
    universe/day/ACC.json). The same order in one fresh process, whatever the parallel split: fails on the old tests."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    core = Path(__file__).resolve().parents[2]
    here = "backtest/tests/test_p0_input_consistency.py::"
    order = ["backtest/tests/test_brief_1110_rebuild_protection.py::test_13_the_rebuild_lock_prevents_a_second_rebuild",
             here + "test_cli_run_refuses_on_the_lock_before_any_replay",
             here + "test_a_file_changed_during_the_replay_invalidates_the_run_and_nothing_is_published",
             here + "test_an_unchanged_run_publishes_as_before"]
    env = {**os.environ, "PYTEST_ADDOPTS": ""}
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly",
                           "-p", "no:xdist", "--basetemp", str(tmp_path / "inner"), *order],
                          cwd=core, env=env, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]
    assert "4 passed" in done.stdout
