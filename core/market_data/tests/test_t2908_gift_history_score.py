"""T-2908 (owner 5 Nov 2026): every session's GIFT NIFTY estimate scored from Kite history, gap-downs included; the
per-side calibration applied only when the study measured one. Fixed bars, a fixed clock, a fake Kite: no network."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta

from market_data import gift_nifty as g

IST = g.IST
CFG = g.load_config()
P, S = date(2026, 11, 4), date(2026, 11, 5)
INDEX_ROW = {"exchange": "NSEIX", "tradingsymbol": "GIFT NIFTY", "name": "GIFT NIFTY", "expiry": "",
             "instrument_token": "291849", "segment": "INDICES", "instrument_type": "EQ", "lot_size": "0"}


def at(day: date, hh: int, mm: int) -> datetime:
    return datetime.combine(day, datetime.min.time(), IST).replace(hour=hh, minute=mm)


def stamp(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S+0530")      # Kite's candle time (offset without a colon)


def minute_bars(price) -> list[list]:
    """GIFT minute bars for the night of P -> S: session 1 to 15:40, session 2 16:35-02:45, session 1 from 06:30."""
    out, t = [], at(P, 9, 15)
    while t < at(S, 9, 15):
        hm = t.hour * 60 + t.minute
        trading = (t.date() == P and (hm < 15 * 60 + 40 or hm >= 16 * 60 + 35)) or \
                  (t.date() == S and (hm < 2 * 60 + 45 or hm >= 6 * 60 + 30))
        if trading:
            p = price(t)
            out.append([stamp(t), p, p, p, p, 0])
        t += timedelta(minutes=1)
    return out


def gap_down_price(t: datetime) -> float:
    """GIFT 24,030 at the 4 Nov close (NIFTY 24,000: basis +30), 23,800 at night, 23,700 at 08:30, 23,650 at 09:05."""
    if t < at(P, 16, 0):
        return 24030.0
    if t < at(S, 6, 30):
        return 23800.0
    return 23700.0 if t < at(S, 9, 0) else 23650.0


def test_price_at_never_looks_ahead_and_refuses_a_stale_bar():
    bars = minute_bars(gap_down_price)
    # the 08:59 bar ends at 09:00: the price AT 09:00 is 23,700, the 09:00 bar (23,650) has not ended yet
    assert g.price_at(bars, at(S, 9, 0), 15) == (at(S, 9, 0), 23700.0)
    assert g.price_at(bars, at(S, 9, 1), 15)[1] == 23650.0
    # 05:00 is inside GIFT's break (02:45-06:30): the last bar ended at 02:45, more than 15 minutes earlier
    assert g.price_at(bars, at(S, 5, 0), 15) is None
    assert g.bar_time("2026-11-04T15:29:00+0530") == at(P, 15, 29)


def test_the_read_slots_are_the_jobs_loop_times():
    assert g.read_slots() == {"night": ("previous", "21:30"), "morning": ("session", "CM_CAS.open-45m"),
                              "preopen": ("session", "CM_CAS.open-10m")}


def test_a_gap_down_session_is_scored_at_every_read_slot():
    out = g.score_history(minute_bars(gap_down_price), P, S, 24000.0, 23600.0, CFG, g.read_slots(), now=at(S, 16, 30))
    assert out["basis"]["basis"] == 30.0                       # GIFT at the 15:15 index close (CAS era) - NIFTY close
    rows = {r["slot"]: r for r in out["rows"]}
    assert all(r["status"] == g.SCORED for r in rows.values())
    assert (rows["night"]["implied_open"], rows["morning"]["implied_open"], rows["preopen"]["implied_open"]) == \
        (23770.0, 23670.0, 23620.0)
    assert rows["preopen"]["actual_gap_pct"] == -1.667 and rows["preopen"]["direction_hit"] == 1
    assert rows["night"]["error_points"] == 170.0              # GIFT under-called the gap-down: implied above actual
    assert g.gap_side(rows["preopen"]["implied_gap_pct"], CFG) == "DOWN"


def test_a_read_with_no_bar_is_unscored_with_its_reason():
    bars = [b for b in minute_bars(gap_down_price) if not b[0].startswith("2026-11-04T2")]   # no bars 20:00-23:59
    rows = {r["slot"]: r for r in g.score_history(bars, P, S, 24000.0, 23600.0, CFG, g.read_slots())["rows"]}
    assert rows["night"]["status"] == g.UNSCORED and "no GIFT NIFTY bar near 2026-11-04 21:30" in rows["night"]["reason"]
    assert rows["preopen"]["status"] == g.SCORED
    none = g.score_history([], P, S, 24000.0, 23600.0, CFG, g.read_slots())["rows"]
    assert {r["status"] for r in none} == {g.UNSCORED} and "basis unknown" in none[0]["reason"]


class FakeKite:
    def __init__(self, bars, days):
        self.bars, self.days, self.calls = bars, days, []

    async def instruments(self, exchange):
        self.calls.append(("instruments", exchange))
        return [INDEX_ROW]

    async def historical(self, token, interval, start, end, oi=True):
        self.calls.append(("historical", token, interval))
        return self.bars if interval == "minute" else self.days


def test_the_daily_job_scores_a_session_whose_live_basis_was_missed(tmp_path):
    store = g.GiftStore(tmp_path / "gift.sqlite3")
    assert store.basis(P) is None                              # 4 Nov: the live basis read never ran
    days = [[stamp(at(P, 9, 15)), 23800.0, 24100.0, 23700.0, 24000.0, 0],
            [stamp(at(S, 9, 15)), 23600.0, 23700.0, 23500.0, 23650.0, 0]]
    kite = FakeKite(minute_bars(gap_down_price), days)
    out = asyncio.run(g.score_session(kite, store, CFG, 256265, S, at(S, 16, 30)))
    assert out["status"] == "SCORED" and out["detail"] == "3 of 3 reads scored"
    assert [c[2] for c in kite.calls if c[0] == "historical"] == ["minute", "day"]       # one request each
    assert {r["slot"] for r in store.slot_scores() if r["status"] == g.SCORED} == {"night", "morning", "preopen"}
    assert store.basis(P)["basis"] == 30.0                    # the missed basis is recorded from the bars
    # a re-run replaces, never duplicates
    asyncio.run(g.score_session(kite, store, CFG, 256265, S, at(S, 17, 0)))
    assert len(store.slot_scores()) == 3


def test_the_daily_job_waits_for_the_open_and_for_a_kite_login(tmp_path):
    store, kite = g.GiftStore(tmp_path / "gift.sqlite3"), FakeKite([], [])
    assert asyncio.run(g.score_session(kite, store, CFG, 256265, S, at(S, 9, 0)))["status"] == "NOT_OPENED"
    assert asyncio.run(g.score_session(kite, store, CFG, 256265, S, at(S, 16, 30), logged_in=False))["status"] == "SKIPPED"
    assert asyncio.run(g.score_session(kite, store, CFG, 256265, date(2026, 11, 7), at(S, 16, 30)))["status"] == \
        "NOT_A_SESSION"
    assert kite.calls == []


def _seed_live_estimate(store):
    store.set_basis({"session": "2026-11-05", "tradingsymbol": "GIFT NIFTY", "gift_at": "2026-11-05T15:15:00+05:30",
                     "gift_ltp": 24030.0, "nifty_close": 24000.0, "basis": 30.0, "recorded_at": "2026-11-05T16:00:00+05:30"})
    store.add_quote({"at": "2026-11-06T09:05:00+05:30", "target_session": "2026-11-06", "tradingsymbol": "GIFT NIFTY",
                     "instrument_token": 291849, "expiry": "", "ltp": 23790.0})


def test_the_strip_shows_the_history_score_of_its_read_slot(tmp_path):
    store = g.GiftStore(tmp_path / "gift.sqlite3")
    _seed_live_estimate(store)
    for k in range(6):
        store.add_slot_score({"session": f"2026-10-{20 + k}", "slot": "preopen", "status": g.SCORED, "error_points": 20.0,
                              "error_pct": 0.08, "direction_hit": 1, "implied_gap_pct": -1.0, "scored_at": "x"})
        store.add_slot_score({"session": f"2026-10-{20 + k}", "slot": "night", "status": g.SCORED, "error_points": 90.0,
                              "error_pct": 0.4, "direction_hit": 1, "implied_gap_pct": -1.0, "scored_at": "x"})
    est = g.current_estimate(store, CFG, at(date(2026, 11, 6), 9, 6))
    assert est["read_slot"] == "preopen" and est["summary"]["sessions"] == 6
    assert est["summary"]["mean_abs_error_pct"] == 0.08 and est["range_pct"] == [-1.08, -0.92]


def test_the_side_calibration_applies_only_when_measured(tmp_path):
    store = g.GiftStore(tmp_path / "gift.sqlite3")
    _seed_live_estimate(store)
    now = at(date(2026, 11, 6), 9, 6)
    raw = g.current_estimate(store, CFG, now)
    assert CFG["estimate"]["side_calibration"] is None and "calibration" not in raw and raw["implied_gap_pct"] == -1.0
    cal = {**CFG, "estimate": {**CFG["estimate"], "side_calibration": {"status": "MEASURED", "study": "T-2908 x",
           "slots": {"preopen": {"DOWN": {"bias_pct": 0.2, "error_p10_pct": -0.3, "error_p90_pct": 0.25, "n": 40}}}}}}
    est = g.current_estimate(store, cal, now)
    # GIFT under-calls gap-downs by 0.2 pp at 09:05: shown -1.2 %, band [-1.2 - 0.25, -1.2 + 0.3]
    assert (est["implied_gap_pct_raw"], est["implied_gap_pct"], est["range_pct"]) == (-1.0, -1.2, [-1.45, -0.9])
    assert est["implied_open"] == 23712.0 and est["calibration"]["side"] == "DOWN"
