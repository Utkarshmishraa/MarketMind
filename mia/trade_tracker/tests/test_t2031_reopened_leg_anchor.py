"""T-2031 (P0, live 26 Oct 2026): a NEW leg of a contract that already had closed legs today got its MIA rule levels
from Kite's blended average of the whole contract, not from its own fills.

NIFTY26OCT22700PE: legs bought at 286.00 (closed 09:42), 146.75 (closed 11:15), 169.32 avg (closed 12:24); leg 4 bought
at 79.20 at 14:17 IST. The first read of leg 4 came before its fill reached the trade journal, so the leg was unknown
and the anchor fell back to Kite's average_price 181.58125 (it blends the earlier legs). The levels were asked for at
that price (stop 149.80, above the 79.20 buy of a long option), STOP_HIT fired at once and the closed review said
RULES_BROKEN, exit 70.05 pts past the stop. The anchor is now set in one place (``set_leg_anchor``) from the leg's own
fills; Kite's average is used only when the contract had no exit today; a stop on the wrong side of the entry is never
stored or shown (fail closed, with a plain reason)."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import httpx
import pytest

from trade_tracker.personal_trades import IST, PersonalConfig, PersonalTracker

from trade_tracker.personal_rules import closed_rule_review, exit_slip
from trade_tracker.storage import TradeRepository

SYMBOL = "NIFTY26OCT22700PE"
KITE_BLENDED_AVG = 181.58125   # Kite's average_price of the contract at 14:17 (live 26 Oct)


def ist(hms: str) -> datetime:
    h, m, s = (int(x) for x in hms.split(":"))
    return datetime(2026, 10, 26, h, m, s, tzinfo=IST)


def fill(side, qty, price, hms, trade_id):
    return {"trade_id": trade_id, "order_id": trade_id, "symbol": SYMBOL, "exchange": "NFO", "product": "NRML",
            "side": side, "quantity": qty, "price": price, "at": ist(hms).astimezone(timezone.utc).isoformat()}


EARLIER_LEGS = [   # legs 1-3, all closed before leg 4 opened
    fill("BUY", 130, 286.0, "09:22:20", "t1"), fill("SELL", 130, 252.35, "09:42:24", "t2"),
    fill("BUY", 130, 146.75, "11:10:49", "t3"), fill("SELL", 130, 156.5, "11:15:36", "t4"),
    fill("BUY", 65, 165.0, "11:16:18", "t5"), fill("BUY", 65, 170.0, "11:20:00", "t6"),
    fill("BUY", 65, 172.95, "11:30:00", "t7"), fill("SELL", 195, 138.25, "12:24:33", "t8"),
]
LEG4_ENTRY = fill("BUY", 65, 79.2, "14:17:06", "t9")
LEG4_EXIT = fill("SELL", 65, 79.75, "14:29:47", "t10")


class Upstream:
    """Server (positions, fills) and Orchestrator (levels: a stop 17.5% below the entry it is given) stand-in."""

    def __init__(self):
        self.clock: datetime | None = None
        self.fills: list[dict] = []
        self.row: dict | None = None
        self.stop_above_entry = False
        self.level_entries: list[float] = []

    def kite_row(self, quantity: int, ltp: float) -> dict:
        bought = 130 + 130 + 195 + (65 if quantity or self.row else 0)
        sold = 130 + 130 + 195 + (0 if quantity else 65)
        return {"tradingsymbol": SYMBOL, "exchange": "NFO", "instrument_token": 9, "product": "NRML",
                "quantity": quantity, "overnight_quantity": 0, "buy_quantity": bought, "sell_quantity": sold,
                "average_price": KITE_BLENDED_AVG if quantity else 0.0, "last_price": ltp, "kind": "OPTION",
                "underlying": "NIFTY", "expiry": "2026-10-27", "strike": 22700.0, "option_type": "PE",
                "lot_size": 65, "lots": 1 if quantity else 0}

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        path = request.url.path
        if path == "/broker/kite/positions":
            as_of = self.clock.astimezone(timezone.utc).isoformat()
            open_rows = [self.row] if self.row and self.row["quantity"] else []
            return httpx.Response(200, json={"status": "AVAILABLE", "as_of": as_of, "open": open_rows,
                                             "net": [self.row] if self.row else [], "day": []})
        if path == "/broker/kite/trade-journal":
            return httpx.Response(200, json={"status": "AVAILABLE", "items": self.fills})
        if path == "/api/orchestrator/levels":
            entry = body["entry_price"]
            self.level_entries.append(entry)
            stop = round(entry * (1.1 if self.stop_above_entry else 0.825), 2)   # 181.58125 -> 149.80 (live)
            return httpx.Response(200, json={
                "status": "AVAILABLE", "stop": stop, "targets": [round(entry * 1.35, 2)], "entry_price": entry,
                "underlying_invalidation": None, "method": "same-day premium levels", "config_version": "t2031",
                "trailing": {"mode": "apply", "moved": False, "trailing_stop": stop, "state": {"stop": stop}}})
        if path == "/api/orchestrator/inbox/personal-events":
            return httpx.Response(200, json={"status": "accepted", "event_id": body["event_id"]})
        return httpx.Response(404)


@pytest.fixture
def setup(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    upstream = Upstream()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/orchestrator/inbox/personal-events", 0
    return PersonalTracker(repo, cfg, transport=httpx.MockTransport(upstream.handler)), upstream


def sync(tracker, upstream, now):
    upstream.clock = now
    return asyncio.run(tracker.sync_once(now, price_alerts=True))


def legs_of(tracker, now):
    return sorted(tracker.positions(now, "all")["items"], key=lambda p: p.get("leg_no") or 99)


def event_types(tracker, now):
    return [e["type"] for item in tracker.positions(now, "all")["items"] for e in item["events"]]


def test_the_26_oct_four_leg_day_anchors_leg_4_on_its_own_fill(setup):
    tracker, upstream = setup
    # 14:17:06 - leg 4 is in Kite's positions, its fill is not in the journal yet (the journal has legs 1-3 only)
    upstream.fills = list(EARLIER_LEGS)
    upstream.row = upstream.kite_row(65, 79.5)
    sync(tracker, upstream, ist("14:17:08"))
    assert KITE_BLENDED_AVG not in upstream.level_entries   # the old code asked for levels at Kite's blended 181.58
    assert upstream.level_entries == []
    open_leg = tracker.positions(ist("14:17:08"))["items"][0]
    assert open_leg["levels"]["status"] == "UNAVAILABLE" and open_leg["levels"]["reasons"][0].startswith(
        "waiting for this leg's own fills")
    assert "STOP_HIT" not in event_types(tracker, ist("14:17:08"))   # the old code: STOP_HIT at once (79.5 < 149.80)

    # 14:18 - the fill arrives: leg 4 is anchored on its own 79.20 and its levels are asked for at that price
    upstream.fills = EARLIER_LEGS + [LEG4_ENTRY]
    sync(tracker, upstream, ist("14:18:00"))
    assert upstream.level_entries == [79.2]
    leg4 = tracker.positions(ist("14:18:00"))["items"][0]
    assert leg4["leg_no"] == 4 and leg4["anchor_entry"] == 79.2
    assert leg4["levels"]["stop"] == 65.34 and leg4["levels"]["stop"] < 79.2
    assert not {"STOP_HIT", "TRAILING_STOP_HIT"} & set(event_types(tracker, ist("14:18:00")))

    # 14:29:47 - leg 4 closes at 79.75: its review uses its own stop, no exit "past the stop"
    upstream.fills = EARLIER_LEGS + [LEG4_ENTRY, LEG4_EXIT]
    upstream.row = upstream.kite_row(0, 79.75)
    sync(tracker, upstream, ist("14:30:00"))
    legs = legs_of(tracker, ist("14:30:00"))
    assert [(p["leg_no"], p["anchor_entry"]) for p in legs] == [(1, 286.0), (2, 146.75), (3, 165.0), (4, 79.2)]
    leg4 = legs[3]
    assert leg4["status"] == "CLOSED" and leg4["exit_price"] == 79.75
    stop_check = next(c for c in leg4["review"]["checks"] if c["id"] == "stop")
    exit_check = next(c for c in leg4["review"]["checks"] if c["id"] == "exitStop")
    assert stop_check["status"] == "KEPT" and "65.34" in stop_check["detail"]
    assert exit_check["status"] == "KEPT" and leg4["review"]["verdict"] != "RULES_BROKEN"


def test_a_stop_above_a_long_entry_is_never_stored_or_alerted(setup):
    tracker, upstream = setup
    upstream.fills = EARLIER_LEGS + [LEG4_ENTRY]
    upstream.row = upstream.kite_row(65, 79.5)
    upstream.stop_above_entry = True   # a levels answer with the stop above the buy price
    sync(tracker, upstream, ist("14:18:00"))
    leg4 = tracker.positions(ist("14:18:00"))["items"][0]
    assert upstream.level_entries == [79.2]
    assert leg4["levels"]["status"] == "UNAVAILABLE" and leg4["levels"]["stop"] is None
    assert leg4["levels"]["current_stop"] is None
    assert leg4["levels"]["reasons"] == ["the MIA rule stop 87.12 is at or above the entry 79.2 of this long leg "
                                         "(a stop must be below the entry): no stop shown"]
    assert "STOP_HIT" not in event_types(tracker, ist("14:18:00"))


def test_a_stored_leg_anchored_on_kites_blend_is_corrected_and_asks_again():
    """A leg row written before this fix (anchor 181.58125, levels from it) gets its own anchor from its fills; the
    wrong levels are kept for audit and cleared so the open leg asks for its own."""
    from trade_tracker.personal_rules import ANCHOR_FILLS, ANCHOR_WAIT_REASON, set_leg_anchor
    pos = {"side": "BUY", "anchor_entry": KITE_BLENDED_AVG, "levels": {"status": "AVAILABLE", "stop": 149.8},
           "levels_at_entry": {"stop": 149.8, "entry_price": KITE_BLENDED_AVG},
           "levels_requested_at": "2026-10-26T08:47:07+00:00", "current_stop": 149.8, "events_seen": ["STOP_HIT"]}
    leg = {"leg_no": 4, "first_entry_price": 79.2}
    assert set_leg_anchor(pos, leg, now=ist("14:18:00")) is True
    assert pos["anchor_entry"] == 79.2 and pos["anchor_basis"] == ANCHOR_FILLS
    assert pos["levels"] is None and pos["levels_requested_at"] is None and pos["current_stop"] is None
    assert pos["events_seen"] == [] and pos["levels_wrong_anchor"]["stop"] == 149.8
    # once anchored on fills it stays (adds never move it); a first leg's Kite average is its own average
    assert set_leg_anchor(pos, {"leg_no": 4, "first_entry_price": 80.0}) is False and pos["anchor_entry"] == 79.2
    first = {"side": "BUY", "anchor_entry": 51.0}
    assert set_leg_anchor(first, {"leg_no": 1, "first_entry_price": 50.0}) is False and first["anchor_entry"] == 51.0
    # no fills leg: Kite's average only while the contract had no exit today
    assert set_leg_anchor(blank := {"side": "BUY", "avg_price": 51.0}, None, exits_today=0) is False
    assert blank["anchor_entry"] == 51.0
    set_leg_anchor(waiting := {"side": "BUY", "avg_price": KITE_BLENDED_AVG}, None, exits_today=455)
    assert waiting["anchor_entry"] is None and waiting["anchor_reason"] == ANCHOR_WAIT_REASON


def test_the_stored_live_leg_4_review_shows_no_wrong_stop():
    """The row stored live on 26 Oct (stop 149.80 recorded for a 79.20 buy): the review never judges the trader against
    it; no slip of 70.05 pts, no RULES_BROKEN from the system's own wrong stop."""
    pos = {"id": "9e42ce6872792c96", "side": "BUY", "product": "NRML", "leg_no": 4, "entry_price": 79.2,
           "avg_price": 79.2, "anchor_entry": KITE_BLENDED_AVG, "exit_price": 79.75, "current_stop": 149.8,
           "opened_at": "2026-10-26T08:47:06+00:00", "opened_at_basis": "FIRST_FILL",
           "closed_at": "2026-10-26T08:59:47+00:00", "levels_at_entry": {"stop": 149.8},
           "levels_requested_at": "2026-10-26T08:47:07+00:00"}
    slip = exit_slip(pos, ["STOP_HIT"], 65, None)
    assert slip is None   # was: "Exit 79.75 was 70.05 beyond the stop 149.8: Rs 4,553 slip"
    review = closed_rule_review(pos, event_types=["STOP_HIT"], idea_linked=False, slip=slip,
                                limits={"last_entry": "15:15", "plan_exit": "15:15"})
    stop_check = next(c for c in review["checks"] if c["id"] == "stop")
    assert stop_check["status"] == "UNAVAILABLE" and "149.8 is at or above the entry 79.2" in stop_check["detail"]
    assert review["verdict"] != "RULES_BROKEN" and "exitStop" not in review["broken"]
