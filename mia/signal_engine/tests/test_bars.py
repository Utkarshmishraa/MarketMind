from datetime import date, datetime, timedelta, timezone

import pytest

from signal_engine.bars import (BarBuilder, IST, TimeframeStack, aggregate, bucket_start, check_pdc,
                                last_close_before, reconcile)
from signal_engine.types import Bar, Tick

UTC = timezone.utc
D = (2026, 10, 6)


def at(h, m, s=0):
    return datetime(*D, h, m, s, tzinfo=IST)


def tk(sym, ts, ltp, cum=None, recv=None):
    return Tick(token=1, symbol=sym, ts_exchange=ts.astimezone(UTC) if ts else None,
                ts_recv=(recv or ts or at(9, 15)).astimezone(UTC), ltp=ltp, volume_cum=cum, ltq=None, prev_close=None)


def b1(sym, ts, o, h, l, c, v, source="TICKS"):
    return Bar(sym, "1m", ts, o, h, l, c, v, source, 0)


def table_bars(n, start=at(9, 15)):
    """minute i: o=100+i c=101+i h=102+i l=99+i v=10*(i+1)  (hand-computable)"""
    return [b1("X", start + timedelta(minutes=i), 100 + i, 102 + i, 99 + i, 101 + i, 10 * (i + 1)) for i in range(n)]


# ---------------------------------------------------------------- tick -> 1m
def test_volume_delta_and_ohlc():
    bb = BarBuilder("X")
    out = []
    for t in [tk("X", at(9, 15, 10), 100, 1000), tk("X", at(9, 15, 40), 103, 1300),
              tk("X", at(9, 15, 50), 99, 1350), tk("X", at(9, 16, 5), 101, 1500),
              tk("X", at(9, 16, 30), 102, 1600), tk("X", at(9, 17, 1), 104, 1650)]:
        out += bb.on_tick(t)
    assert [(b.ts_open, b.o, b.h, b.l, b.c, b.v, b.n_ticks) for b in out] == [
        (at(9, 15), 100, 103, 99, 99, 350, 3),     # first tick's own volume is unknown: 1350-1000
        (at(9, 16), 101, 102, 101, 102, 250, 2)]   # 1600 - 1350
    assert all(b.source == "TICKS" and b.tf == "1m" for b in out)


def test_pre_open_matched_volume_lands_in_the_first_bar():
    # T-2068: the pre-open tick's (indicative) quantity is not the baseline; the day starts at 0, so the opening
    # auction's matched quantity in the first continuous tick's day volume is the open bar's (old: 200).
    bb = BarBuilder("X")
    assert bb.on_tick(tk("X", at(9, 8), 100, 5000)) == []
    bb.on_tick(tk("X", at(9, 15, 1), 101, 5200))
    out = bb.flush(at(9, 16, 3))
    assert [b.v for b in out] == [5200]
    assert bb.out_of_session == 1


def test_mid_session_volume_drop_is_a_glitch_not_a_reset():
    # E-005: a mid-session decrease is a feed glitch: delta 0, baseline kept (was: the new cumulative = the delta).
    bb = BarBuilder("X")
    out = []
    for t in [tk("X", at(9, 15, 5), 100, 9000), tk("X", at(9, 15, 30), 100, 9100),
              tk("X", at(9, 16, 5), 100, 40),          # cumulative dropped mid-session -> glitch
              tk("X", at(9, 16, 20), 100, 90), tk("X", at(9, 17, 0), 100, 100)]:
        out += bb.on_tick(t)
    assert [b.v for b in out] == [100, 0]
    assert bb.volume_resets == 3 and bb.volume_glitches == 3   # 40, 90, 100 all below the 9100 baseline


def test_indices_have_zero_volume():
    bb = BarBuilder("NIFTY 50")
    out = bb.on_tick(tk("NIFTY 50", at(9, 15, 3), 24000)) + bb.on_tick(tk("NIFTY 50", at(9, 16, 3), 24010))
    assert out[0].v == 0 and out[0].c == 24000


def test_late_tick_never_mutates_a_closed_bar_and_does_not_lose_volume():
    bb = BarBuilder("X")
    out = []
    for t in [tk("X", at(9, 15, 5), 100, 1000), tk("X", at(9, 15, 50), 101, 1100),
              tk("X", at(9, 16, 5), 102, 1200)]:
        out += bb.on_tick(t)
    first = out[0]
    assert bb.on_tick(tk("X", at(9, 15, 58), 500, 1150)) == []       # late: minute already closed
    assert bb.late_ticks == 1
    assert out[0] == first and first.h == 101                          # unchanged
    out += bb.on_tick(tk("X", at(9, 17, 5), 103, 1300))
    assert out[1].v == 100 and out[1].h == 102     # 1200 - 1100: the late 1150 was not read as a reset
    assert bb.volume_resets == 0


