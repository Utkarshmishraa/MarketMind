"""T-2677: big response bodies are compressed and encoded off the event loop.

* gzip: Starlette's GZipMiddleware compressed every body at level 9 on the loop thread; on the 4 Nov replay that was the
  largest share (25 %) of the loop's samples inside its late wake-ups. Old code: ``GzipFile.write`` ran on the loop.
* dict routes: FastAPI runs ``jsonable_encoder`` + ``json.dumps`` of a returned dict on the loop, for a sync handler too
  (live 3 Nov 06:58-06:59 IST: three 2-5 s stalls inside that encoder while 4.8-15 MB Test-a-day desk bodies were read).
  Old code: the alert history and Test-a-day desk bodies were encoded on the loop thread.
Each test records which thread did the work (the loop thread is recorded by an ASGI wrapper) and that the bytes a client
receives are unchanged. Plain fakes, no network, no timing."""
from __future__ import annotations

import gzip
import json
import threading

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from ideas import http_perf
from ideas.tests.test_t333_observed_signals import live  # noqa: F401  (pytest fixture)

BIG = {"items": [{"idea_id": f"id-{i}", "symbol": "NIFTY", "levels": [i, i + 0.5, None], "ok": i % 2 == 0,
                  "note": "SIMULATED row ₹"} for i in range(4000)], "as_of": "2026-11-04T05:30:00+00:00"}


class _LoopThread:
    """ASGI wrapper that remembers the thread the app's coroutine (the event loop) runs on."""

    def __init__(self, app):
        self.app, self.ident = app, None

    async def __call__(self, scope, receive, send):
        self.ident = threading.get_ident()
        await self.app(scope, receive, send)


def _spy(monkeypatch, owner, name, threads, min_len=10_000):
    original = getattr(owner, name)

    def spy(self, *args, **kwargs):
        first = args[0] if args else b""
        if len(first) >= min_len:
            threads.append(threading.get_ident())
        return original(self, *args, **kwargs)
    monkeypatch.setattr(owner, name, spy)


def test_a_big_body_is_gzipped_in_a_worker_thread_with_the_same_decoded_bytes(monkeypatch):
    api = FastAPI()   # not named app: the route inventory guard counts @app routes

    @api.get("/api/ideas/big")
    def big():
        return http_perf.json_body(BIG)

    loop = _LoopThread(http_perf.SelectiveGZip(api, minimum_size=1024))
    threads: list[int] = []
    _spy(monkeypatch, gzip.GzipFile, "write", threads)
    with TestClient(loop) as client:
        response = client.get("/api/ideas/big", headers={"accept-encoding": "gzip"})
    assert response.status_code == 200 and response.headers["content-encoding"] == "gzip"
    assert "accept-encoding" in response.headers["vary"].lower()
    assert response.content == http_perf.json_body(BIG).body     # httpx decodes: the very same bytes
    assert threads and loop.ident not in threads                 # old code: written on the loop thread


def test_a_small_or_identity_body_takes_the_plain_path(monkeypatch):
    api = FastAPI()

    @api.get("/api/ideas/small")
    def small():
        return {"ok": True}

    with TestClient(http_perf.SelectiveGZip(api, minimum_size=1024)) as client:
        small_body = client.get("/api/ideas/small", headers={"accept-encoding": "gzip"})
        identity = client.get("/api/ideas/small", headers={"accept-encoding": "identity"})
    assert "content-encoding" not in small_body.headers and small_body.json() == {"ok": True}
    assert "content-encoding" not in identity.headers


def _encoded_threads(monkeypatch):
    threads: list[int] = []
    original = json.JSONEncoder.encode

    def spy(self, o):
        text = original(self, o)
        if len(text) >= 10_000:
            threads.append(threading.get_ident())
        return text
    monkeypatch.setattr(json.JSONEncoder, "encode", spy)
    return threads


