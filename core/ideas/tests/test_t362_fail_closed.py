"""T-362 (audit I-001, I-003, I-004, B-004, Q-001..Q-003, Q-011, Q-012, X-R-001, decision D-006): a card is verified
(shown on the Desk's main list) only when it passes every alert-quality check: it fails CLOSED and never gates on the
user's personal limits. Owner 5 Nov 2026: the approve route is retired; ``verify`` is the one judgement the route made
(lapse check, the card's own approval facts, the Desk's take-or-watch rule), now what puts a card on the Desk.

Fixtures are ported from the audit reproductions (I/approve_bypass.py, Q/q1_approval_
bypass.py, tools/X-risk/x1_gate_crossexam.py). Every expected value below is written from the hazard, not read from the
gate code: a price already under the stop, at T2, a closed market, an unreadable config or a missing quote must be
refused; a valid, freshly quoted, liquid card at 10:35 on a trading day must be approvable without an override. All
cards are SIMULATED; no port, no Kite, temp SQLite only.
"""
from __future__ import annotations

import dataclasses
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from ideas import guardrails
from ideas.api import create_app
from ideas.ban_list import BanListStore
from ideas.ideas import liquidity, monitor, risk_gate
from shared.contracts import risk_rules
from shared.session import IST
from ideas.ideas.store import IdeaStore
from ideas.tests.test_runtime import make_settings

DAY = date(2026, 10, 7)                                   # a Wednesday trading day (verified 2026 calendar)
NOW = {"t": datetime(2026, 10, 7, 10, 35, tzinfo=IST)}
NIFTY = {"label": "NIFTY 13 OCT 25000 CE", "tradingsymbol": "NIFTY26O1325000CE", "option_type": "CE", "lot_size": 65,
         "underlying": "NIFTY", "strike": 25000, "expiry": "2026-10-13"}
SBIN = {"label": "SBIN OCT 800 CE", "tradingsymbol": "SBIN26OCT800CE", "option_type": "CE", "lot_size": 750,
        "underlying": "SBIN", "strike": 800, "expiry": "2026-10-27"}
STATE: dict = {"legs": {}}
OVERRIDE = {"override_reason": "SIMULATED: I checked this myself on the broker screen"}


def leg(symbol, bid=99.5, ask=100.0, ltp=100.0):
    return {"tradingsymbol": symbol, "bidprice": bid, "askPrice": ask, "lastPrice": ltp,
            "totalTradedVolume": 65 * 50_000, "openInterest": 750 * 90_000}


def chain():
    if STATE.get("down"):
        return None
    legs = STATE["legs"]
    at = NOW["t"].astimezone(timezone.utc).isoformat()   # T-3490: each leg's own quote stamp is the one aged
    return {"symbol": "X", "source": "KITE_LIVE", "timestamp": at,
            "strikes": [{"strikePrice": 25000.0, "CE": {"timestamp": at, **legs.get("NIFTY", leg("NIFTY26O1325000CE"))},
                         "PE": {}},
                        {"strikePrice": 800.0, "CE": {"timestamp": at, **legs.get("SBIN", leg("SBIN26OCT800CE", 9.95, 10.0,
                                                                                                 10.0))}, "PE": {}}]}


@pytest.fixture
def app(tmp_path, monkeypatch):
    """The real app; the live quote is the production build_quote over a stubbed chain, judged at the frozen NOW."""
    NOW["t"] = datetime(2026, 10, 7, 10, 35, tzinfo=IST)
    STATE.clear()
    STATE["legs"] = {}
    # These tests isolate live quote/risk hazards, using explicit synthetic
    # historical inputs. Certification failure is exercised separately.
    from shared.contracts import backtest_lookup as lookup
    minimum = risk_rules.load_config()[0]['idea_gate']['min_backtest_trades']
    monkeypatch.setattr(lookup, 'backtest_for', lambda *a, **k: {
        'status': 'OK', 'source': 'SIMULATED_TEST_FIXTURE', 'primary': 'REAL_OPTION|minute',
        'layers': {'REAL_OPTION|minute': {'symbol': {'development': {
            'n': minimum, 'expectancy_rupees': 10}}}}})
    monkeypatch.setattr(monitor, "clock", lambda: NOW["t"])

    async def quote(symbol, contract, limits, client_factory=None):
        return liquidity.build_quote(chain(), contract, limits, now=NOW["t"].astimezone(timezone.utc))
    monkeypatch.setattr(liquidity, "option_quote", quote)
    settings = dataclasses.replace(make_settings(tmp_path / "orch.sqlite3", insight=False),
                                   trade_tracker_url="http://127.0.0.1:9")    # Tracker DOWN throughout (D-006)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    bans = BanListStore(settings.database_path)
    bans.initialize()
    with TestClient(create_app(settings)) as client:
        yield client, store, bans


