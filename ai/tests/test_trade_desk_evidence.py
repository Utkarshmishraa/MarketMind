"""Review 8 Oct 2026 (S3-S6, docs/reviews/2026-10/mia-aiad-data-review-2026-10-08.md): the trade desk evidence states
whole-session totals next to a labelled sample, names initial vs trailed stops, labels replay data and carries a
compact, credential-free summary of the user's own trades. SIMULATED data only."""
import json

import pytest

from aiad.intelligence import trade_desk
from aiad.intelligence.safety import check_context
from tests.test_intelligence_market import FIXTURE

DAY = "2026-10-08"
H = {"X-AIAD-Token": "tok"}


def _idea(n: int, hour: int, minute: int, **extra) -> dict:
    return {"idea_id": f"sim-{n}", "symbol": "SIMULATED", "kind": "EQUITY", "family": "SIM_BREAKOUT", "side": "BUY",
            "status": "ACTIVE" if n % 3 else "CLOSED", "opened_session": DAY,
            "entry_at": f"{DAY}T{hour:02d}:{minute:02d}:00+05:30", "entry": 100.0 + n, "stop": 95.0 + n,
            "targets": [110.0 + n], "reasons": ["SIMULATED " + "x" * 300] * 5,
            "events": [{"type": "NEW_IDEA", "at": f"{DAY}T{hour:02d}:{minute:02d}:00+05:30", "price": 100.0 + n,
                        "detail": {}}], **extra}


def _decision(n: int, kind: str = "NO_TRADE") -> dict:
    minute = n // 2                                            # ~ one decision every 30 s from 09:15 IST
    at = f"{DAY}T{3 + (minute + 45) // 60:02d}:{(minute + 45) % 60:02d}:{(n % 2) * 30:02d}+00:00"
    return {**FIXTURE, "decision_id": f"d{n}", "decision": kind, "created_at": at,
            "risk": {"reasons": ["OPTION_STOP_UNAVAILABLE", "OPTION_TARGET_UNAVAILABLE"] if kind == "NO_TRADE" else []}}


# --- S3: totals over the whole session vs a labelled sample -------------------------------------------------------

