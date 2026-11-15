"""T-3478 (live 13-14 Nov 00:00-08:00 IST: 'Ops board recorder failed: ConnectTimeout' 8-15 times an hour while the
broker answered its own reads): every failed read of the broker's session checks logged a warning. Now one warning when
the outage starts, the failed reads counted, and one line with the count when the checks answer again; each read still
hands the board its reason. SIMULATED recorder; no network."""
from __future__ import annotations

import asyncio

from ideas import ops_board


class Recorder:
    def __init__(self):
        self.fail = True

    async def __call__(self):
        if self.fail:
            raise TimeoutError("connect")
        return {"checks": []}


def _board(recorder):
    async def status_get():
        return {}
    return ops_board.OpsBoard(status_get=status_get, summary=dict, store=None, aiad_cfg=lambda: ("", ""),
                              recorder=recorder)


def test_an_outage_logs_one_warning_and_one_recovery_line_with_the_count(caplog):
    recorder = Recorder()
    board = _board(recorder)
    with caplog.at_level("INFO", logger="ideas.ops_board"):
        failed = [asyncio.run(board._read_recorder()) for _ in range(5)]
        recorder.fail = False
        good = asyncio.run(board._read_recorder())
        again = asyncio.run(board._read_recorder())
    assert all(f == (None, "TimeoutError") for f in failed)                 # the board still hears every reason
    assert good == ({"checks": []}, None) and again == good
    warnings = [r.getMessage() for r in caplog.records if "ops_board_recorder_failed" in r.getMessage()]
    assert warnings == ["ops_board_recorder_failed error=TimeoutError"]     # old code: 5 lines
    recovered = [r.getMessage() for r in caplog.records if "ops_board_recorder_recovered" in r.getMessage()]
    assert recovered == ["ops_board_recorder_recovered failed_reads=5 error=TimeoutError"]


def test_a_second_outage_warns_again(caplog):
    recorder = Recorder()
    board = _board(recorder)
    with caplog.at_level("INFO", logger="ideas.ops_board"):
        asyncio.run(board._read_recorder())
        recorder.fail = False
        asyncio.run(board._read_recorder())
        recorder.fail = True
        asyncio.run(board._read_recorder())
    warnings = [r for r in caplog.records if "ops_board_recorder_failed" in r.getMessage()]
    assert len(warnings) == 2
