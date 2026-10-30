"""T-602 / T-570 (server half): /monitor diet, conditional GET and a cached case-file detail read.

Root cause (T-602): every /monitor poll (desk + alerts-fx, 15 s) carried each pending entry card's full evidence
(sizing, the same daily risk block on every card, option time facts, stop check, exposure, guardrails, notification
text, backtest summary): 0.63 MB on this 9 Oct-sized fixture (live 0.53 MB). The desk needs it only for the ONE card
whose case file is open. Root cause (T-570 server half): an unchanged poll rebuilt and re-sent the whole body (no
validator), and the case-file detail read recomputed every input (quote, budget, card facts) on every call.

Every row, quote and budget here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from market_contracts import risk_config
from orchestrator.ideas import card_risk, liquidity, monitor
from orchestrator.ideas.router import monitor_view
from orchestrator.ideas.router import shared as router_shared
from orchestrator.ideas import read_views
from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_monitor_links import Tracker, at, position
from orchestrator.tests.test_runtime import make_settings
from orchestrator.tests.test_t566_inbox_diet import backtest_block, seed

MONITOR = "/api/orchestrator/monitor"
INBOX = "/api/orchestrator/inbox"
PENDING_ROWS = 60


def _quote(symbol, contract_, limits, client_factory=None):
    return {"verdict": "OK", "reasons": [], "source": "SIMULATED_LIVE", "as_of": at("10:04").isoformat(),
            "spread_pct": 1.92, "bid": 10.2, "ask": 10.4, "ltp": 10.3, "volume_units": 250000.0,
            "oi_units": 900000.0, "volume_lots": 2500.0, "oi_lots": 9000.0, "lot_size": 100,
            "limits": {"max_spread_pct": 5.0, "min_volume_lots": 100.0, "min_oi_lots": 500.0}}


@pytest.fixture
def realistic(tmp_path, monkeypatch):
    """The 9 Oct desk shape: pending option entry ideas with a live quote, the sizing block, card facts (stop check,
    option time facts, exposure), guardrails and the stored backtest-gate record, plus lapsed rows."""
    monkeypatch.setattr(monitor, "clock", lambda: at("10:05"))
    monkeypatch.setattr(monitor, "sweep", lambda *a, **k: [])
    monkeypatch.setattr(monitor, "tracker_positions", Tracker())

    async def quote(*a, **k):
        return _quote(*a, **k)
    monkeypatch.setattr(liquidity, "option_quote", quote)
    import replay_lab.backtest.lookup as lookup
    monkeypatch.setattr(lookup, "backtest_for", backtest_block)
    from orchestrator import risk_budget as rb
    from orchestrator import risk_budget_router

    async def budget():
        cfg = risk_config.load_config()
        cap = {"base": 500000.0, "source": "KITE_OPENING_BALANCE", "as_of": at("09:00").isoformat(),
               "kite_fetched_at": at("09:00").isoformat(), "opening_balance": 500000.0, "collateral": 0.0,
               "collateral_relation": "UNVERIFIED", "cap_rupees": None, "cap_binds": False, "live_cash": 480000.0,
               "live_cash_as_of": at("10:04").isoformat(), "unavailable": {}, "notes": []}
        return cfg, rb.build_budget(cfg, cap, None)
    monkeypatch.setattr(risk_budget_router, "current_budget", budget)

    async def indicators(symbol, timeout=3.0):
        return {"ltp": 101.5, "as_of": at("10:04").isoformat(), "atr": {"5minute": 0.8, "15minute": 1.4}}
    monkeypatch.setattr(card_risk, "indicators", indicators)
    settings = replace(make_settings(tmp_path / "o.sqlite3", insight=False), trade_tracker_url=None)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    with TestClient(create_app(settings)) as c:
        # the test seeds and changes rows through its own IdeaStore on the same file: it announces its committed
        # writes on the app's T-586 bus exactly as the app's live store does (api.py attach)
        from orchestrator.events import attach
        attach(store, c.app.state.decision_events)
        yield c, store


def _rows(body: dict) -> list[dict]:
    return body["queue"]["items"] + body["queue"]["blocked"] + body["queue"]["held"]


def test_desk_view_is_under_the_target_and_the_detail_read_has_the_evidence(realistic):
    """Old code: ?view=desk was ignored and the body was the full 0.63 MB; every card carried its evidence."""
    c, store = realistic
    seed(store, lapsed=40, pending=PENDING_ROWS)
    full = c.get(MONITOR)
    assert full.status_code == 200, full.text
    desk = c.get(MONITOR, params={"view": "desk"})
    assert desk.status_code == 200, desk.text
    print(f"T-602 sizes: default {len(full.content)} B, view=desk {len(desk.content)} B")
    assert len(full.content) > 500_000                   # the fixture is 9 Oct-sized (live: 0.53 MB)
    assert len(desk.content) < 400_000, len(desk.content)
    body = desk.json()
    assert body["view"] == "desk" and body["detail"]["omitted"] == list(read_views.DESK_DETAIL_KEYS)
    rows = _rows(body)
    assert len(rows) == PENDING_ROWS
    by_id = {r["event_id"]: r for r in _rows(full.json())}
    for row in rows:
        assert not set(read_views.DESK_DETAIL_KEYS) & set(row)
        old = read_views.desk_trim(by_id[row["event_id"]])   # T-566: less the fields no desk reader uses
        # what the lists, chips, CHASE flag, rule limits and sounds read is unchanged
        for k in ("status", "payload", "risk_gate", "approval", "liquidity", "category", "segment", "event_at",
                  "title", "contract_state", "reward_risk", "rr_used"):
            assert row.get(k) == old.get(k), k
    # the case file: the detail read carries every left-out field (the full backtest block, not the summary)
    one = rows[0]["event_id"]
    detail = c.get(f"{INBOX}/{one}", params={"mode": "live"})
    assert detail.status_code == 200, detail.text
    item = detail.json()["item"]
    for k in read_views.DESK_DETAIL_KEYS:
        assert k in item, k
    # T-1320 (owner 22 Oct 2026): the advisory loss warnings are on; the block never blocks (D-006)
    assert item["guardrails"]["enabled"] is True and item["guardrails"]["blocking"] is False
    assert item["sizing"]["information_only"] is True and item["time_facts"]["dte_trading"] is not None
    assert item["message"] == by_id[one]["message"] and len(item["backtest"]["layers"]) == 3
    assert item["risk_gate"]["verdict"] == by_id[one]["risk_gate"]["verdict"]
    # the default body is unchanged for alerts-fx and the app shell
    assert all("sizing" in r and "message" in r for r in _rows(full.json()))


def test_monitor_sends_an_etag_and_answers_304_with_no_work_when_nothing_changed(realistic, monkeypatch):
    """Old code: no ETag and every poll rebuilt the body (lapse sweep, links, ideas, annotation) and sent it."""
    c, store = realistic
    seed(store, lapsed=5, pending=6)
    builds = []
    real = monitor.build_monitor

    async def counting(*a, **k):
        builds.append(1)
        return await real(*a, **k)
    monkeypatch.setattr(monitor, "build_monitor", counting)
    first = c.get(MONITOR, params={"view": "desk"})
    assert first.status_code == 200 and first.headers.get("etag"), first.headers
    etag = first.headers["etag"]
    monkeypatch.setattr(router_shared, "MONITOR_REUSE_SECONDS", 0.0)   # past the T-262 burst window
    again = c.get(MONITOR, params={"view": "desk"}, headers={"If-None-Match": etag})
    assert again.status_code == 304 and again.content == b"" and again.headers["etag"] == etag
    assert again.headers.get("x-monitor-revalidated") == "unchanged"
    assert len(builds) == 1                                           # no SQLite / Tracker / annotation work
    # without If-None-Match the body always comes (the current desk keeps working); T-1380: from the same snapshot
    plain = c.get(MONITOR, params={"view": "desk"})
    assert plain.status_code == 200 and plain.json()["queue"]["items"] is not None and len(builds) == 1


def test_a_change_hint_ends_the_304_window_and_an_equal_rebuild_is_still_304(realistic, monkeypatch):
    c, store = realistic
    _, pending = seed(store, lapsed=0, pending=3)
    monkeypatch.setattr(router_shared, "MONITOR_REUSE_SECONDS", 0.0)
    etag = c.get(MONITOR, params={"view": "desk"}).headers["etag"]
    assert c.get(MONITOR, params={"view": "desk"}, headers={"If-None-Match": etag}).status_code == 304
    store.inbox.lapse(pending[0], "SIMULATED lapse")                  # a committed write -> inbox_changed hint
    changed = c.get(MONITOR, params={"view": "desk"}, headers={"If-None-Match": etag})
    assert changed.status_code == 200 and changed.headers["etag"] != etag
    assert pending[0] not in {r["event_id"] for r in _rows(changed.json())}
    # no hint, but the idle window is over: rebuilt, and as the body is equal still a 304 without the body
    etag2 = changed.headers["etag"]
    monkeypatch.setattr(monitor_view, "MONITOR_IDLE_REVALIDATE_SECONDS", 0.0)
    rebuilt = c.get(MONITOR, params={"view": "desk"}, headers={"If-None-Match": etag2})
    assert rebuilt.status_code == 304 and rebuilt.headers.get("x-monitor-revalidated") == "rebuilt"


def test_an_open_position_is_never_served_from_the_idle_window(realistic, monkeypatch):
    """Prices move without a change hint: with a position open a poll past the price window is rebuilt (T-1380: the
    window is monitoring.poll_seconds; here it is over at once), a 304 only if the body is equal."""
    c, store = realistic
    tracker = Tracker()
    tracker.items = [position("p1", "X26OCT100CE", "09:20", ltp=11.0)]
    monkeypatch.setattr(monitor, "tracker_positions", tracker)
    monkeypatch.setattr(router_shared, "MONITOR_REUSE_SECONDS", 0.0)
    monkeypatch.setattr(monitor_view, "MONITOR_PRICE_REFRESH_SECONDS", 0.0)
    first = c.get(MONITOR, params={"view": "desk"})
    assert first.status_code == 200 and first.json()["active"][0]["ltp"] == 11.0
    tracker.items = [position("p1", "X26OCT100CE", "09:20", ltp=12.5)]
    moved = c.get(MONITOR, params={"view": "desk"}, headers={"If-None-Match": first.headers["etag"]})
    assert moved.status_code == 200 and moved.json()["active"][0]["ltp"] == 12.5


def test_case_file_detail_is_not_recomputed_on_repeat_and_a_change_drops_it(realistic, monkeypatch):
    """Old code: every detail call re-ran the full annotation (quote, budget, card facts) with use_cache=False."""
    c, store = realistic
    _, pending = seed(store, lapsed=0, pending=2)
    calls = []
    real = card_risk.card_facts

    async def counting(*a, **k):
        calls.append(1)
        return await real(*a, **k)
    monkeypatch.setattr(card_risk, "card_facts", counting)
    url = f"{INBOX}/{pending[0]}"
    first = c.get(url, params={"mode": "live"})
    assert first.status_code == 200 and len(calls) == 1
    second = c.get(url, params={"mode": "live"})
    assert second.status_code == 200 and second.content == first.content and len(calls) == 1
    # the same bytes carry the same ETag: a conditional repeat is a 304 with no body
    etag = first.headers.get("etag")
    assert etag
    cond = c.get(url, params={"mode": "live"}, headers={"If-None-Match": etag})
    assert cond.status_code == 304 and cond.content == b""
    # fresh=true always recomputes
    assert c.get(url, params={"mode": "live", "fresh": "true"}).status_code == 200 and len(calls) == 2
    # a committed change to ANOTHER row keeps this one; a change to this row drops it
    store.inbox.lapse(pending[1], "SIMULATED lapse")
    assert c.get(url, params={"mode": "live"}).status_code == 200 and len(calls) == 2
    store.inbox.decide(pending[0], False, "SIMULATED rejection")
    after = c.get(url, params={"mode": "live"})
    assert after.json()["item"]["status"] == "REJECTED"


def test_json_reads_get_an_etag_and_304_and_writes_are_untouched(realistic):
    """T-570: the other per-poll desk reads (here /inbox) send no body when unchanged."""
    c, store = realistic
    seed(store, lapsed=3, pending=0)
    first = c.get(INBOX, params={"mode": "live", "limit": 50})
    etag = first.headers.get("etag")
    # T-1564: the list reads carry a strong read ETag (http_perf.read_etag: the body without its read instant)
    assert first.status_code == 200 and etag and etag.startswith('"inbox-')
    again = c.get(INBOX, params={"mode": "live", "limit": 50}, headers={"If-None-Match": etag})
    assert again.status_code == 304 and again.content == b""
    other = c.get(INBOX, params={"mode": "live", "limit": 50}, headers={"If-None-Match": 'W/"nope"'})
    assert other.status_code == 200 and other.json()["items"]
    assert "etag" not in c.post(f"{INBOX}/nope/reject", json={"note": ""}).headers


def test_etag_weak_comparison():
    from orchestrator.http_perf import etag_matches
    assert etag_matches('W/"abc"', '"abc"') and etag_matches('"x", W/"abc"', 'W/"abc"') and etag_matches("*", '"a"')
    assert not etag_matches(None, '"a"') and not etag_matches('"b"', '"a"')
