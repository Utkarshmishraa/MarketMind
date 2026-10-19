"""T-252 / WS-C evidence loop: every job states what it produced and FAILS when it produced nothing; the evening's
labelling jobs run before the long backfill; the unit's time limit covers the job timeouts; the session's option
bars are archived so ideas can be labelled."""
from __future__ import annotations

import asyncio
import json
import os
import re
from datetime import date, datetime, time
from pathlib import Path
from types import SimpleNamespace

import pytest
import httpx

from batch_scheduler import result as job_result
from batch_scheduler.jobs import IST, load_settings, parse_config
from batch_scheduler.runner import DEFERRED, FAILED, SUCCESS, Runner
from orchestrator.tests.test_batch_scheduler import CALENDAR, at, job, settings_for

MIA = Path(__file__).resolve().parents[2]


class Writes:
    """Fake executor: the job exits with ``code`` and reports ``result`` through the runner's result file."""

    def __init__(self, result=None, code=0):
        self.result, self.code, self.calls = result, code, 0

    def __call__(self, job, argv, timeout):
        self.calls += 1
        if self.result is not None:
            job_result.report(**self.result)
        return self.code, None if self.code == 0 else f"exit code {self.code}"


def run(tmp_path, executor, **job_kw):
    settings = settings_for(tmp_path, [job(require_output=True, **job_kw)])
    events: list = []
    r = Runner(settings, executor=executor, module_check=lambda m: (True, None), sleep=lambda s: None,
               clock=lambda: at(date(2026, 10, 5)), emit=lambda e, **f: events.append((e, f)))
    code, outcomes, _ = r.run()
    return code, outcomes, events, r


def test_exit_0_without_a_result_is_failed_for_a_job_that_must_produce_output(tmp_path):
    code, outcomes, events, _ = run(tmp_path, Writes(None))
    assert code == 1 and outcomes[0].status == FAILED and "no result" in outcomes[0].reason
    assert any(e == "batch_job_failed" for e, _ in events)


def test_nothing_present_is_failed_with_the_jobs_own_words(tmp_path):
    code, outcomes, _, _ = run(tmp_path, Writes(dict(produced=0, present=0, expected=67,
                                                      detail="0 of 67 entered MIA ideas labelled")))
    assert outcomes[0].status == FAILED and outcomes[0].reason == "produced nothing: 0 of 67 entered MIA ideas labelled"


def test_an_empty_session_with_nothing_expected_is_not_a_failure(tmp_path):
    code, outcomes, _, _ = run(tmp_path, Writes(dict(produced=0, present=0, expected=0, detail="no idea contracts")))
    assert code == 0 and outcomes[0].status == SUCCESS and outcomes[0].result == "no idea contracts"


def test_a_resumed_job_with_nothing_left_to_do_is_still_a_success(tmp_path):
    code, outcomes, _, _ = run(tmp_path, Writes(dict(produced=0, present=220, expected=220, detail="all present")))
    assert outcomes[0].status == SUCCESS


def test_a_deferred_job_is_neither_success_nor_incident_and_retries_next_run(tmp_path):
    ex = Writes(dict(produced=0, present=0, deferred=True, detail="inside the Kite fetch blackout window"))
    code, outcomes, events, r = run(tmp_path, ex)
    assert code == 0 and outcomes[0].status == DEFERRED and not any(e == "batch_job_failed" for e, _ in events)
    code2, again, _ = r.run()
    assert [o.status for o in again] == [DEFERRED] and ex.calls == 2   # not final: planned again


def test_an_invalid_kite_session_stays_the_single_clear_exit_77_reason(tmp_path):
    from replay_lab.kite_session import MESSAGE
    ex = Writes(None, code=77)
    code, outcomes, _, _ = run(tmp_path, ex, max_retries=2)
    assert outcomes[0].status == FAILED and outcomes[0].reason == MESSAGE and ex.calls == 1


def test_a_job_that_does_not_require_output_is_unchanged(tmp_path):
    settings = settings_for(tmp_path, [job()])
    r = Runner(settings, executor=Writes(None), module_check=lambda m: (True, None), sleep=lambda s: None,
               clock=lambda: at(date(2026, 10, 5)), emit=lambda *a, **k: None)
    assert r.run()[1][0].status == SUCCESS


