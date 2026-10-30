"""T-2218 outside benchmark: a pasted third-party option call is parsed strictly, saved append-only after the owner
confirms it, followed on paper with the paper ledger's fill and cost rules, and compared with MarketMind's own paper
rows without ever being mixed into them.

Live case (owner 29 Oct 2026 10:40): a channel's "NIFTY 3 NOV 22750 CE above 219, T 250/270/300, SL 180, lot 65"
could not be recorded or measured at all; MIA's own 22800 CE idea of 10:27 was held by the backtest gate, so "who was
right" had no answer. Before T-2218 orchestrator.outside_calls did not exist, so every test here failed.
SIMULATED fixtures with a fixed clock; no Kite, no network, no orders."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import clock as clk
from orchestrator import outside_calls as oc
from orchestrator import paper_ledger as pl
from orchestrator import paper_scores
from orchestrator.tests.test_t1343_alert_review import ledger_row
from replay_lab.outcomes import load_costs

IST = clk.IST
COSTS = load_costs()
CALL_DAY = date(2026, 10, 29)
NOW = datetime(2026, 10, 29, 16, 30, tzinfo=IST)
TEXT = "NIFTY 3 NOV 22750 CE above 219, T 250/270/300, SL 180, lot 65"
CONTRACT = {"tradingsymbol": "NIFTY26N0322750CE", "instrument_token": 12345, "expiry": "2026-11-03",
            "exchange": "NFO", "lot_size": 65, "lot_basis": "KITE_INSTRUMENT_LIST"}


def at(hhmm: str, day: date = CALL_DAY) -> datetime:
    return datetime.combine(day, datetime.strptime(hhmm, "%H:%M").time(), IST)


def bar(hhmm, o, h, low, c, day=CALL_DAY):
    return {"at": at(hhmm, day), "open": o, "high": h, "low": low, "close": c}


def call_row(text=TEXT, called="10:40", source="Channel A", call_id="oc-1"):
    parsed = oc.parse(text, CALL_DAY)
    assert parsed["ok"], parsed
    return {"call_id": call_id, "session": CALL_DAY.isoformat(), "source": source,
            "called_at": at(called).isoformat(), "call": parsed["call"]}


# -- parser -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, contract, entry, targets, stop, lot", [
    (TEXT, "NIFTY 3 Nov 2026 22750 CE", ("ABOVE", 219), [250, 270, 300], 180, 65),
    ("🔥 NIFTY 3 NOV 22750 CE 🔥\nBuy above 219\nTarget 250/270/300\nSL 180\nLot size 65",
     "NIFTY 3 Nov 2026 22750 CE", ("ABOVE", 219), [250, 270, 300], 180, 65),
    ("BUY BANKNIFTY 25TH NOV 51000 PE ABOVE 320 T1 350 T2 380 SL 290", "BANKNIFTY 25 Nov 2026 51000 PE",
     ("ABOVE", 320), [350, 380], 290, None),
    ("Bank Nifty 25th Nov 51000 PE above 320 tgt 350/380 sl 300", "BANKNIFTY 25 Nov 2026 51000 PE",
     ("ABOVE", 320), [350, 380], 300, None),
    ("PERSISTENT NOV 5900 CE buy between 180-185 TGT 200-220 STOP LOSS 165", "PERSISTENT Nov 2026 (monthly) 5900 CE",
     ("RANGE", 185), [200, 220], 165, None),
    ("NIFTY NOV 4 22800 CE below 150 targets 170, 190 sl 130", "NIFTY 4 Nov 2026 22800 CE", ("BELOW", 150),
     [170, 190], 130, None),
    ("NIFTY 3 NOV 22750 CALL above 219 T 250 SL 180", "NIFTY 3 Nov 2026 22750 CE", ("ABOVE", 219), [250], 180, None),
])
def test_valid_calls_parse_to_the_same_fields(text, contract, entry, targets, stop, lot):
    out = oc.parse(text, CALL_DAY)
    assert out["ok"], out
    call = out["call"]
    assert call["contract"] == contract
    assert (call["entry"]["kind"], call["entry"]["level"]) == entry
    assert call["targets"] == targets and call["stop"] == stop and call["lot_size"] == lot
    assert call["side"] == "BUY" and contract in out["summary"]


def test_every_documented_format_parses():
    for text in oc.FORMATS:
        assert oc.parse(text, CALL_DAY)["ok"], text


def test_a_year_left_out_is_the_next_such_date_on_or_after_the_call_day():
    out = oc.parse("NIFTY 2 JAN 24000 CE above 100 T 120 SL 80", date(2026, 12, 30))
    assert out["call"]["expiry"] == "2027-01-02"
    passed = oc.parse("NIFTY 2 OCT 2026 24000 CE above 100 T 120 SL 80", CALL_DAY)
    assert not passed["ok"] and "before the call day" in passed["reasons"][0]


@pytest.mark.parametrize("text, reason", [
    ("NIFTY 3 NOV 22750 CE buy @219 T 250 SL 180", "no direction"),                    # ambiguous entry
    ("NIFTY 3 NOV 22750 CE around 219 T 250 SL 180", "no direction"),
    ("NIFTY 3 NOV 22750 CE above 219 below 210 T 250 SL 180", "ambiguous"),
    ("NIFTY 3 NOV 22750 CE above 219 T 250 SL 180 SL 170", "two different stop losses"),
    ("NIFTY 3 NOV 22750 CE above 219 T1 250 T1 260 SL 180", "two different prices"),
    ("NIFTY 3 NOV 22750 CE and NIFTY 3 NOV 22800 CE above 219 T 250 SL 180", "more than one contract"),
])
def test_ambiguous_calls_are_rejected_with_the_reason(text, reason):
    out = oc.parse(text, CALL_DAY)
    assert not out["ok"] and any(reason in r for r in out["reasons"]), out


@pytest.mark.parametrize("text, reason", [
    ("", "nothing was pasted"),
    ("NIFTY 22750 CE above 219 T 250 SL 180", "expiry is missing"),
    ("PERSISTENT 5900 CE watchlist", "expiry is missing"),
    ("NIFTY 3 NOV 22750 CE above 219 T 250", "no stop loss"),
    ("NIFTY 3 NOV 22750 CE above 219 SL 180", "no target"),
    ("NIFTY 3 NOV 22750 CE T 250 SL 180", "no entry price"),
    ("SELL NIFTY 3 NOV 22750 CE above 219 T 250 SL 180", "only option BUY"),
    ("NIFTY 3 NOV 22750 CE above 219 T 250 SL 230", "not below the entry"),
    ("NIFTY 3 NOV 22750 CE above 219 T 210 SL 180", "not above the entry"),
    ("NIFTY 3 NOV 22750 CE above 219 T 270/250 SL 180", "rising order"),
    ("NIFTY 31 NOV 22750 CE above 219 T 250 SL 180", "not a real date"),
    ("good morning traders", "no option contract"),
])
def test_invalid_calls_are_rejected_with_the_reason(text, reason):
    out = oc.parse(text, CALL_DAY)
    assert not out["ok"] and any(reason in r for r in out["reasons"]), out


# -- tracking ---------------------------------------------------------------------------------------------------------
def test_entry_not_triggered_before_expiry_is_not_entered():
    bars = [bar("10:41", 200, 210, 195, 205), bar("15:29", 190, 200, 185, 188, date(2026, 11, 3))]
    row = oc.track(call_row(), CONTRACT, bars, None, expired=True, costs_cfg=COSTS)
    assert (row["outcome"], row["status"], row["entry_fill"]) == ("NOT_ENTERED", "CLOSED", None)
    still = oc.track(call_row(), CONTRACT, bars[:1], None, expired=False, costs_cfg=COSTS)
    assert (still["outcome"], still["status"]) == ("OPEN", "OPEN")


def test_t1_first_exits_one_lot_at_t1_after_costs_and_reports_later_targets():
    bars = [bar("10:39", 260, 300, 150, 260),          # before the call: never used
            bar("10:41", 210, 221, 208, 220),           # entry above 219
            bar("10:42", 222, 251, 215, 250),           # T1 250 first
            bar("10:50", 255, 272, 240, 270),           # T2 reached after the exit: reported only
            bar("11:00", 200, 200, 170, 175)]
    row = oc.track(call_row(), CONTRACT, bars, None, expired=False, costs_cfg=COSTS)
    assert (row["outcome"], row["status"], row["exit_type"]) == ("T1_BEFORE_STOP", "CLOSED", "TARGET")
    assert row["entry_at"] == at("10:41").isoformat() and row["entry_fill"] == 219 and row["exit_fill"] == 250
    assert (row["entry_fill_basis"], row["exit_fill_basis"]) == ("CANDLE", "CANDLE")
    assert row["targets_reached"] == 2
    assert row["gross_rupees_1_lot"] == round((250 - 219) * 65, 2)
    assert 0 < row["costs_rupees_1_lot"] and row["net_rupees_1_lot"] == round(row["gross_rupees_1_lot"]
                                                                               - row["costs_rupees_1_lot"], 2)
    assert row["gross_r"] == round(31 / 39, 4) and row["net_r"] < row["gross_r"]
    assert row["provenance"] == "OUTSIDE_CALL" and "OUTSIDE CALL" in row["label"]


def test_stop_first_and_a_bar_touching_both_counts_as_the_stop():
    bars = [bar("10:41", 210, 225, 208, 222), bar("10:45", 220, 255, 175, 200)]
    row = oc.track(call_row(), CONTRACT, bars, None, expired=False, costs_cfg=COSTS)
    assert (row["outcome"], row["exit_type"], row["exit_fill"]) == ("STOP_FIRST", "STOP", 180)
    assert row["net_rupees_1_lot"] < row["gross_rupees_1_lot"] < 0


def test_a_gap_through_a_level_fills_at_the_open_and_the_tape_wins_when_recorded():
    bars = [bar("10:41", 230, 235, 228, 233), bar("10:42", 170, 172, 160, 165)]
    quotes = {("NIFTY26N0322750CE", at("10:41"), "BUY"): {"price": 231.5, "at": at("10:41").isoformat()}}
    row = oc.track(call_row(), CONTRACT, bars, lambda s, t, side: quotes.get((s, t, side)), expired=False,
                   costs_cfg=COSTS)
    assert (row["entry_fill"], row["entry_fill_basis"]) == (231.5, "TAPE")
    assert (row["exit_fill"], row["exit_fill_basis"]) == (170, "CANDLE")   # gapped below the stop: the open
    assert "quoted entry" in row["cost_basis"]


def test_open_at_expiry_closes_at_the_last_close():
    bars = [bar("10:41", 210, 221, 208, 220), bar("15:29", 215, 230, 200, 205, date(2026, 11, 3))]
    row = oc.track(call_row(), CONTRACT, bars, None, expired=True, costs_cfg=COSTS)
    assert (row["outcome"], row["exit_fill"], row["status"]) == ("EXPIRED", 205, "CLOSED")


def test_the_monthly_contract_is_the_last_expiry_of_the_month():
    rows = [{"name": "NIFTY", "instrument_type": "CE", "strike": "22750", "expiry": e, "tradingsymbol": s,
             "instrument_token": "1", "exchange": "NFO", "lot_size": "65"}
            for e, s in (("2026-11-03", "NIFTY26N0322750CE"), ("2026-11-24", "NIFTY26NOV22750CE"))]
    month = oc.parse("NIFTY NOV 22750 CE above 219 T 250 SL 180", CALL_DAY)["call"]
    assert oc.resolve_contract(month, rows)["tradingsymbol"] == "NIFTY26NOV22750CE"
    weekly = oc.parse(TEXT, CALL_DAY)["call"]
    assert oc.resolve_contract(weekly, rows)["tradingsymbol"] == "NIFTY26N0322750CE"
    assert oc.resolve_contract({**weekly, "strike": 22800.0}, rows) is None


# -- store, run and comparison ---------------------------------------------------------------------------------------
@pytest.fixture
def env(tmp_path):
    db = tmp_path / "orchestrator.sqlite3"
    db.touch()
    with clk.use(clk.ManualClock(NOW)):
        yield db, pl.PaperLedger(pl.ledger_path(db))


def test_save_needs_confirmation_is_append_only_and_refuses_a_duplicate(env):
    db, _ = env
    body = {"text": TEXT, "source": "Channel A", "called_at": "10:40"}
    with pytest.raises(oc.CallError) as no_confirm:
        oc.save(db, body)
    assert no_confirm.value.status == 422
    saved = oc.save(db, {**body, "confirm": True})
    assert saved["summary"].startswith("NIFTY 3 Nov 2026 22750 CE") and saved["called_at"] == at("10:40").isoformat()
    with pytest.raises(oc.CallError) as dup:
        oc.save(db, {**body, "confirm": True})
    assert dup.value.status == 409
    with pytest.raises(oc.CallError) as bad:
        oc.save(db, {**body, "text": "NIFTY 3 NOV 22750 CE T 250 SL 180", "confirm": True})
    assert bad.value.status == 422 and bad.value.problem["reasons"]
    with pytest.raises(oc.CallError):
        oc.save(db, {**body, "called_at": "17:00", "confirm": True})   # in the future
    conn = sqlite3.connect(oc.calls_path(db))
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("DELETE FROM outside_calls")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("UPDATE outside_calls SET source='x'")
    conn.close()


def test_run_follows_open_calls_keeps_closed_rows_final_and_never_touches_the_paper_ledger_scores(env):
    db, ledger = env
    oc.save(db, {"text": TEXT, "source": "Channel A", "called_at": "10:40", "confirm": True})
    oc.save(db, {"text": "NIFTY 3 NOV 22750 CE above 300 T 350 SL 250", "source": "Channel B", "called_at": "10:45",
                 "confirm": True})
    bars = [bar("10:41", 210, 221, 208, 220), bar("10:42", 222, 251, 215, 250)]
    asked = []

    def bars_of(contract, start, end):
        asked.append((contract["tradingsymbol"], start, end))
        return bars
    summary = oc.run(db, ledger, CALL_DAY, COSTS, contracts=lambda call, day: CONTRACT, bars_of=bars_of,
                     quote_near=lambda *a: None)
    assert summary == {"calls": 2, "tracked": 2, "closed": 1, "failed": 0}
    rows = oc.tracked(ledger)
    by_source = {r["source"]: r for r in rows.values()}
    assert by_source["Channel A"]["outcome"] == "T1_BEFORE_STOP" and by_source["Channel B"]["outcome"] == "OPEN"
    assert asked[0][1] == at("10:40")
    again = oc.run(db, ledger, CALL_DAY, COSTS, contracts=lambda call, day: CONTRACT, bars_of=lambda *a: [],
                   quote_near=lambda *a: None)
    assert again["tracked"] == 1                       # the CLOSED row is final
    assert oc.tracked(ledger)[by_source["Channel A"]["call_id"]]["outcome"] == "T1_BEFORE_STOP"
    assert paper_scores.scores_view(ledger)["status"] == "UNAVAILABLE" or not paper_scores.scores_view(ledger).get("cells")


def test_a_call_whose_contract_is_unknown_stays_open_until_its_expiry_has_passed(env):
    db, ledger = env
    oc.save(db, {"text": TEXT, "source": "Channel A", "called_at": "10:40", "confirm": True})
    oc.run(db, ledger, CALL_DAY, COSTS, contracts=lambda c, d: None, bars_of=lambda *a: [], quote_near=None)
    assert next(iter(oc.tracked(ledger).values()))["status"] == "OPEN"
    oc.run(db, ledger, date(2026, 11, 4), COSTS, contracts=lambda c, d: None, bars_of=lambda *a: [], quote_near=None)
    row = next(iter(oc.tracked(ledger).values()))
    assert (row["status"], row["outcome"]) == ("CLOSED", "NO_DATA") and "instrument list" in row["note"]


def test_the_comparison_numbers_per_source_and_for_marketmind(env):
    db, ledger = env
    for i, (src, t) in enumerate((("Channel A", TEXT), ("Channel A", "NIFTY 3 NOV 22750 CE above 230 T 260 SL 200"),
                                  ("Channel B", "NIFTY 3 NOV 22750 CE above 500 T 600 SL 400"))):
        oc.save(db, {"text": t, "source": src, "called_at": f"10:4{i}", "confirm": True})
    bars = [bar("10:43", 225, 232, 220, 231), bar("10:44", 231, 252, 226, 250), bar("10:50", 240, 241, 195, 196)]
    oc.run(db, ledger, CALL_DAY, COSTS, contracts=lambda c, d: CONTRACT, bars_of=lambda *a: bars,
           quote_near=lambda *a: None)
    iso = CALL_DAY.isoformat()
    mia = [ledger_row("i1", "NIFTY", CONTRACT["tradingsymbol"], "F", 200, 180, 230, f"{iso}T10:27:00+05:30",
                      outcome="T1_BEFORE_STOP", net=1500.0, session=iso),
           ledger_row("i2", "NIFTY", "NIFTY26N0322800CE", "F", 100, 90, 120, f"{iso}T11:00:00+05:30", net=-700.0,
                      session=iso)]
    pl.write_session(ledger, iso, mia, "v", "OK")
    view = oc.compare_view(db, ledger, weeks=4)
    assert view["label"].startswith("OUTSIDE CALL") and view["mixed_into_marketmind_scores"] is False
    a, b = view["sources"]
    assert (a["source"], a["calls"], a["entered"], a["t1_first"], a["stop_first"]) == ("Channel A", 2, 2, 1, 1)
    assert a["net_rupees_1_lot_total"] == round(sum(r["result"]["net_rupees_1_lot"] for r in view["calls"]
                                                    if r["source"] == "Channel A"), 2)
    assert a["score"]["status"] == paper_scores.INSUFFICIENT and a["score"]["hits"] == 1
    assert (b["source"], b["entered"], b["open"], b["net_rupees_1_lot_total"]) == ("Channel B", 0, 0, None)
    live = view["marketmind"]["live"]
    assert (live["entered"], live["t1_first"], live["stop_first"], live["net_rupees_1_lot_total"]) == (2, 1, 1, 800.0)
    first = next(c for c in view["calls"] if c["result"]["card_entry"] == 219)
    assert [m["idea_id"] for m in first["marketmind_same_contract"]] == ["i1"]
    assert paper_scores.scores_view(ledger)["live_rows"] == 2   # outside calls never enter the LIVE scores


def test_routes_parse_save_and_read(env):
    db, ledger = env
    from orchestrator.outside_calls_router import build_router
    app = FastAPI()
    app.include_router(build_router(db, ledger))
    client = TestClient(app)
    preview = client.post("/api/orchestrator/outside-calls/parse", json={"text": TEXT, "called_at": "10:40"}).json()
    assert preview["ok"] and preview["saved"] is False and not oc.calls_path(db).exists()
    rejected = client.post("/api/orchestrator/outside-calls/parse", json={"text": "NIFTY 3 NOV 22750 CE"}).json()
    assert not rejected["ok"] and rejected["reasons"]
    assert client.post("/api/orchestrator/outside-calls", json={"text": TEXT}).status_code == 422
    saved = client.post("/api/orchestrator/outside-calls", json={"text": TEXT, "confirm": True, "called_at": "10:40"})
    assert saved.status_code == 200 and saved.json()["call"]["label"] == oc.LABEL
    view = client.get("/api/orchestrator/outside-calls").json()
    assert view["status"] == "OK" and view["calls"][0]["tracked"] is False and view["calls"][0]["waiting"]


def test_the_paper_ledger_run_follows_outside_calls_and_says_so(env, monkeypatch):
    db, ledger = env
    seen = {}

    def fake(trading_db, led, session, costs_cfg, tape_roots):
        seen["args"] = (trading_db, session)
        return {"calls": 1, "tracked": 1, "closed": 0, "failed": 0}
    monkeypatch.setattr(oc, "run", fake)
    monkeypatch.setattr(pl, "_build", lambda *a, **k: ([], None, {"status": "NOT_NEEDED"}))
    from orchestrator import held_track
    monkeypatch.setattr(held_track, "run_session", lambda *a, **k: {"rows": 0})

    class Store:
        database_path = db
    out = pl.run(Store(), ledger, CALL_DAY, COSTS, refresh_open=False)
    assert seen["args"] == (db, CALL_DAY) and out[-1]["outside_calls"]["tracked"] == 1
    assert pl._outside_detail(out[-1]["outside_calls"]) == "; outside calls 1 followed (0 closed)"
    assert pl._outside_detail({"calls": 0, "tracked": 0, "closed": 0, "failed": 0}) == ""
