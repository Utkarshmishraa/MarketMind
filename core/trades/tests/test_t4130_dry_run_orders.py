"""T-4130 (owner 19 Nov 2026 night): the dry-run order path. Every approved idea the paper ledger entered or exited gets
the exact Kite Connect order request a live system would send, a SIMULATED Kite-shaped response from the stored data,
and a row in the append-only Tracker book, mode DRY_RUN. Nothing is ever sent.

Old code: no dry-run module, no migration 19, no /api/trades/dry-run routes: every test here fails on it."""
from __future__ import annotations

import ast
import json
import socket
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from trades import dry_run_book as book
from trades import dry_run_orders as dro
from trades import risk_engine
from trades.storage import TradeRepository

IST = timezone(timedelta(hours=5, minutes=30))
CORE = Path(__file__).resolve().parents[2]
CFG = {"enabled": True, "dry_run_only": True, "min_seconds_between_orders": 1, "max_pacing_seconds": 60,
       "max_entry_orders_per_day": 20, "max_entry_value_rupees_per_day": 500000, "lots_per_order": 1,
       "limit_buffer_pct": 0.5, "tick": 0.05, "poll_seconds": 300}
# Kite Connect v3 "Orders" request parameters (config/kite_api_catalogue.yaml order_place, retrieved 2026-11-12) that a
# regular order uses; the request carries exactly these
DOCS_FIELDS = {"variety", "exchange", "tradingsymbol", "transaction_type", "quantity", "product", "order_type", "price",
               "trigger_price", "validity", "disclosed_quantity", "tag"}


# stage 0 of D-015: every order also passes the pre-trade checks and the risk engine (trades/tests/test_t4130_stage0_controls.py
# tests them); here the limits are wide and the freeze limit known, so these tests keep judging the order path itself
LIMITS = risk_engine.build_limits(
    {"scenarios_rupees": [1000000], "default_rupees": 1000000, "risk_per_trade_pct": 1.0, "heat_cap_pct": 50,
     "daily_loss_limit_pct": 50},
    {"kill_switch": False, "drawdown_halt_pct": 50, "max_open_lots": 10, "own_orders_per_minute": 30,
     "own_orders_per_day": 100, "max_modifications_per_order": 3})
FREEZE = {"NIFTY": 3510}


def run_session(repo, session, rows, c, slippage):
    return book.run_session(repo, session, rows, c, slippage, limits=LIMITS, freeze=FREEZE)


def cfg(**over) -> dict:
    return dro.validate_config({**CFG, **over})


def row(**over) -> dict:
    base = {"idea_id": "I1", "session": "2026-11-18", "provenance": "LIVE", "kind": "OPTION", "side": "BUY",
            "symbol": "NIFTY", "tradingsymbol": "NIFTY25N2526000CE", "horizon": "INTRADAY", "lot_size": 65,
            "entry_at": "2026-11-18T10:15:00+05:30", "card_entry": 120.0, "stop": 100.0, "target_1": 150.0,
            "targets": [150.0, 170.0], "entry_fill": 120.4, "entry_fill_basis": "TAPE",
            "entry_quote_at": "2026-11-18T10:15:02+05:30", "status": "CLOSED", "exit_type": "TARGET_1_HIT",
            "exit_at": "2026-11-18T11:00:00+05:30", "exit_fill": 150.2, "exit_fill_basis": "TAPE_BID_TOUCH",
            "price_band": {"lower": 0.05, "upper": 500.0, "as_of": "2026-11-18", "source": "TEST: a quote's circuit limits"}}
    return {**base, **over}


def no_slip(price, intent, at):
    return {"per_unit": 0.5, "basis": "TEST: 0.5 a unit"}


@pytest.fixture
def repo(tmp_path):
    r = TradeRepository(tmp_path / "tracker.sqlite3")
    r.initialize()
    return r


def base_of(r: dict, c: dict | None = None) -> dict:
    b, why = dro._base(r, c or cfg())
    assert b is not None, why
    return b


