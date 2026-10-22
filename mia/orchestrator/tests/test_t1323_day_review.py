"""T-1323 evening review: your trades vs MIA's paper ideas, facts only. SIMULATED rows only, fixed clock, no network.
Before T-1323 neither the module nor GET /api/orchestrator/personal/day-review existed."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import paper_ledger as pl
from orchestrator import personal_day_review as dr

DAY = "2026-10-22"
NOW = datetime(2026, 10, 22, 12, 30, tzinfo=timezone.utc)      # 18:00 IST


def leg(i, under, otype, opened, closed, net, rr=None, link=None, status="CLOSED", side="BUY"):
    """A SIMULATED Tracker positions item (status=all shape) with the P&L contract."""
    item = {"id": f"p{i}", "tradingsymbol": f"{under}26OCT{24000 + i}{otype}", "name": f"{under} {otype} SIMULATED",
            "underlying": under, "kind": "OPTION", "option_type": otype, "side": side, "status": status,
            "opened_at": f"{DAY}T{opened}:00+05:30", "closed_at": f"{DAY}T{closed}:00+05:30" if closed else None,
            "pnl_contract": True, "net_since_entry": net, "net_since_entry_reason": None if net is not None else
            "no fills", "levels": {"stop": 10.0}, "idea_link": {"idea_id": link} if link else None}
    if rr is not None:
        item["levels"]["risk"] = {"checks": [{"name": "risk_reward", "status": rr, "value": 1.2 if rr == "FAIL" else 2.0,
                                              "limit": 1.5}]}
    return item


def tracker_body():
    return {"as_of": NOW.isoformat(), "items": [
        leg(1, "NIFTY", "CE", "09:20", "09:40", -1500.0, rr="FAIL"),
        leg(2, "NIFTY", "PE", "09:50", "10:10", -2000.0, rr="FAIL"),     # flip: 10 min after the losing CE close
        leg(3, "NIFTY", "CE", "11:00", "11:20", 800.0, rr="PASS"),       # 50 min after the PE loss: not a flip
        leg(4, "BANKNIFTY", "PE", "12:00", "12:30", -700.0, link="idea-9"),
        leg(5, "NIFTY", "CE", "13:00", None, None, status="OPEN"),
        {**leg(6, "NIFTY", "PE", "10:00", "10:05", -50.0), "closed_at": "2026-10-21T10:05:00+05:30"},   # other day
    ]}


def idea(i, symbol, otype, outcome, net, provenance="LIVE"):
    status = "OPEN" if outcome == "OPEN" else "CLOSED"
    return {"idea_id": f"idea-{i}", "session": DAY, "provenance": provenance, "basis": "PAPER", "family": "F",
            "rule_version": "v@1", "gate_verdict": "NONE", "gate_code": None, "kind": "OPTION", "side": "BUY",
            "symbol": symbol, "tradingsymbol": f"{symbol}26OCT24000{otype}", "horizon": "INTRADAY", "lot_size": 75.0,
            "regime_label": None, "entry_at": f"{DAY}T09:30:00+05:30", "card_entry": 100.0, "stop": 90.0,
            "target_1": 120.0, "targets_json": "[120.0]", "risk_points": 10.0, "levels_valid": 1, "entry_fill": 100.0,
            "entry_fill_basis": "FALLBACK", "entry_quote_at": None, "outcome": outcome, "status": status,
            "exit_type": None if status == "OPEN" else "X", "exit_at": None, "exit_fill": None,
            "exit_fill_basis": None, "gross_r": None, "gross_rupees_1_lot": None, "costs_rupees_1_lot": None,
            "net_rupees_1_lot": net, "net_r": None, "cost_basis": "costs.yaml fallback slippage"}


def ideas():
    return [idea(1, "NIFTY", "CE", "T1_BEFORE_STOP", 1200.0), idea(2, "NIFTY", "CE", "STOP_FIRST", -800.0),
            idea(3, "BANKNIFTY", "CE", "OPEN", None), idea(4, "NIFTY", "PE", "T1_BEFORE_STOP", 500.0, "REPLAY")]


def body(**kw):
    rows = [dr._ledger_row(r) for r in ideas()]
    args = dict(day=DAY, now=NOW, tracker_body=tracker_body(), tracker_reason=None, past=False, mia_rows=rows,
                mia_source="paper ledger (SIMULATED)", mia_reason=None)
    args.update(kw)
    return dr.review(**args)


def test_t1323_your_counts_nets_and_by_underlying():
    y = body()["yours"]
    assert (y["trades"], y["open"], y["wins"], y["losses"]) == (4, 1, 1, 3)    # the other day's leg is not counted
    assert y["net"] == -3400.0
    assert y["by_underlying"] == [{"underlying": "NIFTY", "trades": 3, "net": -2700.0},
                                  {"underlying": "BANKNIFTY", "trades": 1, "net": -700.0}]
    open_leg = next(t for t in y["items"] if t["status"] == "OPEN")
    assert open_leg["net"] is None and open_leg["net_reason"] == "open: not closed yet"


def test_t1323_flips_and_weak_entries():
    y = body()["yours"]
    flips = [t["symbol"] for t in y["items"] if t["flip"]]
    assert flips == ["NIFTY26OCT24002PE"] and y["flips"] == 1
    assert next(t for t in y["items"] if t["flip"])["flip_of"] == "NIFTY26OCT24001CE"
    assert (y["weak_entries"], y["weak_entries_known"]) == (2, 3)
    no_check = next(t for t in y["items"] if t["underlying"] == "BANKNIFTY")
    assert no_check["weak_entry"] is None and "reward:risk" in no_check["weak_entry_reason"]


def test_t1323_flip_window_is_respected():
    trades = dr.your_trades(tracker_body(), DAY, False, (5.0, "test"))[0]
    assert trades["flips"] == 0                                         # 10 min gap > 5 min window


def test_t1323_linked_idea_or_not_linked():
    items = body()["yours"]["items"]
    linked = next(t for t in items if t["underlying"] == "BANKNIFTY")
    assert linked["linked_idea"] == "idea-9" and linked["linked_idea_text"] is None
    assert all(t["linked_idea_text"] == dr.NOT_LINKED for t in items if t["underlying"] == "NIFTY")


def test_t1323_mia_counts_live_only_and_labelled():
    m = body()["mia"]
    assert (m["ideas_alerted"], m["t1_before_stop"], m["stopped"], m["open"]) == (3, 1, 1, 1)
    assert m["net_after_costs"] == 400.0 and m["excluded_non_live"] == 1
    assert m["label"] == "MIA paper ideas (simulated fills, not your trades)"


def test_t1323_overlap_same_underlying_and_side():
    out = body()
    pairs = sorted((o["your_symbol"], o["idea_id"]) for o in out["overlap"])
    # NIFTY CE trades (1, 3, open 5) match the two NIFTY CE ideas; the PE flip matches nothing LIVE (idea-4 is REPLAY);
    # the BANKNIFTY PE trade does not match the BANKNIFTY CE idea
    assert pairs == sorted((f"NIFTY26OCT2400{n}CE", f"idea-{i}") for n in (1, 3, 5) for i in (1, 2))


def test_t1323_unavailable_parts_never_zero():
    out = body(tracker_body=None, tracker_reason="Trade Tracker unreachable (ConnectError)", mia_rows=None,
               mia_reason="paper ledger: no paper ledger run for this session")
    assert out["yours"] is None and out["mia"]["ideas_alerted"] is None and out["mia"]["net_after_costs"] is None
    parts = {u["part"]: u["reason"] for u in out["unavailable"]}
    assert parts["yours"].startswith("Trade Tracker unreachable") and "no paper ledger run" in parts["mia"]
    assert "overlap" in parts and out["overlap"] == []
    unknown_net = tracker_body()
    unknown_net["items"][0]["net_since_entry"] = None
    y = body(tracker_body=unknown_net)
    assert y["yours"]["net"] is None and any(u["part"] == "yours.net" for u in y["unavailable"])
    no_checks = {"items": [leg(1, "NIFTY", "CE", "09:20", "09:40", -100.0)]}
    z = body(tracker_body=no_checks)
    assert z["yours"]["weak_entries"] is None and any(u["part"] == "yours.weak_entries" for u in z["unavailable"])


def test_t1323_facts_are_plain_and_not_advice():
    out = body()
    text = " ".join(out["facts"])
    assert "You closed 4 trade(s): 1 won, 3 lost; net after charges Rs -3,400." in out["facts"]
    assert "paper, simulated fills" in text and "not like for like" in text
    assert not any(word in text.lower() for word in ("should", "recommend", "buy now", "sell now"))
    assert out["label"] == "Evening review: facts, not advice"


def test_t1323_paper_ledger_reader(tmp_path: Path):
    ledger = pl.PaperLedger(tmp_path / "t-paper-ledger.sqlite3")
    rows, _, reason = dr.read_mia(ledger, None, DAY)
    assert rows is None and "not been built" in reason                  # a GET never creates the ledger
    pl.write_session(ledger, DAY, ideas(), None, None)
    rows, source, reason = dr.read_mia(ledger, None, DAY)
    assert reason is None and len(rows) == 4 and source.startswith("paper ledger (PAPER / SIMULATED")
    assert dr.mia_ideas(rows, source, None)[0]["ideas_alerted"] == 3


def test_t1323_before_the_nightly_run_reads_session_outcomes(tmp_path: Path):
    class Store:   # SIMULATED idea store with no idea that day
        mode = "LIVE"

        def ideas(self, session, limit, events):
            return []

        def outcomes(self, session):
            return []

    rows, source, reason = dr.read_mia(pl.PaperLedger(tmp_path / "none.sqlite3"), Store(), DAY)
    assert rows == [] and reason is None and source.startswith("session outcomes")
    assert dr.mia_ideas(rows, source, None)[0]["ideas_alerted"] == 0


def test_t1323_endpoint_shape_and_past_day():
    calls = []

    async def today(url):
        calls.append(("today", url))
        return tracker_body(), None

    async def past(url, day):
        calls.append(("past", day))
        return {"items": [{"tradingsymbol": "NIFTY26OCT24000CE", "underlying": "NIFTY", "kind": "OPTION",
                           "option_type": "CE", "side": "BUY", "entry_at": "2026-10-21T09:20:00+05:30",
                           "exit_at": "2026-10-21T09:40:00+05:30", "net_pnl": -400.0}]}, None

    app = FastAPI()
    app.include_router(dr.build_router("http://127.0.0.1:8002", fetch_today=today, fetch_past=past,
                                       mia_reader=lambda d: ([dr._ledger_row(r) for r in ideas()], "paper", None),
                                       clock=lambda: NOW))
    client = TestClient(app)
    data = client.get("/api/orchestrator/personal/day-review").json()
    assert set(data) >= {"date", "as_of", "label", "yours", "mia", "overlap", "facts", "unavailable"}
    assert data["date"] == DAY and data["as_of"].endswith("+05:30")
    assert set(data["yours"]) >= {"trades", "wins", "losses", "net", "weak_entries", "flips", "by_underlying", "items"}
    assert set(data["mia"]) >= {"ideas_alerted", "t1_before_stop", "stopped", "open", "net_after_costs", "source",
                                "label"}
    old = client.get("/api/orchestrator/personal/day-review", params={"date": "2026-10-21"}).json()
    assert old["yours"]["trades"] == 1 and old["yours"]["net"] == -400.0
    assert calls == [("today", "http://127.0.0.1:8002"), ("past", "2026-10-21")]
    assert client.get("/api/orchestrator/personal/day-review", params={"date": "22-10-2026"}).status_code == 422


def test_t1323_registered_in_api():
    src = (Path(__file__).resolve().parents[1] / "api.py").read_text(encoding="utf-8")
    assert "from orchestrator.personal_day_review import build_router" in src