def test_totals_cover_the_whole_session_and_the_sample_is_labelled_and_fits():
    ideas = [_idea(n, 9 + n * 6 // 189, (n * 2) % 60) for n in range(189)][::-1]      # newest first, like MIA
    decisions = [_decision(n) for n in range(450)][::-1]
    ev = trade_desk.gather(decisions, ideas, None, DAY)
    totals, sizes = ev["session_totals"], ev["sample_sizes"]
    assert totals["ideas_total"] == 189 and sizes["ideas_total"] == 189
    assert totals["ideas_by_status"] == {"ACTIVE": 126, "CLOSED": 63}
    assert totals["decisions_total"] == 450 and ev["no_trade_summary"]["count"] == 450
    assert totals["decisions_by_decision"] == {"NO_TRADE": 450}
    assert totals["blocks_over_all_decisions"]["OPTION_STOP_UNAVAILABLE"] == 450
    assert sizes["truncated"] is True and 1 <= sizes["ideas_shown"] < 189
    tags = {i["sampled_as"] for i in ev["ideas_sample"]}
    assert {"latest", "morning"} <= tags                                   # both ends of the session
    assert "sample" in ev["how_to_read"] and "session_totals" in ev["how_to_read"]
    assert len(json.dumps(ev, default=str)) <= trade_desk.EVIDENCE_CHARS
    meanings = {m["code"] for m in ev["block_meanings"]}
    assert {"OPTION_STOP_UNAVAILABLE", "OPTION_TARGET_UNAVAILABLE"} <= meanings
    assert "session_totals" in trade_desk.SYSTEM and "only a sample" in trade_desk.SYSTEM


def test_the_focus_idea_is_sampled_first():
    ideas = [_idea(n, 10, n) for n in range(30)]
    ev = trade_desk.gather([], ideas, {"idea": ideas[17]}, DAY)
    assert ev["ideas_sample"][0]["sampled_as"] == "focus" and ev["ideas_sample"][0]["idea_id"] == "sim-17"


# --- S4: trailed stops, event meaning, realised legs, price basis --------------------------------------------------

TRAILED = {"idea_id": "opt-1", "symbol": "SIMULATED", "kind": "OPTION", "family": "SIM_OPTION", "side": "BUY",
           "status": "CLOSED", "opened_session": DAY, "entry_at": f"{DAY}T10:00:00+05:30", "entry": 15.2,
           "stop": 16.5, "targets": [17.7, 19.4], "targets_hit": 1, "exit_state": {"initial_stop": 13.1},
           "realised_legs": [{"horizon": "OPTION", "entry": 15.2, "exit": 17.7, "return_pct": 16.45}],
           "contract": {"tradingsymbol": "SIMULATED26OCT100CE", "strike": 100, "option_type": "CE", "lot_size": 50},
           "events": [
               {"type": "NEW_IDEA", "at": f"{DAY}T10:00:00+05:30", "price": 15.2, "detail": {}},
               {"type": "TARGET_1_HIT", "at": f"{DAY}T10:40:00+05:30", "price": 17.7,
                "detail": {"return_pct": 16.45, "new_stop": 15.2, "final": False}},
               {"type": "STOP_TRAILED", "at": f"{DAY}T11:05:00+05:30", "price": 18.9,
                "detail": {"new_stop": 16.5, "previous_stop": 15.2, "return_pct": 24.34, "reason": "PEAK_TRAIL"}},
               {"type": "STOP_HIT", "at": f"{DAY}T11:30:00+05:30", "price": 16.5, "detail": {"return_pct": 8.55}}]}


def test_a_trailed_idea_names_both_stops_and_the_trail_event_carries_the_new_stop_not_the_close():
    c = trade_desk.compact_idea(TRAILED)
    assert c["initial_stop"] == 13.1 and c["current_stop"] == 16.5 and c["stop_trailed"] is True
    assert "stop" not in c                                                 # no ambiguous bare "stop"
    assert c["price_basis"].startswith("option premium")
    assert c["realised_legs"] == [{"horizon": "OPTION", "entry": 15.2, "exit": 17.7, "return_pct": 16.45}]
    trail = next(e for e in c["events"] if e["type"] == "STOP_TRAILED")
    assert trail["new_stop"] == 16.5 and trail["bar_close"] == 18.9 and "price" not in trail
    assert trail["return_pct"] == 24.34
    target = next(e for e in c["events"] if e["type"] == "TARGET_1_HIT")
    assert target["price_is"] == "target level reached" and target["return_pct"] == 16.45
    assert trade_desk.compact_idea({**TRAILED, "kind": "EQUITY"})["price_basis"] == "stock price (Rs)"


def test_initial_stop_falls_back_to_the_first_trail_previous_stop():
    raw = {k: v for k, v in TRAILED.items() if k != "exit_state"}
    assert trade_desk.compact_idea(raw)["initial_stop"] == 15.2


def test_the_figure_check_rejects_a_bar_close_stated_as_the_stop():
    ctx = trade_desk.DeskContext(question="What happened to the stop?",
                                 evidence=trade_desk.gather([], [TRAILED], None, DAY))
    bad, errors = trade_desk.grounding_check("Idea opt-1's stop was trailed to 18.9 at 11:05.", ctx)
    assert not bad.passed and "18.9" in bad.detail and "bar_close" in errors[-1]
    ok, errors = trade_desk.grounding_check(
        "Idea opt-1's stop was trailed from 15.2 to 16.5 at 11:05 when the candle closed at 18.9; the initial "
        "stop was 13.1.", ctx)
    assert ok.passed and not errors


# --- S5: replay labelled -----------------------------------------------------------------------------------------

def test_replay_evidence_is_labelled_and_never_presented_as_live():
    ev = trade_desk.gather([], [{**_idea(1, 10, 0), "mode": "TEST"}], None, DAY, mode="replay",
                           personal={"available": True, "label": "should not be used"})
    assert ev["data_mode"].startswith("REPLAY") and "not live" in ev["data_mode"]
    assert ev["ideas_sample"][0]["data_mode"].startswith("REPLAY")
    assert ev["personal_trades"] == {"available": False, "reason": "not included in replay mode"}
    assert trade_desk.gather([], [_idea(1, 10, 0)], None, DAY)["data_mode"].startswith("LIVE")
    assert "REPLAY" in trade_desk.SYSTEM


# --- T-472 (data review S2b, S9a): CONTEXT/INFORMATIONAL meanings, compact nifty_context, decision time in IST -----

def _context_decision(n: int) -> dict:
    d = _decision(n, "CONTEXT")
    d["risk"] = {"status": "INFORMATIONAL", "reasons": []}
    d["nifty_context"] = {
        "kind": "NIFTY_CONTEXT", "as_of": f"{DAY}T04:00:00+00:00", "information_only": True, "entry_alerts": False,
        "decision_basis": "SIMULATED " + "x" * 400,
        "source": {"state": "LIVE", "keys": ["kite"], "label": "SIMULATED"},
        "summary": {"bias": "BULLISH", "strength": 0.61, "text": "Trend up, next resistance 25,111.00",
                    "close": 25012.5, "regime": "TRENDING", "regime_15m": "TRENDING", "trend_60m": "UP"},
        "levels": {"previous_day": {"date": "2026-10-07", "high": 25050.0, "low": 24890.0, "close": 24990.0,
                                    "basis": "SIMULATED"},
                   "opening_range": {"high": 25030.0, "low": 24975.0, "minutes": 15, "complete": True},
                   "day_open": 24995.0, "nearest_support": 24950.0, "nearest_resistance": 25111.0, "atr_5m": 18.0},
        "integrity": {"status": "PASS", "checks": [{"name": "SIMULATED"}]},
        "notes": ["SIMULATED note"]}
    return d


def test_glossary_explains_context_and_informational():
    assert "CONTEXT" in trade_desk.GLOSSARY and "INFORMATIONAL" in trade_desk.GLOSSARY
    ev = trade_desk.gather([_context_decision(1), _decision(2)], [], None, DAY)
    codes = [m["code"] for m in ev["block_meanings"]]
    assert "CONTEXT" in codes and "INFORMATIONAL" in codes
    # not mentioned when no context cycle is in the evidence
    plain = trade_desk.gather([_decision(2)], [], None, DAY)
    assert {"CONTEXT", "INFORMATIONAL"}.isdisjoint(m["code"] for m in plain["block_meanings"])


def test_compact_decision_carries_a_compact_nifty_context():
    c = trade_desk.compact_decision(_context_decision(1))
    ctx = c["nifty_context"]
    assert ctx["bias"] == "BULLISH" and ctx["close"] == 25012.5 and ctx["information_only"] is True
    assert ctx["previous_day"] == {"date": "2026-10-07", "high": 25050.0, "low": 24890.0, "close": 24990.0}
    assert ctx["opening_range"] == {"high": 25030.0, "low": 24975.0, "complete": True}
    assert ctx["nearest_resistance"] == 25111.0 and ctx["integrity"] == "PASS" and ctx["source_state"] == "LIVE"
    assert ctx["as_of"] == f"{DAY}T09:30:00+05:30"
    for dropped in ("decision_basis", "notes", "keys", "kind", "checks"):
        assert dropped not in json.dumps(ctx)
    assert len(json.dumps(ctx)) < 600
    check_context(ctx)                                             # raises on a secret-like key or value
    assert "nifty_context" not in trade_desk.compact_decision(_decision(2))
    ev = trade_desk.gather([_context_decision(1)], [], None, DAY)
    assert ev["context_summary"]["latest"][0]["nifty_context"]["bias"] == "BULLISH"


@pytest.mark.parametrize("raw, ist", [
    ("2026-10-08T09:44:38+00:00", "2026-10-08T15:14:38+05:30"),
    ("2026-10-08T09:44:38.951388Z", "2026-10-08T15:14:38.951388+05:30"),
    ("2026-10-07T19:30:00+00:00", "2026-10-08T01:00:00+05:30"),
    ("2026-10-08T15:14:38+05:30", "2026-10-08T15:14:38+05:30"),
    ("2026-10-08T09:44:38", "2026-10-08T09:44:38"),            # naive: left alone, no guessed zone
    ("not a time", "not a time"), (None, None)])
def test_compact_decision_time_is_ist(raw, ist):
    assert trade_desk.compact_decision({**FIXTURE, "created_at": raw})["time"] == ist


def test_session_decision_times_are_ist():
    ev = trade_desk.gather([_decision(n) for n in range(4)], [], None, DAY)
    assert ev["session_totals"]["first_decision_at"].endswith("+05:30")
    assert ev["session_totals"]["first_decision_at"] == f"{DAY}T09:15:00+05:30"
