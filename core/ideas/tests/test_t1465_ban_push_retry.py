"""T-1465: 'Market events ban push failed' (jobs, 23 Oct 18:57:06 and 19:00:20 IST).

Root cause: the jobs container's start-up ban-list run (slots missed while it was down run once on start) posted the
list to http://ideas:8001 while the decisions container was restarting in the same deploy (it accepted
connections at 18:57:07 and 19:00:21, about one second later). push_ban_list tried once, so a restart race became a
WARN and the list waited for the next slot. The console line also showed only severity/source/trade date: the error
and the manual route were cut off by the console's three-field limit. Now a transient failure (connection error or
5xx) is retried with backoff, a 4xx is not, and the warning leads with the error and the attempts.
"""
from __future__ import annotations

import json
import logging

import httpx

from market_events import service
from shared.observability.console_text import text_line
from ideas.tests.test_market_events import FETCHED, Nse, config, http_for


def _orchestrator(fail_first: int, error=None, status: int = 503):
    calls = {"push": 0}

    def handler(request):
        if request.url.path.endswith("/attempts"):
            return httpx.Response(200, json={"recorded": {}})
        calls["push"] += 1
        if calls["push"] <= fail_first:
            if error is not None:
                raise error("connection refused", request=request)
            return httpx.Response(status)
        return httpx.Response(200, json={"set": len(json.loads(request.content)["symbols"])})
    return handler, calls


def test_t1465_push_during_a_decisions_restart_is_retried_and_lands(tmp_path, caplog):
    handler, calls = _orchestrator(fail_first=1, error=httpx.ConnectError)
    sleeps = []
    with caplog.at_level(logging.INFO, logger="market_events"):
        results = service.download(config(tmp_path), only=["nse_fo_ban"], http=http_for(Nse(), tmp_path),
                               now=lambda: FETCHED, push_transport=httpx.MockTransport(handler),
                               push_sleep=sleeps.append)
    ban = results["nse_fo_ban"]
    assert ban["pushed"] is True and "push_error" not in ban and ban["push_attempts"] == 2   # old code: 1 try, failed
    assert calls["push"] == 2 and sleeps == [service.PUSH_RETRY_GAPS_SECONDS[0]]
    assert service.exit_code(results) == 0
    assert not [r for r in caplog.records if r.getMessage() == "market_events_ban_push_failed"]
    [retry] = [r for r in caplog.records if r.getMessage() == "market_events_ban_push_retry"]
    assert retry.levelno == logging.INFO and retry.log_fields["error"] == "ConnectError"


def test_t1465_push_that_keeps_failing_warns_once_with_error_and_attempts_first(tmp_path, caplog):
    handler, calls = _orchestrator(fail_first=99, error=httpx.ConnectError)
    with caplog.at_level(logging.INFO, logger="market_events"):
        results = service.download(config(tmp_path), only=["nse_fo_ban"], http=http_for(Nse(), tmp_path),
                               now=lambda: FETCHED, push_transport=httpx.MockTransport(handler),
                               push_sleep=lambda s: None)
    attempts = len(service.PUSH_RETRY_GAPS_SECONDS) + 1
    assert results["nse_fo_ban"]["push_error"] == "ConnectError" and results["nse_fo_ban"]["push_attempts"] == attempts
    assert calls["push"] == attempts and service.exit_code(results) == 2
    [record] = [r for r in caplog.records if r.getMessage() == "market_events_ban_push_failed"]
    assert record.levelno == logging.WARNING
    line = text_line({"level": "WARNING", "message": record.getMessage(), "event": record.log_event,
                      "fields": record.log_fields})
    # the docker console line (3 fields) now says what failed and how often it was tried
    assert "error could not connect" in line and f"attempts {attempts}" in line and "trade date 2026-10-05" in line


def test_t1465_a_rejected_push_is_not_retried(tmp_path):
    handler, calls = _orchestrator(fail_first=99, status=401)
    results = service.download(config(tmp_path), only=["nse_fo_ban"], http=http_for(Nse(), tmp_path), now=lambda: FETCHED,
                           push_transport=httpx.MockTransport(handler), push_sleep=lambda s: None)
    assert calls["push"] == 1 and results["nse_fo_ban"]["push_error"] == "HTTPStatusError"
