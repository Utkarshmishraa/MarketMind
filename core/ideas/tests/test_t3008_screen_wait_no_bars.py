"""T-3008 (5 Nov 2026 idea_late_entry log lines: screen_oldest_wait_s 12663.9 at 12:47, 19739.7 at 14:45, 19861.5 at
14:46 IST, i.e. one second per second since the start): the fast pass's screen lane marked a symbol checked only when
it had 1-minute bars and a prior day, so a symbol it reached every pass but could not decide on stayed 'unchecked'
forever and the gauge measured the uptime, not starvation. Now a reached symbol is marked checked either way and
counted (fast_no_bars / fast_no_prior_day). Fixture bars (fake_kite), fixed clock, no Kite, no network. Fails on the
old code."""
from __future__ import annotations

import asyncio
from datetime import timezone

from ideas.ideas.pacing import PassTuning
from ideas.tests.fake_kite import SESSION, at_ist, build_service

UTC = timezone.utc


def test_a_reached_symbol_without_bars_counts_as_checked(tmp_path, monkeypatch):
    service, kite, names = build_service(tmp_path, symbols=12, watch=2, scale=100.0, monkeypatch=monkeypatch)
    service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0)
    empty = names[5]                                  # token 6: its history answers with no 1-minute bar
    kite.prices = {empty: 100.6, names[6]: 100.6}     # both near the level: in the screen lane every pass
    real = kite.bars
    kite.bars = lambda token, interval, start, end: [] if token == 6 and interval == "1m" else \
        real(token, interval, start, end)
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert empty in service._staged_seen              # old: never marked, its wait grew with the uptime
    view = service.state["timeliness"]
    assert view["fast_no_bars"] == 1 and view["fast_no_prior_day"] == 0
    # the service has run an hour: the next pass's gauge is the wait since that check, not the uptime
    service._started_at -= 3600.0
    service._staged_seen = {s: seen for s, seen in service._staged_seen.items() if s in (empty, names[6])}
    service._shortlist = ()
    monkeypatch.setattr(service, "_fast_lanes", _only(service._fast_lanes, {empty, names[6]}))
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:01").astimezone(UTC)))
    assert service.state["timeliness"]["screen_oldest_wait_s"] < 600.0   # old: 3600 s + (never checked)


def _only(real, keep: set[str]):
    """The real lane split, with the screen lane cut to ``keep`` (the two near symbols of this test)."""
    def lanes(targets, *args, **kwargs):
        armed, screen = real(targets, *args, **kwargs)
        return armed, [t for t in screen if t[0] in keep]
    return lanes
