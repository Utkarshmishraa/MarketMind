"""T-3769 slice (roadmap Phase 3, design V-15): "Your day, scored", the midday check-in and the post-market review of the
trader's own day. Fails on the old code: there was no such read (the evening review of the ideas service sets his trades
beside the paper ideas, not against the plan he entered with). Every value is SIMULATED (the mocked server and ideas
service of test_personal_trades), a fixed clock (Monday 5 Oct 2026), no Kite, no network, no orders."""
from __future__ import annotations

import ast
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import shared.session
from trades import day_score
from trades.day_score import DayScore
from trades.tests.test_personal_trades import IST, NOW, fill, run, setup, sync   # noqa: F401  (the fixture and the helpers)

DAY = date(2026, 10, 5)


def ist(h, m=0, day=DAY):
    return datetime(day.year, day.month, day.day, h, m, tzinfo=IST)


def item(pid, *, entry=51.0, exit_=60.0, stop=42.0, targets=(60.0, 65.0), side="BUY", net=6000.0, hold=29.0, slip=None,
         idea=None, plan=True):
    return {"id": pid, "name": f"NIFTY {pid}", "tradingsymbol": pid, "side": side, "entry_price": entry, "exit_price": exit_,
            "net_pnl": net, "hold_minutes": hold, "exit_slip": slip, "idea_link": idea, "stop": stop if plan else None,
            "levels_at_entry": {"stop": stop, "targets": list(targets)} if plan else None, "position_key": f"NFO|{pid}|NRML"}


def snap(shown, sounded):
    return {"outcome": {"alerts_shown": shown, "alerts_sounded": sounded}}


# ── the time rule: shared.session only ──
def test_the_phase_follows_the_session_and_the_configured_time():
    sched = shared.session.load()
    close = sched.close_time(DAY, "FO")
    at = day_score.midday_at()
    assert at == "FO.open+195m"
    assert day_score.phase(ist(11, 0), DAY, at, sched)[0] == "BEFORE_MIDDAY"
    assert "12:30" in day_score.phase(ist(11, 0), DAY, at, sched)[1]
    assert day_score.phase(ist(12, 30), DAY, at, sched)[0] == "MIDDAY"
    just_before = datetime.combine(DAY, close, IST) - timedelta(minutes=1)
    assert day_score.phase(just_before, DAY, at, sched)[0] == "MIDDAY"
    assert day_score.phase(datetime.combine(DAY, close, IST), DAY, at, sched)[0] == "POST"
    assert day_score.phase(ist(10, 0, DAY + timedelta(days=1)), DAY, at, sched)[0] == "POST"
    saturday = date(2026, 10, 3)
    state, why = day_score.phase(ist(13, 0, saturday), saturday, at, sched)
    assert state == "NOT_A_SESSION" and why        # a day that is not a verified session says so, never a score


def test_a_bad_midday_setting_is_refused(tmp_path):
    path = tmp_path / "tracker.yaml"
    path.write_text("tracker:\n  midday_check:\n    at: noon\n", encoding="utf-8")
    with pytest.raises(ValueError, match="midday_check.at"):
        day_score.midday_at(path)


# ── the post-market review (pure) ──
def test_each_trade_is_read_against_its_plan_and_the_day_is_counted_not_graded():
    items = [item("A", exit_=60.0), item("B", exit_=55.0, net=1500.0), item("C", exit_=40.0, net=-2000.0, hold=12.0),
             item("D", plan=False, net=300.0)]
    shown = {"A": snap(5, 2), "B": snap(3, 1), "C": snap(4, 4), "D": None}
    out = day_score.post_market("2026-10-05", items, shown)
    by = {t["id"]: t for t in out["trades"]}
    assert (by["A"]["left"], by["B"]["left"], by["C"]["left"], by["D"]["left"]) == ("at_target", "between", "past_stop", "unknown")
    assert by["A"]["r_multiple"] == 1.0 and by["C"]["r_multiple"] == -1.22 and by["D"]["r_multiple"] is None
    assert out["counts"] == {"trades": 4, "with_plan": 3, "no_plan": 1, "at_target": 1, "between": 1, "past_stop": 1}
    assert out["score"]["text"] == "2 of 3 trades with a plan stayed inside its stop"
    assert out["net"] == pytest.approx(5800.0)
    assert out["alerts"] == {"trades_recorded": 3, "shown": 12, "sounded": 7}      # D was opened before the record began
    texts = [l["text"] for l in out["lines"]]
    assert any("1 left past its stop" in t for t in texts) and any("no plan recorded" in t for t in texts)
    assert any(l["rank"] == "watch" for l in out["lines"])                          # a stop overrun is worth a look
    assert out["advice"].startswith("none") and "never blocks" in out["label"]
    assert out["unavailable"][0]["part"] == "alerts_taken_vs_skipped"               # kept by the Ideas table, said


