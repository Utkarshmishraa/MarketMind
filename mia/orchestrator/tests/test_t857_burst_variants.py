"""T-857 pre-registered burst variants, replayed by the T-831 engine (REPLAY only): a market-wide cap on same-direction
new ideas per rolling 15 minutes, and 'the NIFTY context must agree'. Point-in-time inputs only; default behaviour
unchanged (no live key). SIMULATED rows only. Before T-857 / T-831 no such selection existed."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from orchestrator import paper_replay as pr
from orchestrator.ideas.series import IST

MIA = Path(__file__).resolve().parents[2]
T0 = datetime(2026, 10, 16, 9, 44, tzinfo=IST)


def idea(iid, minute, opt="PE", side="BUY", kind="OPTION"):
    return {"idea_id": iid, "entry_at": (T0 + timedelta(minutes=minute)).isoformat(), "kind": kind, "side": side,
            "tradingsymbol": f"X26OCT100{opt}" if kind == "OPTION" else "X", "family": "STAGED_BREAKDOWN"}


def admitted(decisions):
    return sorted(k for k, (ok, _) in decisions.items() if ok)


def test_t857_cap_same_direction_rolling_window():
    rows = [idea(f"P{i}", i) for i in range(5)] + [idea("C0", 2, opt="CE"), idea("P16", 16), idea("P17", 17)]
    out = pr.select(pr.CANDIDATES["t857-cap2-15m"], rows)
    # 2 PE in (t-15, t]; CE counted separately; at 10:00 neither P0 (09:44) nor P1 (09:45, the open edge) is in it
    assert admitted(out) == ["C0", "P0", "P1", "P16", "P17"]
    assert out["P2"] == (False, "CAP_BEARISH_2_IN_15M")
    assert admitted(pr.select(pr.CANDIDATES["t857-cap4-15m"], rows)) == ["C0", "P0", "P1", "P16", "P17", "P2", "P3"]
    assert admitted(pr.select(pr.CANDIDATES["current"], rows)) == sorted(r["idea_id"] for r in rows)


def test_t857_direction_of_options_and_equity():
    assert pr.direction(idea("a", 0, "PE")) == "BEARISH" and pr.direction(idea("b", 0, "CE")) == "BULLISH"
    assert pr.direction(idea("c", 0, "PE", side="SELL")) == "BULLISH"
    assert pr.direction(idea("d", 0, kind="EQUITY", side="SELL")) == "BEARISH"
    bad = idea("e", 0)
    bad["tradingsymbol"] = "X26OCTFUT"
    assert pr.direction(bad) is None and pr.select(pr.CANDIDATES["t857-cap2-15m"], [bad])["e"] == (False, "DIRECTION_UNKNOWN")


def ctx(minute, bias, integrity="PASS", seconds=0):
    moment = T0 + timedelta(minutes=minute, seconds=seconds)
    return moment, {"as_of": moment.isoformat(), "integrity": {"status": integrity}, "summary": {"bias": bias}}


def test_t857_nifty_context_must_agree_point_in_time_and_fresh():
    timeline = [ctx(-1, "BEARISH", seconds=30), ctx(5, "NEUTRAL"), ctx(9, "BULLISH", integrity="FAIL"),
                ctx(12, "BULLISH")]
    rows = [idea("P0", 0), idea("C0", 0, opt="CE"), idea("P1", 1), idea("P6", 6), idea("C10", 10, opt="CE"),
            idea("C12", 12, opt="CE"), idea("C11", 11, opt="CE")]
    out = pr.select(pr.CANDIDATES["t857-nifty-agrees"], rows, timeline)
    assert out["P0"][0] and out["P0"][1].startswith("NIFTY_AGREES")             # bearish card 30 s old
    assert out["C0"][1].startswith("NIFTY_DISAGREES")
    assert out["P1"][1] == "NIFTY_UNAVAILABLE: the NIFTY context is stale"     # 90 s old > 60 s
    assert out["P6"][1].startswith("NIFTY_UNAVAILABLE: the context has no clear direction")
    assert out["C10"][1].startswith("NIFTY_UNAVAILABLE: data integrity FAIL")
    assert out["C11"][1] == "NIFTY_UNAVAILABLE: the NIFTY context is stale"    # the 12:00 card is later: never used
    assert out["C12"][0]
    assert pr.select(pr.CANDIDATES["t857-nifty-agrees"], [idea("P0", 0)], [])["P0"][0] is False   # no card: fail closed


def test_t857_variants_are_preregistered_and_no_live_key_exists():
    for cid in ("t857-cap2-15m", "t857-cap4-15m", "t857-nifty-agrees"):
        pr.check_preregistration(pr.CANDIDATES[cid])
    text = (MIA.parent / pr.T857_PREREG).read_text(encoding="utf-8")
    assert "BEFORE any REPLAY run" in text and "Holm" in text
    ideas_yaml = (MIA / "config" / "ideas.yaml").read_text(encoding="utf-8")
    assert "t857" not in ideas_yaml.lower() and "same_direction" not in ideas_yaml   # default behaviour unchanged


def test_code_review_11_the_job_result_tells_nothing_to_replay_from_a_replay_that_wrote_nothing(tmp_path, monkeypatch):
    """Code review 23 Oct #11: produced = present = expected = rows made 0 / 0 / 0 look the same whether the night had
    nothing to replay or the replay broke. expected is now the rows the entered LIVE ideas owe, counted apart."""
    from batch_scheduler.result import judge
    from orchestrator import paper_ledger, paper_scores
    monkeypatch.setattr(paper_ledger, "entered_items", lambda *a, **k: ([], None, {}))
    monkeypatch.setattr(paper_scores, "replay_scores_view", lambda *a, **k: {})
    monkeypatch.setattr(pr, "check_preregistration", lambda *a, **k: None)
    day = T0.date()
    result = pr.run(None, None, [day], ["current"], None)
    produced, present, expected, detail = pr.job_counts(result, day.isoformat())
    assert (produced, present, expected) == (0, 0, 0)
    assert "0 of 1 session(s) had entered LIVE ideas: nothing to replay" in detail
    assert judge({"produced": 0, "present": 0, "expected": expected, "detail": detail}, True)[0] == "OK"
    # the sessions owed 4 rows (2 ideas x 2 rule versions) and none were written: FAILED, not a quiet success
    broken = {"written": [], "sessions_asked": 1, "sessions_with_ideas": 1, "expected_rows": 4}
    produced, present, expected, detail = pr.job_counts(broken, day.isoformat())
    assert expected == 4 and judge({"produced": produced, "present": present, "expected": expected,
                                    "detail": detail}, True)[0] == "FAILED"
