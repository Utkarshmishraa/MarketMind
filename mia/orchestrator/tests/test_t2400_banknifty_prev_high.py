"""T-2400 guard (30 Oct 2026): BANKNIFTY's previous-day high for 30 Oct is the 29 Oct day bar's high (54,980.15), and
no CE setup forms while the session stays below it.

Live 30 Oct the read-only audit took a 'BANKNIFTY CE' strike refusal at spot 54,827.7 for a CE setup on a wrong stored
high. The stored idea shows otherwise: that spot is the APPROACHING notice (bar 09:35, detail level 54,980.15, spot
54,827.7, distance 0.21 ATR, within entry_timing.approaching.within_atr 0.25), whose card also needs a strike; the
WATCH formed only at 12:11 on a close of 54,995.7 above the same level 54,980.15. These tests pin that chain: the
stored day bar round trip, the previous-session context the live pass reads, find_watch / first_stage at a fixed
clock, and that an approach notice is never a setup and names the real level."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from orchestrator.ideas import staged
from orchestrator.ideas.equity import daily_contexts
from orchestrator.ideas.params import load_params
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.store import IdeaStore

PARAMS = load_params()
STAGED = dict(PARAMS["staged"])
APPROACH = (PARAMS.get("entry_timing") or {}).get("approaching") or {}
PREV_HIGH = 54_980.15                     # BANKNIFTY 29 Oct 2026 day high (the ticket's Kite figure)
NOW = datetime(2026, 10, 30, 10, 0, tzinfo=IST)


def _daily() -> list[Bar]:
    """30 weekday sessions to 29 Oct 2026; every range ~726 points so the 14-session ATR is ~726 (0.21 ATR = ~152)."""
    days, d = [], date(2026, 10, 29)
    while len(days) < 30:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    out = []
    for i, day in enumerate(sorted(days)):
        base = 54_000 + i * 10
        high = PREV_HIGH if day == date(2026, 10, 29) else base + 400
        out.append(Bar(datetime.combine(day, datetime.min.time(), IST), base, high, high - 726, base + 100, 0))
    return out


def _session(top: float = 54_916.0) -> list[Bar]:
    """30 Oct 09:15-09:59 one-minute index bars rising to an intraday high of ``top`` (never a close above it)."""
    start = datetime(2026, 10, 30, 9, 15, tzinfo=IST)
    out = []
    for m in range(45):
        close = 54_500 + (top - 16 - 54_500) * m / 44
        out.append(Bar(start + timedelta(minutes=m), close - 5, close + 16 if m == 44 else close + 5, close - 10, close, 0))
    assert max(b.high for b in out) == top
    return out


def test_stored_day_bar_round_trip_keeps_the_29_oct_high(tmp_path):
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    store.upsert_daily_bars("BANKNIFTY", _daily())
    back = store.daily_bars("BANKNIFTY")
    assert back[-1].session == date(2026, 10, 29) and back[-1].high == PREV_HIGH
    prev = [c for c in daily_contexts("BANKNIFTY", back) if c.session == date(2026, 10, 29) and c.atr is not None][-1]
    assert prev.high == PREV_HIGH


def test_no_ce_setup_below_the_previous_day_high_at_10_00():
    prev = daily_contexts("BANKNIFTY", _daily())[-1]
    assert prev.session == date(2026, 10, 29) and prev.high == PREV_HIGH and prev.atr
    bars = [b for b in _session() if b.ts + timedelta(minutes=1) <= NOW]   # bars closed by 10:00
    assert staged.find_watch("BANKNIFTY", prev, bars, "CE", STAGED) is None
    assert staged.first_stage("BANKNIFTY", prev, bars, "CE", STAGED, now=NOW) == (None, None)


def test_an_approach_notice_is_not_a_setup_and_names_the_real_level():
    prev = daily_contexts("BANKNIFTY", _daily())[-1]
    bars = [b for b in _session() if b.ts + timedelta(minutes=1) <= NOW]
    hit = staged.find_approaching(prev, bars, "CE", APPROACH, STAGED, symbol="BANKNIFTY")
    assert hit is not None                                   # within 0.25 ATR short of 54,980.15 by 10:00
    at, spot, distance, _ = hit
    assert spot < PREV_HIGH and 0 < distance <= APPROACH["within_atr"] and at <= NOW
    emitted = []

    class _Idea:   # only the emit seam _emit_approaching writes through
        def emit(self, kind, when, price, **detail):
            emitted.append((kind, when, price, detail))

    staged._emit_approaching(_Idea(), prev, "CE", hit)
    assert [(k, d["level"], d["spot"]) for k, _, _, d in emitted] == [("APPROACHING", PREV_HIGH, spot)]
