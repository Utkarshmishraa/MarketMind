"""T-3209 (perf probe: the News page's live-prices read 0.2-0.75 s): the recorded-close read of each stock with no close
quote made a new HTTP client per symbol (``httpx.get``: a CA-bundle load, ~35 ms of CPU holding the GIL, T-2996), up to
25 in a row. Now every recorded read goes through the process's one shared client. Counted calls, fixed clock."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest

from src.core import http_clients
from src.services import kite_auth_service as auth
from src.services import live_prices_service as lp

IST = timezone(timedelta(hours=5, minutes=30))
FINAL = datetime(2026, 10, 23, 16, 0, tzinfo=IST)


def test_recorded_closes_use_one_shared_client_never_a_new_one_per_symbol(monkeypatch):
    monkeypatch.setattr(lp, "_DAY_CLOSE", {"final": FINAL, "quotes": {}, "asked": set(), "recorded": {}})
    monkeypatch.setattr(lp, "_DAY_CLOSE_FAILURES", auth.FailureMemory())
    monkeypatch.setattr(lp.httpx, "get", lambda *a, **k: pytest.fail("a new client per symbol"))
    asked, made = [], []

    def get(url, params=None, headers=None, timeout=None):
        asked.append(params["symbol"])
        days = [["2026-10-22T00:00:00+05:30", 98, 101, 97, 100.0, 5], ["2026-10-23T00:00:00+05:30", 100, 104, 99, 102.0, 7]]
        return httpx.Response(200, json={"provider": "RECORDED", "bars": {"day": days}}, request=httpx.Request("GET", url))

    def shared(name, timeout):
        made.append(name)
        return SimpleNamespace(get=get)
    monkeypatch.setattr(http_clients, "shared", shared)
    symbols = [f"S{i}" for i in range(60)]   # T-4287: every stock of one page's read is looked up (old limit: 25)
    quotes, errors = lp._recorded_quotes({s: [f"NSE:{s}"] for s in symbols}, {}, FINAL)
    assert errors == [] and sorted(asked) == sorted(symbols)
    assert set(made) == {"market-data-recorded"}           # the one shared client, asked for by name
    assert quotes["NSE:S3"]["last_price"] == 102.0 and quotes["NSE:S3"]["ohlc"]["close"] == 100.0
