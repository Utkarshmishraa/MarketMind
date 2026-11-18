"""Session study 2026-10-05 Finding 4: after-close batch jobs and an invalid Kite session / empty output.

- replay_universe reported SUCCESS with nothing written: per-symbol HTTP 403s were counted as "failed" and the
  job still exited 0, and files from the first download were never refreshed (path.exists() = done).
- An invalid Kite token (logged in on the other machine) produced hundreds of per-symbol HTTPStatusError lines
  and kept requesting. Now: the first 401/403 stops the job with one reason; the runner records it, no retry.

Mock Kite only (httpx.MockTransport); no network, no credentials (dummy strings)."""
from __future__ import annotations

import asyncio
import json
from datetime import date
from types import SimpleNamespace

import httpx
import pytest

from jobs.runner import FAILED
from backtest import kite_session
from backtest.kite_session import EXIT_KITE_SESSION, KiteSessionInvalid
from backtest.tools import fetch_minute_history, fetch_universe

SETTINGS = SimpleNamespace(zerodha_api_key="dummy", zerodha_access_token="dummy", zerodha_api_base_url="https://kite.test")
NSE_ROWS = [{"instrument_token": token, "tradingsymbol": symbol, "segment": "NSE"}
            for token, symbol in ((101, "AAA"), (102, "BBB"), (103, "CCC"))]


class FakeKite:
    """Instruments always OK; historical answers ``status`` (403 = TokenException) or candles."""

    def __init__(self, status=200, last_day="2026-10-05"):
        self.status, self.last_day, self.historical = status, last_day, 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/api/market/historical/"):
            self.historical += 1
            if self.status != 200:
                return httpx.Response(self.status, json={"status": "error", "error_type": "TokenException",
                                                         "message": "Incorrect `api_key` or `access_token`."})
            return httpx.Response(200, json={"provider": "KITE", "candles": [[f"{self.last_day}T09:15:00+0530", 1, 2, 1, 2, 10]]})
        if request.url.path == "/api/market/instruments/NSE":
            return httpx.Response(200, json={"provider": "KITE", "exchange": "NSE", "instruments": NSE_ROWS})
        return httpx.Response(404)

    def factory(self):
        return lambda: httpx.AsyncClient(transport=httpx.MockTransport(self.handler))


@pytest.fixture
def universe_data(tmp_path, monkeypatch):
    (tmp_path / "catalogue").mkdir()
    rows = [{"symbol": s} for s in ("AAA", "BBB", "CCC")]
    (tmp_path / "catalogue" / "nifty_total_market.json").write_text(json.dumps({"rows": rows}))
    monkeypatch.setattr(fetch_universe, "option_underlyings", lambda: {"AAA"})

    return tmp_path


def run_universe(data, kite, end="2026-10-05"):
    return asyncio.run(fetch_universe.main("2026-09-15", end, 450, settings=SETTINGS,
                                           client_factory=kite.factory(), data_dir=data))


def test_universe_stops_at_first_403_with_one_clear_reason(universe_data):
    kite = FakeKite(status=403)
    with pytest.raises(KiteSessionInvalid) as err:
        run_universe(universe_data, kite)
    assert kite.historical == 1                       # stopped, not 7 per-symbol failures
    assert str(err.value).startswith(kite_session.MESSAGE) and "TokenException" in str(err.value)
    assert "dummy" not in str(err.value)              # never the token
    assert not (universe_data / "universe").exists()


def test_universe_nothing_written_is_a_failure_not_success():
    code, verdict = fetch_universe.outcome({"written": 0, "failed": 7, "due": 7, "jobs": 7})
    assert code == 1 and verdict.startswith("FAILED: nothing written")
    assert fetch_universe.outcome({"written": 1, "failed": 6, "due": 7, "jobs": 7})[0] == 1   # >20% failed
    assert fetch_universe.outcome({"written": 9, "failed": 1, "due": 10, "jobs": 10})[0] == 0
    assert fetch_universe.outcome({"written": 0, "failed": 0, "due": 0, "jobs": 7})[0] == 0   # all current


