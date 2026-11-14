"""T-1594 (owner 24 Oct 2026): the Day review. A session's entry cards stay readable from the close until the next
session's 09:00 (history after), with their PAPER outcome after costs and the gate verdicts stored at the time; the owner
marks each card worked / did not work / right to skip with fixed tags and a note. SIMULATED fixtures (no Kite, no orders).
Fails on the old code: ideas.day_review and its routes did not exist (a lapsed or held card left the Desk and
nothing kept the owner's verdict)."""
from __future__ import annotations

from datetime import date, datetime, time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.observability.service_token import HEADER, read_token
from ideas import alert_review, day_review as dr
from ideas import paper_ledger as pl
from ideas.api import create_app
from ideas.day_review_router import build_router
from ideas.ideas.series import IST
from ideas.inbox import HELD_BACKTEST, Inbox
from ideas.tests.test_runtime import make_settings
from ideas.tests.test_t236_session_outcomes import ACT, DAY, STOP, T1, WATCH, make, store
from ideas.tests.test_backtest_gate_advisory import committed_gate_mode
from option_charges import load_costs

@pytest.fixture(autouse=True)
def _gate_advisory(monkeypatch):
    """This review's fixture expects its entry cards pending first (it sets each outcome itself); without a gate cache the
    committed enforce_negative would hold them as having no figure (T-2077). The option cards here are of a day the gate
    still judged option ideas (its applies_to then), so each card carries the verdict it was stamped with."""
    risk = committed_gate_mode(monkeypatch, "advisory")
    risk["backtest_gate"]["applies_to"] = ["OPTION", "EQUITY"]


NEXT = date(2026, 10, 7)          # DAY is Tue 6 Oct 2026; Wed 7 Oct is the next session


def ist(day: date, hm: str) -> datetime:
    return datetime.combine(day, time.fromisoformat(hm), IST)


AFTER_CLOSE, NEXT_0830, NEXT_0915 = ist(DAY, "16:10"), ist(NEXT, "08:30"), ist(NEXT, "09:15")


def entry_event(idea) -> str:
    return next(e for e in idea.events if e.type == "ACTIVATED").event_id


def session(tmp_path):
    """WIN approved (T1), HELD held by the backtest gate (stopped), LAPSE expired undecided (time exit), THIN pending
    with a thin live quote (stopped), NOENT watch only (never an entry card, never triggered). The store puts each
    entry card in the inbox itself; the fixture sets what happened to it."""
    s = store(tmp_path)
    ideas = {"WIN": make("WIN", [ACT, T1], "ACTIVE"), "HELD": make("HELD", [ACT, STOP], "CLOSED", family="OTHER_FAM"),
             "LAPSE": make("LAPSE", [ACT, ("TIME_EXIT", "15:15", 5.0, dict(return_pct=-2.0))], "CLOSED"),
             "THIN": make("THIN", [ACT, STOP], "CLOSED"), "NOENT": make("NOENT", [WATCH], "PENDING")}
    s.save_ideas(list(ideas.values()))
    inbox = Inbox(s.database_path)
    with inbox.connect() as conn:
        assert {r[0] for r in conn.execute("SELECT status FROM notification_inbox")} == {"PENDING_APPROVAL"}
        conn.execute("UPDATE notification_inbox SET status='APPROVED', decided_at=? WHERE event_id=?",
                     ("2026-10-06T10:21:00+05:30", entry_event(ideas["WIN"])))
        conn.execute("UPDATE notification_inbox SET status=? WHERE event_id=?", (HELD_BACKTEST, entry_event(ideas["HELD"])))
    assert inbox.lapse(entry_event(ideas["LAPSE"]), "approval window passed")
    from ideas.ideas import journal
    journal.ensure_schema(s)
    with s.connect() as conn:
        conn.execute("INSERT INTO idea_alert_snapshots (event_id, idea_id, mode, first_shown_at, quote_verdict, spread_pct)"
                     " VALUES (?,?,?,?,?,?)", (entry_event(ideas["THIN"]), "THIN", "LIVE", "2026-10-06T10:20:30+05:30",
                                               "THIN", 9.5))
    return s


def stores(tmp_path):
    return pl.PaperLedger(tmp_path / "i-paper-ledger.sqlite3"), dr.FeedbackStore(tmp_path / "i-day-review.sqlite3")


def by_id(body):
    return {c["idea_id"]: c for c in body["cards"]}