def seed(store, eid, contract=NIFTY, entry=100.0, stop=85.0, targets=(115.0, 122.5, 130.0), event_type="NEW_IDEA",
         at="default", category="OPTION_IDEA", kind="OPTION", detail=None, eligibility=True):
    at = (NOW["t"] - timedelta(minutes=5)).isoformat() if at == "default" else at
    payload = {"idea_id": f"idea-{eid}", "kind": kind, "event_type": event_type, "price": entry, "contract": contract,
               "detail": detail if detail is not None else {"stop": stop, "targets": list(targets)}}
    if eligibility:
        from backtest.core.gate_store import gate_config_version
        payload['backtest_gate'] = {'verdict': 'ELIGIBLE', 'config_version': gate_config_version(),
                                    'source': 'SIMULATED_TEST_FIXTURE'}
    if kind == "EQUITY":
        payload.update(side="BUY", symbol="XYZ")
        payload.pop("contract")
    store.inbox.accept(event_id=eid, source="IDEAS", category=category, title=f"SIMULATED {eid}",
                       message="SIMULATED", symbol="NIFTY", event_at=at, payload=payload)


class Verdict:
    """The judgement of one card in the old route's answer shape: 200 verified, 409 with the reason."""

    def __init__(self, status_code: int, detail: str):
        self.status_code, self.detail = status_code, detail
        self.text = detail

    def json(self) -> dict:
        return {"detail": self.detail}


def verify(client, eid, body=None):
    """Would the Desk list this card as verified now? ``body`` (a written reason) is ignored: no reason releases a
    card. The lapse check runs first (it stores the lapse), then the card's fresh facts and desk_action's verdict."""
    from ideas.ideas import desk_action
    from ideas.ideas.read_views import FULL_STATUSES
    from ideas.inbox import INFO_ONLY
    store = client.app.state.ideas_service.store
    lapsed = monitor.check_before_approval(store, eid)
    if lapsed:
        return Verdict(409, f"Lapsed: {lapsed}. This item is no longer actionable.")
    item = client.get(f"/api/ideas/inbox/{eid}", params={"fresh": "true"}).json()["item"]
    if item.get("status") == INFO_ONLY:
        return Verdict(409, "Information only: no backtest")
    never = (item.get("approval") or {}).get("never") or []
    if never:
        return Verdict(409, "Not approvable: " + "; ".join(never) + ".")
    if item.get("status") in FULL_STATUSES and (item.get("payload") or {}).get("idea_id"):
        gate = risk_rules.load_config()[0].get("idea_gate") or {}
        event_type = (item.get("payload") or {}).get("event_type")
        lane = ("watch" if monitor.queue_kind(item, {"entry_events": set(gate.get("entry_events") or [])}) == "watch"
                else "notices" if event_type in set(gate.get("not_approvable_events") or []) else "items")
        out = desk_action.verdict(item, lane)
        if out.get("desk_action") != desk_action.TAKE:
            return Verdict(409, f"Not approvable: Watch only - do not trade: {out.get('watch_reason')}.")
    return Verdict(200, "verified")


def card(client, eid):
    return next(i for i in client.get("/api/ideas/inbox").json()["items"] if i["event_id"] == eid)


# ── positive control and D-006 ─────────────────────────────────────────────────────────────────────────────────────────
def test_a_fresh_liquid_valid_index_card_is_approvable_without_override_even_with_the_tracker_down(app):
    client, store, _ = app
    seed(store, "ok")
    shown = card(client, "ok")
    assert shown["approval"]["state"] == "OK", shown["approval"]
    assert {c["name"] for c in shown["risk_gate"]["checks"]}.isdisjoint(risk_gate.REMOVED_CHECKS)
    assert verify(client, "ok").status_code == 200


def test_personal_losses_and_trade_counts_never_block(app, monkeypatch):
    """X1 / Q-004 under D-006: however much the user lost or traded today, alerts are not gated on it."""
    client, store, _ = app
    monkeypatch.setattr(guardrails, "load", lambda path=None: {"enabled": True, "trades_per_day": 5,
                                                               "cooldown_after_loss_minutes": 30})
    seed(store, "x1", entry=100.0, stop=60.0, targets=(140.0, 160.0, 180.0))   # Rs 2,600 one-lot risk
    shown = card(client, "x1")
    assert shown["guardrails"]["blocking"] is False and shown["guardrails"]["enforcement"] == "ADVISORY"
    assert verify(client, "x1").status_code == 200


