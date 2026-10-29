"""T-1753: the backtest engine and the staged replay sum each session's volume slots once per series.

Old code: for every session of a series, ``engine._volume_profile`` (and ``staged_replay.run``) flattened the bars of the
earlier ``relative_volume.sessions`` sessions, ``profile_for`` regrouped them by session (an IST conversion per bar) and
re-hashed every earlier session's bar tuple for the slot cache. ``rvol.SessionProfiles`` keeps the series grouped and
the slot totals per session for one run. rvol.py and engine.py are in the backtest fingerprint, so every result must be
identical: the old functions are kept here verbatim and compared on many SIMULATED series (several symbols, 1- and
5-minute bars, missing bars, zero-volume sessions, holidays and weekends, every window setting)."""
from __future__ import annotations

import pickle
import random
from datetime import date, datetime, timedelta

import pytest

from orchestrator.ideas import rvol
from orchestrator.ideas.rvol import SessionProfiles, profile_for
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.simulate import by_session
from replay_lab.backtest import engine

HOLIDAYS = {date(2026, 10, 2), date(2026, 10, 21), date(2026, 11, 10)}
PARAMS = [{"relative_volume": {"sessions": n, "min_sessions": m}} for n in (1, 3, 5, 7, 20) for m in (0, 1, 3, 5)]
PARAMS += [{}, {"relative_volume": {"sessions": 0, "min_sessions": 3}}, {"relative_volume": {"sessions": 5}},
           {"relative_volume": {"min_sessions": 3}}, {"relative_volume": {"sessions": -2, "min_sessions": 1}},
           {"relative_volume": {"sessions": "5", "min_sessions": "3"}}, {"relative_volume": None}]


def _series(seed: int, minutes: int, days: int = 30) -> list[Bar]:
    rnd, out, day = random.Random(seed), [], date(2026, 9, 21)
    for _ in range(days):
        day += timedelta(days=1)
        while day.weekday() >= 5 or day in HOLIDAYS:
            day += timedelta(days=1)
        if rnd.random() < 0.05:
            continue   # a session missing from the archive
        quiet = rnd.random() < 0.08   # a session with no volume at all (index-like series)
        start = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
        for i in range(375 // minutes):
            if rnd.random() < 0.07:
                continue   # a missing bar
            volume = 0.0 if quiet or rnd.random() < 0.03 else round(rnd.uniform(10, 5000) * (1 + (i % 7) / 3), 2)
            out.append(Bar(start + timedelta(minutes=minutes * i), 100.0, 101.0, 99.0, 100.5, volume))
    return out


def _old_engine_profile(sessions_bars, sessions, session, params):
    """``engine._volume_profile`` before T-1753, verbatim."""
    n = int((params.get("relative_volume") or {}).get("sessions") or 0)
    from bisect import bisect_left
    k = bisect_left(sessions, session)
    earlier = sessions[max(0, k - n):k] if n > 0 else []
    return profile_for([b for s in earlier for b in sessions_bars[s]], session, params)


def _old_replay_profile(minutes, session, params):
    """``staged_replay.run``'s profile before T-1753, verbatim."""
    keep = int((params.get("relative_volume") or {}).get("sessions") or 0)
    days = set(sorted({b.session for b in minutes if b.session < session})[-keep:]) if keep > 0 else set()
    return profile_for([b for b in minutes if b.session in days], session, params)


def _exact(profile):
    """Every byte of a result, dict order included."""
    return pickle.dumps(None if profile is None
                        else (profile.slot_minutes, list(profile.avg.items()), profile.sessions, profile.min_sessions))


@pytest.fixture(autouse=True)
def _fresh_cache():
    rvol._session_slots.cache_clear()
    yield
    rvol._session_slots.cache_clear()


@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("minutes", (1, 5))
def test_results_are_byte_identical_to_the_old_engine_and_replay(seed, minutes):
    bars = _series(seed, minutes)
    sessions_bars = by_session(bars)
    sessions = sorted(sessions_bars)
    asked = sessions + [sessions[-1] + timedelta(days=3), date(2026, 9, 1)]   # a day after the series, one before it
    known = 0
    for params in PARAMS:
        profiles = SessionProfiles(sessions_bars, params, sessions)
        replay = SessionProfiles(by_session(bars), params)
        for session in asked:
            want = _exact(_old_engine_profile(sessions_bars, sessions, session, params))
            assert _exact(engine._volume_profile(sessions_bars, sessions, session, params, profiles)) == want
            assert _exact(engine._volume_profile(sessions_bars, sessions, session, params)) == want
            assert _exact(replay.profile(session)) == _exact(_old_replay_profile(bars, session, params)) == want
            known += want != _exact(None)
    assert known > 100   # the comparison covered real profiles, not only unknowns


def test_a_backtest_run_regroups_nothing_and_sums_each_session_once(monkeypatch):
    """Old code: one regrouping of the earlier bars and ``sessions`` slot-cache lookups (a hash of every earlier bar)
    per session of the run: here 29 regroupings and ~140 lookups."""
    bars = _series(7, 5)
    sessions_bars = by_session(bars)
    sessions = sorted(sessions_bars)
    params = {"relative_volume": {"sessions": 5, "min_sessions": 3}}
    calls = {"group": 0, "lookup": 0, "slot": 0}
    real_group, real_slot = rvol._by_session, rvol.slot_of
    monkeypatch.setattr(rvol, "_by_session", lambda h: calls.__setitem__("group", calls["group"] + 1) or real_group(h))
    monkeypatch.setattr(rvol, "_session_slots", lambda *a: calls.__setitem__("lookup", calls["lookup"] + 1))
    monkeypatch.setattr(rvol, "slot_of", lambda ts, m: calls.__setitem__("slot", calls["slot"] + 1) or real_slot(ts, m))
    profiles = SessionProfiles(sessions_bars, params, sessions)
    got = [engine._volume_profile(sessions_bars, sessions, s, params, profiles) for s in sessions]
    assert any(p is not None for p in got)
    assert calls["group"] == 0 and calls["lookup"] == 0
    used = sum(1 for b in bars if b.session < sessions[-1] and any(b.volume > 0 for b in sessions_bars[b.session]))
    assert calls["slot"] == used   # every bar of an earlier session converted to its slot exactly once


def test_the_engine_loops_hand_one_profile_holder_per_series():
    source = open(engine.__file__, encoding="utf-8").read()
    assert source.count("profiles = SessionProfiles(sessions_bars, ctx.params, sessions)") == 2
    assert source.count("_volume_profile(sessions_bars, sessions, session, ctx.params, profiles)") == 2
