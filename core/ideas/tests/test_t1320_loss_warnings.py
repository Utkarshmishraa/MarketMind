"""T-1320 / T-1321 (owner 22 Oct 2026, docs/DECISIONS.md): advisory loss warnings from the user's own trades.

Cool-down after a losing close, losing streak, flip to the opposite side of the same underlying soon after a loss, and
a weak entry (the card's own reward:risk FAIL). Warnings only: `blocking` is always False (D-006); unreadable trades
are UNKNOWN, never a clean day. The old code (guardrails off, no streak / flip / weak-entry rows, no risk-day pattern)
fails these tests.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from ideas import guardrails
from shared.contracts import risk_config

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 10, 22, 13, 0, tzinfo=IST)
CFG = {"enabled": True, "trades_per_day": None, "cooldown_after_loss_minutes": 30, "losses_in_a_row": 3,
       "flip_window_minutes": 30, "day_loss_rupees": None}


def leg(realised, closed_hhmm=None, *, opt="PE", und="NIFTY", status="CLOSED", opened_hhmm="09:30", costs=60.0):
    out = {"status": status, "realised": realised, "costs": costs, "underlying": und, "option_type": opt,
           "side": "BUY", "tradingsymbol": f"{und}26OCT25000{opt}",
           "opened_at": f"2026-10-22T{opened_hhmm}:00+05:30"}
    if closed_hhmm:
        out["closed_at"] = f"2026-10-22T{closed_hhmm}:00+05:30"
    return out


def body(*items, day=None):
    return {"items": list(items), "day": day or {}}


def rows(out):
    return {c["name"]: c for c in out["checks"]}


def card(opt="CE", und="NIFTY", rr=None):
    item = {"payload": {"contract": {"underlying": und, "option_type": opt}}}
    if rr is not None:
        item["risk_gate"] = {"checks": [rr]}
    return item


# ── shipped config ───────────────────────────────────────────────────────────────────────────────────────────────────
def test_shipped_config_is_the_owners_advisory_preferences():
    cfg = guardrails.load()
    assert cfg["enabled"] is True and cfg["trades_per_day"] is None and cfg["day_loss_rupees"] is None
    assert (cfg["cooldown_after_loss_minutes"], cfg["losses_in_a_row"], cfg["flip_window_minutes"]) == (30, 3, 30)


# ── losing streak ────────────────────────────────────────────────────────────────────────────────────────────────────
def test_three_losing_closes_in_a_row_warn_with_the_day_net():
    pos = body(leg(-5000.0, "10:00"), leg(-4000.0, "11:00"), leg(-5020.0, "12:48"),
               day={"closed_net": -14200.0})
    out = guardrails.evaluate(CFG, pos, NOW)
    streak = rows(out)["loss_streak"]
    assert streak["status"] == "WARN" and streak["value"] == 3 and streak["limit"] == 3
    assert streak["text"] == "3 losing trades in a row today, net −₹14,200."
    assert streak["text"] in out["warnings"] and out["blocking"] is False


def test_a_win_resets_the_streak():
    pos = body(leg(-5000.0, "10:00"), leg(-4000.0, "10:30"), leg(-1000.0, "11:00"), leg(2500.0, "11:30"),
               leg(-900.0, "12:00"))
    streak = rows(guardrails.evaluate(CFG, pos, NOW))["loss_streak"]
    assert streak["status"] == "OK" and streak["value"] == 1


def test_breakeven_resets_the_streak_too():
    pos = body(leg(-5000.0, "10:00"), leg(-4000.0, "10:30"), leg(-1000.0, "11:00"), leg(0.0, "11:30"))
    assert rows(guardrails.evaluate(CFG, pos, NOW))["loss_streak"]["value"] == 0


# ── cool-down ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_cooldown_warns_inside_the_window_and_clears_after_it():
    pos = body(leg(-5000.0, "12:48"))
    inside = rows(guardrails.evaluate(CFG, pos, NOW))["cooldown"]
    assert inside["status"] == "WARN" and inside["value"] == 12
    assert inside["text"] == "Your cool-down preference is 30 min; the last loss closed 12 min ago."
    after = rows(guardrails.evaluate(CFG, pos, NOW + timedelta(minutes=20)))["cooldown"]
    assert after["status"] == "OK" and after["value"] == 32


def test_yesterdays_loss_does_not_count_today():
    old = leg(-5000.0, "12:48")
    old["closed_at"] = "2026-10-21T12:48:00+05:30"
    out = rows(guardrails.evaluate(CFG, body(old), NOW))
    assert out["cooldown"]["status"] == "OK" and out["loss_streak"]["value"] == 0


# ── flip ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_flip_warns_on_the_opposite_side_within_the_window():
    pos = body(leg(-3000.0, "12:42", opt="PE"))
    flip = rows(guardrails.evaluate(CFG, pos, NOW, card=card("CE")))["flip"]
    assert flip["status"] == "WARN" and flip["value"] == 18
    assert flip["text"] == "Opposite side on NIFTY 18 min after a losing NIFTY PE closed"


def test_no_flip_after_the_window_on_the_same_side_or_another_underlying():
    pos = body(leg(-3000.0, "12:20", opt="PE"))
    assert rows(guardrails.evaluate(CFG, pos, NOW, card=card("CE")))["flip"]["status"] == "OK"    # 40 min ago
    pos = body(leg(-3000.0, "12:50", opt="PE"))
    assert rows(guardrails.evaluate(CFG, pos, NOW, card=card("PE")))["flip"]["status"] == "OK"    # same side
    assert rows(guardrails.evaluate(CFG, pos, NOW, card=card("CE", "BANKNIFTY")))["flip"]["status"] == "OK"
    win = body(leg(3000.0, "12:50", opt="PE"))
    assert rows(guardrails.evaluate(CFG, win, NOW, card=card("CE")))["flip"]["status"] == "OK"     # not a loss


def test_flip_for_equity_sides():
    short = {"status": "CLOSED", "realised": -800.0, "closed_at": "2026-10-22T12:50:00+05:30",
             "underlying": "SBIN", "side": "SELL", "tradingsymbol": "SBIN"}
    long_card = {"symbol": "SBIN", "payload": {"side": "BUY"}}
    assert rows(guardrails.evaluate(CFG, body(short), NOW, card=long_card))["flip"]["status"] == "WARN"


def test_without_a_card_there_is_no_flip_or_weak_entry_row():
    out = rows(guardrails.evaluate(CFG, body(leg(-3000.0, "12:42")), NOW))
    assert "flip" not in out and "weak_entry" not in out and "cooldown" in out


# ── weak entry ───────────────────────────────────────────────────────────────────────────────────────────────────────
def test_weak_entry_restates_the_cards_reward_risk_fail():
    rr = {"name": "risk_reward", "status": "FAIL", "value": 1.4, "limit": 1.5, "reason": "R:R 1:1.40"}
    out = guardrails.evaluate(CFG, body(), NOW, card=card(rr=rr))
    weak = rows(out)["weak_entry"]
    assert weak["status"] == "WARN" and weak["text"] == "Weak entry: reward:risk 1.40 is below the 1.5 minimum"
    assert weak["text"] in out["warnings"] and out["blocking"] is False
    ok = {**rr, "status": "PASS", "value": 2.1}
    assert rows(guardrails.evaluate(CFG, body(), NOW, card=card(rr=ok)))["weak_entry"]["status"] == "OK"
    na = {**rr, "status": "UNAVAILABLE", "value": None}
    assert rows(guardrails.evaluate(CFG, body(), NOW, card=card(rr=na)))["weak_entry"]["status"] == "UNKNOWN"


def test_weak_entry_shows_even_when_the_trades_cannot_be_read():
    rr = {"name": "risk_reward", "status": "FAIL", "value": 1.2, "limit": 1.5}
    out = rows(guardrails.evaluate(CFG, None, NOW, "Tracker down", card=card(rr=rr)))
    assert out["weak_entry"]["status"] == "WARN" and out["loss_streak"]["status"] == "UNKNOWN"


# ── unreadable trades ────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("positions", [None, {"items": "x"},
                                       body(leg(None, "12:00")), body({**leg(-1.0), "closed_at": "garbage"})])
def test_unreadable_trades_are_unknown_never_a_clean_day(positions):
    out = guardrails.evaluate(CFG, positions, NOW, "Tracker down" if positions is None else None, card=card("CE"))
    by = rows(out)
    assert {by[n]["status"] for n in ("loss_streak", "cooldown", "flip")} == {"UNKNOWN"}
    assert out["warnings"] == [] and out["blocking"] is False
    pattern = guardrails.day_pattern(CFG, positions, NOW, "Tracker down" if positions is None else None)
    assert pattern["status"] == "UNKNOWN" and pattern["facts"]["losses_in_a_row"] is None
    assert pattern["blocking"] is False and pattern["reason"]


# ── day pattern ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_day_pattern_facts_and_warnings():
    pos = body(leg(2000.0, "09:50", opt="CE"), leg(-5000.0, "10:00"), leg(-4000.0, "11:00"), leg(-5020.0, "12:42"),
               leg(None, opt="CE", status="OPEN", opened_hhmm="12:55"), day={"closed_net": -12260.0})
    out = guardrails.day_pattern(CFG, pos, NOW)
    assert out["status"] == "WARN" and out["enforcement"] == "ADVISORY" and out["blocking"] is False
    assert out["facts"] == {"trades_today": 4, "wins": 1, "losses": 3, "losses_in_a_row": 3, "realised_net": -12260.0,
                            "last_loss_at": "2026-10-22T12:42:00+05:30", "minutes_since_last_loss": 18}
    by = rows(out)
    assert [c["name"] for c in out["checks"]] == ["loss_streak", "cooldown", "flip"]
    assert by["loss_streak"]["status"] == by["cooldown"]["status"] == by["flip"]["status"] == "WARN"
    assert by["flip"]["value"] == 13      # the open CE was opened 13 min after the losing PE closed
    assert len(out["warnings"]) == 3
    assert not any("should" in w.lower() for w in out["warnings"])


def test_day_pattern_ok_on_a_clean_day_and_net_from_legs_when_the_tracker_has_no_closed_net():
    out = guardrails.day_pattern(CFG, body(leg(1500.0, "10:00", costs=50.0)), NOW)
    assert out["status"] == "OK" and out["warnings"] == [] and out["facts"]["realised_net"] == 1450.0
    assert rows(out)["flip"]["text"] == "no open personal position"


def test_day_pattern_off_when_disabled():
    out = guardrails.day_pattern({**CFG, "enabled": False}, body(leg(-1.0, "12:50")), NOW)
    assert out["status"] == "OFF" and out["checks"] == [] and out["blocking"] is False


def test_the_day_loss_setting_is_room_today_only_not_a_second_guardrail_row():
    """T-2509: one rule for one setting: day_loss_rupees is the Desk's Room today (ideas/room_today.py, realised plus
    open loss); the realised-only guardrail row of T-1320 is gone from the card block and the day pattern."""
    pos = body(leg(-9000.0, "10:00"), day={"closed_net": -9100.0})
    assert "day_loss" not in rows(guardrails.day_pattern({**CFG, "day_loss_rupees": 5000}, pos, NOW))
    assert "day_loss" not in rows(guardrails.evaluate({**CFG, "day_loss_rupees": 5000}, pos, NOW))
    assert not hasattr(guardrails, "_day_loss_row")


def test_rupees_use_indian_grouping():
    from shared.contracts.money import rupees   # T-2823: the one server money formatter
    assert rupees(-132900) == "−₹1,32,900" and rupees(999) == "₹999"
    assert rupees(12345678) == "₹1,23,45,678"


def test_blocking_is_always_false():
    pos = body(*[leg(-1000.0, f"12:{m:02d}") for m in (10, 20, 30, 40, 50)])
    rr = {"name": "risk_reward", "status": "FAIL", "value": 0.5, "limit": 1.5}
    out = guardrails.evaluate({**CFG, "day_loss_rupees": 1}, pos, NOW, card=card("CE", rr=rr))
    assert out["blocking"] is False and len(out["warnings"]) >= 4
    assert guardrails.day_pattern(CFG, pos, NOW)["blocking"] is False


# ── risk-day carries the pattern ─────────────────────────────────────────────────────────────────────────────────────
def test_risk_day_serves_the_pattern(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ideas import risk_budget as rb, risk_budget_router as rbr

    now = datetime.now(IST)
    # the three losses are closed inside TODAY (IST): a fixed 5 minutes back falls on yesterday between 00:00 and 00:05 and the
    # day pattern then rightly ignores them (20 Nov 2026 midnight flake): half the time since midnight when that is shorter
    since_midnight = now - now.replace(hour=0, minute=0, second=0, microsecond=0)
    closed = (now - min(timedelta(minutes=5), since_midnight / 2)).isoformat()
    tracker = {"items": [{"status": "CLOSED", "realised": -r, "costs": 0.0, "closed_at": closed, "underlying": "NIFTY",
                          "option_type": "PE", "side": "BUY"} for r in (100.0, 200.0, 300.0)], "day": {}}

    async def budget():
        cfg = risk_config.load_config()
        return cfg, rb.build_budget(cfg, None)

    async def positions(url):
        return tracker, None
    monkeypatch.setattr(rbr, "current_budget", budget)
    monkeypatch.setattr(rbr, "fetch_positions", positions)
    monkeypatch.setattr(guardrails, "load", lambda path=None: CFG)
    app = FastAPI()
    app.include_router(rbr.build_router(tracker_url="http://127.0.0.1:8002"))
    pattern = TestClient(app).get("/api/ideas/risk-day").json()["pattern"]
    assert pattern["status"] == "WARN" and pattern["facts"]["losses_in_a_row"] == 3
    assert pattern["blocking"] is False and pattern["enforcement"] == "ADVISORY"


def test_risk_day_pattern_is_unknown_when_the_tracker_is_unreachable(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ideas import risk_budget as rb, risk_budget_router as rbr

    async def budget():
        cfg = risk_config.load_config()
        return cfg, rb.build_budget(cfg, None)
    monkeypatch.setattr(rbr, "current_budget", budget)
    monkeypatch.setattr(guardrails, "load", lambda path=None: CFG)
    app = FastAPI()
    app.include_router(rbr.build_router())
    out = TestClient(app).get("/api/ideas/risk-day").json()["pattern"]
    assert out["status"] == "UNKNOWN" and out["reason"] == "Trade Tracker not configured"