def test_universe_refreshes_stale_files_and_skips_current_ones(universe_data):
    first = run_universe(universe_data, FakeKite(last_day="2026-10-01"), end="2026-10-01")
    assert first.pop("history_reads")["asked"] == 7                       # the run's history reads (history_run)
    assert first == {"written": 7, "failed": 0, "due": 7, "jobs": 7}     # 3 day + 3 15minute + 1 5minute (F&O)
    again = run_universe(universe_data, FakeKite(last_day="2026-10-01"), end="2026-10-01")
    assert again["due"] == 0                                            # current files are not re-fetched
    later = run_universe(universe_data, FakeKite(last_day="2026-10-05"), end="2026-10-05")
    assert later["written"] == 7                                        # stale (ends 1 Oct) -> refreshed
    stored = json.loads((universe_data / "universe" / "day" / "AAA.json").read_text())
    assert stored["candles"][-1][0].startswith("2026-10-05")


def test_minute_history_stops_at_first_403_and_fails_when_nothing_written(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_minute_history, "option_underlyings", lambda: {"AAA", "BBB"})

    kite = FakeKite(status=403)
    with pytest.raises(KiteSessionInvalid):
        asyncio.run(fetch_minute_history.main(date(2026, 10, 5), date(2026, 10, 5), 10, settings=SETTINGS,
                                              client_factory=kite.factory(), out=tmp_path))
    assert kite.historical == 1
    assert fetch_minute_history.exit_code({"written": 0, "skipped": 0, "failed": 3, "symbols": 3}) == 1
    assert fetch_minute_history.exit_code({"written": 0, "skipped": 3, "failed": 0, "symbols": 3}) == 0


def test_runner_records_kite_session_reason_and_does_not_retry(tmp_path):
    from jobs.tests.test_batch_scheduler import Exec, at, job, runner, settings_for
    s = settings_for(tmp_path, [job(catch_up="latest", max_retries=2)])
    ex = Exec([(EXIT_KITE_SESSION, f"exit code {EXIT_KITE_SESSION}")])
    _, outcomes, _ = runner(s, ex, at(date(2026, 10, 5))).run()
    assert len(ex.calls) == 1                                           # no retry: a token cannot heal itself
    assert outcomes[0].status == FAILED and outcomes[0].reason == kite_session.MESSAGE


def test_backtest_fetch_cli_exit_code_for_session_expired(monkeypatch, capsys):
    from backtest.core import cli, data

    async def expired(*_a, **_k):
        return {"status": "SESSION_EXPIRED", "detail": f"{kite_session.MESSAGE} (HTTP 403)"}
    monkeypatch.setattr(data, "fetch", expired)
    monkeypatch.setattr(cli, "_root", lambda config: None)
    monkeypatch.setattr("shared.observability.client.configure", lambda name: SimpleNamespace(close=lambda: None))
    assert cli.main(["fetch"]) == EXIT_KITE_SESSION
    assert kite_session.MESSAGE in capsys.readouterr().err


def test_fetch_retries_rate_limits_with_backoff_then_succeeds():
    """DF-3: the old retry loop never retried; a 429 now backs off and the next attempt is used."""
    calls, sleeps = [], []

    def handler(request):
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, json={"status": "error"})
        return httpx.Response(200, json={"provider": "KITE", "candles": [["2026-10-05T09:15:00+0530", 1, 2, 1, 2, 10]]})

    async def sleep(s):
        sleeps.append(s)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            from datetime import datetime
            start = datetime(2026, 10, 5, tzinfo=fetch_minute_history.IST)
            return await fetch_minute_history.fetch(client, SETTINGS, None, None, 1, "minute", start,
                                                    start.replace(hour=16), sleep=sleep)
    rows = asyncio.run(go())
    assert len(rows) == 1 and len(calls) == 3 and sleeps == [2.0, 4.0]


def test_fetch_never_retries_an_invalid_session():
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(403, json={}))) as client:
            from datetime import datetime
            start = datetime(2026, 10, 5, tzinfo=fetch_minute_history.IST)
            return await fetch_minute_history.fetch(client, SETTINGS, None, None, 1, "minute", start, start.replace(hour=16))
    with pytest.raises(KiteSessionInvalid):
        asyncio.run(go())


def test_a_stored_range_with_a_holed_session_is_fetched_again():
    full = [[f"2026-10-14T{9 + (15 + m) // 60:02d}:{(15 + m) % 60:02d}:00+0530", 1, 1, 1, 1, 1] for m in range(360)]
    holed = [r for r in full if not r[0].startswith("2026-10-14T10:30")]
    from datetime import date as _d
    assert fetch_minute_history.incomplete_sessions({"candles": full}, _d(2026, 10, 14), _d(2026, 10, 14), "STOCK") == []
    assert fetch_minute_history.incomplete_sessions({"candles": holed}, _d(2026, 10, 14), _d(2026, 10, 14), "STOCK") == ["2026-10-14"]
