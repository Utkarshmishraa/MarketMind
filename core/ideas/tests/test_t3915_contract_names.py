"""T-3915 (live 17 Nov 2026, Ideas click audit): 134 Info rows named their contract by its raw Kite code ('Buy
BANKNIFTY26DEC62300CE', 'Buy NIFTY26NOV25350CE') and one with no contract read 'Buy IREDA CE', while Act now read 'Buy
MIDCPNIFTY NOV 14375 CE'. Every Desk row now names a contract through one function (kite_names.contract_name, the Kite
display name of shared.contracts.kite_names). Mocked monitor build; fails on the old code (raw codes served)."""
from __future__ import annotations

from ideas import desk_view
from shared.contracts import kite_names
from ideas.tests.test_t3266_desk_view import monitor_result


def _lane(tid: str, symbol: str, ts: str | None) -> dict:
    return {"trigger_id": tid, "symbol": symbol, "tradingsymbol": ts, "side": "CE", "status": "Not alerted",
            "words": "Not alerted: OI 25 lots (min 250)", "at": "2026-11-09T11:30:00+05:30", "idea_id": None}


def _labels() -> dict:
    queue = {"items": [], "blocked": [], "hard_to_exit": [], "held": [], "notices": [], "watch": [],
             "why_none": {"text": "", "lane_rows": [_lane("a", "BANKNIFTY", "BANKNIFTY26DEC62300CE"),
                                                    _lane("b", "NIFTY", "NIFTY26N1725300CE"),
                                                    _lane("c", "NAM-INDIA", "NAM-INDIA26DEC1140CE"),
                                                    _lane("d", "IREDA", None)]}}
    alerts = [{"alert_id": "X1", "kind": "PLAN_EXIT_REACHED", "severity": "info", "tradingsymbol": "SENSEX26D0382500CE",
               "symbol": "SENSEX", "fired_at": "2026-11-09T05:00:00+00:00"}]
    rows = desk_view.build(monitor_result(queue=queue, alerts=alerts, waiting=[], active=[]), {"version": "m"})["rows"]
    return {r["key"]: r["label"] for r in rows}


def test_every_row_names_a_contract_by_its_display_name():
    labels = _labels()
    assert labels["lane:a"] == "Buy Bank NIFTY DEC 62300 CE"      # old: Buy BANKNIFTY26DEC62300CE
    assert labels["lane:b"] == "Buy NIFTY 17th w NOV 25300 CE"       # a weekly names its day
    assert labels["lane:c"] == "Buy NAM-INDIA DEC 1140 CE"
    assert labels["lane:d"] == "Buy IREDA CE · no contract picked"   # old: Buy IREDA CE
    assert labels["alert:X1"] == "Plan exit reached · SENSEX 3rd w DEC 82500 CE"


def test_a_served_display_name_wins_and_a_stock_keeps_its_symbol():
    assert kite_names.contract_name("NIFTY26N1725300CE", "NIFTY", "NIFTY NOV 25300 CE (SIMULATED)") == \
        "NIFTY NOV 25300 CE (SIMULATED)"
    assert kite_names.contract_name("RELIANCE") == "RELIANCE"
    assert kite_names.contract_name(None) is None


def test_an_index_root_is_said_as_its_plain_name_not_the_exchange_code():
    """T-3915 reopened (live 19 Nov 2026): 'Buy NIFTYNXT50 DEC 72100 CE', 'Buy MIDCPNIFTY DEC 14100 CE' on Ideas."""
    assert kite_names.contract_name("NIFTYNXT50" "26DEC72100CE", "NIFTYNXT50") == "NIFTY Next 50 DEC 72100 CE"
    assert kite_names.contract_name("MIDCPNIFTY26DEC14100CE", "MIDCPNIFTY") == "Midcap NIFTY DEC 14100 CE"
    assert kite_names.contract_name("MIDCPNIFTY26DEC14000PE", "MIDCPNIFTY", "MIDCPNIFTY DEC 14000 PE") == \
        "Midcap NIFTY DEC 14000 PE"
    assert kite_names.contract_name("SENSEX50" "26DEC120000CE", "SENSEX50") == "SENSEX 50 DEC 120000 CE"
    # a name the trader already says stays as it is
    assert kite_names.contract_name("SENSEX26D0382500CE", "SENSEX") == "SENSEX 3rd w DEC 82500 CE"
    assert desk_view.contract_words("Buy MIDCPNIFTY26DEC14100CE now") == "Buy Midcap NIFTY DEC 14100 CE now"
