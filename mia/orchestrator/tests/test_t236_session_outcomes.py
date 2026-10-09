"""T-236 (R-082): the session outcomes read model and its endpoint. SIMULATED fixtures only (no Kite, no orders)."""
from __future__ import annotations

from datetime import date, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import session_outcomes as so
from orchestrator.ideas.lifecycle import Idea
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore
from orchestrator.session_outcomes_router import build_router
from replay_lab.outcomes import load_costs

DAY = date(2026, 10, 6)
CONTRACT = {"tradingsymbol": "X26OCT105CE", "instrument_token": 9, "underlying": "X", "expiry": "2026-10-27",
            "strike": 105.0, "option_type": "CE", "lot_size": 100, "exchange": "NFO", "label": "X OCT 105 CE",
            "strike_display": "105", "expiry_display": "27 Oct 2026"}
LEVELS = dict(stop=4.2, targets=[6.0, 6.5, 7.2], reasons=["t"])
GATE = {"verdict": "HOLD", "code": "NOT_CERTIFIED", "mode": "shadow", "reason": "no certification"}


def at(hm: str) -> datetime:
    return datetime.combine(DAY, datetime.strptime(hm, "%H:%M").time(), IST)


def make(idea_id, steps, status, family="STAGED_BREAKOUT", kind="OPTION", contract=True, **extra) -> Idea:
    idea = Idea(idea_id=idea_id, kind=kind, symbol="X", side="BUY", family=family, horizon="OPTION", entry=5.1,
                entry_at=at("10:00"), stop=4.2, targets=[6.0, 6.5, 7.2], reasons=["t"], opened_session=DAY,
                contract=dict(CONTRACT) if contract else None, status=status)
    for kind_, hm, price, detail in steps:
        idea.emit(kind_, at(hm), price, **detail)
    for key, value in extra.items():
        setattr(idea, key, value)
    return idea


ACT = ("ACTIVATED", "10:20", 5.1, dict(LEVELS, backtest_gate=GATE))
T1 = ("TARGET_1_HIT", "10:30", 6.0, dict(final=False, new_stop=5.1, return_pct=17.6))
STOP = ("STOP_HIT", "10:40", 4.2, dict(targets_hit=0, return_pct=-17.6))
WATCH = ("WATCHLIST", "10:00", 5.0, dict(level=100.0, spot=101.0))


def store(tmp_path, mode="LIVE") -> IdeaStore:
    s = IdeaStore(tmp_path / "i.sqlite3", mode)
    s.initialize()
    return s


def by_id(report):
    return {r["idea_id"]: r for r in report["items"]}


def test_outcomes_labels_r_rupees_and_reasons(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("WIN", [ACT, T1], "ACTIVE"), make("LOSS", [ACT, STOP], "CLOSED", family="OTHER_FAM"),
                  make("OPEN", [ACT], "ACTIVE"), make("EXP", [ACT, ("TIME_EXIT", "15:15", 5.0, dict(return_pct=-2.0))], "CLOSED"),
                  make("NOENT", [WATCH], "PENDING")])
    report = so.build(s, DAY, load_costs())
    rows = by_id(report)
    # T-558: WIN touched T1 and is still open (stop at cost): no actual result yet; booking at T1 is a counterfactual
    assert rows["WIN"]["outcome"] == "T1_BEFORE_STOP" and rows["WIN"]["r_multiple"] is None
    assert rows["WIN"]["net_rupees_1_lot"] is None and rows["WIN"]["exit_reason"] is None
    assert rows["WIN"]["counterfactual_t1_exit_r"] == 1.0 and rows["WIN"]["counterfactual_t1_exit_net_rupees_1_lot"] < 90.0
    assert rows["WIN"]["lot_size"] == 100.0
    assert rows["LOSS"]["outcome"] == "STOP_FIRST" and rows["LOSS"]["r_multiple"] == -1.0
    assert rows["LOSS"]["net_rupees_1_lot"] < -90.0
    assert rows["LOSS"]["failure_code"] == "STOP_HIT" and "min after the entry alert" in rows["LOSS"]["failure_reason"]
    assert rows["WIN"]["failure_code"] is None
    assert rows["OPEN"]["outcome"] == "OPEN" and rows["OPEN"]["r_multiple"] is None and rows["OPEN"]["net_rupees_1_lot"] is None
    assert rows["EXP"]["outcome"] == "EXPIRED" and rows["EXP"]["failure_code"] == "TIME_EXIT"
    assert rows["NOENT"]["outcome"] == "NOT_ENTERED" and rows["NOENT"]["entry_at"] is None
    assert rows["WIN"]["gates"]["backtest"]["verdict"] == "HOLD" and rows["WIN"]["gates"]["backtest"]["code"]   # the store stamps its own verdict (fail-closed HOLD here)
    summary = report["summary"]
    assert summary["counts"] == {"t1_before_stop": 1, "stop_first": 1, "expired": 1, "open": 1, "not_entered": 1,
                                 "triggered": 5, "entered": 4}
    assert summary["decided"] == 3 and summary["win_rate"] == round(1 / 3, 4)
    assert summary["by_family"]["OTHER_FAM"]["stop_first"] == 1 and summary["by_family"]["STAGED_BREAKOUT"]["t1"] == 1
    assert summary["by_reason"] == {"STOP_HIT": 1, "TIME_EXIT": 1}
    assert summary["excluded_from_live"] == {} and all(r["provenance"] == "LIVE" for r in report["items"])


