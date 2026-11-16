"""T-3641 (live Sunday 15 Nov 2026 10:30-10:48 IST: 'kite_margins_read status=SESSION_INVALID' and 'GET /kite/margins
answered 503' every 30-90 s): off-market a held SESSION_INVALID is one "Kite login needed" state. No Kite call until a
login; the last good margins are served labelled with their own time. Mocked Kite, fixed IST clock (shared.session
decides the watched hours), no network, no credentials beyond fixture strings."""
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

CORE_ROOT = Path(__file__).resolve().parents[2]
if str(CORE_ROOT) not in sys.path:
    sys.path.append(str(CORE_ROOT))

from src.services import broker_positions as bp  # noqa: E402
from src.services import margins_service as ms  # noqa: E402
from src.services import market_state_service as mss  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
SUNDAY = datetime(2026, 11, 15, 10, 30, tzinfo=IST)     # the live report: a weekend, off-market
GOOD = {"status": "success", "data": {"available": {"opening_balance": 1000.0, "live_balance": 900.0,
                                                    "collateral": 0.0}}}


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    token = {"value": "token-a"}
    monkeypatch.setattr(bp.kite_auth_service, "_read_env",
                        lambda key: token["value"] if "ACCESS_TOKEN" in key else "key")
    monkeypatch.setattr(bp, "_kite_wait", lambda family: None)
    monkeypatch.setattr(mss, "ist_now", lambda now=None: SUNDAY)
    ms.clear_cache()
    yield token
    ms.clear_cache()


def kite(calls, status=200):
    def respond(request):
        calls.append(request.url.path)
        if status != 200:
            return httpx.Response(status, json={"status": "error", "error_type": "TokenException"})
        return httpx.Response(200, json=GOOD)
    return httpx.Client(transport=httpx.MockTransport(respond))


def test_the_fixed_clock_is_off_market():
    assert ms._off_market() is True


def test_off_market_an_invalid_session_makes_no_more_kite_calls_and_serves_the_last_good_labelled(monkeypatch):
    """Old: every read past 10 s started one more Kite read with the rejected token (one warning + 503 each)."""
    started, calls, clock = [], [], [0.0]
    monkeypatch.setattr(ms, "_spawn", lambda fn: (started.append(fn), fn()))
    first = ms.margins(kite(calls), now=lambda: clock[0])
    clock[0] += 60
    ms.margins(kite(calls, status=403), now=lambda: clock[0])   # served at once; its refresh meets the expired session
    assert len(calls) == 2
    for _ in range(10):                                          # the open pages' polls, 30-90 s apart
        clock[0] += 45
        answer = ms.margins(kite(calls, status=403), now=lambda: clock[0])
        assert answer["kite_login_needed"] is True
        assert answer["opening_balance"] == 1000.0 and answer["fetched_at"] == first["fetched_at"]
    assert len(calls) == 2 and len(started) == 1                 # no Kite call, no retry until a login


def test_off_market_with_no_good_answer_the_code_is_said_without_calling_kite(monkeypatch):
    monkeypatch.setattr(ms, "_spawn", lambda fn: fn())
    calls, clock = [], [0.0]
    with pytest.raises(ms.MarginsError):
        ms.margins(kite(calls, status=403), now=lambda: clock[0])
    for _ in range(5):
        clock[0] += 45
        with pytest.raises(ms.MarginsError) as error:
            ms.margins(kite(calls, status=403), now=lambda: clock[0])
        assert error.value.code == "SESSION_INVALID"
    assert len(calls) == 1


def test_a_login_ends_the_login_needed_state_at_once(isolated, monkeypatch):
    monkeypatch.setattr(ms, "_spawn", lambda fn: fn())
    calls, clock = [], [0.0]
    with pytest.raises(ms.MarginsError):
        ms.margins(kite(calls, status=403), now=lambda: clock[0])
    isolated["value"] = "token-b"                                # the owner logs in: a new access token
    answer = ms.margins(kite(calls), now=lambda: clock[0])
    assert answer["opening_balance"] == 1000.0 and "kite_login_needed" not in answer
    assert len(calls) == 2


def test_in_the_watched_hours_the_held_failure_is_still_retried(monkeypatch):
    monkeypatch.setattr(ms, "_off_market", lambda: False)
    started, calls, clock = [], [], [0.0]
    monkeypatch.setattr(ms, "_spawn", started.append)
    with pytest.raises(ms.MarginsError):
        ms.margins(kite(calls, status=403), now=lambda: clock[0])
    clock[0] += 30
    with pytest.raises(ms.MarginsError):
        ms.margins(kite(calls, status=403), now=lambda: clock[0])
    assert len(started) == 1
