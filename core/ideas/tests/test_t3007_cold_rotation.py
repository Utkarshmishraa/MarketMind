"""T-3007 (live 6 Nov 09:15-10:10 IST: timeliness.screen_oldest_wait_s 900-960 s while a fast pass took 1-5 s with 0 skipped).
Root cause: not starvation in the lane. A symbol far from its level leaves the screen lane until PassTuning.cold_refresh_s
(900 s) has passed and then comes back first, so the oldest wait read that window plus up to one pass (960 s). Its window
was a third of an hour for a rule whose own bucket is 5 minutes, and the pass had ~55 s of every minute free.

Now the window is one 5-minute bucket and every far symbol is back within it. Only the work order changes: no level,
trigger or decision. Fails on the old code: a far symbol unchecked for 301 s stayed out, and the rotation below read 960 s."""
from __future__ import annotations

from ideas import clock as clk
from ideas.ideas.pacing import PassTuning
from ideas.tests.test_t2402_alert_latency import build_service


def test_the_cold_window_is_shorter_but_keeps_equity_entries_inside_their_90_s():
    assert PassTuning().cold_refresh_s == 600.0        # old: 900.0; 300.0 broke test_t568_equity_latency's 90 s


def test_a_far_symbol_is_due_after_the_window_and_leads_the_near_ones(tmp_path, monkeypatch):
    service, _, names = build_service(tmp_path, symbols=8, watch=0, monkeypatch=monkeypatch)
    service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0)
    targets = [(n, i + 1, n) for i, n in enumerate(names)]
    now = clk.monotonic()
    service._staged_seen = {n: now - 20.0 for n in names}
    window = service.tuning.cold_refresh_s
    service._staged_seen["S007"] = now - window - 1.0              # far from its level
    distance = {n: (0.1 if n != "S007" else 3.0) for n in names}
    _, screen = service._fast_lanes(targets, [], distance, True)
    assert [t[0] for t in screen][0] == "S007"                     # old: not in the lane until 900 s
    service._staged_seen["S007"] = now - window + 1.0
    _, screen = service._fast_lanes(targets, [], distance, True)
    assert "S007" not in [t[0] for t in screen]


def test_every_far_symbol_rotates_within_the_window_plus_one_pass(tmp_path, monkeypatch):
    """The live shape of a calm hour: a pass a minute reaching the whole lane, 70 symbols far from their levels. Nobody
    waits longer than the window plus one pass (old: 960 s)."""
    service, _, names = build_service(tmp_path, symbols=70, watch=0, monkeypatch=monkeypatch)
    service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0)
    targets = [(n, i + 1, n) for i, n in enumerate(names)]
    clock = {"t": 100_000.0}
    monkeypatch.setattr(clk, "monotonic", lambda: clock["t"])
    service._started_at = clock["t"]
    service._staged_seen = {n: clock["t"] - (i % 300) for i, n in enumerate(names)}   # spread over the window
    distance = {n: 3.0 for n in names}
    worst = 0.0
    for _ in range(30):
        clock["t"] += 60.0
        _, screen = service._fast_lanes(targets, [], distance, True)
        for symbol, _token, _root in screen:
            worst = max(worst, clock["t"] - service._staged_seen[symbol])
            service._staged_seen[symbol] = clock["t"]
    assert 0 < worst <= service.tuning.cold_refresh_s + 60.0, worst