# -- 1. the payload: the docs' field list, quantity, exchange, product, tag -------------------------------------------
def test_the_entry_request_is_exactly_the_kite_docs_fields():
    req = dro.entry_intent(base_of(row()), cfg())["request"]
    assert set(req) == DOCS_FIELDS and tuple(req) == dro.REQUEST_FIELDS
    assert req == {"variety": "regular", "exchange": "NFO", "tradingsymbol": "NIFTY25N2526000CE",
                   "transaction_type": "BUY", "quantity": 65, "product": "MIS", "order_type": "LIMIT", "price": 120.6,
                   "trigger_price": 0, "validity": "DAY", "disclosed_quantity": 0, "tag": req["tag"]}
    assert req["tag"].isalnum() and len(req["tag"]) <= 20 and req["tag"] != dro.order_tag("I1", dro.EXIT)
    assert dro.KITE_ORDERS_DOC["url"] == "https://kite.trade/docs/connect/v3/orders/"
    assert dro.KITE_ORDERS_DOC["retrieved"] == "2026-11-12"


def test_quantity_is_lots_times_the_lot_size_of_that_date_and_the_venue_follows_the_contract():
    b = base_of(row(lot_size=75, tradingsymbol="SENSEX25N2081000PE", horizon="SWING"), cfg(lots_per_order=2))
    req = dro.entry_intent(b, cfg(lots_per_order=2))["request"]
    assert req["quantity"] == 150 and req["exchange"] == "BFO" and req["product"] == "NRML"
    assert dro._base(row(lot_size=None), cfg())[0] is None                  # no lot size: no order, never a default
    assert dro._base(row(lot_size=37.5), cfg())[0] is None
    stock, why = dro._base(row(kind="EQUITY", tradingsymbol=None, symbol="RELIANCE"), cfg())
    assert stock is None and "share count" in why                          # never an invented quantity


def test_a_held_position_is_protected_by_a_gtt_and_an_intraday_one_by_a_stop_loss_order():
    at = datetime(2026, 11, 18, 10, 15, 2, tzinfo=IST)
    sl = dro.stop_intent(base_of(row()), cfg(), at, 120.4)
    assert sl["form"] == "ORDER" and sl["request"]["order_type"] == "SL" and set(sl["request"]) == DOCS_FIELDS
    assert sl["request"]["transaction_type"] == "SELL" and sl["request"]["trigger_price"] == 100.0
    assert sl["request"]["price"] == 99.5                                   # 0.5 % past the trigger, on the tick
    gtt = dro.stop_intent(base_of(row(horizon="SWING")), cfg(), at, 120.4)
    assert gtt["form"] == "GTT" and gtt["request"]["type"] == "two-leg"
    assert gtt["request"]["condition"]["trigger_values"] == [100.0, 150.0]
    assert all(o["transaction_type"] == "SELL" and o["quantity"] == 65 for o in gtt["request"]["orders"])


# -- 2. tick rounding ---------------------------------------------------------------------------------------------------
def test_prices_round_to_the_tick_toward_a_fill_and_stops_toward_the_position():
    c = cfg()
    assert dro.marketable_limit(123.33, "BUY", c) == 123.95                 # 123.946 up
    assert dro.marketable_limit(123.33, "SELL", c) == 122.70                # 122.7165 down
    assert dro.stop_trigger(100.03, "SELL", 0.05) == 100.05                 # a long's stop never lower than planned
    assert dro.stop_trigger(100.03, "BUY", 0.05) == 100.0                   # a short's never higher
    assert dro.marketable_limit(0.04, "SELL", c) == 0.05                    # never below one tick
    for price in (dro.marketable_limit(87.12, "BUY", c), dro.marketable_limit(87.12, "SELL", c)):
        assert abs(price / 0.05 - round(price / 0.05)) < 1e-9


