"""T-1186: one fixture per evidence state; deterministic and versioned; no alert is never 'invalid'. The Desk rows carry it
(monitor active rows, test_t1338_alert_links)."""
import pytest

from orchestrator.ideas.trade_attribution import STATES, VERSION, evidence_state, link_association

POS = {"tradingsymbol": "NIFTY26O2325000CE", "kind": "OPTION", "side": "BUY", "option_type": "CE",
       "underlying": "NIFTY", "opened_at": "2026-10-21T04:00:00+00:00", "opened_at_basis": "FIRST_FILL"}
IDEA = {"idea_id": "i1", "kind": "OPTION", "side": "BUY", "symbol": "NIFTY",
        "contract": {"tradingsymbol": "NIFTY26O2325000CE", "option_type": "CE", "underlying": "NIFTY"},
        "events": [{"type": "ACTIVATED", "at": "2026-10-21T03:55:00+00:00",
                    "detail": {"evidence": {"regime": "TREND_UP"}}}]}
LINK = {"state": "CONFIRMED", "idea_id": "i1"}


def _pe_idea():
    return {**IDEA, "contract": {**IDEA["contract"], "tradingsymbol": "NIFTY26O2325000PE", "option_type": "PE"}}


CASES = {
    "SUPPORTED": (POS, LINK, IDEA, "OK"),
    "CONTRADICTED": (POS, LINK, _pe_idea(), "OK"),
    "NO_ALERT": (POS, None, None, "OK"),
    "INSUFFICIENT": ({**POS, "opened_at": "2026-10-21T03:50:00+00:00"}, LINK, IDEA, "OK"),
    "STALE": (POS, LINK, None, "UNAVAILABLE"),
    "INVALIDATED": (POS, LINK, {**IDEA, "events": IDEA["events"] + [
        {"type": "STOP_HIT", "at": "2026-10-21T05:00:00+00:00"}]}, "OK"),
}


@pytest.mark.parametrize("state", STATES)
def test_each_state_has_a_fixture(state):
    result = evidence_state(*CASES[state])
    assert result["state"] == state and result["version"] == VERSION


def test_no_alert_is_never_invalid_and_rejected_match_counts_as_none():
    for assoc in (None, {"state": "REJECTED", "idea_id": "i1"}):
        r = evidence_state(POS, assoc, IDEA)
        assert r["state"] == "NO_ALERT" and "not invalid" in r["reason"]


def test_deterministic_and_checks_separated():
    a, b = evidence_state(*CASES["SUPPORTED"]), evidence_state(*CASES["SUPPORTED"])
    assert a == b
    assert a["checks"]["direction"] == "AGREE" and a["checks"]["contract"] == "SAME_CONTRACT"
    assert a["checks"]["timing"] == "AT_OR_AFTER_ALERT" and a["checks"]["regime"]["use"] == "CONTEXT_ONLY"


@pytest.mark.parametrize("attribution, want", [(None, "INFERRED"), ("UNCONFIRMED", "INFERRED"),
                                                ("CONFIRMED_IDEA", "CONFIRMED"), ("INDEPENDENT", "REJECTED")])
def test_a_links_user_attribution_is_the_association(attribution, want):
    link = {"idea_id": "i1", "attribution": {"state": attribution} if attribution else None}
    assert link_association(link) == {"state": want, "idea_id": "i1"}
    assert link_association(None) is None
    assert evidence_state(POS, link_association(link), IDEA)["state"] == ("NO_ALERT" if want == "REJECTED"
                                                                          else "SUPPORTED")


def test_sell_pe_agrees_with_a_long_idea_on_another_contract():
    pos = {**POS, "tradingsymbol": "NIFTY26O2324800PE", "option_type": "PE", "side": "SELL"}
    r = evidence_state(pos, {"state": "INFERRED", "idea_id": "i1"}, IDEA)
    assert r["state"] == "SUPPORTED" and r["association"] == "INFERRED"
    assert r["checks"]["contract"] == "SAME_UNDERLYING_OTHER_CONTRACT"
