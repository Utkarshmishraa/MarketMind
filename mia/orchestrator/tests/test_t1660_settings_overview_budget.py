"""T-1660 (owner 24 Oct 2026: "pages still slow"): System settled at 5.1 s live; GET /api/orchestrator/settings-overview
took ~1.0 s in the page and ~0.5 s alone, on every read.

Root cause (profiled on the real registry): each read parsed the settings registry and ~30 settings YAML files again,
~95 % of the read. They now go through the one parse-once-per-content cache (mia/config_cache.py, T-1515; an edit is
read on the next call). These tests fail on the old code (31 files parsed again; p95 ~0.7-0.9 s on the dev PC). The
budget is the decisions service's per-endpoint p95 in mia/config/ui/perf-budget.json (apiP95Ms.decisions; one config,
no literal here)."""
from __future__ import annotations

import json
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import settings_overview as so

BUDGET = json.loads((Path(__file__).resolve().parents[2] / "config" / "ui" / "perf-budget.json").read_text("utf-8"))
DECISIONS_P95_MS = BUDGET["apiP95Ms"]["decisions"]


def test_a_repeat_overview_parses_no_settings_file_again(tmp_path, monkeypatch):
    """T-1669: the backtest fingerprint readers (gate_store's version, ideas/params) are included now: the repeat read
    parses no YAML at all and does not hash the ~50 fingerprinted files again (it took 36-56 ms per read live)."""
    from replay_lab.backtest import gate_store
    so.build_overview(data_dir=tmp_path)
    callers, hashed = [], []
    real, real_impl = yaml.safe_load, gate_store.implementation_version

    def counting(text, *a, **k):
        callers.append([Path(f.filename).as_posix() for f in traceback.extract_stack()][-3])
        return real(text, *a, **k)
    monkeypatch.setattr(yaml, "safe_load", counting)
    monkeypatch.setattr(gate_store, "implementation_version", lambda *a, **k: hashed.append(1) or real_impl(*a, **k))
    so.build_overview(data_dir=tmp_path)
    assert not callers, f"the repeat read parsed {len(callers)} settings files again: {callers}"
    assert not hashed, "the repeat read hashed the backtest fingerprint files again"


def test_settings_overview_answers_inside_the_decisions_budget(tmp_path):
    app = FastAPI()
    app.include_router(so.router(SimpleNamespace(database_path=str(tmp_path / "trading.db"), config_dir=str(so.MIA_DIR / "config"))))
    client = TestClient(app)
    assert client.get("/api/orchestrator/settings-overview").status_code == 200   # the first read after a start
    samples = []
    for _ in range(8):
        t = time.perf_counter()
        assert client.get("/api/orchestrator/settings-overview").status_code == 200
        samples.append((time.perf_counter() - t) * 1000)
    p95 = sorted(samples)[max(0, round(0.95 * len(samples)) - 1)]
    assert p95 <= DECISIONS_P95_MS, f"settings-overview p95 {p95:.0f} ms > {DECISIONS_P95_MS} ms: {[round(s) for s in samples]}"
