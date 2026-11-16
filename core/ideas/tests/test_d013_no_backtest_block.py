"""D-013 (owner 12 Nov 2026 ~19:00 IST: "going forward i dont want any alerts to be blocked now since we have data for
backtesting"): no backtest, certification or proof result keeps an idea out of Ready to take or silences its alert. The
idea flows with its backtest chip (PROVEN / POSITIVE SO FAR / NO EDGE / NOT TESTED, with its sample size) and its proof line;
the data-quality and safety checks still refuse (fail closed).

Old code: a card with a NO EDGE verdict in any mode but advisory, a card of an idea type not proven on paper (T-2688,
every card on 12 Nov) and a NIFTY BANK card with no backtest support (T-2961) were all Watch only; the risk gate's
historical_expectancy check blocked when the config left it out of non_blocking_checks. SIMULATED cards, fixed values;
no Kite, no network, no orders."""
from __future__ import annotations

import pytest

from ideas.ideas import backtest_gate, card_readiness, desk_action, risk_gate
from shared.contracts import risk_rules
from ideas.tests.test_t2111_desk_action import take_card

NO_EDGE = {"verdict": "HOLD", "code": "UNPROVEN_FAMILY", "expectancy": -186.0, "n": 604, "t1_rate": 0.58,
           "break_even_t1_rate": 0.64}
UNPROVEN = "Type not proven yet: 12 of 30 paper ideas"
NO_SUPPORT = "No backtest support since BANKNIFTY weekly options ended (Nov 2024, NSE/FAOP/64506)"


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.delenv("OPTION_PAPER_ONLY", raising=False)
    monkeypatch.setattr(desk_action, "plan_cost", lambda item, costs=None: None)


def no_edge_card(**over) -> dict:
    card = take_card(payload__backtest_gate=dict(NO_EDGE), **over)
    card[card_readiness.NOW_KEY] = {"unproven": UNPROVEN, "no_backtest_support": NO_SUPPORT}
    return card


def test_a_no_edge_unproven_card_reaches_ready_labelled_whatever_the_gate_mode(monkeypatch):
    # the Desk no longer reads backtest_gate.mode: even a config saying enforce cannot block Ready
    monkeypatch.setattr(backtest_gate, "load_settings", lambda: {"gate": {"mode": "enforce"}, "entry_events": []})
    out = desk_action.verdict(no_edge_card(), "items")
    assert out["desk_action"] == desk_action.TAKE, out
    assert out["backtest_advisory"]["grade"] == desk_action.NO_EDGE and out["backtest_advisory"]["n"] == 604
    assert "loses ₹186 / lot after costs" in out["backtest_advisory"]["text"]
    assert UNPROVEN in out["idea_lines"]                     # the proof is a line on the card and its alert
    assert out["backtest_support"] == NO_SUPPORT
    assert "not_actionable" not in out


def test_the_ready_alert_and_its_verification_say_ready_with_the_lines():
    lanes = {lane: [] for lane in desk_action.LANES}
    lanes["items"] = [no_edge_card()]
    takes = desk_action.stamp(lanes, {})
    assert len(takes) == 1
    said = desk_action.alert_verification("NEW_IDEA", takes[0], None)
    assert said["ready"] is True and UNPROVEN in said["text"]


@pytest.mark.parametrize("gate, exp, grade", [
    ({"verdict": "ELIGIBLE"}, 120.0, desk_action.PROVEN),
    ({"verdict": "HOLD"}, 40.0, desk_action.POSITIVE_SO_FAR),   # review C F-7: never SMALL EDGE on a card cell
    ({"verdict": "HOLD"}, 0.0, desk_action.NO_EDGE),
    ({"verdict": "HOLD", "code": "NO_CACHE"}, None, desk_action.NOT_TESTED),
])
def test_the_chip_grades(gate, exp, grade):
    assert desk_action.backtest_grade(gate, exp) == grade


@pytest.mark.parametrize("over, lane, reason", [
    ({"liquidity__verdict": "NO_QUOTE", "liquidity__reasons": ["option chain is stale (90s old)"]}, "items",
     "No live quote: option chain is stale (90s old)"),
    ({"risk_gate__checks": [{"name": "market_session", "status": "FAIL", "reason": "the F&O session is closed"}]},
     "items", "Market closed: the F&O session is closed"),
    ({"risk_gate__verdict": "UNAVAILABLE", "risk_gate__checks": [{"name": "quote_vs_levels", "status": "UNAVAILABLE",
                                                                  "label": "Quote vs levels"}]}, "items",
     "Risk checks could not run: Quote vs levels"),
])
def test_a_stale_quote_or_closed_session_is_still_refused(over, lane, reason):
    out = desk_action.verdict(no_edge_card(**over), lane)
    assert out["desk_action"] == desk_action.WATCH and out["watch_reason"] == reason


def test_the_backtest_evidence_check_never_blocks_the_risk_gate_whatever_the_config(monkeypatch):
    config, _ = risk_rules.load_config()
    gate = dict(config["idea_gate"])
    gate["non_blocking_checks"] = []                         # a config that forgot it
    cfg = {**config, "idea_gate": gate}
    failing = {"name": "historical_expectancy", "status": "FAIL", "label": "Backtest expectancy", "reason": "loses"}

    def run(name, subject, context, config, gate):
        return dict(failing) if name == "historical_expectancy" else {"name": name, "status": "PASS", "label": name,
                                                                      "reason": ""}
    monkeypatch.setattr(risk_gate, "_run", run)
    kind = next(k for k, names in (gate.get("checks") or {}).items() if "historical_expectancy" in (names or []))
    out = risk_gate.evaluate({"event_type": gate["entry_events"][0], "kind": kind}, {}, cfg)
    assert out["verdict"] == "PASS", out
    assert next(c for c in out["checks"] if c["name"] == "historical_expectancy")["non_blocking"] is True