def test_flush_closes_after_minute_end_plus_grace():
    bb = BarBuilder("X", grace_s=2)
    bb.on_tick(tk("X", at(9, 15, 30), 100, 10))
    assert bb.flush(at(9, 16, 1)) == []
    assert bb.flush(at(9, 16, 2)) != []
    assert bb.flush(at(9, 16, 30)) == []                               # nothing left


def test_empty_minutes_make_no_bar():
    bb = BarBuilder("X")
    out = bb.on_tick(tk("X", at(9, 15, 5), 100, 1)) + bb.on_tick(tk("X", at(9, 18, 5), 101, 2))
    assert [b.ts_open for b in out] == [at(9, 15)]


def test_exchange_timestamp_missing_falls_back_to_receive_time():
    bb = BarBuilder("X")
    bb.on_tick(tk("X", None, 100, 1, recv=at(9, 20, 5)))
    assert bb.no_exchange_ts == 1
    out = bb.flush(at(9, 21, 3))
    assert out[0].ts_open == at(9, 20)


# ---------------------------------------------------------------- aggregation
def test_5m_15m_hand_computed():
    bars = table_bars(15)
    five = aggregate(bars, "5m")
    assert [(b.ts_open, b.o, b.h, b.l, b.c, b.v) for b in five] == [
        (at(9, 15), 100, 106, 99, 105, 150), (at(9, 20), 105, 111, 104, 110, 400), (at(9, 25), 110, 116, 109, 115, 650)]
    (fifteen,) = aggregate(bars, "15m")
    assert (fifteen.ts_open, fifteen.o, fifteen.h, fifteen.l, fifteen.c, fifteen.v) == (at(9, 15), 100, 116, 99, 115, 1200)
    assert fifteen.tf == "15m" and fifteen.source == "TICKS"


def test_60m_hand_computed_and_partial_rules():
    bars = table_bars(60)
    (hour,) = aggregate(bars, "60m")
    assert (hour.o, hour.h, hour.l, hour.c, hour.v) == (100, 161, 99, 160, 18300)
    assert aggregate(bars[:59], "60m") == []                           # last slot missing -> not closed
    (part,) = aggregate(bars[:59], "60m", include_partial=True)
    assert part.c == 159
    assert aggregate(table_bars(3), "5m") == []
    assert len(aggregate(table_bars(3), "5m", include_partial=True)) == 1


def test_kite_style_buckets_for_a_full_session():
    # Pre-CAS era (before 3 Aug 2026): 09:15-15:30, a 15-minute 15:15 bucket.
    july = datetime(2026, 7, 30, 9, 15, tzinfo=IST)
    full = table_bars(375, start=july)                                  # 09:15 .. 15:29
    sixty = aggregate(full, "60m")
    assert [b.ts_open.strftime("%H:%M") for b in sixty] == ["09:15", "10:15", "11:15", "12:15", "13:15", "14:15", "15:15"]
    assert sixty[-1].v == sum(10 * (i + 1) for i in range(360, 375))   # 15-minute last bucket
    assert len(aggregate(full, "5m")) == 75 and len(aggregate(full, "15m")) == 25
    assert bucket_start(july.replace(hour=15, minute=29), "60m") == july.replace(hour=15, minute=15)


def test_closing_auction_era_session_ends_at_1515():
    # T-360: since 3 Aug 2026 F&O stocks trade continuously only to 15:15 (NSE/CMTR/74466); 15:15-15:29 minutes
    # (auction / frozen index / the 15:29 bar that carries the official close) never enter the series.
    full = table_bars(375)                                              # 09:15 .. 15:29 on 6 Oct 2026
    sixty = aggregate(full, "60m")
    assert [b.ts_open.strftime("%H:%M") for b in sixty] == ["09:15", "10:15", "11:15", "12:15", "13:15", "14:15"]
    assert sixty[-1].v == sum(10 * (i + 1) for i in range(300, 360))
    assert len(aggregate(full, "5m")) == 72 and len(aggregate(full, "15m")) == 24
    assert aggregate(table_bars(360), "60m")[-1].ts_open == at(14, 15)   # 15:14 completes the last bucket


def test_aggregate_ignores_out_of_session_and_duplicates():
    bars = table_bars(5) + [b1("X", at(9, 10), 1, 1, 1, 1, 1), b1("X", at(15, 30), 1, 1, 1, 1, 1),
                            b1("X", at(9, 15), 100, 102, 99, 101, 10)]
    (five,) = aggregate(bars, "5m")
    assert five.v == 150


def test_two_sessions_do_not_mix():
    day2 = table_bars(5, start=at(9, 15) + timedelta(days=1))
    out = aggregate(table_bars(5) + day2, "5m")
    assert [b.ts_open.date().day for b in out] == [6, 7]


