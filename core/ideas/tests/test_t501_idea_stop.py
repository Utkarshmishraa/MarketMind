"""T-501 (T-389): an unlinked open fill on an approved idea's contract with no stop of its own shows the idea's stop,
labelled "idea stop (not yours)", reference only. SIMULATED rows."""
from ideas.ideas.monitor_positions import inherited_idea_stop

POS = {"id": "p1", "status": "OPEN", "tradingsymbol": "NIFTY26O2023000PE", "risk_now": {"stop": None}, "levels": {}}
LINK = {"link_id": "l1", "idea_id": "i1", "state": "WAITING_ENTRY", "tradingsymbol": "NIFTY26O2023000PE",
        "approved_at": "2026-10-16T04:00:00+00:00", "position_id": None}
IDEAS = {"i1": {"idea_id": "i1", "stop": 84.5}}


def test_unlinked_fill_without_a_stop_shows_the_approved_idea_stop():
    got = inherited_idea_stop(POS, None, [LINK], IDEAS)
    assert got["stop"] == 84.5 and got["idea_id"] == "i1" and got["label"] == "idea stop (not yours)"
    assert "never used for risk, R or alerts" in got["basis"]


def test_nothing_when_linked_own_stop_other_contract_not_approved_or_closed():
    assert inherited_idea_stop(POS, {"link_id": "x"}, [LINK], IDEAS) is None                       # linked
    assert inherited_idea_stop({**POS, "risk_now": {"stop": 80}}, None, [LINK], IDEAS) is None       # its own stop
    assert inherited_idea_stop({**POS, "tradingsymbol": "OTHER"}, None, [LINK], IDEAS) is None       # other contract
    assert inherited_idea_stop(POS, None, [{**LINK, "state": "SKIPPED"}], IDEAS) is None             # not approved now
    assert inherited_idea_stop({**POS, "status": "CLOSED"}, None, [LINK], IDEAS) is None
    assert inherited_idea_stop(POS, None, [LINK], {"i1": {"stop": None}}) is None                    # idea has no stop
