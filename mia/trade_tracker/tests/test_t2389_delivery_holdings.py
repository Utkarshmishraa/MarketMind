"""T-2389 (owner 30 Oct 08:20: "my equity trade from yesterday is showing as open trade"). Live 29 Oct: JPL 6 shares
held at avg 1119 were sold at 1420; Kite positions showed NSE CNC quantity -6 and the Tracker stored an OPEN SHORT
(every non-zero positions row was a trade by its sign; a CNC equity cannot be short: Kite product CNC = "Cash & Carry
for equity", https://kite.trade/docs/connect/v3/orders/, retrieved 2026-10-30).

Fixtures only (anonymised prices of the live shape), fixed clock. Old code: the sale is OPEN SELL (these fail)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from trade_tracker import delivery
from trade_tracker.holdings_sale_repair import plan_holdings_sale
from trade_tracker.personal_trades import IST, PersonalConfig, PersonalTracker
from trade_tracker.storage import TradeRepository
from trade_tracker.tests.test_personal_trades import Upstream, run, sync

D29 = datetime(2026, 10, 29, tzinfo=IST)
D30 = datetime(2026, 10, 30, tzinfo=IST)
KEY = "NSE|JPL|CNC"


def at(day, h, m):
    return day.replace(hour=h, minute=m)


def eq_row(qty, avg, ltp, product="CNC", overnight=0, close=1400.0):
    return {"tradingsymbol": "JPL", "exchange": "NSE", "instrument_token": 7, "product": product, "quantity": qty,
            "overnight_quantity": overnight, "average_price": avg, "last_price": ltp, "close_price": close,
            "kind": "EQUITY", "underlying": "JPL", "expiry": None, "strike": None, "option_type": None,
            "lot_size": 1, "lots": abs(qty) or None, "pnl": 0.0, "realised": None}


def eq_fill(side, qty, price, when, trade_id, product="CNC"):
    return {"trade_id": trade_id, "order_id": f"o{trade_id}", "symbol": "JPL", "exchange": "NSE", "product": product,
            "side": side, "quantity": qty, "price": price, "at": when.astimezone(timezone.utc).isoformat()}


class HoldingsUpstream(Upstream):
    """The server stand-in plus GET /zerodha/holdings (the server's HoldingDTO list; None = HTTP 503)."""

    def __init__(self):
        super().__init__()
        self.holdings: list[dict] | None = [{"symbol": "JPL", "exchange": "NSE", "quantity": 0.0, "soldQuantity": 6.0,
                                             "avgPrice": 1119.0, "ltp": 1407.95, "pnl": 0.0}]

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == delivery.HOLDINGS_PATH:
            self.calls.append((request.method, request.url.path, None))
            return httpx.Response(200, json=self.holdings) if self.holdings is not None else httpx.Response(503)
        return super().handler(request)


@pytest.fixture
def env(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    upstream = HoldingsUpstream()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/orchestrator/inbox/personal-events", 0
    return PersonalTracker(repo, cfg, transport=httpx.MockTransport(upstream.handler)), upstream


def read(tracker, upstream, rows, fills, now):
    upstream.positions_body = {"open": [r for r in rows if r["quantity"]], "net": rows, "day": []}
    upstream.fills = fills
    run(sync(upstream, tracker, now, price_alerts=False))


def events(tracker, position_id):
    return [e["event_type"] for e in tracker.events_for(position_id)]


def sale_29_oct(tracker, upstream):
    read(tracker, upstream, [eq_row(-6, 1420.0, 1407.95)], [eq_fill("SELL", 6, 1420.0, at(D29, 10, 15), "s1")],
         at(D29, 10, 16))


def test_cnc_sale_covered_by_holdings_is_a_closed_sale_with_realised_pnl_never_an_open_short(env):
    tracker, upstream = env
    sale_29_oct(tracker, upstream)
    assert tracker.positions(at(D29, 10, 17), "open")["items"] == []           # old: one OPEN SELL (short)
    body = tracker.positions(at(D29, 10, 17), "all")
    (item,) = body["items"]
    assert (item["status"], item["side"], item["quantity"], item["close_kind"]) == ("CLOSED", "BUY", 6,
                                                                                   delivery.SOLD_FROM_HOLDINGS)
    assert item["entry_price"] == 1119.0 and item["exit_price"] == 1420.0       # holding average -> sell average
    assert item["realised"] == 1806.0 and item["gross_since_entry"] == 1806.0   # (1420 - 1119) x 6
    assert item["carried"] is True and item["charges_today"] is not None and item["charges_today"] > 0
    assert item["holding"]["average_price"] == 1119.0 and item["holding"]["sold_quantity"] == 6.0
    assert item["review"]["verdict"] == "NOT_A_TRADE" and item["review"]["broken"] == []
    assert events(tracker, item["id"]) == []                                    # nothing opened, no made-up exit
    net = body["day"]["day_net"]
    assert net["closed_gross"] == 1806.0 and net["open_legs"] == 0 and net["value"] == round(
        1806.0 - item["charges_today"], 2)
    assert body["day"]["entries_today"] == 0                                    # a sale from holdings is no entry
    # later reads keep the one record, and the holding's average is read once (kept: it cannot change with a sale)
    read(tracker, upstream, [eq_row(-6, 1420.0, 1405.0)], [eq_fill("SELL", 6, 1420.0, at(D29, 10, 15), "s1")],
         at(D29, 10, 30))
    assert [i["id"] for i in tracker.positions(at(D29, 10, 31), "all")["items"]] == [item["id"]]
    assert upstream.count(delivery.HOLDINGS_PATH) == 1
    closed = tracker.closed_trades(D29.date(), D29.date())["items"]
    assert [(c["close_kind"], c["gross_pnl"], c["review"]["verdict"]) for c in closed] == [
        (delivery.SOLD_FROM_HOLDINGS, 1806.0, "NOT_A_TRADE")]


def test_holdings_read_failing_keeps_the_sale_closed_with_an_unknown_pnl_and_the_reason(env):
    tracker, upstream = env
    upstream.holdings = None
    sale_29_oct(tracker, upstream)
    assert tracker.positions(at(D29, 10, 17), "open")["items"] == []
    (item,) = tracker.positions(at(D29, 10, 17), "all")["items"]
    assert item["status"] == "CLOSED" and item["close_kind"] == delivery.SOLD_FROM_HOLDINGS
    assert item["realised"] is None and item["gross_since_entry"] is None       # unknown, never a guess
    assert item["holding"] is None


def test_holding_that_does_not_cover_the_sale_leaves_the_entry_unknown():
    carry = delivery.holding_carry(eq_row(-6, 1420.0, 1407.95),
                                   [{"symbol": "JPL", "exchange": "NSE", "quantity": 2.0, "avgPrice": 1119.0}])
    assert carry["quantity"] == 6 and carry["price"] is None and "does not cover" in carry["reason"]


def test_cnc_buy_still_held_next_session_moves_to_holdings_with_no_exit_event(env):
    tracker, upstream = env
    read(tracker, upstream, [eq_row(6, 1100.0, 1110.0)], [eq_fill("BUY", 6, 1100.0, at(D29, 11, 0), "b1")],
         at(D29, 11, 1))
    (opened,) = tracker.positions(at(D29, 11, 2), "open")["items"]
    assert opened["side"] == "BUY" and opened["quantity"] == 6                   # an open trade on its own day
    # 30 Oct: Kite shows the delivery in holdings, not in positions (no fills yet); two confirming reads (T-408)
    for minute in (16, 17):
        read(tracker, upstream, [], [], at(D30, 9, minute))
    body = tracker.positions(at(D30, 9, 18), "all")
    assert body["items"] == [] and body["day"]["day_net"]["legs"] == 0          # old: CLOSED at ~last price
    assert "PERSONAL_CLOSED" not in events(tracker, opened["id"])
    with tracker.repo.connect() as conn:
        status, payload = conn.execute("SELECT status, payload FROM personal_positions WHERE id=?",
                                       (opened["id"],)).fetchone()
    moved = json.loads(payload)
    assert status == delivery.MOVED_TO_HOLDINGS and moved["moved_to_holdings"]["quantity"] == 6
    # no exit: no exit price, no "closed with no fills" P&L (old: exit ~last price, UNKNOWN_NO_FILLS)
    assert moved.get("exit_price") is None and moved["pnl_basis"] != "UNKNOWN_NO_FILLS" and moved["realised"] == 0.0


def test_cnc_carried_overnight_row_is_a_holding_at_once(env):
    tracker, upstream = env
    read(tracker, upstream, [eq_row(6, 1100.0, 1110.0)], [eq_fill("BUY", 6, 1100.0, at(D29, 11, 0), "b1")],
         at(D29, 11, 1))
    (opened,) = tracker.positions(at(D29, 11, 2), "open")["items"]
    read(tracker, upstream, [eq_row(6, 1100.0, 1112.0, overnight=6)], [], at(D30, 9, 16))
    assert tracker.positions(at(D30, 9, 17), "all")["items"] == []
    assert "PERSONAL_CLOSED" not in events(tracker, opened["id"])


def test_mis_equity_short_stays_an_open_short(env):
    tracker, upstream = env
    read(tracker, upstream, [eq_row(-6, 1420.0, 1407.95, product="MIS")],
         [eq_fill("SELL", 6, 1420.0, at(D29, 10, 15), "m1", product="MIS")], at(D29, 10, 16))
    (item,) = tracker.positions(at(D29, 10, 17), "open")["items"]
    assert (item["side"], item["quantity"], item["status"], item["close_kind"]) == ("SELL", -6, "OPEN", None)
    assert item["unrealised"] == 72.3                                           # (1420 - 1407.95) x 6, a short
    assert upstream.count(delivery.HOLDINGS_PATH) == 0                          # no holdings read for MIS


def test_fo_nrml_short_stays_an_open_short():
    row = {"kind": "OPTION", "product": "NRML", "quantity": -350, "overnight_quantity": 0}
    assert delivery.trade_quantity(row) == -350 and delivery.sold_from_holdings(row) == 0
    future = {"kind": "FUTURE", "product": "NRML", "quantity": -50, "overnight_quantity": -50}
    assert delivery.trade_quantity(future) == -50 and delivery.sold_from_holdings(future) == 0


def test_a_sale_stored_as_an_open_short_before_the_fix_becomes_the_closed_sale_in_place(env, monkeypatch):
    tracker, upstream = env
    with monkeypatch.context() as old:   # the pre-T-2389 reading: every row a trade by its sign
        old.setattr(delivery, "trade_quantity", lambda r: int(r.get("quantity") or 0))
        old.setattr(delivery, "sold_from_holdings", lambda r: 0)
        sale_29_oct(tracker, upstream)
    (short,) = tracker.positions(at(D29, 10, 17), "open")["items"]
    assert short["side"] == "SELL"
    read(tracker, upstream, [eq_row(-6, 1420.0, 1405.0)], [eq_fill("SELL", 6, 1420.0, at(D29, 10, 15), "s1")],
         at(D29, 10, 30))
    body = tracker.positions(at(D29, 10, 31), "all")
    assert [(i["id"], i["status"], i["side"], i["realised"]) for i in body["items"]] == [
        (short["id"], "CLOSED", "BUY", 1806.0)]
    with tracker.repo.connect() as conn:
        payload = json.loads(conn.execute("SELECT payload FROM personal_positions WHERE id=?",
                                          (short["id"],)).fetchone()[0])
    (audit,) = payload["repair_history"]
    assert audit["type"] == "DELIVERY_SALE_FROM_HOLDINGS" and audit["previous"]["side"] == "SELL"


def test_repair_plan_turns_the_stored_jpl_row_into_the_sale_from_holdings():
    """The repair rule (plan_holdings_sale, the manual fallback): the live 30 Oct state of the row is
    CLOSED with no P&L (the 09:00 read closed the 'short' at the last price)."""
    stored = {"id": "de2f56b38fe9", "position_key": KEY, "status": "CLOSED", "kind": "EQUITY", "product": "CNC",
              "exchange": "NSE", "tradingsymbol": "JPL", "side": "SELL", "quantity": -6, "avg_price": 1420.0,
              "first_seen": at(D29, 10, 16).astimezone(timezone.utc).isoformat(), "session_date": "2026-10-29",
              "closed_at": at(D30, 9, 0).astimezone(timezone.utc).isoformat(), "realised": None,
              "pnl_basis": "UNKNOWN_NO_FILLS", "exit_price": 1407.95, "lot_size": 1}
    raw = json.dumps(stored, sort_keys=True)
    records = [{**stored, "_row_status": "CLOSED", "_raw": raw}]
    fills = [{"trade_id": "s1", "order_id": "o1", "symbol": "JPL", "exchange": "NSE", "product": "CNC", "side": "SELL",
              "quantity": 6, "price": 1420.0, "at": at(D29, 10, 15).astimezone(timezone.utc).isoformat()}]
    created = at(D30, 18, 0).astimezone(timezone.utc).isoformat()
    plan = plan_holdings_sale(records, fills, "de2f56b38fe9", 1119.0, created)
    assert plan["ok"] is True and plan["leg"]["realised"] == 1806.0 and len(plan["changes"]) == 1
    after = json.loads(plan["changes"][0]["after"])
    assert (after["status"], after["side"], after["quantity"], after["entry_price"], after["exit_price"]) == (
        "CLOSED", "BUY", 6, 1119.0, 1420.0)
    assert after["close_kind"] == delivery.SOLD_FROM_HOLDINGS and after["closed_at"] == fills[0]["at"]
    assert after["repair_history"][0]["previous"]["pnl_basis"] == "UNKNOWN_NO_FILLS"
    assert plan_holdings_sale(records, fills[:0], "de2f56b38fe9", 1119.0, created)["ok"] is False
    done = [{**json.loads(plan["changes"][0]["after"]), "_row_status": "CLOSED", "_raw": plan["changes"][0]["after"]}]
    assert plan_holdings_sale(done, fills, "de2f56b38fe9", 1119.0, created)["reason"].startswith("already")


def _stored_closed_short(tracker):
    """The live 30 Oct 16:13 state of JPL de2f56b38fe9: the pre-T-2389 'short', closed at the 30 Oct 09:00 read with no
    P&L (the in-place conversion of ``_apply`` sees OPEN records only, so the release left it as it was)."""
    stored = {"id": "de2f56b38fe9", "position_key": KEY, "source": "KITE_PERSONAL", "status": "CLOSED",
              "kind": "EQUITY", "product": "CNC", "exchange": "NSE", "tradingsymbol": "JPL", "instrument_token": 7,
              "side": "SELL", "quantity": -6, "avg_price": 1420.0, "entry_price": 1420.0, "lot_size": 1,
              "first_seen": at(D29, 10, 16).astimezone(timezone.utc).isoformat(), "session_date": "2026-10-29",
              "opened_at": at(D29, 10, 15).astimezone(timezone.utc).isoformat(),
              "closed_at": at(D30, 9, 0).astimezone(timezone.utc).isoformat(), "realised": None,
              "pnl_basis": "UNKNOWN_NO_FILLS", "exit_price": 1407.95, "events_seen": []}
    with tracker.repo.connect() as conn:
        tracker._save(conn, stored, at(D30, 9, 0))
    return stored["id"]


def _payload(tracker, position_id):
    with tracker.repo.connect() as conn:
        return json.loads(conn.execute("SELECT payload FROM personal_positions WHERE id=?",
                                       (position_id,)).fetchone()[0])


def test_a_closed_stored_short_is_converted_by_the_tracker_itself_at_the_next_read(env):
    """T-2389 follow-up (a): the Tracker converts the stored CLOSED CNC 'short' itself (no manual DB command): the
    closed sale from holdings, realised vs the holding's average, audited, idempotent. Old code: stays SELL, no P&L."""
    tracker, upstream = env
    position_id = _stored_closed_short(tracker)
    sale = [eq_fill("SELL", 6, 1420.0, at(D29, 10, 15), "s1")]
    read(tracker, upstream, [], sale, at(D30, 18, 0))                           # the first read after the release
    pos = _payload(tracker, position_id)
    assert (pos["status"], pos["side"], pos["quantity"], pos["close_kind"]) == ("CLOSED", "BUY", 6,
                                                                               delivery.SOLD_FROM_HOLDINGS)
    assert (pos["entry_price"], pos["exit_price"], pos["realised"]) == (1119.0, 1420.0, 1806.0)
    assert pos["closed_at"] == sale[0]["at"] and pos["holding"]["source"] == "SERVER_HOLDINGS_READ"
    (audit,) = pos["repair_history"]
    assert audit["type"] == "DELIVERY_SALE_FROM_HOLDINGS" and audit["previous"]["side"] == "SELL"
    assert audit["previous"]["pnl_basis"] == "UNKNOWN_NO_FILLS"
    (closed,) = tracker.closed_trades(D29.date(), D29.date())["items"]
    assert (closed["close_kind"], closed["gross_pnl"], closed["review"]["verdict"]) == (
        delivery.SOLD_FROM_HOLDINGS, 1806.0, "NOT_A_TRADE")                    # old: RULES_BROKEN, no P&L
    assert events(tracker, position_id) == []                                   # no alert: nothing traded now
    holdings_reads = upstream.count(delivery.HOLDINGS_PATH)
    read(tracker, upstream, [], sale, at(D30, 18, 30))                          # idempotent: no second change
    assert _payload(tracker, position_id)["repair_history"] == pos["repair_history"]
    assert upstream.count(delivery.HOLDINGS_PATH) == holdings_reads


def test_a_closed_stored_short_whose_holding_has_settled_is_marked_not_repairable_once(env):
    tracker, upstream = env
    position_id = _stored_closed_short(tracker)
    upstream.holdings = []                                                      # settled: Kite no longer lists JPL
    sale = [eq_fill("SELL", 6, 1420.0, at(D29, 10, 15), "s1")]
    read(tracker, upstream, [], sale, at(D30, 18, 0))
    pos = _payload(tracker, position_id)
    assert pos["side"] == "SELL" and pos.get("close_kind") is None              # nothing guessed
    assert pos["holdings_sale_repair"]["status"] == "NOT_REPAIRABLE"
    assert "no JPL holding" in pos["holdings_sale_repair"]["reason"]
    reads = upstream.count(delivery.HOLDINGS_PATH)
    read(tracker, upstream, [], sale, at(D30, 18, 30))
    assert upstream.count(delivery.HOLDINGS_PATH) == reads                      # not asked again at every read


def test_the_manual_fallback_plans_and_applies_with_a_backup_inside_the_container(tmp_path, monkeypatch, capsys):
    """T-2389 follow-up (b): the manual path runs in the trades container (TRACKER_DB_PATH = the volume, fills from the
    server's journal), never against a stale D: copy: dry run -> plan (0600) under <db folder>/repairs, then --apply
    with a backup; a second apply changes nothing."""
    from trade_tracker import holdings_sale_repair

    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    tracker = PersonalTracker(repo, PersonalConfig(), transport=httpx.MockTransport(HoldingsUpstream().handler))
    position_id = _stored_closed_short(tracker)
    sale = [eq_fill("SELL", 6, 1420.0, at(D29, 10, 15), "s1")]
    asked = []
    monkeypatch.setenv("TRACKER_DB_PATH", str(tmp_path / "tracker.sqlite3"))
    real_read = holdings_sale_repair._session_fills
    monkeypatch.setattr(holdings_sale_repair, "_session_fills", lambda base, session: asked.append(session) or sale)
    assert holdings_sale_repair.main(["--record", position_id, "--holding-average", "1119"]) == 0
    assert asked == ["2026-10-29"] and _payload(tracker, position_id)["side"] == "SELL"   # dry run: nothing changed
    (plan,) = (tmp_path / "repairs").glob("t2389-holdings-sale-plan-*.json")
    assert holdings_sale_repair.main(["--apply", "--plan", str(plan)]) == 0
    assert list((tmp_path / "repairs").glob("tracker-before-t-2389-*.sqlite3"))
    pos = _payload(tracker, position_id)
    assert (pos["side"], pos["realised"], pos["close_kind"]) == ("BUY", 1806.0, delivery.SOLD_FROM_HOLDINGS)
    assert holdings_sale_repair.main(["--apply", "--plan", str(plan)]) == 0
    assert "already applied 1" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        real_read("http://example.com", "2026-10-29")   # only the stack's own server
