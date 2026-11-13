"""T-2474 (live 30 Oct 21:17, after a deploy restarted the stack following the night rest): System > Health showed
'Act now · Down: Live signals' while the collector rested on purpose, and 'AI Ready' while the night rest had stopped
the local model runtime. Root cause: the operations board judged services without the rest cycle's state. Now the
board reads the rest markers the host watchdog keeps in its state file (the read-only watchdog folder decisions already
mounts) and times them only through shared.session. Fixed clocks; a temporary watchdog folder."""
import json
from datetime import datetime, timedelta, timezone

import pytest

import shared.session
from ideas import ops_board
from shared import collector_state
from ideas.tests.test_t1216_ops_board import STATUS, ai_down, card, store, summary_with  # noqa: F401 - fixture

IST = shared.session.IST
FRI_NIGHT = datetime(2026, 10, 30, 21, 17, tzinfo=IST)     # Fri 30 Oct, after the close and the night rest
SAT_MORNING = datetime(2026, 10, 31, 10, 0, tzinfo=IST)
MON_EARLY = datetime(2026, 11, 2, 7, 0, tzinfo=IST)        # before the pre-open of Mon 2 Nov
MON_SESSION = datetime(2026, 11, 2, 10, 30, tzinfo=IST)


def folder(tmp_path, rest):
    (tmp_path / "state.json").write_text(json.dumps({"containers": {}, "rest": rest}), encoding="utf-8")
    return tmp_path


def test_the_calendar_days_used_here_are_what_the_tests_assume():
    sched = shared.session.load()
    assert sched.day_state(FRI_NIGHT.date()) == shared.session.OPEN
    assert sched.day_state(MON_SESSION.date()) == shared.session.OPEN


def test_a_collector_rested_after_todays_work_is_resting_off_market(tmp_path):
    d = folder(tmp_path, {"collector_rested_session": "2026-10-30", "collector_rest_confirmed": "2026-10-30"})
    rest = collector_state.night_rest(FRI_NIGHT, state_dir=d)
    assert rest == {"collector": True, "stack": False, "session": "2026-10-30", "should_run": False}


def test_the_whole_night_rest_rests_the_collector_and_the_ai_runtime(tmp_path):
    d = folder(tmp_path, {"rested_session": "2026-10-30", "collector_rested_session": "2026-10-30", "collector_rest_confirmed": "2026-10-30"})
    assert collector_state.night_rest(FRI_NIGHT, state_dir=d)["stack"] is True
    assert collector_state.night_rest(SAT_MORNING, state_dir=d) == {"collector": True, "stack": True,
                                                             "session": "2026-10-30", "should_run": False}
    assert collector_state.night_rest(MON_EARLY, state_dir=d)["collector"] is True   # until the next pre-open


def test_from_the_pre_open_everything_should_run_so_nothing_reads_as_resting(tmp_path):
    d = folder(tmp_path, {"rested_session": "2026-10-30", "collector_rested_session": "2026-10-30", "collector_rest_confirmed": "2026-10-30"})
    rest = collector_state.night_rest(MON_SESSION, state_dir=d)
    assert rest["collector"] is False and rest["stack"] is False and rest["should_run"] is True


def test_an_older_marker_or_no_state_file_is_not_resting(tmp_path):
    d = folder(tmp_path, {"collector_rested_session": "2026-10-29", "collector_rest_confirmed": "2026-10-29"})
    assert collector_state.night_rest(FRI_NIGHT, state_dir=d)["collector"] is False
    assert collector_state.night_rest(FRI_NIGHT, state_dir=tmp_path / "missing")["collector"] is False
    (tmp_path / "state.json").write_text("not json", encoding="utf-8")
    assert collector_state.night_rest(FRI_NIGHT, state_dir=tmp_path)["collector"] is False


def make(store, rest, http_get=ai_down):
    async def status_get():
        return STATUS
    now = FRI_NIGHT.astimezone(timezone.utc)
    return ops_board.OpsBoard(status_get=status_get, summary=summary_with({}), store=store,
                              aiad_cfg=lambda: ("http://ai:8766", "tok"), http_get=http_get, ttl=10.0,
                              monotonic=lambda: 0.0, now=lambda: now, rest=lambda at: rest)


@pytest.mark.asyncio
async def test_a_resting_collector_card_says_so_and_never_makes_the_board_fault(store):
    resting = {"collector": True, "stack": True, "session": "2026-10-30", "should_run": False}
    board = await make(store, resting).get()
    signals = card(board, "collector")
    assert signals["resting"] is True and signals["message"] == ops_board.COLLECTOR_REST_MESSAGE
    assert signals["health"] != "FAULT" and "collector" not in [c["id"] for c in board["header"]["causes"]]
    assert board["header"]["night_rest"] == resting


@pytest.mark.asyncio
async def test_without_a_rest_a_silent_collector_is_still_down(store):
    board = await make(store, {"collector": False, "stack": False, "session": None, "should_run": True}).get()
    assert "resting" not in card(board, "collector")


def test_apply_rest_turns_only_a_not_answering_collector_into_resting():
    cards = [{"id": "collector", "health": "FAULT"}, {"id": "broker", "health": "FAULT"}]
    ops_board.apply_rest(cards, {"collector": True})
    assert cards[0]["resting"] is True and cards[1] == {"id": "broker", "health": "FAULT"}
    running = [{"id": "collector", "health": "OK"}]
    ops_board.apply_rest(running, {"collector": True})
    assert "resting" not in running[0]


@pytest.mark.asyncio
async def test_aiad_answering_without_its_model_runtime_is_not_ready(store):
    async def up(url, headers, timeout):
        return 200, {"runtime": {"state": "NO_RUNTIME", "runtime_reachable": False, "text_ready": False,
                                 "loaded": [], "gpus": []}}
    board = await make(store, {"collector": False, "stack": False}, up).get()
    assert card(board, "ai")["health"] == "WARN" and board["ai"]["runtime"]["runtime_reachable"] is False