# ── live quote vs card (Q-002, B-004, I-008) ───────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("bid,ask,ltp,why", [
    (79.5, 80.0, 80.0, "already below the stop 85"),
    (122.0, 122.5, 122.5, "already at T2 122.5"),
    (88.0, 88.5, 88.5, "11.5 percent below the entry, past the 10 percent drift"),
])
def test_live_price_past_the_card_is_never_approvable(app, bid, ask, ltp, why):
    client, store, _ = app
    STATE["legs"]["NIFTY"] = leg("NIFTY26O1325000CE", bid, ask, ltp)
    seed(store, "q")
    for body in (None, OVERRIDE):
        response = verify(client, "q", body)
        assert response.status_code == 409, (why, response.text)
        assert "Live price vs card" in response.json()["detail"]


def test_premium_chase_is_enforced_from_the_ask_and_no_written_reason_releases_it(app):
    client, store, _ = app
    STATE["legs"]["NIFTY"] = leg("NIFTY26O1325000CE", 109.0, 111.0, 109.5)   # ask +11 percent, ltp +9.5 percent
    seed(store, "chase")
    # T-2127: a gate BLOCK makes the card a WATCH row (desk_action.py); the written reason no longer releases it
    for body in (None, OVERRIDE):
        refused = verify(client, "chase", body)
        # T-2690: the chase reason names the alert price and the price now (from the ask: +11.0%)
        assert refused.status_code == 409 and "Premium already ran" in refused.json()["detail"], refused.text
        assert "now 111.00 (+11.0%)" in refused.json()["detail"], refused.text
    assert "Watch only - do not trade" in refused.json()["detail"]


def test_a_quote_stamped_in_the_future_is_not_fresh(app, monkeypatch):
    client, store, _ = app
    future = NOW["t"] + timedelta(minutes=10)

    async def quote(symbol, contract, limits, client_factory=None):
        c = chain()
        c["timestamp"] = future.astimezone(timezone.utc).isoformat()
        for row in c["strikes"]:
            row["CE"]["timestamp"] = c["timestamp"]
        return liquidity.build_quote(c, contract, limits, now=NOW["t"].astimezone(timezone.utc))
    monkeypatch.setattr(liquidity, "option_quote", quote)
    seed(store, "fut")
    assert "quote_vs_levels" in card(client, "fut")["risk_gate"]["unavailable"]
    assert verify(client, "fut").status_code == 409


# ── fail closed on own errors and missing inputs (I-001, Q-003, Q-011, X-R-001) ─────────────────────────────────────────
def test_risk_yaml_unreadable_refuses_every_idea_approval(app, monkeypatch):
    client, store, _ = app
    seed(store, "a5")
    monkeypatch.setattr(risk_rules, "load_config", lambda path=None: ({}, None))
    for body in (None, OVERRIDE):
        assert verify(client, "a5", body).status_code == 409


def test_malformed_targets_with_insight_down_is_never_approvable(app):
    client, store, _ = app
    STATE["down"] = True
    seed(store, "a9", detail={"stop": 85.0, "targets": 115.0})
    for body in (None, OVERRIDE):
        assert verify(client, "a9", body).status_code == 409


def test_malformed_contract_with_insight_down_is_never_approvable(app):
    client, store, _ = app
    STATE["down"] = True
    seed(store, "x4", contract="NIFTY26O1325000CE")
    for body in (None, OVERRIDE):
        assert verify(client, "x4", body).status_code == 409


def test_a_gate_exception_marks_the_card_and_never_skips_the_quote(app, monkeypatch):
    client, store, _ = app
    seed(store, "boom")

    def broken(*_a, **_k):
        raise RuntimeError("boom")
    monkeypatch.setattr(risk_gate, "subject_from_item", broken)
    shown = card(client, "boom")
    assert "GATE_ERROR" in shown["blocked_by"] and shown["approval"]["state"] == "REFUSED"
    assert verify(client, "boom", OVERRIDE).status_code == 409


def test_event_time_missing_is_refused(app):
    """X5: a card with no event time cannot be judged for age; it is refused (lapsed or override), never plain 200."""
    client, store, _ = app
    seed(store, "x5", at=None)
    assert verify(client, "x5").status_code == 409


