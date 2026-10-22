"""T-1249: option ideas found hours late or not at all after midday.

Live 21 Oct 2026 (notification_inbox received_at, forensic DB copies): option idea saves every ~15 min 09:42-10:42 IST,
none 10:42-13:12, then catch-up saves of hours-old entries (TATASTEEL entry bar 10:45 saved 13:27). Root cause: one
slow ideas pass had ONE deadline (``slow_budget_s``, 150 s); the urgent equity sweep ran first against it, and the
option underlyings' 5-minute prefetch got only what was left, so unreached candidates waited (LimiterDeadline) and an
old first-qualifying bar was then saved as if it were fresh.

Fix: ``PassTuning.option_budget_share`` reserves the last share of the same bounded pass for the option lane (the
urgent equity sweep stops starting requests before it); every pass records the option lane's reached / skipped
underlyings and its entries' bar-close -> save delay; an entry saved more than ``latency_target_s`` (the T-267
timeliness target) after its bar closed is labelled LATE, never suppressed.
"""
from __future__ import annotations

import asyncio
import logging
import time as real_time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from orchestrator.ideas import service as service_module
from orchestrator.ideas.lifecycle import Idea
from orchestrator.ideas.messages import LATE_DETAIL_KEY, LATE_LABEL, render
from orchestrator.ideas.series import IST
from orchestrator.ideas.service import PassTuning, label_late_entries
from orchestrator.tests.fake_kite import SESSION, at_ist, build_service

UTC = timezone.utc


def _greedy_equity_service(tmp_path, monkeypatch, symbols: int = 12):
    """A slow pass whose urgent equity sweep uses EVERY second it is given (the 21 Oct shape): the fake sweep jumps
    the pass clock past the deadline it was handed. Returns (service, kite, names)."""
    service, kite, names = build_service(tmp_path, symbols=symbols, watch=symbols, scale=100.0, monkeypatch=monkeypatch)
    service.tuning = PassTuning(slow_budget_s=30.0, fast_budget_s=30.0, cycle_sleep_s=1.0, quote_screen=False)
    service.ban_list = None
    offset = [0.0]
    monkeypatch.setattr(service_module, "time",
                        SimpleNamespace(monotonic=lambda: real_time.monotonic() + offset[0], time=real_time.time))
    sweeps = []

    async def greedy_sweep(symbols_, tokens, start, now, deadline, params, sectors):
        sweeps.append(len(symbols_))
        if symbols_:
            offset[0] += max(0.0, deadline - service_module.time.monotonic()) + 0.01   # the whole budget it was given
        return 0
    monkeypatch.setattr(service, "_equity_sweep", greedy_sweep)
    return service, kite, names, sweeps


def _underlying_5m(kite):
    return {r[0] for r in kite.requests if r[1] == "5m" and r[0] < 100_000}


def test_option_lane_budget_an_equity_sweep_that_uses_its_whole_budget_still_lets_every_option_candidate_fetch(
        tmp_path, monkeypatch):
    service, kite, names, sweeps = _greedy_equity_service(tmp_path, monkeypatch)
    asyncio.run(service.slow_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert sweeps and sweeps[0] == len(names)                     # the equity sweep really ran first and used it all
    # every option underlying got its 5m bars in the same pass (old code: none, the deadline was already gone)
    assert _underlying_5m(kite) == set(range(1, len(names) + 1))
    lane = service.state["timeliness"]["slow_option_lane"]
    assert lane["candidates"] == len(names) and lane["reached"] == len(names) and lane["skipped"] == 0


def test_option_lane_budget_keeps_the_pass_bounded(tmp_path, monkeypatch):
    service, _, _, _ = _greedy_equity_service(tmp_path, monkeypatch)
    asyncio.run(service.slow_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    # the equity sweep gave up its reserved slice; the pass as a whole still ends inside slow_budget_s
    assert service.state["timeliness"]["last_slow_pass_seconds"] <= service.tuning.slow_budget_s + 1.0
    assert PassTuning.from_env({"IDEAS_OPTION_BUDGET_SHARE": "0.25"}).option_budget_share == 0.25
    assert PassTuning.from_env({"IDEAS_OPTION_BUDGET_SHARE": "5"}).option_budget_share == 0.9   # equity keeps a share


def test_option_lane_budget_pass_summary_counts_reached_skipped_and_logs_one_line(tmp_path, monkeypatch, caplog):
    service, kite, names, _ = _greedy_equity_service(tmp_path, monkeypatch)
    kite.fail_tokens = {1, 2}                                     # two underlyings fail: not reached this pass
    with caplog.at_level(logging.INFO, logger=service_module.__name__):
        asyncio.run(service.slow_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    lane = service.state["timeliness"]["slow_option_lane"]
    assert (lane["candidates"], lane["reached"], lane["skipped"]) == (len(names), len(names) - 2, 2)
    assert lane["late"] == 0 and lane["entries"] == 0 and lane["max_entry_delay_s"] is None
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("idea_slow_pass ")]
    assert len(lines) == 1
    assert f"option_candidates={len(names)} option_reached={len(names) - 2} option_skipped=2" in lines[0]
    assert "option_late=0" in lines[0]


def _option_idea(bar_close: datetime) -> Idea:
    idea = Idea("t1249", "OPTION", "TATASTEEL", "BUY", "INTRADAY_OPTION", "OPTION", 4.2, bar_close, 3.4,
                [4.8, 5.4], ["T-1249 test"], bar_close.date(),
                contract={"tradingsymbol": "TATASTEEL26OCT170CE", "label": "TATASTEEL 170 CE", "option_type": "CE",
                          "expiry_display": "27 Oct", "strike_display": "170", "lot_size": 5500})
    idea.emit("NEW_IDEA", bar_close, 4.2, stop=3.4, targets=[4.8, 5.4], horizon="OPTION", reasons=["T-1249 test"],
              underlying_invalidation=165.0)
    return idea


def test_option_lane_budget_a_late_entry_is_labelled_late_and_kept():
    close = datetime(2026, 10, 21, 10, 50, tzinfo=IST)            # TATASTEEL: 10:45 bar, closed 10:50
    late, fresh, known = _option_idea(close), _option_idea(close), _option_idea(close)
    on_time = _option_idea(datetime(2026, 10, 21, 13, 26, tzinfo=IST))
    detected = datetime(2026, 10, 21, 13, 27, tzinfo=IST)          # saved 13:27 (live 21 Oct)
    rows = label_late_entries([late, on_time], set(), detected, 90.0)
    assert [r["symbol"] for r in rows] == ["TATASTEEL"] and rows[0]["seconds"] == 9420.0
    mark = late.events[0].detail[LATE_DETAIL_KEY]
    assert mark["target_seconds"] == 90.0 and "157 min after its bar closed" in mark["reason"]
    assert LATE_DETAIL_KEY not in on_time.events[0].detail        # 60 s: inside the target, not late
    # an event already stored is never re-labelled; a past-day event is a replay, not a late live entry
    assert label_late_entries([known], {known.events[0].event_id}, detected, 90.0) == []
    assert label_late_entries([fresh], set(), detected + timedelta(days=1), 90.0) == []
    text = render(late, late.events[0])
    assert text.splitlines()[0].startswith(LATE_LABEL) and "Check the live price" in text
    assert LATE_LABEL not in render(on_time, on_time.events[0])
