"""T-3909 (live 17 Nov 2026, Ideas click audit): every option card read "T1 158.40 ... R:R 1.50" while T1 was only 1R
away; the 1.50 was the card's served ``reward_risk`` on the configured T2 basis (risk.yaml entry.rr_basis), shown beside
T1. Now the Desk row's R:R names the target each ratio is to ("T1 1.00 · T2 1.50"), side-signed for a sell, the same for
a stock, and the R:R under 1 chip measures T1. Mocked monitor build, fixed instants; fails on the old code ("1.50")."""
from __future__ import annotations

from ideas import desk_view, desk_view_facts
from ideas.tests.test_t3266_desk_view import idea, monitor_result


def _row(item: dict) -> dict:
    queue = {"items": [item], "blocked": [], "hard_to_exit": [], "held": [], "notices": [], "watch": []}
    rows = desk_view.build(monitor_result(queue=queue, alerts=[], waiting=[], active=[]), {"version": "m"})["rows"]
    return next(r for r in rows if r["key"] == f"idea:{item['event_id']}")


def _rr(row: dict) -> str | None:
    return next((n["value"] for n in row["numbers"] if n["name"] == "R:R"), None)


def _midcap(**pay) -> dict:
    # live 17 Nov: Buy MIDCPNIFTY NOV 14375 CE, entry 134.80, stop 111.20, T1 158.40, T2 170.20; served reward_risk 1.50 (T2)
    item = idea("M1", "MIDCPNIFTY", "10:21", reward_risk=1.5, rr_used="T2")
    item["payload"].update({"price": 134.8, "detail": {"stop": 111.2, "targets": [158.4, 170.2]}, **pay})
    return item


def test_option_buy_card_names_the_ratio_to_each_target():
    row = _row(_midcap())
    assert _rr(row) == "T1 1.00 · T2 1.50"   # old: "1.50" beside T1
    assert {"name": "T1", "value": "158.40"} in row["numbers"]
    assert desk_view.LOW_RR_CHIP not in row.get("chips", [])   # T1 is exactly 1R: not under 1


def test_option_sell_card_is_side_signed():
    item = _midcap(side="SELL", kind="OPTION_SELL", price=100.0, detail={"stop": 120.0, "targets": [80.0, 70.0]})
    assert _rr(_row(item)) == "T1 1.00 · T2 1.50"   # a sell: the stop above the entry, the targets below


def test_stock_card_with_one_target():
    item = idea("S1", "RELIANCE", "10:20", kind="EQUITY", reward_risk=2.9)
    item["payload"]["detail"] = {"stop": 100.0, "targets": [110.0]}
    item["payload"]["price"] = 105.0
    assert _rr(_row(item)) == "T1 1.00"


def test_low_rr_chip_measures_t1_not_the_served_basis():
    # T1 under 1R, T2 far: the served T2-basis figure (2.0) must not hide that T1 pays less than the risk
    item = idea("L1", "TCS", "10:30", kind="EQUITY", reward_risk=2.0)
    item["payload"].update({"price": 100.0, "detail": {"stop": 90.0, "targets": [105.0, 120.0]}})
    row = _row(item)
    assert _rr(row) == "T1 0.50 · T2 2.00"
    assert desk_view.LOW_RR_CHIP in row["chips"]   # old: no chip (it read the served 2.0)


def test_no_figure_without_a_stop_on_the_loss_side():
    assert desk_view_facts.rr({"entry": 100.0, "stop": 110.0, "t1": 120.0},
                              {"payload": {"side": "BUY", "detail": {"stop": 110.0, "targets": [120.0]}}}) is None
