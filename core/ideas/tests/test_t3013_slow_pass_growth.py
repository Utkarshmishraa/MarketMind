"""T-3013 / T-2943: the slow pass no longer does save work that grows with the day, and each pass leaves its line.

Live 5 Nov 2026 the slow pass grew ~50 s -> ~170 s through the session (budget 150 s) and the process ~130 MB/h. Root
cause in code (ideas/ideas/service.py before this change): the equity sweep re-simulates 15 sessions per symbol, and
EVERY chunk with any derived idea went to ``_commit``, which reads all
of today's stored ideas with their full events, rebuilds them and calls save_ideas, which then skipped every
past-session idea that was not stored or had ended. Work per pass = symbols with any idea in those sessions x ideas
stored today, growing all session and churning the heap. Fix: ``drop_settled_past`` drops the past sessions in which no
idea of the batch is still open in the store, so such a commit stops before the lock and the reads. Every pass also
appends one line (stage seconds, counts, heap gauge) to pass-timings/<session>.jsonl (pass_record).
Fixed clock (the fake Kite session), mocked data.
"""
from __future__ import annotations

from datetime import date, timedelta, timezone

from ideas.ideas import pass_record
from ideas.ideas import idea_commit
from ideas.ideas import service as service_module
from ideas.ideas.lifecycle import Idea
from ideas.ideas.pacing import PassTuning
from ideas.tests.fake_kite import SESSION, at_ist, build_service

UTC = timezone.utc
PAST = SESSION - timedelta(days=1)   # 5 Oct 2026, a closed session of the re-simulated window


def _idea(symbol: str, session: date, suffix: str = "") -> Idea:
    close = at_ist(session, "11:00")
    idea = Idea(f"t3013-{symbol}-{session.isoformat()}{suffix}", "OPTION", symbol, "BUY", "INTRADAY_BREAKOUT",
                "OPTION", 4.2, close, 3.4, [4.8, 5.4], ["T-3013 test"], session,
                contract={"tradingsymbol": f"{symbol}26OCT100CE", "label": f"{symbol} 100 CE", "option_type": "CE",
                          "expiry_display": "27 Oct", "strike_display": "100", "lot_size": 500,
                          "expiry": "2026-10-27"})
    idea.emit("NEW_IDEA", close, 4.2, stop=3.4, targets=[4.8, 5.4], horizon="OPTION", reasons=["T-3013 test"],
              underlying_invalidation=99.0)
    return idea


def test_t3013_a_past_session_is_kept_or_dropped_whole_and_today_always_stays():
    older = PAST - timedelta(days=1)
    batch = [_idea("A", PAST), _idea("B", PAST), _idea("C", older), _idea("D", SESSION)]
    kept = idea_commit.drop_settled_past(batch, SESSION, frozenset({batch[0].idea_id}))
    # PAST has an open stored idea (A): the whole session stays (B too: the budget groups by session); C's session
    # has none (nothing a save can change); today's D always stays
    assert [i.symbol for i in kept] == ["A", "B", "D"]
    assert idea_commit.drop_settled_past(batch[:3], SESSION, frozenset()) == []


def _service(tmp_path, monkeypatch, symbols: int = 6):
    service, kite, names = build_service(tmp_path, symbols=symbols, watch=0, scale=100.0, monkeypatch=monkeypatch)
    service.tuning = PassTuning(slow_budget_s=30.0, fast_budget_s=30.0, cycle_sleep_s=1.0, quote_screen=False)
    service.ban_list = None
    service.pass_log_dir = tmp_path / pass_record.PASS_TIMINGS_DIR
    return service, kite, names


def test_t3013_pass_lines_are_one_file_per_session_and_old_files_are_pruned(tmp_path):
    folder = tmp_path / pass_record.PASS_TIMINGS_DIR
    folder.mkdir()
    old = SESSION - timedelta(days=pass_record.KEEP_DAYS + 1)
    (folder / f"{old.isoformat()}.jsonl").write_text("{}\n", encoding="utf-8")
    (folder / f"{(SESSION - timedelta(days=1)).isoformat()}.jsonl").write_text("{}\n", encoding="utf-8")
    pass_record.append(folder, SESSION, {"lane": "slow", "seconds": 1.0})
    pass_record.append(folder, SESSION, {"lane": "fast", "seconds": 0.5})
    assert [r["lane"] for r in pass_record.read(folder, SESSION)] == ["slow", "fast"]
    assert sorted(p.stem for p in folder.glob("*.jsonl")) == [(SESSION - timedelta(days=1)).isoformat(),
                                                              SESSION.isoformat()]
    blocker = tmp_path / "a-file"
    blocker.write_text("", encoding="utf-8")
    pass_record.safe_append(blocker / "sub", SESSION, {"a": 1})   # an unwritable folder never fails the pass
