"""T-3065: an alert on the garbage-collection freeze RATE (T-3007, live 6 Nov: about 8 freezes an hour came before the
fast pass went from 3.5 s to 87-98 s, and nothing said so until the bound was hit). Old code: FreezeAfterSlowFull had no
check_rate, no freezes_last_hour / rate_alert in /api/ideas/status, and no gc_freeze_rate_high warning. Fixed clock,
fake freeze, no real collection."""
import logging

from ideas import gc_policy


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _policy(clock):
    return gc_policy.FreezeAfterSlowFull(slow_ms=100, max_freezes=24, freeze=lambda: None, frozen=lambda: 0,
                                         unfreeze=lambda: None, clock=clock)


def test_the_alert_rate_is_a_third_of_the_freeze_bound():
    assert _policy(_Clock()).rate_alert_per_hour == gc_policy.MAX_FREEZES // 3 == 8


def test_eight_freezes_in_an_hour_warn_once_and_the_warning_ends_when_the_rate_falls(caplog):
    clock = _Clock()
    policy = _policy(clock)
    caplog.set_level(logging.DEBUG, logger="ideas.gc_policy")
    for _ in range(7):                       # 7 slow full collections, one every 5 minutes: under the alert rate
        policy(2, 150)
        clock.now += 300
        assert policy.check_rate() is False
    policy(2, 40)                            # a fast full collection never freezes, so it never counts
    policy(1, 900)                           # nor does a young one
    assert policy.check_rate() is False
    policy(2, 150)                           # the 8th freeze inside the hour
    assert policy.check_rate() is True and policy.check_rate() is True
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "gc_freeze_rate_high" in warnings[0].getMessage()
    snap = policy.snapshot()
    assert snap["freezes_last_hour"] == 8 and snap["rate_alert"] is True and snap["rate_alert_per_hour"] == 8

    clock.now += 1700                        # the first freeze is now more than an hour old: 7 left
    assert policy.check_rate() is False
    assert any("gc_freeze_rate_high_recovered" in r.getMessage() for r in caplog.records)
    assert policy.snapshot()["rate_alert"] is False
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1


def test_switched_off_there_is_no_alert(monkeypatch):
    monkeypatch.setattr(gc_policy, "POLICY", None)
    assert gc_policy.check_rate() is False
