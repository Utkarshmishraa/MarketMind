"""T-566: /inbox and /monitor diet (9 Oct session: /monitor p50 5.8 s, /inbox p50 4.3 s, 1.6 MB bodies).

Root cause: annotate_gate annotated every row of a list read one after another (thread hops, a 3 s signal-engine read,
a quote per card) and attached the full 9-11 KB backtest block to ~190 LAPSED rows the desk only reads status and time
for. These tests pin the fix on a 9 Oct-sized fixture (190 lapsed + 60 pending option ideas): lapsed rows get the
light shape, lists carry a backtest summary, the full annotation stays on the detail read and on view=full, and the
pending rows are annotated concurrently. Every row and quote is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import json
import time as _time
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas import liquidity, monitor
from orchestrator.ideas.router import card_annotation
from orchestrator.ideas import read_views
from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_monitor_links import Tracker, at, contract
from orchestrator.tests.test_runtime import make_settings

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

INBOX = "/api/orchestrator/inbox"
MONITOR = "/api/orchestrator/monitor"
LAPSED_ROWS, PENDING_ROWS = 190, 60


def _stats(n: int, exp: float) -> dict:
    return {"n": n, "t1_rate": 0.5, "expectancy_rupees": exp, "total_rupees": exp * n, "worst_trade_rupees": -5199.81,
            "worst_day_rupees": -5199.81, "max_drawdown_rupees": 5199.81, "avg_time_to_t1_minutes": 61.0,
            "from": "2026-09-29", "to": "2026-09-30", "sessions": n,
            "baseline": {"n": n, "min_n": 30, "sufficient": False, "rate": 0.5, "interval": [0.2065, 1.0],
                         "ci_level": 0.95, "reward_risk": 0.625, "no_skill_rate": 0.6154, "no_skill_empirical": None,
                         "break_even_rate": 0.6154, "break_even_after_costs": 0.7866,
                         "text": f"T1 rate: n too small (n={n}, minimum 30); rate not shown",
                         "excursion": {"winners": {"n": 1, "median_mfe_r": None, "median_mae_r": None},
                                       "losers": {"n": 0, "median_mfe_r": None, "median_mae_r": None}}}}


def backtest_block(symbol="X", family="STAGED_BREAKOUT", side="CE", *_args, **_kwargs) -> dict:
    """A SIMULATED block with the shape of replay_lab.backtest.lookup.backtest_for (three layers, ~9 KB)."""
    layers = {}
    for key, n in (("REAL_OPTION|minute", 3), ("MODELLED|5minute", 12), ("MODELLED|minute", 4)):
        layer, interval = key.split("|")
        layers[key] = {"layer": layer, "interval": interval, "explain": f"SIMULATED {layer} explanation " * 4,
                       "period": {"trades": 734, "sessions": 34, "development": {"from": "2026-09-29", "to": "2026-09-30",
                                                                                 "sessions": 2},
                                  "holdout": {"from": "2026-08-10", "to": "2026-10-08", "sessions": 32}},
                       "symbol": {"development": _stats(n, -120.5), "holdout": _stats(n, 80.0)},
                       "universe": {"development": _stats(n * 40, 15.0), "holdout": _stats(n * 40, -3.0)}}
    return {"status": "OK", "reason": None, "symbol": symbol, "family": family, "side": side,
            "primary": "REAL_OPTION|minute", "layers": layers, "generated_at": "2026-10-08T13:26:45+00:00",
            "config_version": "850eb6369016", "costs_version": "2dca8f5fa392", "horizon_sessions": 2, "lots": 1}


def gate_record(event_id: str) -> dict:
    """The stored T-225 backtest-gate verdict (shadow mode), SIMULATED, ~700 bytes like the live ones."""
    return {"cache_age_sessions": 1, "cache_config_version": "9739335c1f27", "cache_covered_through": "2026-10-02",
            "cell": {"own": None, "peer": None, "peer_source": None, "real_option": None, "source": None},
            "certification": None, "ci_level": 0.9, "code": "UNPROVEN_FAMILY", "config_version": "433da5579525",
            "evaluated_at": "2026-10-05T04:30:00+00:00", "event_id": event_id, "event_type": "IDEA",
            "family": "STAGED_BREAKOUT", "kind": "OPTION", "layer": "MODELLED|5minute", "mode": "shadow",
            "reason": "STAGED_BREAKOUT is UNPROVEN (class UNPROVEN)",
            "reasons": [{"code": "UNPROVEN_FAMILY", "detail": "STAGED_BREAKOUT is UNPROVEN (class UNPROVEN)"},
                        {"code": "REGIME_INELIGIBLE", "detail": "STAGED_BREAKOUT CE not eligible in TREND_DOWN"}],
            "regime": {"alignment": "NEUTRAL", "market_regime": "TREND_DOWN|NORMAL_VOL", "s1_direction": -1},
            "routing": "UNCHANGED", "run_id": "1fea6af62fef4e52822e830a84567430", "schema": 1, "session": "2026-10-05",
            "side": "CE", "symbol": "X", "thresholds": "UNCALIBRATED", "verdict": "HOLD"}


def seed(store: IdeaStore, lapsed: int = LAPSED_ROWS, pending: int = PENDING_ROWS,
         rejected: int = 0) -> tuple[list[str], list[str]]:
    """`lapsed` rows (every fifth one a STOP_HIT notice, the rest entry ideas), `pending` entry ideas and `rejected`
    decided ones (returned with the lapsed ids)."""
    lapsed_ids, pending_ids = [], []
    for n in range(lapsed + pending + rejected):
        event_id = f"sim{n:04d}"
        when = at("09:30") if n < lapsed else at("10:00")
        sym = f"X26OCT{100 + n}CE"
        event_type = "STOP_HIT" if n < lapsed and n % 5 == 4 else "IDEA"
        payload = {"idea_id": f"idea{n:04d}", "event_type": event_type, "kind": "OPTION", "mode": "ALERT", "side": "BUY",
                   "symbol": "X", "price": 10.0, "contract": contract(sym, 1000 + n),
                   "detail": {"stop": 8.0, "targets": [11.0, 12.0, 13.0], "reasons": ["SIMULATED breakout"]},
                   "backtest_gate": gate_record(event_id)}
        store.inbox.accept(event_id=event_id, source="IDEAS", category="OPTION_IDEA", title=f"IDEA · {sym} (SIMULATED)",
                           message=("SIMULATED option idea: buy above 10.00, stop 8.00, targets 11 / 12 / 13. " * 8),
                           payload=payload, symbol="X", event_at=when.isoformat())
        if n < lapsed:
            store.inbox.lapse(event_id, "end of session")
            lapsed_ids.append(event_id)
        elif n >= lapsed + pending:
            store.inbox.decide(event_id, False, "SIMULATED rejection")
            lapsed_ids.append(event_id)
        else:
            pending_ids.append(event_id)
    return lapsed_ids, pending_ids


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(monitor, "clock", lambda: at("10:05"))
    monkeypatch.setattr(monitor, "sweep", lambda *a, **k: [])            # the fixture rows keep their status
    monkeypatch.setattr(monitor, "tracker_positions", Tracker())

    async def no_prefetch(*_a, **_k):
        return {}
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", no_prefetch)

    async def no_quote(symbol, contract_, limits, client_factory=None):   # NO_QUOTE (fail closed), no network
        return liquidity.build_quote(None, contract_, limits)
    monkeypatch.setattr(liquidity, "option_quote", no_quote)
    import replay_lab.backtest.lookup as lookup
    monkeypatch.setattr(lookup, "backtest_for", backtest_block)
    from orchestrator import risk_budget_router

    async def no_budget():
        raise RuntimeError("SIMULATED: no risk budget in this test")
    monkeypatch.setattr(risk_budget_router, "current_budget", no_budget)
    settings = replace(make_settings(tmp_path / "o.sqlite3", insight=False), trade_tracker_url=None)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    with TestClient(create_app(settings)) as c:
        yield c, store


def test_inbox_list_is_light_for_lapsed_rows_and_small(client):
    """The desk `history` read (limit=200) on 9 Oct: 190 of 200 rows were LAPSED, 10 decided (2.5 MB, 74 % backtest
    blocks). Here 190 lapsed + 10 rejected; the pending shape is covered by the monitor test below."""
    c, store = client
    decided, pending = seed(store, pending=0, rejected=10)
    response = c.get(INBOX, params={"mode": "live", "limit": 200})
    assert response.status_code == 200, response.text
    body = response.json()
    rows = {i["event_id"]: i for i in body["items"]}
    assert len(rows) == 200 and body["view"] == "list"
    # old code: every row carried the full ~9 KB backtest block and every gate reason (~2.3 MB for this read)
    assert len(response.content) < 400_000, len(response.content)
    for event_id in decided:
        row = rows[event_id]
        assert row["status"] in ("LAPSED", "REJECTED") and "backtest" not in row
        assert row["risk_gate"]["view"] == "light" and row["risk_gate"]["verdict"] == "N/A"
        assert row["approval"]["state"] == "REFUSED"                    # a lapsed row is never approvable
        # what the desk history and the closed-trade review read is still there
        assert row["title"] and row["event_at"] and row["decided_at"] and row["decision_note"]
        assert row["payload"]["contract"]["tradingsymbol"] and row["payload"]["detail"]["stop"] == 8.0
        assert row["payload"]["backtest_gate"]["verdict"] == "HOLD" and "reasons" not in row["payload"]["backtest_gate"]
        assert "history" not in row                                       # the status-change log is on the detail read
        if row["payload"]["event_type"] == "IDEA":                        # the desk lists it: its case file shows these
            assert row["message"].startswith("SIMULATED option idea")
            assert {ch["name"] for ch in row["risk_gate"]["checks"]} == set(card_annotation.LIGHT_RULE_CHECKS)
            assert any(ch["name"] == "last_entry_time" and len(str(ch["limit"])) == 5 for ch in row["risk_gate"]["checks"])
        else:                                                             # a STOP_HIT notice: listed by title only
            assert "message" not in row and row["risk_gate"]["checks"] == []
    for event_id in pending:
        row = rows[event_id]
        assert row["risk_gate"]["verdict"] in ("PASS", "BLOCK", "UNAVAILABLE") and row["risk_gate"]["checks"]
        assert row["liquidity"]["verdict"] == "NO_QUOTE" and "LIQUIDITY_NO_QUOTE" in row["blocked_by"]
        assert row["approval"]["state"] == "REFUSED"                    # no live quote: fail closed, as before
        bt = row["backtest"]
        assert bt["view"] == "summary" and bt["summary"]["n"] == 3 and bt["summary"]["class"] == "NEGATIVE"
        dev = bt["layers"][bt["primary"]]["symbol"]["development"]
        assert dev["n"] == 3 and dev["expectancy_rupees"] == -120.5 and "baseline" not in dev
        assert len(json.dumps(bt)) < 1500
        assert row["message"] and row["history"] is not None              # an actionable row keeps both
        assert row["payload"]["backtest_gate"]["code"] == "UNPROVEN_FAMILY"
        assert all("reason" in ch for ch in row["risk_gate"]["checks"] if ch["status"] in ("FAIL", "UNAVAILABLE"))


def test_full_view_and_detail_keep_the_full_annotation(client):
    c, store = client
    lapsed, pending = seed(store, lapsed=3, pending=2)
    full = c.get(INBOX, params={"mode": "live", "view": "full"}).json()
    assert full["view"] == "full"
    for row in full["items"]:
        assert row["backtest"]["layers"]["MODELLED|5minute"]["symbol"]["development"]["baseline"]["min_n"] == 30
        assert row["risk_gate"].get("view") != "light"
    detail = c.get(f"{INBOX}/{lapsed[0]}", params={"mode": "live"})
    assert detail.status_code == 200, detail.text
    item = detail.json()["item"]
    assert item["event_id"] == lapsed[0] and item["status"] == "LAPSED"
    assert len(item["backtest"]["layers"]) == 3 and item["backtest"].get("view") is None
    assert item["risk_gate"].get("view") != "light" and item["payload"]["backtest_gate"]["reasons"]
    assert c.get(f"{INBOX}/nope", params={"mode": "live"}).status_code == 404


def test_monitor_with_60_pending_ideas_is_small(client):
    """60 pending entry ideas, each failing its quote checks (the longest gate text): the old body was ~1.1 MB."""
    c, store = client
    _, pending = seed(store, lapsed=0)
    response = c.get(MONITOR)
    assert response.status_code == 200, response.text
    body = response.json()
    rows = body["queue"]["items"] + body["queue"]["blocked"]
    assert len(rows) == PENDING_ROWS
    assert len(response.content) < 450_000, len(response.content)
    assert sum(len(json.dumps(r["backtest"])) for r in rows) < 0.15 * len(response.content)


def test_queue_view_and_monitor_rows_carry_the_summary(client):
    c, store = client
    _, pending = seed(store, lapsed=5, pending=6)
    queue = c.get(INBOX, params={"mode": "live", "view": "queue", "limit": 50}).json()
    assert sorted(i["event_id"] for i in queue["items"]) == sorted(pending)
    assert all(i["backtest"]["view"] == "summary" for i in queue["items"])
    body = c.get(MONITOR).json()
    rows = body["queue"]["items"] + body["queue"]["blocked"]
    assert sorted(i["event_id"] for i in rows) == sorted(pending)
    for row in rows:
        assert row["backtest"]["view"] == "summary" and row["risk_gate"]["checks"] and row["approval"]["state"]


def test_pending_rows_are_annotated_concurrently(client, monkeypatch):
    """Each card's own async step (here a SIMULATED 0.25 s quote read) overlaps with the others: 12 cards took 12 x
    0.25 s = 3 s one after another on the old code; with up to ANNOTATE_CONCURRENCY at a time it is two rounds."""
    c, store = client
    seed(store, lapsed=0, pending=12)
    calls = {"n": 0, "peak": 0, "open": 0}

    async def slow_quote(symbol, contract_, limits, client_factory=None):
        calls["n"] += 1
        calls["open"] += 1
        calls["peak"] = max(calls["peak"], calls["open"])
        await asyncio.sleep(0.25)
        calls["open"] -= 1
        return liquidity.build_quote(None, contract_, limits)
    monkeypatch.setattr(liquidity, "option_quote", slow_quote)
    started = _time.monotonic()
    response = c.get(INBOX, params={"mode": "live", "view": "queue", "limit": 50})
    elapsed = _time.monotonic() - started
    assert response.status_code == 200 and len(response.json()["items"]) == 12
    assert calls["n"] == 12
    assert 1 < calls["peak"] <= card_annotation.ANNOTATE_CONCURRENCY
    assert elapsed < 1.6, elapsed                                     # old code: >= 3.0 s


def test_light_rows_are_cached_by_row_version(client, monkeypatch):
    """A poll does not re-evaluate an unchanged lapsed row; a status change (its version) does."""
    c, store = client
    lapsed, _ = seed(store, lapsed=4, pending=0)
    from orchestrator.ideas import risk_gate
    real = risk_gate.evaluate
    seen: list[str] = []

    def counted(subject, context, config):
        seen.append(subject.get("event_type"))
        return real(subject, context, config)
    monkeypatch.setattr(risk_gate, "evaluate", counted)
    assert c.get(INBOX, params={"mode": "live"}).status_code == 200
    first = len(seen)
    assert first == 4
    assert c.get(INBOX, params={"mode": "live"}).status_code == 200
    assert len(seen) == first                                         # second poll: served from the row cache
    store.inbox.restore(lapsed[0], "SIMULATED restore")                # new row version -> annotated again (now full)
    # the app's own store announces this write (inbox_changed); this test's store is another connection, so the hint
    # is published here (an unannounced write is served from the kept list body for READ_REVALIDATE_SECONDS)
    c.app.state.decision_events.change("inbox_changed", [lapsed[0]])
    assert c.get(INBOX, params={"mode": "live"}).status_code == 200
    assert len(seen) == first + 1


def test_backtest_summary_keeps_what_the_desk_reads():
    block = backtest_block()
    summary = read_views.backtest_summary(block)
    key = summary["primary"]
    # desk-model / coach: bt.primary -> layers[key].symbol.development {n, t1_rate, expectancy_rupees}
    dev = summary["layers"][key]["symbol"]["development"]
    assert (dev["n"], dev["t1_rate"], dev["expectancy_rupees"]) == (3, 0.5, -120.5)
    assert summary["layers"][key]["layer"] == "REAL_OPTION"
    assert summary["layers"][key]["universe"]["development"]["n"] == 120
    assert summary["summary"] == {"layer": key, "n": 3, "expectancy_rupees": -120.5, "min_n": 30, "class": "NEGATIVE",
                                  "layers_total": 3}
    assert read_views.backtest_summary(summary) is summary            # idempotent
    unavailable = {"status": "UNAVAILABLE", "layers": {}, "primary": None, "reason": "no backtest"}
    out = read_views.backtest_summary(unavailable)
    assert out["reason"] == "no backtest" and out["layers"] == {} and out["summary"]["class"] == "NONE"
    assert len(json.dumps(summary)) * 6 < len(json.dumps(block))


def test_history_list_compacts_the_nifty_context_and_full_view_keeps_it(tmp_path, monkeypatch):
    """GET /history?limit=200 carried a 2.6 KB NIFTY context per decision (523 KB of 1.1 MB on 9 Oct). The list keeps
    every field a list reader uses (AIAD trade desk compact_nifty_context: summary, levels, integrity status, source
    state, as_of); view=full returns the stored decision unchanged."""
    from datetime import datetime, timedelta, timezone

    import httpx

    from orchestrator.market_client import MarketClient
    from orchestrator.storage import Repository
    monkeypatch.setenv("CONTRACT_FACTS_WORKER_ENABLED", "false")
    settings = replace(make_settings(tmp_path / "h.sqlite3"), insight_data_url="http://127.0.0.1:9")
    repo = Repository(settings.database_path)
    market = MarketClient(settings, httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(404, json={}))))
    app = create_app(settings, repo, market=market)
    checks = [{"name": f"CHECK_{i}", "status": "PASS", "mode": "blocking", "detail": "SIMULATED integrity detail " * 6}
              for i in range(6)]
    ctx = {"as_of": "2026-10-05T04:30:00+00:00", "kind": "NIFTY_MARKET_CONTEXT", "information_only": True,
           "entry_alerts": False, "decision_basis": "SIMULATED basis " * 6, "notes": ["LAST_15_MINUTES"],
           "summary": {"bias": "BULLISH", "strength": "MODERATE", "text": "SIMULATED", "close": 22563.2},
           "levels": {"previous_day": {"date": "2026-10-02", "high": 1.0, "low": 0.5, "close": 0.8},
                      "opening_range": {"high": 1.0, "low": 0.9, "complete": True}, "nearest_support": 0.95,
                      "nearest_resistance": None},
           "integrity": {"status": "PASS", "evidence_usable": True, "checks": checks, "limits": "SIMULATED " * 10},
           "source": {"state": "SINGLE_SOURCE", "keys": ["ZERODHA"], "label": "SIMULATED label " * 5}}
    base = datetime.now(timezone.utc) + timedelta(minutes=1)
    with TestClient(app) as c:
        with repo.connect() as conn:
            for i in range(20):
                payload = {"decision_id": f"d{i}", "decision": "NO_TRADE", "nifty_context": ctx}
                conn.execute("INSERT INTO decisions (id, created_at, instrument, decision, conflict, data_confidence,"
                             " payload_json) VALUES (?,?,?,?,?,?,?)",
                             (f"d{i}", (base + timedelta(seconds=i)).isoformat(), "NIFTY", "NO_TRADE", 0, "HIGH",
                              json.dumps(payload)))
        listed = c.get("/api/orchestrator/history", params={"limit": 20})
        full = c.get("/api/orchestrator/history", params={"limit": 20, "view": "full"})
    assert listed.status_code == full.status_code == 200
    row = next(i for i in listed.json()["items"] if i.get("decision_id") == "d0")
    compact = row["nifty_context"]
    assert compact["view"] == "compact" and "checks" not in compact["integrity"] and "decision_basis" not in compact
    assert compact["integrity"]["status"] == "PASS" and compact["source"]["state"] == "SINGLE_SOURCE"
    assert compact["summary"] == ctx["summary"] and compact["levels"] == ctx["levels"] and compact["as_of"] == ctx["as_of"]
    assert len(listed.content) * 2 < len(full.content)               # old code: the list was the full body
    assert next(i for i in full.json()["items"] if i.get("decision_id") == "d0")["nifty_context"] == ctx
