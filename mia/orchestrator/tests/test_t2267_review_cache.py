"""T-2267 (live 29 Oct in session: idea review p50 2.3 s): the review's one Kite history read queued on the shared 2/s
history limiter behind the ideas passes, although the passes already held the same bars of that instrument. The review
now takes them from the passes' bar cache first (no Kite call, the one queue unchanged); a cache a little behind is
shown as "bars as of HH:MM"; nothing cached (or too far behind) reads history exactly once, as before.
SIMULATED bars, fixed clock (no Kite, no orders)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from orchestrator import clock as clk
from orchestrator.ideas.barcache import completed_end
from orchestrator.ideas.lifecycle import Idea
from orchestrator.ideas.series import IST, Bar
from orchestrator.tests.test_t236_session_outcomes import CONTRACT, DAY
from orchestrator.tests.test_t566_inbox_diet import client  # noqa: F401  (fixture)

TOKEN = CONTRACT["instrument_token"]
SERIES_START = datetime.combine(DAY, datetime.strptime("09:15", "%H:%M").time(), IST)


def at(hms: str) -> datetime:
    return datetime.combine(DAY, datetime.strptime(hms, "%H:%M:%S").time(), IST)


def day_bars(until: str) -> list[Bar]:
    """SIMULATED closed 5m bars of the contract from 09:15 up to the bar opening at ``until``."""
    out, ts, i = [], SERIES_START, 0
    while ts <= at(until + ":00"):
        close = 5.0 + 0.05 * (i % 7) - 0.03 * (i % 3)
        out.append(Bar(ts=ts, open=5.0, high=max(5.0, close) + 0.2, low=min(5.0, close) - 0.9, close=close, volume=10 + i))
        ts, i = ts + timedelta(minutes=5), i + 1
    return out


def add_idea(store, idea_id: str) -> None:
    idea = Idea(idea_id=idea_id, kind="OPTION", symbol="X", side="BUY", family="STAGED_BREAKOUT", horizon="OPTION",
                entry=5.1, entry_at=at("10:00:00"), stop=4.2, targets=[6.0, 6.5, 7.2], reasons=["t"],
                opened_session=DAY, contract=dict(CONTRACT), status="CLOSED")
    idea.emit("ACTIVATED", at("10:20:00"), 5.1, stop=4.2, targets=[6.0, 6.5, 7.2], reasons=["t"])
    idea.emit("STOP_HIT", at("10:40:00"), 4.2, targets_hit=0, return_pct=-17.6)
    store.save_ideas([idea])


def cache_as_a_pass_would(service, now: datetime, until: str) -> None:
    """What the slow option lane's ``_bars`` leaves behind after its read at ``now``."""
    window = (SERIES_START, completed_end("5m", now))
    service.cache.merge(TOKEN, "5m", SERIES_START, day_bars(until), replace=True)
    service.cache.answered(TOKEN, "5m", SERIES_START, window, now)


@pytest.fixture
def fixed(monkeypatch):
    def set_now(when: datetime) -> None:
        monkeypatch.setattr(clk, "now", lambda tz=timezone.utc: when.astimezone(tz))
    return set_now


def recorder(service, asked: list):
    async def history(token, interval, start, end, *a, **k):
        asked.append((token, interval, start, end))
        return [b for b in day_bars("15:25") if start <= b.ts and b.ts + timedelta(minutes=5) <= end]
    service._history = history


def without_id(body: dict) -> dict:
    return {k: v for k, v in body.items() if k != "idea_id"}


def test_a_cached_review_makes_no_history_call_and_matches_a_fresh_read(client, fixed):  # noqa: F811
    c, store = client
    service = c.app.state.ideas_service
    now = at("11:02:30")
    fixed(now)
    add_idea(store, "CACHED")
    add_idea(store, "FRESH")
    cache_as_a_pass_would(service, now, "10:55")
    asked: list = []
    recorder(service, asked)
    cached = c.get("/api/orchestrator/ideas/CACHED/review")
    assert cached.status_code == 200, cached.text
    assert asked == [], "old code: every review read asked Kite history (queued behind the passes)"
    assert "bars_as_of" not in cached.json() and "cached_bars;dur=" in cached.headers["Server-Timing"]
    service.cache.clear()
    fresh = c.get("/api/orchestrator/ideas/FRESH/review")
    assert fresh.status_code == 200 and len(asked) == 1, "nothing cached: exactly one history read"
    assert asked[0][0] == TOKEN and asked[0][1] == "5m"
    assert without_id(cached.json()) == without_id(fresh.json())
    assert cached.json()["bars_examined"] > 0


def test_a_cache_one_or_two_bars_behind_is_labelled_and_not_kept(client, fixed):  # noqa: F811
    c, store = client
    service = c.app.state.ideas_service
    add_idea(store, "LAG")
    cache_as_a_pass_would(service, at("11:02:30"), "10:55")
    asked: list = []
    recorder(service, asked)
    fixed(at("11:12:30"))      # bars 11:00 and 11:05 have closed; the pass has not read them yet
    lagging = c.get("/api/orchestrator/ideas/LAG/review").json()
    assert asked == []
    assert lagging["bars_as_of"] == "11:00"
    assert any(f.startswith("Bars as of 11:00 IST: the 2 newest closed bars are not in yet") for f in lagging["flags"])
    cache_as_a_pass_would(service, at("11:12:30"), "11:05")   # the pass catches up: the next read is current
    current = c.get("/api/orchestrator/ideas/LAG/review").json()
    assert asked == [] and "bars_as_of" not in current
    assert not any(f.startswith("Bars as of") for f in current["flags"])


def test_a_cache_too_far_behind_reads_history_once(client, fixed):  # noqa: F811
    c, store = client
    service = c.app.state.ideas_service
    add_idea(store, "OLD")
    cache_as_a_pass_would(service, at("11:02:30"), "10:55")
    asked: list = []
    recorder(service, asked)
    fixed(at("11:17:30"))      # three closed bars missing: more than REVIEW_CACHE_MAX_LAG_BARS
    body = c.get("/api/orchestrator/ideas/OLD/review").json()
    assert len(asked) == 1 and "bars_as_of" not in body


def test_held_reports_the_missing_bars_and_refuses_a_series_that_starts_late():
    from orchestrator.ideas.barcache import BarCache
    cache = BarCache()
    now = at("11:02:30")
    cache.merge(TOKEN, "5m", SERIES_START, day_bars("10:55"), replace=True)
    cache.answered(TOKEN, "5m", SERIES_START, (SERIES_START, completed_end("5m", now)), now)
    bars, as_of, missing = cache.held(TOKEN, "5m", at("09:55:00"), now)
    assert missing == 0 and as_of == at("11:00:00") and bars[0].ts == at("09:55:00") and bars[-1].ts == at("10:55:00")
    assert cache.held(TOKEN, "5m", at("11:00:00"), at("11:12:30"))[2] == 2
    assert cache.held(TOKEN, "5m", SERIES_START - timedelta(days=1), now) is None   # series starts after the window
    assert cache.held(TOKEN, "15m", SERIES_START, now) is None
