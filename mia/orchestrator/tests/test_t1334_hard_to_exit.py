"""T-1334, revised by the owner 22 Oct ~15:15 (T-1348): "lets skip hard to exit trades as those are risky, keep on left
menu but folded at the footer bar". A pending option entry whose ONLY problem is its thin live quote (risk.yaml
option_quality spread / volume / OI checks FAIL, nothing else) is stamped hard_to_exit.entry_alert and listed in its own
queue.hard_to_exit: never in queue.items (so the alert shell never chimes it) and never in the counts. It is never
approvable (T-2127), and T-2138: the lane reads the Desk's take-or-watch rule (desk_action.verdict), not the retired
approval OVERRIDE state. Any other failure keeps the card in queue.blocked: quote_vs_levels, premium_chase, fo_ban,
INVALID_LEVELS, and NO_QUOTE stays REFUSED.

Old code (T-1334 13:45): the thin-only card was in queue.items, counted and chimed.
Every quote and card here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas import liquidity, monitor
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_runtime import make_settings

MONITOR = "/api/orchestrator/monitor"
CONTRACT = {"label": "X 27 OCT 100 CE", "tradingsymbol": "X26OCT100CE", "option_type": "CE", "lot_size": 1000,
            "expiry_display": "27 Oct 2026", "underlying": "X"}


def _leg(bid=9.9, ask=10.0, ltp=10.0, volume=200_000, oi=900_000):
    return {"tradingsymbol": "X26OCT100CE", "bidprice": bid, "askPrice": ask, "lastPrice": ltp,
            "totalTradedVolume": volume, "openInterest": oi}


CLOCK = datetime(2026, 10, 5, 10, 35, tzinfo=IST)


def _chain(leg: dict) -> dict:
    return {"symbol": "X", "source": "KITE_LIVE", "timestamp": (CLOCK - timedelta(seconds=10)).isoformat(),
            "lot_size": None, "strikes": [{"strikePrice": 100.0, "CE": leg, "PE": {}}]}


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setattr(monitor, "clock", lambda: CLOCK)
    monkeypatch.setattr(monitor, "sweep", lambda *a, **k: [])

    async def no_positions(url, timeout):
        return {"items": [], "day": {"trades": 0}, "sync": {"last_sync_at": None}}, None
    monkeypatch.setattr(monitor, "tracker_positions", no_positions)
    from orchestrator.ideas.router import shared as router_shared
    monkeypatch.setattr(router_shared, "MONITOR_REUSE_SECONDS", 0.0)
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    store.inbox.accept(event_id="hte-1", source="IDEAS", category="OPTION_IDEA", title="NEW IDEA · X (SIMULATED)",
                       message="SIMULATED test idea", symbol="X", event_at="2026-10-05T10:30:00+05:30",
                       payload={"idea_id": "i-hte", "kind": "OPTION", "event_type": "IDEA", "price": 10.0,
                                "contract": CONTRACT, "detail": {"stop": 8.0, "targets": [10.5, 11.0, 12.0]}})
    state = {"chain": None, "banned": set()}
    from orchestrator.ideas import ban_gate
    monkeypatch.setattr(ban_gate, "status", lambda _list, day: {"loaded": True, "symbols": state["banned"],
                                                                "date": "2026-10-05", "basis": "TODAY"})

    async def quote(symbol, contract, limits, client_factory=None):   # the card's live quote, judged at the clock
        return liquidity.build_quote(state["chain"], contract, limits, now=CLOCK)
    monkeypatch.setattr(liquidity, "option_quote", quote)
    with TestClient(create_app(settings)) as client:
        yield client, store, state


def _card(body: dict) -> tuple[str, dict]:
    queue = body["queue"]
    for lane in ("items", "blocked", "hard_to_exit", "held"):
        for item in queue[lane]:
            if item["event_id"] == "hte-1":
                return lane, item
    raise AssertionError("card not listed")


def test_hard_to_exit_thin_only_card_is_skipped_into_its_own_list(desk):
    client, _store, state = desk
    state["chain"] = _chain(_leg(volume=1_000))                 # 1 lot traded: THIN on volume only
    for view in (None, "desk"):
        body = client.get(MONITOR, params={"view": view} if view else {}).json()
        lane, card = _card(body)
        assert lane == "hard_to_exit", "T-1334 (13:45) listed it in queue.items, counted and chimed"
        assert card["hard_to_exit"]["entry_alert"] is True
        assert card["risk_gate"]["verdict"] == "BLOCK" and card["approval"]["state"] == "OVERRIDE"
        assert card["hard_to_exit"]["line"].startswith("hard to exit: volume ")
        assert body["counts"]["queue"] == 0 and body["counts"]["blocked"] == 0
        assert body["queue"]["counts"]["hard_to_exit"] == 1
        assert body["queue"]["counts"]["pending_by_segment"]["FNO"] == 0
    alerts = client.get(MONITOR, params={"view": "alerts"}).json()
    assert alerts["queue"]["items"] == [], "the alert shell reads queue.items only: nothing to chime"


@pytest.mark.parametrize("leg, check", [
    (_leg(bid=2.25, ask=2.33, ltp=2.31, volume=1_000), "quote_vs_levels"),   # live price below the stop: void
    (_leg(bid=9.9, ask=11.2, ltp=10.0, volume=1_000), "premium_chase"),      # ask 12% above the entry
    (_leg(volume=1_000), "fo_ban"),                                           # underlying in the F&O ban period
])
def test_hard_to_exit_thin_plus_another_failure_stays_blocked(desk, leg, check):
    client, _store, state = desk
    state["chain"] = _chain(leg)
    state["banned"] = {"X"} if check == "fo_ban" else set()
    body = client.get(MONITOR).json()
    lane, card = _card(body)
    failed = {c["name"] for c in card["risk_gate"]["checks"] if c["status"] == "FAIL"}
    assert check in failed and card["liquidity"]["verdict"] == "THIN"
    assert lane == "blocked" and "entry_alert" not in card["hard_to_exit"]
    assert body["counts"]["queue"] == 0 and body["counts"]["blocked"] == 1


def test_hard_to_exit_no_quote_is_never_an_entry_alert_and_stays_refused(desk):
    client, _store, state = desk
    state["chain"] = None
    _lane, card = _card(client.get(MONITOR).json())
    assert card["liquidity"]["verdict"] == "NO_QUOTE" and card["blocked_by"] == ["LIQUIDITY_NO_QUOTE"]
    assert "hard_to_exit" not in card and card["approval"]["state"] == "REFUSED"


def test_hard_to_exit_approve_is_refused_even_with_the_written_reason(desk):
    """T-2127: a hard-to-exit card is a WATCH row (desk_action.py); no written reason releases it any more."""
    client, store, state = desk
    state["chain"] = _chain(_leg(volume=1_000))
    assert _card(client.get(MONITOR).json())[0] == "hard_to_exit"
    for body in ({}, {"override_reason": "ok"}, {"override_reason": "SIMULATED: thin book accepted, one lot, limit exit"}):
        refused = client.post("/api/orchestrator/inbox/hte-1/approve", json=body)
        assert refused.status_code in (409, 422) and store.inbox.get("hte-1")["status"] == "PENDING_APPROVAL"
    assert "Watch only - do not trade" in refused.json()["detail"]


def _thin_item(**over) -> dict:
    checks = [{"name": "bid_ask_spread", "status": "FAIL"}, {"name": "option_volume", "status": "FAIL"},
              {"name": "option_oi", "status": "PASS"}, {"name": "quote_vs_levels", "status": "PASS"},
              {"name": "risk_reward", "status": "FAIL", "non_blocking": True}]
    item = {"status": "PENDING_APPROVAL", "category": "OPTION_IDEA",
            "payload": {"idea_id": "i", "kind": "OPTION", "event_type": "IDEA",
                        "backtest_gate": {"verdict": "ELIGIBLE", "expectancy": 120.0}},
            "liquidity": {"verdict": "THIN"}, "hard_to_exit": {"code": "LIQUIDITY_THIN", "line": "hard to exit: x"},
            "risk_gate": {"verdict": "BLOCK", "checks": checks, "hard_failures": [], "unavailable": []}}
    for key, value in over.items():
        item[key] = value
    return item


def test_hard_to_exit_thin_only_rule():
    assert liquidity.thin_only(_thin_item()) is True
    gate = _thin_item()["risk_gate"]
    for name in ("premium_chase", "quote_vs_levels", "fo_ban", "expiry"):
        failing = {**gate, "checks": gate["checks"] + [{"name": name, "status": "FAIL"}]}
        assert liquidity.thin_only(_thin_item(risk_gate=failing)) is False, name
    unavailable = {**gate, "checks": gate["checks"] + [{"name": "historical_expectancy", "status": "UNAVAILABLE"}]}
    assert liquidity.thin_only(_thin_item(risk_gate=unavailable)) is False
    assert liquidity.thin_only(_thin_item(blocked_by=["INVALID_LEVELS"])) is False
    assert liquidity.thin_only(_thin_item(liquidity={"verdict": "NO_QUOTE"})) is False
    assert liquidity.thin_only(_thin_item(hard_to_exit=None)) is False
    # T-2138: the Desk's take-or-watch rule decides what else holds the card, never the retired approval OVERRIDE state
    assert liquidity.thin_only(_thin_item(approval={"state": "REFUSED", "never": ["x"], "override": []})) is True
    assert liquidity.thin_only(_thin_item(test=True)) is False                       # Test data: never a trade
    assert liquidity.thin_only(_thin_item(status="APPROVED")) is False               # not open
    assert liquidity.thin_only(_thin_item(held_window_passed="Entry window passed")) is False
    assert liquidity.thin_only(_thin_item(already_approved={"approved_at": None})) is False