def test_timeframe_stack_matches_batch_aggregate_and_closes_on_last_slot():
    bars = table_bars(75)
    st = TimeframeStack("X", {"5m": 100, "15m": 100, "60m": 100})
    closed = {"5m": [], "15m": [], "60m": []}
    for b in bars:
        for tf, new in st.add_1m(b).items():
            closed[tf] += new
    for tf in ("5m", "15m", "60m"):
        assert closed[tf] == aggregate(bars, tf), tf
        assert st.series(tf) == closed[tf]
    assert [b.ts_open for b in closed["5m"]][0] == at(9, 15)
    # the 09:15 5m bar closes the moment the 09:19 1m bar is added, not later
    st2 = TimeframeStack("X")
    got = [st2.add_1m(b)["5m"] for b in table_bars(5)]
    assert [len(g) for g in got] == [0, 0, 0, 0, 1]


def test_timeframe_stack_ignores_duplicate_1m_and_flushes_by_time():
    st = TimeframeStack("X")
    bars = table_bars(4)                                               # 09:19 never arrives
    for b in bars:
        st.add_1m(b)
    st.add_1m(bars[2])
    assert st.duplicates == 1
    assert st.flush(at(9, 20, 1))["5m"] == []
    # T-742: passing the boundary cannot supply the absent 09:19 minute.
    assert st.flush(at(9, 20, 2))["5m"] == []
    assert st.incomplete_buckets["5m"] == 1


def test_seed_resumes_open_buckets_and_respects_caps():
    hist = table_bars(75) + table_bars(7, start=at(9, 15) + timedelta(days=1))
    st = TimeframeStack("X", {"1m": 50, "5m": 4, "15m": 3, "60m": 2})
    st.seed(hist)
    assert len(st.series("1m")) == 50 and len(st.series("5m")) == 4
    live = table_bars(10, start=at(9, 22) + timedelta(days=1))[:3]      # continue day 2 from 09:22
    assert [b.ts_open.minute for b in st.pending("5m")] == [20, 21]
    out = {}
    for b in live:
        for tf, new in st.add_1m(b).items():
            out.setdefault(tf, []).extend(new)
    assert [b.ts_open.strftime("%H:%M") for b in out["5m"]] == ["09:20"]
    five = out["5m"][0]                      # 09:20 bucket = hist minutes 5,6 (v 60,70) + live minutes 0,1,2 (v 10,20,30)
    assert (five.o, five.c, five.v) == (105, 103, 190)


# ---------------------------------------------------------------- PDC and reconciliation
def test_pdc_tick_wins_and_mismatch_is_reported(caplog):
    assert check_pdc(100.0, 100.1) == (100.0, None)
    with caplog.at_level("DEBUG", logger="signal_engine.bars"):
        pdc, pct = check_pdc(100.0, 101.0, warn_pct=0.3)
    assert not caplog.records    # T-1993: pure; the service reports it once (old: one more line per symbol per start)
    assert pdc == 100.0 and pct == pytest.approx(0.990099, rel=1e-4)
    # T-360 / E-003: PDC is the official close (tick prev_close) only; the last stored 1m close is never a substitute
    # (it differed from the official close by >0.3 percent on 15.1 percent of pre-CAS and 38.9 percent of CAS days).
    assert check_pdc(None, 99.5) == (None, None) and check_pdc(None, None) == (None, None)
    assert check_pdc(0.0, 99.5) == (None, None)


def test_last_close_before():
    bars = table_bars(3) + table_bars(3, start=at(9, 15) + timedelta(days=1))
    assert last_close_before(bars, date(2026, 10, 7)) == 103
    assert last_close_before(bars, date(2026, 10, 6)) is None


def test_reconcile_replace_backfill_and_tolerances():
    live = [b1("X", at(9, 15), 100, 101, 99, 100.5, 1000), b1("X", at(9, 16), 100, 101, 99, 100.5, 1000),
            b1("X", at(9, 18), 100, 101, 99, 100.5, 1000)]
    hist = [b1("X", at(9, 15), 100, 101, 99, 100.5, 1015, "HIST"),        # 1.5% volume: inside 2%
            b1("X", at(9, 16), 100, 101, 99, 100.6, 1000, "HIST"),        # close off by 0.0995%: replace
            b1("X", at(9, 17), 100, 100, 100, 100, 5, "HIST"),            # missing live: backfill
            b1("X", at(9, 18), 100, 101, 99, 100.5, 1100, "HIST"),        # 10% volume: replace
            b1("X", at(9, 19), 100, 100, 100, 100, 5, "HIST")]            # >= upto: ignored
    r = reconcile(live, hist, 0.05, 2.0, upto=at(9, 19))
    assert r.matched == 1
    assert [(b.ts_open.minute, b.source) for b in r.replace] == [(16, "HIST"), (18, "HIST")]
    assert [(b.ts_open.minute, b.source) for b in r.backfill] == [(17, "HIST_BACKFILL")]
    assert [m[2] for m in r.mismatches] == ["c", "v"]
