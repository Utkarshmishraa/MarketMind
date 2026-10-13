"""T-348: the service and research Wilson helpers should agree at their shared 95% defaults."""

from __future__ import annotations

import pytest

from replay_lab.baseline import wilson_interval
from signal_engine.replay_report import wilson as signal_wilson
from trade_tracker.analytics import wilson as tracker_wilson


@pytest.mark.parametrize("successes,total", [(0, 0), (0, 1), (1, 1), (2, 4), (5, 10), (10, 10)])
def test_shared_95_percent_wilson_helpers_have_parity(successes: int, total: int) -> None:
    signal = signal_wilson(successes, total)
    tracker = tracker_wilson(successes, total)
    research = wilson_interval(successes, total)

    if total == 0:
        assert signal == (None, None)
        assert tracker is None
        assert research is None
        return

    assert tracker is not None and research is not None
    assert signal[0] == pytest.approx(tracker[0], abs=0.0001)
    assert signal[1] == pytest.approx(tracker[1], abs=0.0001)
    assert signal[0] == pytest.approx(research[0], abs=0.0001)
    assert signal[1] == pytest.approx(research[1], abs=0.0001)
