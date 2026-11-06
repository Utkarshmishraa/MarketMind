"""T-3013 / T-2943: the slow pass no longer does save work that grows with the day, and each pass leaves its line.

Live 5 Nov 2026 the slow pass grew ~50 s -> ~170 s through the session (budget 150 s) and the process ~130 MB/h. Root
cause in code (ideas/ideas/service.py before this change): the option lane re-simulates 5 sessions per symbol and the
equity sweep 15, and EVERY symbol (option) / chunk (equity) with any derived idea went to ``_commit``, which reads all
of today's stored ideas with their full events, rebuilds them and calls save_ideas, which then skipped every
past-session idea that was not stored or had ended. Work per pass = symbols with any idea in those sessions x ideas
stored today, growing all session and churning the heap. Fix: ``drop_settled_past`` drops the past sessions in which no
idea of the batch is still open in the store, so such a commit stops before the lock and the reads. Every pass also
appends one line (stage seconds, counts, heap gauge) to pass-timings/<session>.jsonl (pass_record).
Fixed clock (the fake Kite session), mocked data.
"""
from __future__ import annotations

import asyncio
from datetime import date, timedelta, timezone

from ideas.ideas import pass_record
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
    kept = service_module.drop_settled_past(batch, SESSION, frozenset({batch[0].idea_id}))
    # PAST has an open stored idea (A): the whole session stays (B too: the budget groups by session); C's session
    # has none (nothing a save can change); today's D always stays
    assert [i.symbol for i in kept] == ["A", "B", "D"]
    assert service_module.drop_settled_past(batch[:3], SESSION, frozenset()) == []


def _service(tmp_path, monkeypatch, symbols: int = 6):
    service, kite, names = build_service(tmp_path, symbols=symbols, watch=0, scale=100.0, monkeypatch=monkeypatch)
    service.tuning = PassTuning(slow_budget_s=30.0, fast_budget_s=30.0, cycle_sleep_s=1.0, quote_screen=False)
    service.ban_list = None
    service.pass_log_dir = tmp_path / pass_record.PASS_TIMINGS_DIR
    return service, kite, names


def test_t3013_re_derived_past_ideas_no_save_can_change_never_reach_the_save(tmp_path, monkeypatch):
    service, kite, names = _service(tmp_path, monkeypatch)
    # every symbol re-derives a closed-session idea the store never held (as the 5-session re-simulation does)
    monkeypatch.setattr(service_module, "simulate_options", lambda symbol, *a, **k: [_idea(symbol, PAST)])
    saves, full_reads = [], []
    real_save, real_ideas = service.store.save_ideas, service.store.ideas

    def save(ideas, *a, **k):
        saves.append([i.symbol for i in ideas])
        return real_save(ideas, *a, **k)

    def ideas(*a, **k):
        if (a[5] if len(a) > 5 else k.get("events")) == "full":
            full_reads.append(a)
        return real_ideas(*a, **k)
    monkeypatch.setattr(service.store, "save_ideas", save)
    monkeypatch.setattr(service.store, "ideas", ideas)

    async def passes(count: int):   # one event loop: the limiter's lock belongs to it
        for n in range(count):
            await service.slow_pass(at_ist(SESSION, "11:00").astimezone(UTC) + timedelta(minutes=5 * n))
    asyncio.run(passes(4))
    # old code: one full read of today's ideas and one save_ideas per symbol on every pass (24 of each here)
    assert saves == [] and full_reads == []
    lines = pass_record.read(service.pass_log_dir, SESSION)
    slow = [line for line in lines if line["lane"] == "slow"]
    assert len(slow) == 4
    for line in slow:   # what the live check reads: the stages and the heap gauge of every pass
        assert line["stages"]["commits_skipped"] == len(names) and "commits" not in line["stages"]
        assert {"setup_s", "option_candidates_s", "option_lane_wall_s", "simulate_options_s"} <= set(line["stages"])
        assert {"bars", "bar_series", "events_memo", "gc_frozen", "rss_mb"} <= set(line["heap"])
        assert line["counts"]["option_reached"] == len(names)
    # the bar cache holds the same series every pass (the passes re-read, they do not add series)
    assert len({line["heap"]["bar_series"] for line in slow[1:]}) == 1


def test_t3013_a_past_session_with_an_open_stored_idea_is_still_saved(tmp_path, monkeypatch):
    service, kite, names = _service(tmp_path, monkeypatch)
    held = _idea(names[0], PAST)
    service.store.save_ideas([held])          # stored and open (NEW_IDEA): its next events must still be saved
    monkeypatch.setattr(service_module, "simulate_options",
                        lambda symbol, *a, **k: [_idea(symbol, PAST), _idea(symbol, PAST, "-b")])
    saves = []
    real_save = service.store.save_ideas

    def save(ideas, *a, **k):
        saves.append(sorted(i.idea_id for i in ideas))
        return real_save(ideas, *a, **k)
    monkeypatch.setattr(service.store, "save_ideas", save)
    asyncio.run(service.slow_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    # only names[0]'s batch reaches the save, whole (its sibling of the same session too); the rest stop early
    assert saves == [sorted([held.idea_id, held.idea_id + "-b"])]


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