def test_review_lists_every_card_of_the_session_with_its_state_gates_and_outcome_after_costs(tmp_path):
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    before = dr.view(s, ledger, marks, None, costs_cfg=load_costs(), now=AFTER_CLOSE)
    assert before["status"] == "OK" and before["session"] == DAY.isoformat() and before["period_state"] == "OPEN"
    cards = by_id(before)
    assert set(cards) == {"WIN", "HELD", "LAPSE", "THIN", "NOENT"}
    assert {k: c["state"] for k, c in cards.items()} == {"WIN": "approved", "HELD": "held", "LAPSE": "expired",
                                                         "THIN": "take_with_care", "NOENT": "watch_only"}
    assert cards["HELD"]["state_words"] == "Watch only: backtest says this loses"   # T-2129: was Take with care
    # before the night's ledger: the session outcomes figures, labelled as such
    assert cards["HELD"]["outcome"]["basis"] == "SESSION_OUTCOMES"
    pl.run(s, ledger, DAY, load_costs(), tape_roots=[])
    dr.invalidate()
    body = dr.view(s, ledger, marks, DAY, costs_cfg=load_costs(), now=AFTER_CLOSE)
    cards = by_id(body)
    held = cards["HELD"]
    assert held["contract"] == "X26OCT105CE" and held["direction"] == "CE (up)" and held["family"] == "OTHER_FAM"
    assert held["time"].startswith("2026-10-06T10:20")
    out = held["outcome"]
    assert out["basis"] == "PAPER_LEDGER" and out["label"] == "PAPER / SIMULATED"
    assert out["group"] == "stop" and out["stop_reached"] and not out["target_reached"]
    assert out["entry"] == 5.1 and out["exit"] == 4.2 and out["costs_rupees_1_lot"] > 0
    assert out["net_rupees_1_lot"] == pytest.approx((4.2 - 5.1) * 100 - out["costs_rupees_1_lot"], abs=0.01)
    assert cards["WIN"]["outcome"]["group"] == "target" and cards["WIN"]["outcome"]["target_reached"]
    assert cards["LAPSE"]["outcome"]["group"] == "other_exit" and cards["LAPSE"]["outcome"]["exit"] == 5.0
    assert cards["NOENT"]["outcome"]["group"] == "not_triggered" and cards["NOENT"]["outcome"]["net_rupees_1_lot"] is None
    gates = {g["gate"]: g for g in held["gates"]}
    # stamped then: no nightly verdict file in this test (T-3591), said so in words
    assert gates["backtest"]["verdict"] == "HOLD" and gates["backtest"]["code"] == "NO_VERDICT_FILE"
    assert "nightly backtest verdict" in gates["backtest"]["words"]
    assert {g["gate"]: g for g in cards["THIN"]["gates"]}["liquidity"]["words"] == "THIN · spread 9.5 %"
    assert body["counts"]["to_review"] == 5 and body["counts"]["paper_priced"] >= 3


def test_t1800_each_card_says_where_its_bars_come_from_and_our_recording_is_labelled(tmp_path, monkeypatch):
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    root = tmp_path / "data"
    part = root / "market_minds/bars_1m/symbol=X/date=2026-10-06/part.parquet"
    part.parent.mkdir(parents=True)
    part.write_bytes(b"")
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(root))
    dr.invalidate()
    body = dr.view(s, ledger, marks, DAY, costs_cfg=load_costs(), now=AFTER_CLOSE)
    assert body["bar_sources"]["status"] == "OK"
    assert body["bar_sources"]["symbols"]["X"] == {"source": "RECORDED_LIVE",
                                                  "words": "recorded live, not exchange history"}
    assert {c["bar_source"] for c in body["cards"]} == {"RECORDED_LIVE"}
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path / "absent"))
    dr.invalidate()
    body = dr.view(s, ledger, marks, DAY, costs_cfg=load_costs(), now=AFTER_CLOSE)
    assert body["bar_sources"]["status"] == "UNAVAILABLE" and {c["bar_source"] for c in body["cards"]} == {None}
    dr.invalidate()


def test_review_period_runs_from_the_close_to_the_next_session_0900_then_history(tmp_path):
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    period = dr.review_period(DAY)
    # the F&O close of the session's schedule era (continuous trading to 15:40 in the closing-auction era)
    assert period["opens_at"] == "2026-10-06T15:40:00+05:30" and period["closes_at"] == "2026-10-07T09:00:00+05:30"
    assert dr.last_completed(ist(DAY, "12:00")) == date(2026, 10, 5)      # in session: the previous session
    assert dr.last_completed(AFTER_CLOSE) == DAY
    assert dr.last_completed(NEXT_0830) == DAY
    assert dr.view(s, ledger, marks, None, costs_cfg=None, now=NEXT_0830)["period_state"] == "OPEN"
    later = dr.view(s, ledger, marks, None, costs_cfg=None, now=NEXT_0915)
    assert later["session"] == DAY.isoformat() and later["period_state"] == "HISTORY" and len(later["cards"]) == 5
    assert dr.last_completed(ist(date(2026, 10, 3), "11:00")) == date(2026, 10, 1)   # Sat; Fri 2 Oct is a holiday


