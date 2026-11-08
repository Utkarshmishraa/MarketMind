"""T-2216 / T-2510 (slow list 31 Oct, off-market, eight deploys in a day): the ideas reads that were over budget for the
browser were 11-150 ms warm; the slow answers were each start's first reads. These tests pin the causes found on the
request path. Each failed on the old code. Fixed clock, counters of the expensive calls (no timing, no sleeps), SIMULATED
rows, no network."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import session_outcomes as so
from ideas import startup_warm
from ideas.ideas import monitor

