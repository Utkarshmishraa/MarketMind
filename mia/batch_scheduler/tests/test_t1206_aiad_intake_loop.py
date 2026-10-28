"""T-1206: the jobs loop asks AIAD for its knowledge intake at the batches.yaml cadence (every 2 min 08:45-15:45 on a
session day, every 30 min otherwise, schedule anchors); AI off (the ai service not running) is skipped and logged once,
never an incident. Old code: no loop action and no AIAD route, so nothing ran the intake under Docker (the WSL timers
were deleted). Fixed clocks; SIMULATED AIAD answers."""
from __future__ import annotations

from datetime import datetime, time, timedelta

import httpx
import pytest

from batch_scheduler import aiad_intake, loop
from batch_scheduler.loop import IST, LoopState, aiad_intake_event, due_actions

THU = datetime(2026, 10, 15, tzinfo=IST)       # a trading day
SAT = datetime(2026, 10, 17, tzinfo=IST)


def _starts(day: datetime, start: tuple[int, int], minutes: int) -> list[str]:
    state, out = LoopState(), []
    first = day.replace(hour=start[0], minute=start[1])
    for m in range(minutes):
        now = first + timedelta(minutes=m)
        if "aiad_intake" in due_actions(now, state):
            out.append(now.strftime("%H:%M"))
    return out


def test_the_cadence_comes_from_batches_yaml_anchors():
    day = loop.SCHEDULE.on(THU.date())
    assert day.aiad_window == (time(8, 45), time(15, 45))
    assert (loop.SCHEDULE.aiad_session_minutes, loop.SCHEDULE.aiad_other_minutes) == (2, 30)


def test_every_two_minutes_in_session_and_every_thirty_outside_or_on_a_weekend():
    assert _starts(THU, (10, 0), 10) == ["10:00", "10:02", "10:04", "10:06", "10:08"]
    assert _starts(THU, (20, 0), 61) == ["20:00", "20:30", "21:00"]
    assert _starts(SAT, (10, 0), 61) == ["10:00", "10:30", "11:00"]


def test_ai_off_is_logged_once_until_ai_answers_again():
    state = LoopState()
    assert aiad_intake_event(state, aiad_intake.AI_OFF) == ("scheduler_action_skipped",
                                                            {"action": "aiad_intake", "reason": "ai_off"})
    assert aiad_intake_event(state, aiad_intake.AI_OFF) is None
    assert aiad_intake_event(state, 0) == ("scheduler_action_finished", {"action": "aiad_intake", "exit": 0})
    assert aiad_intake_event(state, aiad_intake.AI_OFF)[0] == "scheduler_action_skipped"


@pytest.fixture
def token(monkeypatch, tmp_path):
    path = tmp_path / "client-token"
    path.write_text("SIMULATED-token\n", encoding="utf-8")
    monkeypatch.delenv("AIAD_CLIENT_TOKEN", raising=False)
    monkeypatch.delenv("AIAD_CLIENT_TOKEN_FILE", raising=False)    # the validation's variable stays unset (T-1540)
    monkeypatch.setenv(aiad_intake.TOKEN_FILE_ENV, str(path))
    monkeypatch.setenv("AIAD_URL", "http://ai:8766")


def test_the_request_posts_with_the_token_and_reports_the_run(token):
    seen = []

    def handler(request):
        seen.append((request.method, str(request.url), request.headers.get("authorization")))
        return httpx.Response(200, json={"status": "OK", "observed": 4, "indexed": 2})
    assert aiad_intake.run(httpx.MockTransport(handler)) == (0, {"status": "OK", "observed": 4, "indexed": 2})
    assert seen == [("POST", "http://ai:8766/v1/knowledge/intake", "Bearer SIMULATED-token")]


@pytest.mark.parametrize("error", [httpx.ConnectError("SIMULATED refused"), httpx.ConnectError("Name or service not known")])
def test_ai_off_is_its_own_exit_code(token, error):
    def handler(request):
        raise error
    assert aiad_intake.run(httpx.MockTransport(handler))[0] == aiad_intake.AI_OFF


def test_a_run_already_going_is_not_a_failure_and_other_errors_are(token):
    assert aiad_intake.run(httpx.MockTransport(lambda r: httpx.Response(409, json={})))[0] == 0
    assert aiad_intake.run(httpx.MockTransport(lambda r: httpx.Response(401, json={})))[0] == 1


def test_no_token_never_calls_aiad(monkeypatch):
    monkeypatch.delenv("AIAD_CLIENT_TOKEN", raising=False)
    monkeypatch.delenv(aiad_intake.TOKEN_FILE_ENV, raising=False)
    code, out = aiad_intake.run(httpx.MockTransport(lambda r: (_ for _ in ()).throw(AssertionError("called"))))
    assert code == 1 and out["status"] == "UNCONFIGURED"
