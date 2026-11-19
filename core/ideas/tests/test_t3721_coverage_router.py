"""T-3721 wired: GET /api/ideas/coverage-matrix serves the after-close step's stored matrix, or says what fills it and when it last ran.
Fixtures only. The old code had the pure matrix with no stored result and no read."""
from __future__ import annotations

from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import coverage_router as cr
from shared.session import IST

STATUS = {"job": "coverage", "last_session": "2026-11-19", "last_status": "SUCCESS", "last_finished_at": None, "last_result": "ok", "next_run_at": None}
STORED = {"label": "RESEARCH / READ-ONLY: counted from recorded live sessions and alerts", "built_at": "2026-11-19T16:40:00+00:00",
          "first_recorded_session": "2026-10-05", "recorded_sessions": 32, "min_sessions": 5, "conditions": ["range_day"], "kinds": ["stocks"],
          "matrix": {"range_day": {"sessions": 20, "stocks": {"alerts": 0, "sessions_with_alert": 0, "state": "GAP", "families": {}}}},
          "calibratable": {"cells": {}, "calibratable_now": [], "blocked": []}, "history_sessions": {"range_day": 700}, "basis": "NIFTY 50's own day"}


def client(stored, status=STATUS):
    app = FastAPI()
    app.include_router(cr.build_router(lambda: stored, lambda: datetime(2026, 11, 20, 9, 0, tzinfo=IST), lambda job, at: {**status, "job": job}))
    return TestClient(app)


def test_the_stored_matrix_is_served_with_its_label_sample_size_and_the_job_that_fills_it():
    got = client(STORED).get("/api/ideas/coverage-matrix").json()
    assert got["state"] == "OK" and got["recorded_sessions"] == 32 and got["label"].startswith("RESEARCH / READ-ONLY")
    assert got["matrix"]["range_day"]["stocks"]["state"] == "GAP" and got["job"]["name"] == "Coverage job" and got["fills"] == cr.FILLS


def test_with_no_stored_result_it_says_which_job_fills_it_and_when_it_last_ran():
    got = client(None).get("/api/ideas/coverage-matrix").json()
    assert got["state"] == "EMPTY" and got["matrix"] == {} and "has not run" in got["reason"]
    assert got["job"]["last_session"] == "2026-11-19" and got["job"]["job"] == "coverage"


def test_an_unreadable_result_is_stated_never_an_empty_matrix():
    def broken():
        raise OSError("disk")
    app = FastAPI()
    app.include_router(cr.build_router(broken, lambda: datetime(2026, 11, 20, 9, 0, tzinfo=IST), lambda job, at: STATUS))
    got = TestClient(app).get("/api/ideas/coverage-matrix").json()
    assert got["state"] == "UNAVAILABLE" and "could not be read" in got["reason"]