# ── the real chain ───────────────────────────────────────────────────────────────────────────────────────────

def real_settings():
    return load_settings(MIA / "config" / "batches.yaml")


def test_labelling_runs_before_the_backfill_and_the_long_jobs():
    names = [j.name for j in real_settings().jobs]
    order = ["minute_history", "session_options", "replay_universe", "scoreboard", "backtest_fetch", "backtest_run",
             "backtest_certify"]
    positions = [names.index(n) for n in order]
    assert positions == sorted(positions), names
    jobs = {j.name: j for j in real_settings().jobs}
    for must in ("minute_history", "session_options", "replay_universe", "scoreboard", "backtest_fetch", "backtest_run"):
        assert jobs[must].require_output, must


def test_the_backfill_has_its_own_nightly_budget_inside_its_job_timeout():
    fetch = {j.name: j for j in real_settings().jobs}["backtest_fetch"]
    minutes = float(fetch.args[fetch.args.index("--budget-minutes") + 1])
    assert minutes * 60 < fetch.timeout_seconds and fetch.max_retries == 0   # stops itself; never killed mid-write


def test_the_unit_time_limit_covers_the_worst_chain_the_job_timeouts_allow():
    unit = (MIA / "deploy" / "systemd" / "mia-batches.service.in").read_text(encoding="utf-8")
    hours = float(re.search(r"^TimeoutStartSec=(\d+(?:\.\d+)?)h$", unit, re.M).group(1))
    worst = Runner(real_settings()).worst_case_seconds()
    assert hours * 3600 >= worst, (hours, worst / 3600)


# ── backfill progress, fetch exit codes ──────────────────────────────────────────────────────────────────────

def test_backfill_progress_line_gives_percent_and_nights():
    from replay_lab.backtest.cli import backfill_progress
    plan = {"rate_limit_per_second": 2.0, "rows": [
        {"kind": "day", "symbols": 100, "already_complete": 100, "requests": 0},
        {"kind": "5minute", "symbols": 100, "already_complete": 25, "requests": 30000},
        {"kind": "options", "symbols": 600, "requests": 1200}]}
    p = backfill_progress(plan, 75)
    assert p["percent_complete"] == 62.5 and p["requests_remaining"] == 30000
    assert p["nights_remaining"] == 4          # 75 min x 60 x 2/s = 9,000 requests a night
    assert "62.5%" in p["line"] and "4 night(s)" in p["line"]


def fetch_args(**kw):
    return SimpleNamespace(budget_minutes=75, symbols=None, only=None, **kw)


def test_fetch_exit_codes_and_results(tmp_path, monkeypatch):
    from replay_lab.backtest import cli
    monkeypatch.setenv(job_result.ENV, str(tmp_path / "r.json"))
    config = {"fetch": {"max_runtime_minutes": 300}}
    assert cli._report_fetch({"status": "SESSION_EXPIRED", "detail": "Kite session not valid"}, config,
                             fetch_args()) == 77
    assert cli._report_fetch({"status": "BLACKOUT", "detail": "inside the blackout"}, config, fetch_args()) == 0
    assert job_result.judge(job_result.read(tmp_path / "r.json"), True)[0] == "DEFERRED"
    monkeypatch.setattr(cli, "_root", lambda c: tmp_path)
    monkeypatch.setattr("replay_lab.backtest.data.plan", lambda *a, **k: {
        "rate_limit_per_second": 2.0, "rows": [{"kind": "5minute", "symbols": 10, "already_complete": 4,
                                                "requests": 900}]})
    assert cli._report_fetch({"status": "STOPPED", "detail": "max_runtime_minutes reached", "requests": 8800}, config,
                             fetch_args()) == 0
    data = job_result.read(tmp_path / "r.json")
    assert data["produced"] == 8800 and "40% of 10 series complete" in data["detail"] and "1 night(s)" in data["detail"]
    assert job_result.judge(data, True)[0] == "OK"


# ── session option bars (what the scoreboard labels from) ───────────────────────────────────────────────────

