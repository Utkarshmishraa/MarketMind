"""T-3807 review of 17 Nov 2026 (S5): the owner-line id test ran a pattern that backtracked cubically (800 chars 0.87 s,
2,000 chars ~14 s) under the console handler's lock, blocking every logging thread. A 2,000-char adversarial value is
now decided in milliseconds. Wall-clock bound: timing-marked (tests/ops/test_t1709_timing_marker.py)."""
import time

import pytest

from shared.observability.console_text import is_id, plain_value

pytestmark = pytest.mark.timing


@pytest.mark.parametrize("value", [
    "a:" + "12345" * 400 + "!",           # the old pattern backtracked cubically on this
    "a:" + "1" * 190 + "!",               # the longest value still tested as an id
    "0123456789abcdef" * 125,
])
def test_the_id_test_is_linear_on_an_adversarial_value(value):
    started = time.perf_counter()
    for _ in range(20):
        is_id(value)
        plain_value("detail", value)
    assert time.perf_counter() - started < 0.5
