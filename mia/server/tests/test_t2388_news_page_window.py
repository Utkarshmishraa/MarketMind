"""T-2388 / T-2299: /news (0.8-0.9 s): a page older than 120 s waited for AIAD although AIAD ingests news once per
15-minute run. SIMULATED AIAD page; fixed SWR clock."""
from __future__ import annotations

import time

import pytest

from src.core.swr import SWRCache
from src.services import news_reader
from tests.test_t1693_read_caches import SLOW, Clock, _aiad_page, _join, stored  # noqa: F401 - fixture

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time (as T-1693); the release gate runs it serially


def test_a_news_page_one_aiad_run_old_is_served_at_once(monkeypatch, stored):  # noqa: F811
    """Old code (stale window 120 s): the read 5 minutes after the last one waited for AIAD (SLOW)."""
    _page, calls = _aiad_page(monkeypatch)
    clock = Clock()
    monkeypatch.setattr(news_reader, "_PAGES", SWRCache("aiad-news", news_reader._load_page, news_reader.PAGE_FRESH_SECONDS,
                                                        news_reader.PAGE_STALE_SECONDS, clock=clock))
    news_reader.list_news("ALL", False, True, 1, 0, 20, False)
    clock.t += 300
    started = time.monotonic()
    out = news_reader.list_news("ALL", False, True, 1, 0, 20, False)
    assert time.monotonic() - started < SLOW / 2 and out["items"]
    _join("aiad-news")
    assert len(calls) == 2