# -- 3. the simulated fill from stored data ------------------------------------------------------------------------------
def test_the_simulated_fill_is_the_next_recorded_quote_and_is_labelled():
    intent = {**dro.entry_intent(base_of(row()), cfg())}
    seen = dro.recorded_price(row(), dro.ENTRY)
    assert seen["quoted"] and seen["price"] == 120.4 and seen["at"] == datetime(2026, 11, 18, 10, 15, 2, tzinfo=IST)
    fill = dro.fill_of(intent, seen, no_slip, 0.05)
    assert fill["status"] == dro.COMPLETE and fill["average_price"] == 120.4   # a quote pays no extra model slippage
    response = dro.simulated_response(intent, fill)
    assert response["label"] == "SIMULATED" and response["simulated"] is True and response["mode"] == "DRY_RUN"
    assert response["data"]["order_id"].startswith("SIM") and not response["data"]["order_id"].isdigit()
    assert response["order"]["status"] == "COMPLETE" and response["order"]["filled_quantity"] == 65
    assert dro.slippage_points(intent, 120.4) == 0.4


def test_a_bar_price_pays_the_slippage_model_and_a_price_past_the_limit_stays_unfilled():
    intent = dro.entry_intent(base_of(row(entry_fill=120.0, entry_fill_basis="CARD")), cfg())
    seen = dro.recorded_price(row(entry_fill=120.0, entry_fill_basis="CARD"), dro.ENTRY)
    assert not seen["quoted"]
    fill = dro.fill_of(intent, seen, no_slip, 0.05)
    assert fill["average_price"] == 120.5 and fill["slippage_basis"] == "TEST: 0.5 a unit"
    gapped = dro.fill_of(intent, {**seen, "price": 125.0, "quoted": True}, no_slip, 0.05)
    assert gapped["status"] == dro.OPEN_STATUS and gapped["average_price"] == 0
    unknown = dro.fill_of(intent, seen, lambda *a: None, 0.05)              # the model has no figure: no fill claimed
    assert unknown["status"] == dro.OPEN_STATUS and "UNAVAILABLE" in unknown["fill_basis"]


def test_the_real_slippage_model_prices_an_unquoted_option_side():
    from option_charges import load_costs
    slip = book.model_slippage(load_costs())
    got = slip(120.0, {"tradingsymbol": "NIFTY25N2526000CE", "kind": "OPTION"},
               datetime(2026, 11, 18, 10, 15, tzinfo=IST))
    assert got is not None and got["per_unit"] >= 0.05                      # at least one tick, from the friction table


# -- 4. a whole session through the book -----------------------------------------------------------------------------------
def test_a_session_builds_entry_stop_and_exit_and_the_summary_reads_like_the_paper_log(repo):
    result = run_session(repo, "2026-11-18", [row()], cfg(), no_slip)
    assert [(i["leg"], i.get("status")) for i in result["items"]] == [
        ("ENTRY", "COMPLETE"), ("STOP", "TRIGGER PENDING"), ("EXIT", "COMPLETE")]
    view = book.day_view(repo, "2026-11-18")
    assert view["label"] == "SIMULATED" and view["orders_sent"] == 0 and view["count"] == 3
    assert {r["mode"] for r in view["items"]} == {"DRY_RUN"}
    entry = view["items"][0]
    assert entry["request"]["tradingsymbol"] == "NIFTY25N2526000CE" and entry["response"]["simulated"] is True
    s = book.summary(repo, "2026-11-18")
    assert s["simulated_fills"] == 2 and s["resting_stops"] == 1 and s["orders_refused"] == 0
    assert s["gross_pnl_rupees"] == round((150.2 - 120.4) * 65, 2) and s["closed_ideas"] == 1
    assert s["slippage_points_mean"] == pytest.approx((0.4 - 0.2) / 2)


def test_an_open_paper_row_gets_its_exit_on_a_later_pass(repo):
    run_session(repo, "2026-11-18", [row(status="OPEN", exit_type=None, exit_at=None, exit_fill=None)],
                     cfg(), no_slip)
    assert [r["leg"] for r in book.day_view(repo, "2026-11-18")["items"]] == ["ENTRY", "STOP"]
    run_session(repo, "2026-11-18", [row()], cfg(), no_slip)
    assert [r["leg"] for r in book.day_view(repo, "2026-11-18")["items"]] == ["ENTRY", "STOP", "EXIT"]