# ── ban list (I-001 case A, X3) ────────────────────────────────────────────────────────────────────────────────────────
def test_ban_list_not_loaded_is_never_approvable(app):
    """T-1775: the ban status is essential; unverifiable, it refuses even with a written reason (was overridable)."""
    client, store, _ = app
    seed(store, "x3", contract=SBIN, entry=10.0, stop=9.0, targets=(11.0, 11.5, 12.0))
    for body in (None, OVERRIDE):
        refused = verify(client, "x3", body)
        assert refused.status_code == 409 and "F&O ban list" in refused.json()["detail"]
        assert "not overridable" in refused.json()["detail"]


def test_a_banned_stock_is_never_approvable(app):
    client, store, bans = app
    bans.set_ban_list(["SBIN"], as_of=DAY, source="NSE")     # before the app's first read (the store caches per day)
    seed(store, "x3b", contract=SBIN, entry=10.0, stop=9.0, targets=(11.0, 11.5, 12.0))
    for body in (None, OVERRIDE):
        response = verify(client, "x3b", body)
        assert response.status_code == 409 and "not overridable" in response.json()["detail"]


# ── time at APPROVAL (I-004b, Q-012) ───────────────────────────────────────────────────────────────────────────────────
def test_a_card_from_15_10_approved_at_15_16_is_judged_at_15_16(app):
    client, store, _ = app
    # T-874: the cut-off is the sourced 15:15 (spot freeze), not the owner's 14:45; the APPROVAL time still decides
    NOW["t"] = datetime(2026, 10, 7, 15, 16, tzinfo=IST)
    seed(store, "late", at=datetime(2026, 10, 7, 15, 10, tzinfo=IST).isoformat())
    refused = verify(client, "late")
    assert refused.status_code == 409 and "15:16" in refused.json()["detail"]


def test_closed_market_is_never_approvable(app):
    client, store, _ = app
    NOW["t"] = datetime(2026, 10, 11, 11, 0, tzinfo=IST)     # Sunday
    seed(store, "sun")
    for body in (None, OVERRIDE):
        assert verify(client, "sun", body).status_code == 409


def test_stock_idea_cannot_be_approved_in_the_closing_auction(app):
    client, store, _ = app
    NOW["t"] = datetime(2026, 10, 7, 15, 29, tzinfo=IST)
    seed(store, "a8", category="STOCK_IDEA", kind="EQUITY", entry=100.0, stop=97.0, targets=(106.0,),
         at=datetime(2026, 10, 7, 14, 59, tzinfo=IST).isoformat())
    for body in (None, OVERRIDE):
        assert verify(client, "a8", body).status_code == 409    # CM_CAS continuous session ended at 15:15


def test_approaching_notice_is_never_approvable(app):
    client, store, _ = app
    seed(store, "i", event_type="APPROACHING", detail={"level": 101.0})
    for body in (None, OVERRIDE):
        assert verify(client, "i", body).status_code == 409


def test_expired_contract_is_never_approvable(app):
    client, store, _ = app
    seed(store, "exp", contract={**NIFTY, "expiry": "2026-10-06"})
    for body in (None, OVERRIDE):
        assert verify(client, "exp", body).status_code == 409


# ── RiskEngine: personal limits removed as code, so no stricter built-in default can return (X-R-006) ──────────────────


# ── advisory guardrails (pure) ─────────────────────────────────────────────────────────────────────────────────────────
def test_guardrails_warn_from_the_users_own_trades_and_never_block():
    """T-882 (owner 16 Oct 2026): trades-per-day stays removed. T-1320 (owner 22 Oct 2026): the cool-down and losing
    streak are back as the owner's ADVISORY warning preferences: the user's own trades give warning rows, and nothing
    ever blocks (D-006)."""
    now = datetime(2026, 10, 7, 11, 0, tzinfo=IST)
    positions = {"day": {"realised": -2600.0, "entries_today": 5},
                 "items": [{"status": "CLOSED", "realised": -1700.0, "closed_at": "2026-10-07T10:50:00+05:30"},
                           {"status": "CLOSED", "realised": -900.0, "closed_at": "2026-10-07T10:00:00+05:30"}]}
    cfg = guardrails.load()
    out = guardrails.evaluate(cfg, positions, now)
    assert cfg["enabled"] is True and cfg["trades_per_day"] is None and cfg["cooldown_after_loss_minutes"] == 30
    by = {c["name"]: c for c in out["checks"]}
    assert "trades_today" not in by and by["cooldown"]["status"] == "WARN" and by["cooldown"]["value"] == 10
    assert by["loss_streak"]["status"] == "OK" and by["loss_streak"]["value"] == 2   # 2 of 3
    assert out["blocking"] is False and out["enforcement"] == "ADVISORY"