def test_the_alert_history_body_is_encoded_off_the_loop_with_the_same_bytes(monkeypatch):
    from ideas.alert_history_router import build_router

    class History:
        def day(self, day, *_args):
            return BIG

    app = FastAPI()
    app.include_router(build_router(History()))
    loop = _LoopThread(app)
    threads = _encoded_threads(monkeypatch)
    with TestClient(loop) as client:
        response = client.get("/api/ideas/alerts/history?date=2026-11-04")
    assert response.status_code == 200
    assert response.content == http_perf.json_body(BIG).body
    assert threads and loop.ident not in threads


def test_the_test_day_desk_body_is_encoded_in_its_threadpool_step(monkeypatch):
    from ideas import day_runs_router

    monkeypatch.setattr(day_runs_router, "_gate", lambda: {"available": True})
    monkeypatch.setattr(day_runs_router.day_runs, "desk_at", lambda run_id, when: {**BIG, "label": "TEST"})
    app = FastAPI()
    app.include_router(day_runs_router.build_router())
    loop = _LoopThread(app)
    threads = _encoded_threads(monkeypatch)
    with TestClient(loop) as client:
        response = client.get("/api/ideas/test-day/runs/r1/desk", params={"at": "2026-11-04T11:00:00+05:30"})
        refused = client.get("/api/ideas/test-day/runs/r1/desk", params={"at": "2026-11-04T11:00:00"})
    assert response.status_code == 200 and response.json()["label"] == "TEST"
    assert response.content == http_perf.json_body({**BIG, "label": "TEST"}).body
    assert threads and loop.ident not in threads
    assert refused.status_code == 422                            # the handler's own errors are unchanged


def test_the_observed_sample_worker_reads_its_config_files_off_the_loop(live, monkeypatch):  # noqa: F811
    """Old code: ``sample_seconds()`` (ideas.yaml) and ``window_end()`` (signal_engine.yaml) ran on the loop thread on
    every sample pass and build (replay: ~10 % of the loop's samples inside late wake-ups; live 2 Nov a 2.2 s culprit)."""
    import asyncio
    import pytest
    from datetime import timedelta

    from ideas import observed_signals as ob
    from ideas.tests.test_t333_observed_signals import EXIT_AT, OPEN_AT, Feed, add, service

    monkeypatch.setattr(ob, "MEMO_SECONDS", 0)
    add(live, "ce000001")
    feed = Feed(OPEN_AT + timedelta(minutes=1), 100.2)
    svc = service(live, feed)
    reads: list[int] = []
    end = svc.window_end
    svc.window_end = lambda: reads.append(threading.get_ident()) or end()
    monkeypatch.setattr(ob, "sample_seconds", lambda params=None: reads.append(threading.get_ident()) or 10.0)

    class Stop(Exception):
        pass

    async def run():
        loop_thread = threading.get_ident()
        naps = []

        async def nap(seconds):
            naps.append(seconds)
            if len(naps) == 2:
                raise Stop
        with pytest.raises(Stop):
            await svc.sample_worker(sleep=nap)
        await svc.view()
        return loop_thread
    loop_thread = asyncio.run(run())
    assert reads and loop_thread not in reads
    assert svc.cache.count("ce000001") == 2 and EXIT_AT > feed.now   # the samples are taken as before


def test_off_loop_json_keeps_a_handlers_own_response_and_its_query_parameters():
    routes = APIRouter()

    @routes.get("/a")
    @http_perf.off_loop_json
    async def a(n: int = 2):
        return {"n": n}

    @routes.get("/b")
    @http_perf.off_loop_json
    def b():
        return http_perf.Response(content=b"raw", media_type="text/plain")

    app = FastAPI()
    app.include_router(routes)
    with TestClient(app) as client:
        assert client.get("/a?n=5").json() == {"n": 5}
        assert client.get("/a?n=x").status_code == 422
        assert client.get("/b").text == "raw"
