"""T-1359 (owner 22 Oct 2026: "Yes, build the plain-language layer: four traffic-light questions per card, a 'what
happens next' line, rupees not points, jargon behind Show details with ? explanations, short AI explanation, one colour
language."). Server half: item["plain"] from the card's own fields (orchestrator/ideas/plain_facts.py) and the one
glossary on the day-policy read.

Old code: no card carried a ``plain`` block and the day-policy read had no glossary. The fixtures are modelled on the
22 Oct desk cases (PRESTIGE NOV 1400 PE, OBEROIRLTY NOV 1600 PE, HDFCBANK) but every figure here is SIMULATED; no Kite,
no network, no orders. Not a score (D-009), not advice (D-008)."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas import liquidity, monitor, plain_facts
from orchestrator.ideas.plain_glossary import glossary
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_runtime import make_settings

NOW = datetime(2026, 10, 22, 10, 40, tzinfo=IST)
CONFIG = Path(plain_facts.__file__).resolve().parents[2] / "config"
LIM = {"min_rr": 1.5, "chase_pct": 10.0, "quote_age_s": 60.0, "min_bt_trades": 30.0, "min_bt_exp": 0.0}


def _check(name, status, value=None, limit=None, unit="", reason=""):
    return {"name": name, "status": status, "value": value, "limit": limit, "unit": unit, "reason": reason}


def _quote(verdict="OK", ltp=31.0, bid=30.9, ask=31.2, volume=1850.0, age=10, reasons=()):
    return {"verdict": verdict, "ltp": ltp, "bid": bid, "ask": ask, "volume_lots": volume, "oi_lots": 9000.0,
            "as_of": (NOW - timedelta(seconds=age)).isoformat(), "reasons": list(reasons),
            "limits": {"max_spread_pct": 5.0, "min_volume_lots": 100.0, "min_oi_lots": 500.0}}


def _card(symbol, event_type, price, stop, targets, lot, checks, quote=None, rr=None, used="T2", status="PENDING_APPROVAL",
          event_at="2026-10-22T10:05:00+05:30", detail=None, sizing=None):
    return {"event_id": f"e-{symbol}", "status": status, "category": "OPTION_IDEA", "event_at": event_at,
            "payload": {"idea_id": f"i-{symbol}", "kind": "OPTION", "event_type": event_type, "price": price,
                        "contract": {"tradingsymbol": symbol, "lot_size": lot},
                        "detail": {"stop": stop, "targets": targets, **(detail or {})}},
            "risk_gate": {"verdict": "BLOCK", "checks": checks}, "liquidity": quote, "reward_risk": rr,
            "rr_used": used, "sizing": sizing}


def prestige():
    # entry 30, stop 21, T1 36.24, T2 42 on a 375 lot: risk Rs 3,375, T1 +Rs 2,340, T2 +Rs 4,500; gate basis T2 1.33
    return _card("PRESTIGE26NOV1400PE", "IDEA", 30.0, 21.0, [36.24, 42.0], 375, [
        _check("historical_expectancy", "FAIL", -211.0, 0.0, "rupees",
               "staged_breakdown 15m: 40 trades 2026-04-01..2026-09-30, T1 rate 38%, Rs -211/lot after costs"),
        _check("risk_reward", "FAIL", 1.33, 1.5, "ratio", "R:R T1 0.69, T2 1.33"),
        _check("premium_chase", "PASS", 4.0, 10.0, "percent")], quote=_quote(), rr=1.33,
        sizing={"lots_that_fit_by_cash": 3})


def oberoi():
    # entry 53.40, stop 40, T2 63.05 on a 350 lot: R:R 0.72; 79 lots traded (THIN); premium 50.10 below the entry
    return _card("OBEROIRLTY26NOV1600PE", "IDEA", 53.4, 40.0, [58.0, 63.05], 350, [
        _check("historical_expectancy", "UNAVAILABLE", 12, 30, "trades",
               "only 12 backtested trades for this symbol and family (minimum 30)"),
        _check("risk_reward", "FAIL", 0.72, 1.5, "ratio")],
        quote=_quote("THIN", ltp=50.1, bid=49.9, ask=50.3, volume=79.0,
                     reasons=["volume 79 lots below minimum 100"]), rr=0.72)


def hdfc():
    return _card("HDFCBANK26NOV1000CE", "ACTIVATED", 42.5, 36.0, [52.0, 58.0], 550, [
        _check("historical_expectancy", "PASS", 380.0, 0.0, "rupees", "x: 64 trades a..b"),
        _check("risk_reward", "PASS", 2.38, 1.5, "ratio"), _check("premium_chase", "PASS", 1.4, 10.0, "percent")],
        quote=_quote(ltp=43.0, bid=42.9, ask=43.1, volume=5200.0), rr=2.38)


def colours(block):
    return {q["id"]: q["colour"] for q in block["questions"]}


def test_prestige_lost_money_before_and_gain_vs_loss_is_amber_in_rupees():
    block = plain_facts.plain_block(prestige(), LIM, NOW)
    assert colours(block) == {"made_money": "RED", "gain_vs_loss": "AMBER", "exit_easily": "GREEN", "on_time": "GREEN"}
    q = {x["id"]: x for x in block["questions"]}
    assert q["made_money"]["answer_text"] == "No: lost Rs 211 per lot on average (40 past trades)"
    assert q["gain_vs_loss"]["answer_text"] == "Risk Rs 3,375 to make Rs 4,500 (second target)"
    assert "minimum 1.5" in q["gain_vs_loss"]["basis"] and "below Rs 0 red" in q["made_money"]["basis"]
    assert block["rupees"] == {"at_stop": -3375.0, "at_t1": 2340.0, "at_t2": 4500.0, "lots_cash_allows": 3,
                               "per": "1 lot (375 units)"}
    assert block["next_text"] == "The option price is now above the entry level Rs 30."   # live 31 vs entry 30
    card = prestige()
    card["liquidity"] = _quote(ltp=29.2, bid=29.1, ask=29.3)
    assert plain_facts.plain_block(card, LIM, NOW)["next_text"] == ("Nothing to do yet. This becomes a trade only if "
                                                                    "the option price rises above Rs 30.")
    assert block["label"] == "Facts in plain words - not advice"


def test_oberoi_thin_waiting_and_reward_below_one_is_red():
    block = plain_facts.plain_block(oberoi(), LIM, NOW)
    assert colours(block) == {"made_money": "AMBER", "gain_vs_loss": "RED", "exit_easily": "AMBER", "on_time": "GREEN"}
    q = {x["id"]: x for x in block["questions"]}
    assert q["made_money"]["answer_text"] == "Not tested enough yet (12 past trades)"
    assert q["exit_easily"]["answer_text"] == "Maybe hard: only 79 lots traded today"
    assert q["on_time"]["answer_text"] == "Yes: price has not reached the entry level"
    assert block["next_text"] == ("Nothing to do yet. This becomes a trade only if the option price rises above "
                                  "Rs 53.40.")


def test_hdfcbank_activated_is_green_and_says_when_the_entry_was_reached():
    block = plain_facts.plain_block(hdfc(), LIM, NOW)
    assert set(colours(block).values()) == {"GREEN"}
    assert block["next_text"] == "The entry level Rs 42.50 was reached at 10:05."


def test_missing_inputs_are_grey_unknown_never_a_guessed_colour():
    card = _card("SIMX26NOV100CE", "IDEA", 10.0, None, [], 100, [], quote=None, rr=None, used=None)
    block = plain_facts.plain_block(card, LIM, NOW)
    assert set(colours(block).values()) == {"GREY"}
    for q in block["questions"]:
        assert q["answer_text"].startswith("Unknown: ") and q["basis"].startswith("unknown: ")
    assert block["rupees"]["at_stop"] is None and block["rupees"]["lots_cash_allows"] is None


def test_ended_card_says_when_it_ended_and_is_not_on_time():
    card = _card("SIMX26NOV100CE", "STOP_HIT", 21.0, 21.0, [36.0, 42.0], 375, [], status="ALERT_ONLY",
                 event_at="2026-10-22T11:20:00+05:30")
    block = plain_facts.plain_block(card, LIM, NOW)
    assert block["next_text"] == "Ended: stop hit at 11:20."
    assert colours(block)["on_time"] == "RED"


def test_live_price_past_the_stop_says_the_idea_no_longer_holds():
    card = prestige()
    card["liquidity"] = _quote(ltp=20.5, bid=20.4, ask=20.6)
    block = plain_facts.plain_block(card, LIM, NOW)
    assert block["next_text"] == "The price is now below the stop; this idea no longer holds."
    assert colours(block)["on_time"] == "RED"


def test_chase_and_stale_quote_are_amber():
    card = prestige()
    card["risk_gate"]["checks"] = [c for c in card["risk_gate"]["checks"] if c["name"] != "premium_chase"]
    card["liquidity"] = _quote(ltp=33.9, bid=33.8, ask=34.0)               # ask 13.3% above the entry 30
    assert colours(plain_facts.plain_block(card, LIM, NOW))["on_time"] == "AMBER"
    card["liquidity"] = _quote(age=300)
    q = plain_facts.plain_block(card, LIM, NOW)["questions"][3]
    assert q["colour"] == "AMBER" and "at most 60s" in q["basis"]


def test_thresholds_come_from_the_gate_config_not_a_second_copy():
    risk = yaml.safe_load((CONFIG / "risk.yaml").read_text(encoding="utf-8"))
    ideas = yaml.safe_load((CONFIG / "ideas.yaml").read_text(encoding="utf-8"))
    lim = plain_facts.limits()
    assert lim["min_rr"] == risk["entry"]["min_risk_reward"]
    assert lim["chase_pct"] == risk["entry"]["max_premium_chase_percent"]
    assert lim["quote_age_s"] == ideas["approval_quote"]["max_quote_age_seconds"]
    assert lim["min_bt_trades"] == risk["idea_gate"]["min_backtest_trades"]
    # the gate's check limit decides when the gate ran it; else the config limit; both move the colour
    card = prestige()
    card["risk_gate"]["checks"][1]["limit"] = 1.2
    assert colours(plain_facts.plain_block(card, LIM, NOW))["gain_vs_loss"] == "GREEN"
    card["risk_gate"]["checks"] = [c for c in card["risk_gate"]["checks"] if c["name"] != "risk_reward"]
    assert colours(plain_facts.plain_block(card, {**LIM, "min_rr": 1.3}, NOW))["gain_vs_loss"] == "GREEN"
    assert colours(plain_facts.plain_block(card, {**LIM, "min_rr": 2.0}, NOW))["gain_vs_loss"] == "AMBER"
    card["liquidity"] = _quote(ltp=33.9, bid=33.8, ask=34.0)                # ask 13.3% above the entry 30
    card["risk_gate"]["checks"] = [c for c in card["risk_gate"]["checks"] if c["name"] != "premium_chase"]
    assert colours(plain_facts.plain_block(card, {**LIM, "chase_pct": 15.0}, NOW))["on_time"] == "GREEN"
    assert colours(plain_facts.plain_block(card, LIM, NOW))["on_time"] == "AMBER"


IMPERATIVE = re.compile(r"^(buy|sell|exit|hold|enter|approve|reject|take|avoid)\b|\byou should\b|\bmust\b|"
                        r"\bconsider\b|strong buy|\bcertain|guarantee|\bscore\b|\brating\b", re.IGNORECASE)


@pytest.mark.parametrize("make", [prestige, oberoi, hdfc])
def test_no_score_no_imperative_words_and_answers_are_short(make):
    block = plain_facts.plain_block(make(), LIM, NOW)
    text = json.dumps(block)
    assert '"score"' not in text and "conviction" not in text.lower()
    for q in block["questions"]:
        assert not IMPERATIVE.search(q["answer_text"]), q["answer_text"]
        assert len(q["answer_text"].split()) <= 12, q["answer_text"]
        assert q["colour"] in {"GREEN", "AMBER", "RED", "GREY"} and q["question"].endswith("?")
    assert not IMPERATIVE.search(block["next_text"]), block["next_text"]
    terms = glossary()
    assert {t["term"] for t in terms["terms"]} >= {"premium", "stop", "targets", "open interest", "spread",
                                                   "reward:risk", "expiry", "lot"}
    assert not any(IMPERATIVE.search(t["text"]) for t in terms["terms"])


def test_list_form_is_compact_and_detail_form_keeps_question_and_basis():
    full = plain_facts.plain_block(prestige(), LIM, NOW)
    small = plain_facts.compact(full)
    assert small == {"q": [["RED", "No: lost Rs 211 per lot on average (40 past trades)"],
                           ["AMBER", "Risk Rs 3,375 to make Rs 4,500 (second target)"],
                           ["GREEN", "Yes: 1,850 lots traded today"],
                           ["GREEN", "Yes: price is within 10% of the entry"]],
                     "next": "The option price is now above the entry level Rs 30.", "rs": [-3375, 2340, 4500, 3],
                     # T-1337: the chase fact (ideas/chase.py compact): Rs 1.20 past the entry = Rs 450 per lot
                     "ch": ["PAST_ENTRY", 31.2, 30.0, 1.2, 450.0, 4.0, 19, 0.49, 1.06, "act", "live buy price", 10.0]}
    assert all({"question", "basis"} <= set(q) for q in full["questions"])
    assert len(json.dumps(small)) < 450          # the T-566 desk budget leaves ~0.5 KB per card
    assert [q for q, _ in plain_facts.QUESTIONS] == [q["id"] for q in full["questions"]]   # q order = glossary order


def test_desk_list_carries_compact_plain_detail_the_full_block_and_day_policy_the_glossary(tmp_path, monkeypatch):
    """Old code: no `plain` on any card and no glossary on the day-policy read. The default /monitor and /inbox lists
    stay without it (T-566 budgets)."""
    monkeypatch.setattr(monitor, "clock", lambda: NOW)
    monkeypatch.setattr(monitor, "sweep", lambda *a, **k: [])

    async def no_positions(url, timeout):
        return {"items": [], "day": {"trades": 0}, "sync": {"last_sync_at": None}}, None
    monkeypatch.setattr(monitor, "tracker_positions", no_positions)
    from orchestrator.ideas.router import shared as router_shared
    monkeypatch.setattr(router_shared, "MONITOR_REUSE_SECONDS", 0.0)
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    contract = {"label": "SIMX 24 NOV 100 CE", "tradingsymbol": "SIMX26NOV100CE", "underlying": "SIMX",
                "option_type": "CE", "lot_size": 1000, "strike": 100.0, "expiry": "2026-11-24",
                "expiry_display": "24 Nov 2026"}
    store.inbox.accept(event_id="pl-1", source="IDEAS", category="OPTION_IDEA", title="IDEA · SIMX (SIMULATED)",
                       message="SIMULATED test idea", symbol="SIMX", event_at="2026-10-22T10:30:00+05:30",
                       payload={"idea_id": "i-pl", "kind": "OPTION", "event_type": "IDEA", "price": 10.0,
                                "contract": contract, "detail": {"stop": 8.0, "targets": [12.0, 14.0]}})
    from orchestrator.ideas import ban_gate
    monkeypatch.setattr(ban_gate, "status", lambda _list, day: {"loaded": True, "symbols": set(),
                                                                "date": "2026-10-22", "basis": "TODAY"})

    async def quote(symbol, contract, limits, client_factory=None):
        return _quote(ltp=9.6, bid=9.5, ask=9.7)
    monkeypatch.setattr(liquidity, "option_quote", quote)
    with TestClient(create_app(settings)) as client:
        desk = client.get("/api/orchestrator/monitor", params={"view": "desk"}).json()["queue"]
        row = next(i for lane in ("items", "blocked", "hard_to_exit", "held") for i in desk.get(lane) or []
                   if i["event_id"] == "pl-1")
        full_body = client.get("/api/orchestrator/monitor").json()["queue"]
        listed = next(i for i in client.get("/api/orchestrator/inbox").json()["items"] if i["event_id"] == "pl-1")
        detail = client.get("/api/orchestrator/inbox/pl-1").json()["item"]
        policy = client.get("/api/orchestrator/desk/day-policy").json()
    small = row["plain"]
    assert len(small["q"]) == 4 and all(c in {"GREEN", "AMBER", "RED", "GREY"} for c, _ in small["q"])
    assert small["q"][2] == ["GREEN", "Yes: 1,850 lots traded today"]
    assert small["rs"][:3] == [-2000, 2000, 4000]
    assert small["next"] == "Nothing to do yet. This becomes a trade only if the option price rises above Rs 10."
    assert [q["id"] for q in detail["plain"]["questions"]] == ["made_money", "gain_vs_loss", "exit_easily", "on_time"]
    assert all(q["basis"] for q in detail["plain"]["questions"])
    assert detail["plain"]["rupees"]["at_stop"] == -2000.0 and detail["plain"]["rupees"]["at_t2"] == 4000.0
    assert "plain" not in listed
    assert all("plain" not in i for lane in ("items", "blocked", "held") for i in full_body.get(lane) or [])
    assert policy["glossary"]["questions"]["on_time"] == "Is it still on time?"
    assert {t["term"] for t in policy["glossary"]["terms"]} >= {"premium", "stop", "targets", "lot"}