# ── pure gate cases ported from the audit's I/gate_fuzz.py (D-006: personal-limit cases dropped) ─────────────
def _subject(**kw):
    base = {"idea_id": "s", "event_type": "NEW_IDEA", "kind": "OPTION", "entry": 100.0, "stop": 80.0,
            "targets": [120.0, 130.0, 150.0], "contract": {"lot_size": 50, "underlying": "NIFTY", "expiry": "2026-10-13"},
            "at": "2026-10-07T10:30:00+05:30"}
    base.update(kw)
    return base


def _status(name, subj, ctx=None):
    cfg, _ = risk_rules.load_config()
    return risk_gate._run(name, subj, ctx or {}, cfg, cfg["idea_gate"])["status"]


@pytest.mark.parametrize("at", ["2026-10-07T15:20:00", "yesterday", None])
def test_time_checks_without_a_usable_time_are_unavailable_never_pass(at):
    for name in ("last_entry_time", "opening_window", "market_session"):
        assert _status(name, _subject(at=at)) == "UNAVAILABLE", name


def test_sunday_is_a_closed_market_even_when_the_clock_checks_pass():
    sunday = datetime(2026, 10, 4, 11, 0, tzinfo=IST)
    assert _status("market_session", _subject(), {"now": sunday}) == "FAIL"
    cfg, _ = risk_rules.load_config()
    verdict = risk_gate.evaluate(_subject(), {"now": sunday}, cfg)
    assert verdict["verdict"] == "BLOCK" and "market_session" in verdict["hard_failures"]


def test_ban_list_by_lowercase_name_and_unloaded_list():
    banned = {"ban": {"loaded": True, "symbols": {"IDEA"}, "date": "x"}}
    assert _status("fo_ban", _subject(contract={"lot_size": 50, "name": "idea"}), banned) == "FAIL"
    assert _status("fo_ban", _subject(contract={"lot_size": 50, "underlying": "IDEA"}),
                   {"ban": {"loaded": False, "symbols": set(), "date": "x"}}) == "UNAVAILABLE"


def test_premium_chase_with_a_supplied_fresh_quote_fails_and_without_one_is_unavailable():
    now = datetime(2026, 10, 7, 10, 35, tzinfo=IST)
    quote = {"bid": 15.0, "ask": 15.1, "ltp": 15.0, "volume": 10**7, "oi": 10**7, "as_of": now.isoformat()}
    subj = _subject(entry=10.0, stop=8.0, targets=[12.0, 13.0, 15.5])
    ctx = {"now": now, "quote_required": True, "quote": quote, "approval_quote": {"max_entry_drift_percent": 10, "max_quote_age_seconds": 60}}
    assert _status("premium_chase", subj, ctx) == "FAIL"                     # +51% vs the 10% limit
    assert _status("quote_vs_levels", subj, ctx) == "FAIL"                   # +50% drift
    assert _status("premium_chase", subj, {**ctx, "quote": None}) == "UNAVAILABLE"


@pytest.mark.parametrize("config,subject_kw", [({}, {}), (None, {"kind": "OPTION_STOCK"})])
def test_unreadable_config_or_unknown_kind_is_unavailable(config, subject_kw):
    cfg = risk_rules.load_config()[0] if config is None else config
    assert risk_gate.evaluate(_subject(**subject_kw), {}, cfg)["verdict"] == "UNAVAILABLE"


def test_a_stale_config_listing_old_personal_checks_cannot_revive_them():
    cfg, _ = risk_rules.load_config()
    gate = {**cfg["idea_gate"], "checks": {"OPTION": ["per_trade_risk", "daily_loss_remaining", "trades_per_day",
                                                      "cooldown_after_stop"]}}
    out = risk_gate.evaluate(_subject(), {"day_state": {"daily_loss_rupees": 99999.0}}, {**cfg, "idea_gate": gate})
    assert out["checks"] == [] and out["verdict"] == "UNAVAILABLE"   # nothing left to check: fail closed, never PASS


def test_premarket_plan_states_personal_limits_as_advisory_only():
    from ideas import premarket_plan
    off = premarket_plan.risk_block({"trading": {"max_risk_per_trade_rupees": 999}}, None, {"enabled": False})
    assert "max_loss_per_trade_rupees" not in off and "Advisory" not in off["words"]
    on = premarket_plan.risk_block({}, None, {"enabled": True, "per_trade_loss_rupees": 999, "daily_loss_rupees": 999,
                                              "trades_per_day": 5, "cooldown_after_loss_minutes": 30})
    assert "max_loss_per_day_rupees" not in on and on["trades_allowed_per_day"] == 5 and "Rs 999" not in on["words"]
    assert "never block" in on["words"] and "may risk" not in on["words"] and "Stop for the day" not in on["words"]
