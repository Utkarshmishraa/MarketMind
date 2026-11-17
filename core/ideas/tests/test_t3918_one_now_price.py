"""T-3918 (live 17 Nov 2026, Ideas click audit): every option card had two different 'now' prices, 'Now 124.00' in its
numbers (the bid) and 'Alert 134.80, now 124.60' in its lines (the ask). One card, one now: the price a new entry would
pay at the card's one quote (the ask for a buy, the bid for a sell). Mocked monitor build; fails on the old code."""
from __future__ import annotations

import re

from ideas import desk_view
from ideas.tests.test_t3266_desk_view import idea, monitor_result


def _row(item: dict) -> dict:
    queue = {"items": [item], "blocked": [], "hard_to_exit": [], "held": [], "notices": [], "watch": []}
    rows = desk_view.build(monitor_result(queue=queue, alerts=[], waiting=[], active=[]), {"version": "m"})["rows"]
    return next(r for r in rows if r["key"] == f"idea:{item['event_id']}")


def _nows(row: dict) -> set[str]:
    shown = {n["value"] for n in row["numbers"] if n["name"] == "Now"}
    shown |= {m for line in row.get("lines") or [] for m in re.findall(r"now ([\d,]+\.\d\d)", line)}
    return shown


def _midcap(**pay) -> dict:
    item = idea("M1", "MIDCPNIFTY", "10:21",
                liquidity={"verdict": "OK", "bid": 124.0, "ask": 124.6, "oi_lots": 900, "spread_pct": 0.5})
    item["payload"].update({"price": 134.8, "detail": {"stop": 111.2, "targets": [158.4, 170.2]}, **pay})
    return item


def test_a_buy_card_has_one_now_the_ask():
    assert _nows(_row(_midcap())) == {"124.60"}   # old: {"124.00", "124.60"}


def test_a_sell_card_has_one_now_the_bid():
    item = _midcap(side="SELL", kind="OPTION_SELL", price=120.0, detail={"stop": 140.0, "targets": [100.0]})
    assert _nows(_row(item)) == {"124.00"}   # old: {"124.60", "124.00"}
