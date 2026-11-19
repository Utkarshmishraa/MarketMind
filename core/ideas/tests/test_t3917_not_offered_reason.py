"""T-3917 (live 17 Nov 2026, Ideas click audit): ten 'Not offered · <contract>' Info rows opened an empty detail: the
served alert row had no ``why``. An alert row now says what its alert says beyond its contract (why it was not offered),
and a title that only names the contract and kind adds nothing. Mocked monitor build; fails on the old code (why None)."""
from __future__ import annotations

from ideas import desk_view
from ideas.tests.test_t3266_desk_view import monitor_result


def _rows(alerts: list[dict]) -> dict:
    queue = {"items": [], "blocked": [], "hard_to_exit": [], "held": [], "notices": [], "watch": []}
    body = desk_view.build(monitor_result(queue=queue, alerts=alerts, waiting=[], active=[]), {"version": "m"})
    return {r["key"]: r for r in body["rows"]}


def test_a_not_offered_row_says_why():
    rows = _rows([{"alert_id": "N1", "kind": "NOT_OFFERED", "severity": "info", "name": "FINNIFTY NOV 28350 CE",
                   "tradingsymbol": "FINNIFTY26NOV28350CE", "symbol": "FINNIFTY",
                   "title": "Buy FINNIFTY NOV 28350 CE · Not alerted: spread 1.18% (max 1%)",
                   "fired_at": "2026-11-09T05:00:00+00:00"},
                  {"alert_id": "T1", "kind": "TRAILING_STOP_HIT", "severity": "info",
                   "tradingsymbol": "NIFTY26N1725300CE", "symbol": "NIFTY",
                   "title": "Trailing stop hit · NIFTY26N1725300CE", "fired_at": "2026-11-09T05:01:00+00:00"}])
    assert rows["alert:N1"]["label"] == "Not offered · Fin NIFTY NOV 28350 CE"   # T-3915: the index's plain name
    assert rows["alert:N1"]["why"] == "Not alerted: spread 1.18% (max 1%)"   # old: None (an empty detail)
    # its title only names the kind and the contract: the card says so (reopened 19 Nov: never an empty card)
    assert rows["alert:T1"]["why"] == desk_view.ALERT_SAYS_NO_MORE