# -- 5. the kill switch ---------------------------------------------------------------------------------------------------
def test_the_kill_switch_is_on_by_default_and_no_live_mode_exists(repo):
    loaded = dro.load_config()
    assert loaded is not None and loaded["dry_run_only"] is True and loaded["min_seconds_between_orders"] >= 1
    assert dro.MODES == ("DRY_RUN",)
    result = run_session(repo, "2026-11-18", [row()], cfg(dry_run_only=False), no_slip)
    assert result["refused_all"] == dro.KILLED
    rows = book.day_view(repo, "2026-11-18")["items"]
    assert [(r["outcome"], r["reason"]) for r in rows] == [("REFUSED", dro.KILLED)] and rows[0]["request"] == {}
    assert dro.refusal_of_mode(None) == dro.BAD_CONFIG and dro.refusal_of_mode(cfg(enabled=False)) == dro.DISABLED
    assert dro.validate_config({**CFG, "dry_run_only": "no"}) is None


# -- 6. the order-rate limit -----------------------------------------------------------------------------------------------
def test_orders_are_spaced_at_least_one_second_and_a_faster_limit_is_refused():
    at = datetime(2026, 11, 18, 10, 15, tzinfo=IST)
    pacer = dro.Pacer(1, 60)
    assert [pacer.admit(at) for _ in range(3)] == [at, at + timedelta(seconds=1), at + timedelta(seconds=2)]
    assert dro.Pacer(1, 1.5, [at, at + timedelta(seconds=1)]).admit(at) is None   # 2 s late > 1.5 s: refused
    assert dro.Pacer(1, 0, [at]).admit(at, bounded=False) == at + timedelta(seconds=1)   # an exit is only spaced
    with pytest.raises(ValueError):
        dro.Pacer(0.1, 60)                                                  # 10 a second: not allowed here
    assert dro.validate_config({**CFG, "min_seconds_between_orders": 0.5}) is None


def test_two_ideas_at_the_same_moment_are_sent_one_second_apart(repo):
    run_session(repo, "2026-11-18", [row(), row(idea_id="I2", tradingsymbol="NIFTY25N2526100CE")], cfg(), no_slip)
    entries = [r for r in book.day_view(repo, "2026-11-18")["items"] if r["leg"] == "ENTRY"]
    sent = sorted(datetime.fromisoformat(r["send_at"]) for r in entries)
    assert len(sent) == 2 and sent[1] - sent[0] >= timedelta(seconds=1)
    every = sorted(datetime.fromisoformat(r["send_at"]) for r in book.day_view(repo, "2026-11-18")["items"])
    assert all(b - a >= timedelta(seconds=1) for a, b in zip(every, every[1:]))


# -- 7. the day caps (owner preferences) --------------------------------------------------------------------------------------
def test_the_day_entry_caps_refuse_entries_but_never_an_exit(repo):
    two = [row(), row(idea_id="I2", tradingsymbol="NIFTY25N2526100CE", entry_at="2026-11-18T10:30:00+05:30")]
    result = run_session(repo, "2026-11-18", two, cfg(max_entry_orders_per_day=1), no_slip)
    assert {(i["idea_id"], i["leg"]): i.get("refused") for i in result["items"]}[("I2", "ENTRY")] == dro.COUNT_CAP
    assert ("I1", "EXIT") in {(i["idea_id"], i["leg"]) for i in result["items"] if not i.get("refused")}
    guard = dro.Guard(cfg(max_entry_value_rupees_per_day=1000), set(), 0, 0, [])
    entry = dro.entry_intent(base_of(row()), cfg())
    assert guard.check(entry)[0] == dro.VALUE_CAP                            # 120.6 x 65 = 7,839 > 1,000
    full = dro.Guard(cfg(max_entry_orders_per_day=0, max_entry_value_rupees_per_day=0), set(), 5, 1e9, [])
    exit_ = dro.exit_intent(base_of(row()), cfg())
    assert full.check(exit_)[0] is None                                      # risk-reducing: never capped