def test_rupees_are_null_not_faked_without_evidence(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("NOLOT", [ACT, T1], "ACTIVE"), make("EQ", [ACT, T1], "ACTIVE"), make("W", [ACT, T1], "ACTIVE")])

    class Edited:   # the stored payloads, with one contract's lot size removed and one idea turned into an equity idea
        mode = "LIVE"
        outcomes = staticmethod(s.outcomes)

        @staticmethod
        def ideas(**kw):
            out = []
            for i in s.ideas(**kw):
                if i["idea_id"] == "NOLOT":
                    i = {**i, "contract": {k: v for k, v in i["contract"].items() if k != "lot_size"}}
                if i["idea_id"] == "EQ":
                    i = {**i, "kind": "EQUITY", "contract": None}
                out.append(i)
            return out

    rows = by_id(so.build(Edited, DAY, load_costs()))
    for key in ("NOLOT", "EQ"):
        assert rows[key]["net_rupees_1_lot"] is None and rows[key]["gross_rupees_1_lot"] is None
        assert rows[key]["counterfactual_t1_exit_net_rupees_1_lot"] is None
    assert rows["EQ"]["counterfactual_t1_exit_r"] == 1.0          # R needs no lot size
    assert by_id(so.build(s, DAY, None))["W"]["net_rupees_1_lot"] is None   # no cost model: no rupee figure
    report = so.build(s, DAY, None)
    assert report["summary"]["net_rupees_1_lot"] is None and "unavailable" in report["costs_basis"]


TRAIL_AT_COST = ("TRAILING_STOP_HIT", "11:10", 5.1, dict(targets_hit=1, return_pct=0.0))


def test_t558_t1_then_trailed_at_cost_is_0r_with_reason_and_a_labelled_t1_counterfactual(tmp_path):
    """Review 9 Oct F5: T1 moves the stop to cost and books nothing, so 'T1 hit' then a trail-out at entry paid 0 R.
    The old model reported +1 R and +₹ (the T1 print) as if booked."""
    s = store(tmp_path)
    s.save_ideas([make("TRAIL", [ACT, T1, TRAIL_AT_COST], "CLOSED"), make("LOSS", [ACT, STOP], "CLOSED"),
                  make("T3", [ACT, T1, ("TARGET_2_HIT", "10:50", 6.5, dict(final=False, new_stop=6.0, return_pct=27.0)),
                              ("TARGET_3_HIT", "11:00", 7.2, dict(final=True, return_pct=41.0))], "CLOSED")])
    report = so.build(s, DAY, load_costs())
    rows = by_id(report)
    trail = rows["TRAIL"]
    assert trail["outcome"] == "T1_BEFORE_STOP"                       # the first outcome is still a fact
    assert trail["r_multiple"] == 0.0 and trail["exit_type"] == "TRAILING_STOP_HIT" and trail["exit_price"] == 5.1
    assert trail["exit_reason"] == "trailed at cost after T1"
    assert trail["gross_rupees_1_lot"] == 0.0 and trail["net_rupees_1_lot"] < 0      # costs make it a small loss
    assert trail["counterfactual_t1_exit_r"] == 1.0 and trail["counterfactual_t1_exit_net_rupees_1_lot"] > 0
    assert "COUNTERFACTUAL" in trail["counterfactual_label"]
    assert rows["LOSS"]["r_multiple"] == -1.0 and rows["LOSS"]["counterfactual_t1_exit_r"] == -1.0
    assert rows["LOSS"]["exit_reason"] == "stop"
    assert rows["T3"]["r_multiple"] == round((7.2 - 5.1) / 0.9, 3) and rows["T3"]["exit_reason"] == "final target 3"
    assert rows["T3"]["counterfactual_t1_exit_r"] == 1.0
    summary = report["summary"]
    assert summary["realised_r"] == {"sum": round(0.0 - 1.0 + (7.2 - 5.1) / 0.9, 3), "n": 3}
    cf = summary["counterfactual_t1_exit"]
    assert cf["r_sum"] == 1.0 and cf["n"] == 3 and cf["label"].startswith("COUNTERFACTUAL")
    assert summary["t1_then_trailed_at_cost"] == 1
    # the actual net total is never mixed with the counterfactual one
    assert summary["net_rupees_1_lot"] == round(sum(r["net_rupees_1_lot"] for r in report["items"]), 2)