def test_an_unknown_net_is_said_never_summed_as_zero_and_an_empty_day_says_so():
    out = day_score.post_market("2026-10-05", [item("A", net=None)], {})
    assert out["net"] is None and "not known" in out["lines"][-1]["text"]
    empty = day_score.post_market("2026-10-05", [], {})
    assert empty["net"] == 0.0 and empty["score"] is None and empty["lines"][0]["text"].startswith("No trade of yours")


def test_a_stop_overrun_after_the_stop_alert_is_said_with_its_rupees():
    slipped = item("C", exit_=40.0, net=-2000.0, slip={"points": 2.0, "rupees": 1400.0})
    out = day_score.post_market("2026-10-05", [slipped], {})
    assert any("went past the stop after the stop alert" in l["text"] and "1,400" in l["text"] for l in out["lines"])


def test_one_behaviour_line_from_your_own_record_for_a_very_short_hold():
    cfg = {"short_hold_minutes": 30.0, "min_record_trades": 2.0}
    history = [{"hold_minutes": 10.0, "net": -500.0}, {"hold_minutes": 5.0, "net": -300.0}, {"hold_minutes": 90.0, "net": 800.0}]
    out = day_score.post_market("2026-10-05", [item("C", hold=12.0)], {}, history, cfg)
    line = [l["text"] for l in out["lines"] if "Held 12 minutes" in l["text"]]
    assert line and "lost" in line[0] and "2 trades" in line[0]
    assert not [l for l in day_score.post_market("2026-10-05", [item("C", hold=60.0)], {}, history, cfg)["lines"]
                if "Held" in l["text"]]


# ── the midday check-in (pure) ──
def test_the_midday_check_in_counts_the_open_book_the_booked_day_and_what_changed():
    legs = [{"id": "o1", "display_name": "NIFTY 25000 CE", "side": "BUY", "unrealised": 1200.0, "current_stop": 40.0},
            {"id": "o2", "display_name": "NIFTY 24800 PE", "side": "BUY", "unrealised": -300.0, "levels": {"stop": 30.0}}]
    events = [{"type": "TARGET_1_HIT", "at": "x", "sounded": True}, {"type": "TRAIL_MOVED", "at": "x", "sounded": False},
              {"type": "STOP_NEAR", "at": "x", "sounded": True}, {"type": "PERSONAL_OPENED", "at": "x", "sounded": False}]
    out = day_score.midday("2026-10-05", ist(12, 40), "12:30", legs, [item("A", net=500.0)], events)
    assert out["kind"] == "MIDDAY" and out["open"]["legs"] == 2 and out["open"]["unrealised"] == 900.0
    assert out["booked"] == {"trades": 1, "net": 500.0}
    assert out["since_open"] == {"targets hit": 1, "stops trailed": 1, "trades opened": 1} and out["alerts_sounded"] == 2
    assert out["open"]["rows"][1]["stop"] == 30.0
    assert out["lines"][0]["text"].startswith("2 open legs, +₹900 open; 1 trade closed, +₹500 booked")
    assert {u["part"] for u in out["unavailable"]} == {"room_left", "market_change"}
    unknown = day_score.midday("2026-10-05", ist(12, 40), "12:30", [{**legs[0], "unrealised": None}], [], [])
    assert unknown["open"]["unrealised"] is None and "open result not known" in unknown["lines"][0]["text"]


# ── the read over a real Tracker store ──
def trade_day(setup, held=29):
    tracker, upstream, repo = setup
    run(sync(upstream, tracker, NOW))
    upstream.ltp = 61.0
    run(sync(upstream, tracker, NOW + timedelta(minutes=5)))
    tracker.record_awareness(NOW + timedelta(minutes=6))
    upstream.open = False
    upstream.fills = [fill("BUY", 700, 51.0, NOW, "t1"), fill("SELL", 700, 60.0, NOW + timedelta(minutes=held), "t2")]
    run(sync(upstream, tracker, NOW + timedelta(minutes=held + 1)))
    return tracker, repo