# -- 8. the duplicate guard and the append-only book -------------------------------------------------------------------------
def test_a_second_pass_adds_nothing_and_the_store_refuses_a_duplicate_order(repo):
    run_session(repo, "2026-11-18", [row()], cfg(), no_slip)
    again = run_session(repo, "2026-11-18", [row()], cfg(), no_slip)
    assert again["items"] == [] and book.day_view(repo, "2026-11-18")["count"] == 3
    guard = dro.Guard(cfg(), {dro.intent_key("I1", dro.ENTRY)}, 1, 0, [])
    assert guard.check(dro.entry_intent(base_of(row()), cfg()))[0] == dro.DUPLICATE
    with sqlite3.connect(repo.database_path) as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO dry_run_orders (session, idea_id, leg, intent_key, outcome, request_json, "
                         "recorded_at) VALUES ('2026-11-18','I1','ENTRY','I1|ENTRY','SIMULATED','{}','x')")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO dry_run_orders (mode, session, idea_id, leg, intent_key, outcome, request_json, "
                         "recorded_at) VALUES ('LIVE','2026-11-18','I9','ENTRY','I9|ENTRY','SIMULATED','{}','x')")
        for sql in ("UPDATE dry_run_orders SET status='X'", "DELETE FROM dry_run_orders"):
            with pytest.raises(sqlite3.DatabaseError, match="append-only"):
                conn.execute(sql)


# -- 9. no code path transmits --------------------------------------------------------------------------------------------------
TRANSPORTS = {"httpx", "requests", "urllib", "urllib3", "aiohttp", "http", "socket", "websocket", "websockets",
              "kiteconnect", "ssl", "asyncio"}


@pytest.mark.parametrize("name", ["dry_run_orders.py", "dry_run_book.py"])
def test_the_intent_and_book_modules_hold_no_transport_and_call_no_kite_method(name):
    source = (CORE / "trades" / name).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert not imported & TRANSPORTS, imported & TRANSPORTS
    calls = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not {c for c in calls if c in {"post", "put", "patch", "delete", "send", "request", "connect_ex"}
                or c.endswith(("_order", "_gtt", "Order"))}, calls
    import sys
    sys.path.insert(0, str(CORE.parent / "tests" / "ops"))
    from test_t2498_no_order_path import KITE_WRITE, MUTATION_NAMES
    assert not MUTATION_NAMES.search(source) and not KITE_WRITE.search(source)


def test_a_session_runs_with_the_network_cut(repo, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the dry run tried to open a connection")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    result = run_session(repo, "2026-11-18", [row()], cfg(), no_slip)
    assert result["built"] == 3


def test_only_the_one_module_builds_an_order_request():
    """One owner of order intents: no other core source builds the request (``kite_order_request``) or names its field list."""
    offenders = []
    for path in CORE.rglob("*.py"):
        if "tests" in path.parts or path.name == "dry_run_orders.py" or "node_modules" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if "kite_order_request(" in text or "REQUEST_FIELDS" in text:
            offenders.append(str(path.relative_to(CORE)))
    assert not offenders, offenders


# -- 10. the read API ---------------------------------------------------------------------------------------------------------
def test_the_read_api_lists_the_day_and_its_summary(repo, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from trades import dry_run_router as rt

    async def rows(client, session):
        return [row()]
    monkeypatch.setattr(rt, "ledger_rows", rows)
    feed = rt.DryRunFeed(repo, config_loader=lambda: cfg(), costs_loader=lambda: {}, limits_loader=lambda: LIMITS,
                         freeze_loader=lambda: FREEZE)
    app = FastAPI()
    app.include_router(rt.dry_run_router(feed))
    client = TestClient(app)
    ran = client.post("/api/trades/dry-run/run", params={"session": "2026-11-18"}).json()
    assert ran["status"] == "OK" and ran["mode"] == "DRY_RUN"
    day = client.get("/api/trades/dry-run/orders", params={"session": "2026-11-18"}).json()
    assert day["count"] == 3 and day["orders_sent"] == 0 and day["label"] == "SIMULATED"
    summary = client.get("/api/trades/dry-run/summary", params={"session": "2026-11-18"}).json()
    assert summary["simulated_fills"] == 2 and "gross_pnl_rupees" in summary
    assert client.get("/api/trades/dry-run/orders", params={"session": "18-11-2026"}).status_code == 422
