"""T-4080 (17 Nov 2026: the first news run after a deploy asked market-data before it answered, and the company-name
list waited a whole 15-minute turn): after a failed rebuild only the rebuild is asked again after 2 minutes, at most three
times and never past the turn; a rebuild that works, or a stopped clock, ends the retries. The feeds are not asked early."""
from __future__ import annotations

from aiad.news import job


class Sleeper:
    def __init__(self, stop_at: int | None = None) -> None:
        self.calls, self.stop_at = [], stop_at

    def __call__(self, seconds: float) -> bool:
        self.calls.append(seconds)
        return self.stop_at is not None and len(self.calls) >= self.stop_at


def test_a_failed_rebuild_is_asked_again_every_two_minutes_up_to_three_times():
    sleeper, asked = Sleeper(), []
    left = job.names_retry_wait(900, True, sleep=sleeper, refresh=lambda: asked.append(1) or {"status": "ERROR"})
    assert sleeper.calls == [120, 120, 120] and len(asked) == 3
    assert left == 900 - 360


def test_the_retries_stop_when_the_rebuild_works():
    sleeper = Sleeper()
    left = job.names_retry_wait(900, True, sleep=sleeper, refresh=lambda: {"status": "OK"})
    assert sleeper.calls == [120] and left == 780


def test_nothing_is_asked_early_when_the_last_rebuild_worked():
    sleeper = Sleeper()
    assert job.names_retry_wait(900, False, sleep=sleeper, refresh=lambda: 1 / 0) == 900
    assert sleeper.calls == []


def test_a_retry_never_passes_the_turns_own_wait():
    sleeper = Sleeper()
    assert job.names_retry_wait(150, True, sleep=sleeper, refresh=lambda: {"status": "ERROR"}) == 30
    assert sleeper.calls == [120]


def test_a_stopped_clock_ends_the_wait_at_once():
    sleeper = Sleeper(stop_at=1)
    assert job.names_retry_wait(900, True, sleep=sleeper, refresh=lambda: 1 / 0) == 0
