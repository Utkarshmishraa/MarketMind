"""T-1436: System > Health showed 'Jobs · UNAVAILABLE · BATCH_SCHEDULER' with every metric '—' (live 23 Oct 14:16)
while the jobs container was healthy and Nightly jobs read 17/17 done. Root cause: the jobs container runs the batch
scheduler loop, which serves no HTTP and has no Operations probe (CARDS probe None), so the card's only health input
was request metrics that never exist: always UNAVAILABLE. The card now takes its state from the scheduler's own job
records. Fixed clock, simulated job rows; no network, no Kite."""
from datetime import datetime, time, timezone

import pytest

from ideas import ops_board
from ideas.tests.test_t1216_ops_board import ai_down, card, make_board, store  # noqa: F401 - fixture

IN_SESSION = datetime(2026, 10, 23, 8, 46, tzinfo=timezone.utc)      # 14:16 IST, a Friday (trading day)
AFTER_CLOSE = datetime(2026, 10, 23, 11, 0, tzinfo=timezone.utc)     # 16:30 IST
HOLD = (time(8, 45), time(16, 0))                                    # config/batches.yaml loop: day hold, first slot


def rows(n=17, failed=(), not_done=()):
    out = []
    for i in range(n):
        name = f"job{i}"
        status = "FAILED" if name in failed else "NEVER_RUN" if name in not_done else "SUCCESS"
        out.append({"job": name, "session": "2026-10-22", "status": status})
    return out


def test_t1436_operations_health_jobs_idle_in_session_is_a_real_state():
    view = ops_board.jobs_view(rows(), IN_SESSION, HOLD, trading_day=True)
    assert view["health"] == "OK" and view["state"] == "IDLE"
    assert "Idle by design in market hours" in view["message"] and "16:00 IST" in view["message"]
    assert "17 of 17 jobs done" in view["message"] and "serves no pages" in view["message"]   # T-4143: plain words


def test_t1436_operations_health_jobs_after_the_close_counts_and_flags_failures():
    view = ops_board.jobs_view(rows(failed=("job3",)), AFTER_CLOSE, HOLD, trading_day=True)
    assert view["health"] == "WARN" and view["state"] == "FAILED" and "job3" in view["message"]
    assert "16 of 17 jobs done" in view["message"]
    advisory = ops_board.jobs_view(rows(failed=("job3",)), AFTER_CLOSE, HOLD, True, advisory={"job3"})
    assert "advisory only" in advisory["message"]
    pending = ops_board.jobs_view(rows(not_done=("job5",)), AFTER_CLOSE, HOLD, trading_day=True)
    assert pending["health"] == "OK" and pending["state"] == "PENDING" and "not done yet: job5" in pending["message"]
    done = ops_board.jobs_view(rows(), AFTER_CLOSE, HOLD, trading_day=True)
    assert done["state"] == "DONE" and "Idle" not in done["message"]


def test_t1436_operations_health_jobs_holiday_is_not_called_market_hours():
    assert ops_board.jobs_view(rows(), IN_SESSION, HOLD, trading_day=False)["state"] == "DONE"


def test_t1436_operations_health_jobs_unreadable_state_says_so(monkeypatch, tmp_path):
    # T-3004: no scheduler view (the jobs container writes it) is said, never a healthy card
    monkeypatch.setenv("BATCH_SCHEDULER_STATE", str(tmp_path / "state.json"))
    view = ops_board.jobs_state(IN_SESSION)
    assert view["health"] == "UNAVAILABLE" and "could not be read (SchedulerViewError)" in view["message"]


def test_t1436_operations_health_jobs_state_reads_the_deployed_config(monkeypatch, tmp_path):
    from jobs import scheduler_view
    monkeypatch.setenv("BATCH_SCHEDULER_STATE", str(tmp_path / "state.json"))
    scheduler_view.write(IN_SESSION)   # the repo config, as the jobs loop writes it
    view = ops_board.jobs_state(IN_SESSION)                            # repo config + whatever state file exists
    assert view["health"] in ("OK", "WARN") and view["message"]


@pytest.mark.asyncio
async def test_t1436_operations_health_board_jobs_card_is_not_unavailable(store):  # noqa: F811
    board = make_board(store, {}, ai_down)
    board.jobs = lambda now: ops_board.jobs_view(rows(), IN_SESSION, HOLD, True)
    jobs = card(await board.get(), "jobs")
    assert jobs["health"] == "OK"                                      # old: UNAVAILABLE (no HTTP, no probe)
    assert jobs["jobs_state"] == "IDLE" and "Idle by design" in jobs["message"]
    assert jobs["p95_ms"] is None and jobs["throughput_per_min"] == 0.0   # still no invented request timings