def test_non_live_rows_are_marked_and_not_in_live_totals(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("LIVE1", [ACT, T1], "ACTIVE"), make("SIM1", [ACT, STOP], "CLOSED")])

    class Marked:   # a fixture/demo source that flags one idea payload (the live store never carries such a flag)
        mode = "LIVE"
        outcomes = staticmethod(s.outcomes)

        @staticmethod
        def ideas(**kw):
            return [{**i, "simulated": True} if i["idea_id"] == "SIM1" else i for i in s.ideas(**kw)]

    report = so.build(Marked, DAY, load_costs())
    rows = by_id(report)
    assert rows["SIM1"]["provenance"] == "SIMULATED" and rows["LIVE1"]["provenance"] == "LIVE"
    assert report["summary"]["counts"]["triggered"] == 1 and report["summary"]["counts"]["stop_first"] == 0
    assert report["summary"]["excluded_from_live"] == {"SIMULATED": 1} and "SIM1" not in str(report["summary"]["by_family"])
    replay = so.build(_replay(tmp_path), DAY, load_costs())
    assert replay["mode"] == "REPLAY" and replay["summary"]["counts"]["triggered"] == 0
    assert replay["summary"]["excluded_from_live"] == {"REPLAY": 1}


def _replay(tmp_path):
    s = IdeaStore(tmp_path / "replay.sqlite3", "REPLAY")
    s.initialize()
    s.save_ideas([make("RP", [ACT, T1], "ACTIVE")])
    return s


def test_other_sessions_are_not_listed(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("A", [ACT, T1], "ACTIVE")])
    assert so.build(s, date(2026, 10, 5), load_costs())["items"] == []
    assert so.build(s, DAY, load_costs())["session"] == "2026-10-06"


def test_outcome_row_fields_are_used_when_present(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("W", [ACT, T1], "ACTIVE")])
    s.record_outcomes([{"idea_id": "W", "session": "2026-10-06", "family": "STAGED_BREAKOUT", "symbol": "X",
                        "first_outcome": "T1", "mfe_r": 1.4, "mae_r": -0.2, "minutes_to_outcome": 10.0, "closed": False,
                        "entry_price": 5.1, "initial_stop": 4.2, "target_1": 6.0, "regime": {"market_regime": "TREND_UP"},
                        "gates": {"backtest_gate": GATE, "risk_gate_at_entry": {"verdict": "PASS", "failed": []}}}])
    row = by_id(so.build(s, DAY, load_costs()))["W"]
    assert row["mfe_r"] == 1.4 and row["mae_r"] == -0.2 and row["regime_label"] == "TREND_UP"
    assert row["gates"]["risk"]["verdict"] == "PASS" and row["minutes_to_outcome"] == 10.0


def test_endpoint_default_date_bad_date_and_failure(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("A", [ACT, T1], "ACTIVE")])
    app = FastAPI()
    app.include_router(build_router(s))
    client = TestClient(app)
    body = client.get("/api/orchestrator/session-outcomes", params={"date": "2026-10-06"}).json()
    assert body["schema"] == so.SCHEMA and body["items"][0]["idea_id"] == "A"
    default = client.get("/api/orchestrator/session-outcomes").json()
    assert default["session"] == so.today_ist().isoformat()
    assert client.get("/api/orchestrator/session-outcomes", params={"date": "nope"}).status_code == 422

    class Broken:
        mode = "LIVE"

        def ideas(self, **kw):
            raise RuntimeError("secret detail")

    broken = FastAPI()
    broken.include_router(build_router(Broken()))
    res = TestClient(broken).get("/api/orchestrator/session-outcomes")
    assert res.status_code == 503 and "secret" not in res.text


def test_module_has_no_order_calls_or_writes():
    from pathlib import Path
    for name in ("session_outcomes.py", "session_outcomes_router.py"):
        text = (Path(so.__file__).parent / name).read_text(encoding="utf-8")
        for banned in ("place_order", "modify_order", "cancel_order", "INSERT", "UPDATE ", "DELETE"):
            assert banned not in text, (name, banned)