class Resp:
    def __init__(self, status, candles=None):
        self._response = httpx.Response(status, json={"provider": "KITE", "candles": candles or []},
                                        request=httpx.Request("GET", "http://gateway.test"))

    @property
    def status_code(self):
        return self._response.status_code

    def json(self):
        return self._response.json()

    def raise_for_status(self):
        self._response.raise_for_status()

    def __getattr__(self, name):
        return getattr(self._response, name)


class Client:
    def __init__(self, status=200, candles=None):
        self.status, self.candles, self.urls = status, candles, []

    async def get(self, url, headers=None, params=None):
        self.urls.append(url)
        return Resp(self.status, self.candles)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FastLimiter:
    async def wait(self):
        return None


def seed_ideas(tmp_path):
    from orchestrator.ideas.lifecycle import Idea
    from orchestrator.ideas.store import IdeaStore
    store = IdeaStore(tmp_path / "live.sqlite3", "LIVE")
    store.initialize()
    day = date(2026, 10, 6)
    for i, name in enumerate(("X26OCT105CE", "Y26OCT50PE")):
        contract = {"tradingsymbol": name, "instrument_token": 500 + i, "underlying": name[0], "expiry": "2026-10-27",
                    "strike": 105.0, "option_type": "CE", "lot_size": 100, "exchange": "NFO", "label": name,
                    "strike_display": "105", "expiry_display": "27 Oct 2026"}
        idea = Idea(idea_id=f"i{i}", kind="OPTION", symbol=name[0], side="BUY", family="STAGED_BREAKOUT",
                    horizon="OPTION", entry=5.1, entry_at=datetime.combine(day, time(10, 0), IST), stop=4.2,
                    targets=[6.0], reasons=["t"], opened_session=day, contract=contract, status="WATCH_ONLY")
        store.save_ideas([idea])
    return tmp_path / "live.sqlite3"


def settings():
    return SimpleNamespace(zerodha_api_key="k", zerodha_access_token="t", zerodha_api_base_url="https://k.invalid")


def candles():
    return [[f"2026-10-06T09:{15 + i}:00+0530", 5, 5.2, 4.9, 5.1, 100] for i in range(3)]


def test_session_option_bars_are_archived_and_a_rerun_asks_for_nothing(tmp_path):
    from replay_lab.tools import fetch_session_options as tool
    db = seed_ideas(tmp_path)
    client = Client(200, candles())
    out = tmp_path / "options_minute"
    first = asyncio.run(tool.main(date(2026, 10, 6), db, settings=settings(), client_factory=lambda: client, out=out,
                                  limiter=FastLimiter()))
    assert first == {"contracts": 2, "index_chain": 0, "written": 2, "already": 0, "empty": 0, "failed": 0}
    saved = json.loads((out / "X26OCT105CE.json").read_text())
    assert saved["kind"] == "OPTION" and len(saved["candles"]) == 3
    calls = len(client.urls)
    second = asyncio.run(tool.main(date(2026, 10, 6), db, settings=settings(), client_factory=lambda: client, out=out,
                                   limiter=FastLimiter()))
    assert second["already"] == 2 and len(client.urls) == calls
    assert tool.verdict(second)[0] == 0


def test_session_option_job_fails_on_nothing_and_stops_on_an_invalid_token(tmp_path):
    from replay_lab.kite_session import KiteSessionInvalid
    from replay_lab.tools import fetch_session_options as tool
    db = seed_ideas(tmp_path)
    empty = asyncio.run(tool.main(date(2026, 10, 6), db, settings=settings(), client_factory=lambda: Client(200, []),
                                  out=tmp_path / "o", limiter=FastLimiter()))
    assert empty["empty"] == 2 and tool.verdict(empty)[0] == 1
    with pytest.raises(KiteSessionInvalid):
        asyncio.run(tool.main(date(2026, 10, 6), db, settings=settings(), client_factory=lambda: Client(403),
                              out=tmp_path / "p", limiter=FastLimiter()))
    none = asyncio.run(tool.main(date(2026, 10, 7), db, settings=settings(), client_factory=lambda: Client(),
                                 out=tmp_path / "q", limiter=FastLimiter()))
    # T-1066: no contract at all (no ideas AND no index chain) is a FAILURE: that quiet "success" hid a month of
    # missing option bars (17 Sep - 14 Oct)
    assert none["contracts"] == 0 and tool.verdict(none)[0] == 1