def test_feedback_is_validated_stored_with_who_and_when_editable_and_sorted_last(tmp_path):
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    with pytest.raises(dr.FeedbackError) as bad:
        dr.save_feedback(s, marks, {"session": "6 Oct", "idea_id": "", "verdict": "great", "tags": ["luck", "other"]})
    text = str(bad.value)
    assert bad.value.status == 422 and "session must be a date" in text and "verdict must be one of" in text
    assert "unknown tag(s) luck" in text and "the tag 'other' needs a note" in text
    with pytest.raises(dr.FeedbackError) as long_note:
        dr.save_feedback(s, marks, {"session": DAY.isoformat(), "idea_id": "WIN", "verdict": "worked", "note": "x" * 501})
    assert "longer than 500" in str(long_note.value)
    with pytest.raises(dr.FeedbackError) as missing:
        dr.save_feedback(s, marks, {"session": NEXT.isoformat(), "idea_id": "WIN", "verdict": "worked"})
    assert missing.value.status == 404
    first = dr.save_feedback(s, marks, {"session": DAY.isoformat(), "idea_id": "HELD", "verdict": "did_not_work",
                                        "tags": ["stop_too_tight", "entry_too_late"], "note": "chased it"})
    assert first["revision"] == 1 and first["by"] == "owner" and first["at"] and first["family"] == "OTHER_FAM"
    assert first["tags"] == ["entry_too_late", "stop_too_tight"]          # fixed order
    edit = dr.save_feedback(s, marks, {"session": DAY.isoformat(), "idea_id": "HELD", "verdict": "right_to_skip",
                                       "tags": ["news"], "note": None})
    assert edit["revision"] == 2 and edit["first_at"] == first["first_at"] and edit["verdict_words"] == "Right to skip"
    with marks.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM day_review_feedback_history").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM day_review_feedback").fetchone()[0] == 1
    body = dr.view(s, ledger, marks, DAY, costs_cfg=None, now=AFTER_CLOSE)
    assert body["cards"][-1]["idea_id"] == "HELD" and body["cards"][-1]["feedback"]["verdict"] == "right_to_skip"
    assert body["counts"]["reviewed"] == 1 and body["counts"]["by_verdict"]["right_to_skip"] == 1
    dr.save_feedback(s, marks, {"session": DAY.isoformat(), "idea_id": "WIN", "verdict": "worked"})
    counts = dr.families_view(marks, 4, now=NEXT_0830)["families"]
    assert counts["OTHER_FAM"] == {"reviewed": 1, "worked": 0, "did_not_work": 0, "right_to_skip": 1, "tags": {"news": 1}}
    assert counts["STAGED_BREAKOUT"]["worked"] == 1
    fed = alert_review.owner_feedback(marks, [DAY.isoformat()])
    assert fed["status"] == "OK" and fed["reviewed"] == 2 and fed["families"]["OTHER_FAM"]["right_to_skip"] == 1


def test_routes_read_without_writing_and_the_write_needs_the_service_token(tmp_path):
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    app = FastAPI()
    app.include_router(build_router(s, s.database_path, ledger=ledger, feedback=marks))
    client = TestClient(app)
    got = client.get("/api/ideas/day-review", params={"session": DAY.isoformat()})
    assert got.status_code == 200 and len(got.json()["cards"]) == 5
    assert not marks.database_path.exists()                               # a GET never creates the feedback file
    refused = client.post("/api/ideas/day-review/feedback", json={"session": DAY.isoformat(), "idea_id": "WIN",
                                                                        "verdict": "maybe"})
    assert refused.status_code == 422 and refused.json()["detail"]["problems"]
    ok = client.post("/api/ideas/day-review/feedback", json={"session": DAY.isoformat(), "idea_id": "WIN",
                                                                   "verdict": "worked", "tags": ["hard_to_exit"]})
    assert ok.status_code == 200 and ok.json()["feedback"]["tag_words"] == ["Hard to exit"]
    # T-2760: the families route counts the last 4 weeks on the engine clock: read it the morning after DAY (on the
    # wall clock this failed once 4 weeks had passed since 6 Oct)
    with dr.clk.use(dr.clk.ManualClock(NEXT_0830)):
        families = client.get("/api/ideas/day-review/families").json()["families"]
    assert families["STAGED_BREAKOUT"]["worked"] == 1
    # the decisions app: the write route is behind the machine's service token (T-1190)
    real = TestClient(create_app(make_settings(tmp_path / "o.sqlite3")), raise_server_exceptions=False)
    real.headers.pop(HEADER, None)
    body = {"session": DAY.isoformat(), "idea_id": "WIN", "verdict": "worked"}
    assert real.post("/api/ideas/day-review/feedback", json=body).status_code == 401
    assert real.post("/api/ideas/day-review/feedback", json=body, headers={HEADER: "wrong"}).status_code == 401
    assert real.post("/api/ideas/day-review/feedback", json=body,
                     headers={HEADER: read_token()}).status_code == 404     # through the guard; WIN is not in that store
