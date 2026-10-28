"""T-1660 (owner 24 Oct 2026: "pages still slow"): Options settled at 6.5 s live (off-market, Kite logged out) with
atm-signals 1.5 s, smart-money/NIFTY 1.2 s and decision/NIFTY 1.0 s.

Root cause: the signal model sat behind a 3-second cache, so every page open missed it, and the page's parallel reads
each computed the same symbol again (atm-signals computes all four indices, smart-money and decision NIFTY once more)
on threads behind one GIL. On a closed market the model is a pure function of the recorded snapshots, so it is now kept
until a snapshot is recorded or pruned (or the date changes, or the market opens), and parallel callers share one
computation. These tests fail on the old code (a second round of reads computed again; parallel reads computed NIFTY
up to three times). Budget: mia/config/ui/perf-budget.json apiP95Ms["market-data"] (one config, no literal here).
SIMULATED snapshots; no Kite, no network."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from insight_data import signals as sg
from insight_data import signals_api as api
from insight_data.tests.test_signals import DAY, build_store

BUDGET = json.loads((Path(__file__).resolve().parents[2] / "config" / "ui" / "perf-budget.json").read_text("utf-8"))
MARKET_DATA_P95_MS = BUDGET["apiP95Ms"]["market-data"]
OPTIONS_READS = ("/api/signals/atm-signals", "/api/signals/smart-money/NIFTY", "/api/signals/decision/NIFTY",
                 "/api/confluence/NIFTY?range=2")


@pytest.fixture
def closed_app(tmp_path, monkeypatch):
    from insight_data.api import create_app
    from insight_data.chain import InsightData
    from insight_data.tests.test_insight_data import FakeKite
    monkeypatch.setattr(api, "market_session", lambda now=None: {"is_market_open": False})
    computed: list[str] = []
    real = sg.compute

    def counting(store, symbol, *a, **k):
        computed.append(symbol.upper())
        return real(store, symbol, *a, **k)
    monkeypatch.setattr(sg, "compute", counting)
    store = build_store(tmp_path, 150)
    app = create_app(data=InsightData(FakeKite(), ttl=0), store=store, record=False)
    return app, store, computed


async def _gather(app, paths):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        return await asyncio.gather(*[client.get(p) for p in paths])


def test_parallel_page_reads_compute_each_symbol_once_and_a_closed_market_keeps_the_model(closed_app, monkeypatch):
    app, store, computed = closed_app
    first = asyncio.run(_gather(app, OPTIONS_READS))
    assert all(r.status_code == 200 for r in first)
    assert computed.count("NIFTY") == 1, f"parallel reads computed NIFTY {computed.count('NIFTY')} times: {computed}"
    # the next page open, well past the old 3-second window: answered from the kept model, the same bodies
    real_monotonic = time.monotonic
    monkeypatch.setattr(api.time, "monotonic", lambda: real_monotonic() + 3600)
    before = len(computed)
    again = asyncio.run(_gather(app, OPTIONS_READS))
    assert len(computed) == before, f"a closed market recomputed {computed[before:]}"
    # T-1973: atm-signals also says how it was served (computed first, from memory again); the bodies are the same
    served = ("served", "age_seconds", "refreshing")
    def body(r):
        return {k: v for k, v in r.json().items() if k not in served}
    assert [body(r) for r in again] == [body(r) for r in first]
    assert again[0].json()["served"] == "cached" and again[0].json()["as_of"] == first[0].json()["as_of"]


def test_a_new_recorded_snapshot_or_the_market_opening_recomputes(closed_app, monkeypatch):
    app, store, computed = closed_app
    asyncio.run(_gather(app, ("/api/signals/decision/NIFTY",)))
    n = len(computed)
    with store.connect() as conn:   # the recorder stores one more minute
        at = (DAY + timedelta(minutes=150)).isoformat()
        prev = conn.execute("SELECT max(id) FROM chain_snapshots WHERE symbol = 'NIFTY'").fetchone()[0]
        new = conn.execute("INSERT INTO chain_snapshots (captured_at, quote_time, symbol, expiry, source, spot, atm, pcr, pcr_atm_5,"
                           " max_pain, total_ce_oi, total_pe_oi) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                           (at, at, "NIFTY", "2026-10-06", "KITE_LIVE", 22560.0, 22550.0, 1.0, 1.0, 22550.0, 1, 1)).lastrowid
        conn.execute("INSERT INTO chain_rows (snapshot_id, strike, side, ltp, bid, ask, oi, oi_change, volume, iv) "
                     "SELECT ?, strike, side, ltp, bid, ask, oi, oi_change, volume, iv FROM chain_rows WHERE snapshot_id = ?",
                     (new, prev))
    body = asyncio.run(_gather(app, ("/api/signals/decision/NIFTY",)))[0].json()
    assert len(computed) == n + 1 and body["snapshot_last"].startswith("2026-10-05T11:45")
    monkeypatch.setattr(api, "market_session", lambda now=None: {"is_market_open": True})
    asyncio.run(_gather(app, ("/api/signals/decision/NIFTY",)))
    assert len(computed) == n + 2, "the market opening did not leave the closed-market model"


def test_options_signal_reads_answer_inside_the_market_data_budget(closed_app):
    app, store, computed = closed_app
    asyncio.run(_gather(app, OPTIONS_READS))         # the first page open computes
    samples = {p: [] for p in OPTIONS_READS}

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            for _ in range(8):
                for p in OPTIONS_READS:
                    t = time.perf_counter()
                    assert (await client.get(p)).status_code == 200
                    samples[p].append((time.perf_counter() - t) * 1000)
    asyncio.run(run())
    p95 = {p: sorted(s)[max(0, round(0.95 * len(s)) - 1)] for p, s in samples.items()}
    over = {p: round(v) for p, v in p95.items() if v > MARKET_DATA_P95_MS}
    assert not over, f"over the {MARKET_DATA_P95_MS} ms market-data budget: {over}"
