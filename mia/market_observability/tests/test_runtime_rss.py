"""T-439 (03 V15 part): /api/runtime reports resident memory on Linux from /proc/self/statm."""
import os

import pytest

from market_observability.client import linux_rss_bytes


@pytest.mark.skipif(not os.path.exists("/proc/self/statm"), reason="Linux only")
def test_linux_rss_is_a_positive_int():
    rss = linux_rss_bytes()
    assert isinstance(rss, int) and rss > 0


def test_unreadable_or_odd_statm_is_none(tmp_path):
    assert linux_rss_bytes(str(tmp_path / "missing")) is None
    (tmp_path / "statm").write_text("garbage", encoding="ascii")
    assert linux_rss_bytes(str(tmp_path / "statm")) is None