def test_the_post_market_read_joins_the_plan_it_entered_with_and_the_alerts_it_showed(setup):
    tracker, _ = trade_day(setup)
    engine = DayScore(tracker)
    built = engine.build(("primary",), DAY, ist(16, 30))
    assert built["state"] == "POST" and built["accounts"][0]["account"]["id"] == "primary"
    post = built["accounts"][0]["post_market"]
    [trade] = post["trades"]
    assert trade["left"] == "at_target" and trade["r_multiple"] == 1.0 and trade["net"] is not None
    assert trade["alerts_shown"] >= 3 and trade["alerts_sounded"] >= 1            # from the awareness snapshots
    assert post["score"]["text"] == "1 of 1 trade with a plan stayed inside its stop"
    midday = engine.build(("primary",), DAY, ist(13, 0))["accounts"][0]["midday"]
    assert midday["open"]["legs"] == 0 and midday["booked"]["trades"] == 1 and midday["booked"]["net"] == trade["net"]
    assert engine.build(("primary",), DAY, ist(11, 0))["accounts"] == []          # before the check-in: nothing to say


@pytest.mark.parametrize("held,asked", [(29, 1), (45, 0)])
def test_the_record_behind_the_behaviour_line_is_read_only_when_a_trade_was_a_very_short_hold(setup, held, asked):
    tracker, _ = trade_day(setup, held)
    engine = DayScore(tracker)
    calls = []
    engine._history = lambda day, ids: calls.append(1) or []
    built = engine.build(("primary",), DAY, ist(16, 30))
    assert len(calls) == asked and built["accounts"][0]["post_market"]["counts"]["trades"] == 1


def test_the_post_market_review_is_stored_after_the_close_once_and_replaced_only_when_it_changes(setup):
    tracker, repo = trade_day(setup)
    engine = DayScore(tracker)
    assert engine.store_post_market(ist(13, 0)) == 0                                # in session: nothing stored
    assert engine.store_post_market(ist(16, 30)) == 1
    assert engine.store_post_market(ist(16, 31)) == 0                               # the same review is not written again
    stored = engine.stored(DAY, "primary")
    assert stored["kind"] == "POST" and stored["counts"]["trades"] == 1 and stored["built_at"]
    assert tracker.record_day_scores(ist(16, 32)) == 0                              # the Tracker's worker hook, nothing new
    with repo.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM day_scores").fetchone()[0] == 1


def test_post_market_route_reads_the_kept_review_instead_of_rebuilding_closed_trades(setup):
    tracker, _ = trade_day(setup)
    engine = DayScore(tracker)
    assert engine.store_post_market(ist(16, 30)) == 1

    def fail_build(*_args, **_kwargs):
        raise AssertionError("a kept post-market review should serve the route")

    engine.build = fail_build
    app = FastAPI()
    app.include_router(day_score.day_score_router(engine))
    got = TestClient(app).get(day_score.ROUTE, params={"date": DAY.isoformat(), "account": "a"}).json()
    assert got["accounts"][0]["post_market"]["counts"]["trades"] == 1


def test_the_route_is_read_only_and_refuses_bad_choices(setup):
    tracker, _ = trade_day(setup)
    app = FastAPI()
    app.include_router(day_score.day_score_router(DayScore(tracker)))
    client = TestClient(app)
    got = client.get(day_score.ROUTE, params={"date": "2026-10-03"}).json()           # a Saturday
    assert got["state"] == "NOT_A_SESSION" and got["accounts"] == []
    assert client.get(day_score.ROUTE, params={"date": "yesterday"}).status_code == 422
    assert client.get(day_score.ROUTE, params={"account": "zzz"}).status_code == 422
    assert client.post(day_score.ROUTE).status_code == 405


def test_the_module_never_calls_an_order_method_and_only_it_writes_the_table():
    tree = ast.parse(Path(day_score.__file__).read_text(encoding="utf-8"))
    called = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
              for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert not called & {"place_order", "modify_order", "cancel_order"}
    core = Path(day_score.__file__).resolve().parents[1]
    writers = [str(p.relative_to(core)) for p in core.rglob("*.py")
               if "tests" not in p.parts and p.name != "day_score.py" and "INTO day_scores" in p.read_text(encoding="utf-8", errors="ignore")]
    assert writers == []
