"""R-088 / T-310..T-312: scanner definitions, day tracker, relative volume, ranking, pre-filter (pure; hand-built fixtures)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from collector import scanner as S
from collector.types import Bar

from .b_fixtures import make_cfg

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

IST = timezone(timedelta(hours=5, minutes=30))
DAY = date(2026, 10, 6)
PREV = date(2026, 10, 5)
CFG = make_cfg()
SC = CFG.scanner


def ts(h, m, day=DAY):
    return datetime(day.year, day.month, day.day, h, m, tzinfo=IST)


def b1(h, m, o, hi, lo, c, v=100, day=DAY):
    return Bar("X", "1m", ts(h, m, day), o, hi, lo, c, v, "TICKS", 1)


def b5(h, m, o, hi, lo, c, v=500, day=DAY):
    return Bar("X", "5m", ts(h, m, day), o, hi, lo, c, v, "TICKS", 1)


def sc(**over):
    kw = {"scanner." + k: v for k, v in over.items()}
    return make_cfg(**kw).scanner


def flat_minutes(h0, m0, n, px, day=DAY, v=100):
    out = []
    t = ts(h0, m0, day)
    for i in range(n):
        x = t + timedelta(minutes=i)
        out.append(b1(x.hour, x.minute, px, px + 0.1, px - 0.1, px, v, day))
    return out


# --- classification ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("chg,expect,strong", [
    (0.5, "RISING", False), (0.49, "FLAT", False), (0.0, "FLAT", False), (-0.49, "FLAT", False), (-0.5, "FALLING", False),
    (2.0, "RISING", True), (-2.0, "FALLING", True), (1.99, "RISING", False), (None, None, False)])
def test_classify_threshold_edges(chg, expect, strong):
    assert S.classify(chg, 0.5, 2.0) == (expect, strong)


def test_classify_uses_the_configured_thresholds():
    assert S.classify(1.0, 1.0, 3.0) == ("RISING", False)
    assert S.classify(0.99, 1.0, 3.0) == ("FLAT", False)


@pytest.mark.parametrize("gap,expect", [(0.5, "GAP_UP"), (0.49, None), (-0.5, "GAP_DOWN"), (-0.49, None), (None, None)])
def test_gap_tag_edges(gap, expect):
    assert S.gap_tag(gap, 0.5) == expect


def test_pct_is_none_for_unknown_or_non_positive_base():
    assert S.pct(101.0, 100.0) == pytest.approx(1.0)
    assert S.pct(None, 100.0) is None and S.pct(101.0, None) is None and S.pct(101.0, 0.0) is None


# --- PDH / PDL breakout with and without confirm_on_close ------------------------------------------------------------------------
def tracker(scfg, pdh=100.0, pdl=95.0, minutes=()):
    tr = S.DayTracker(scfg, DAY, pdh, pdl)
    for b in minutes:
        tr.on_1m(b)
    return tr


def test_breakout_pdh_needs_a_closed_5m_bar_when_confirm_on_close():
    tr = tracker(sc(confirm_on_close=True), minutes=flat_minutes(9, 15, 15, 98.0))
    # price spikes above PDH inside a 5m bar that closes back below: LTP is above, no closed bar is
    assert "BREAKOUT_PDH" not in S.tags_for(tr, price=101.0, pdh=100.0, pdl=95.0)
    tr.on_5m(b5(9, 30, 98.0, 100.6, 97.9, 99.5))            # closes at/below PDH: still no breakout
    assert "BREAKOUT_PDH" not in S.tags_for(tr, price=101.0, pdh=100.0, pdl=95.0)
    tr.on_5m(b5(9, 35, 99.5, 101.5, 99.4, 101.2))           # CLOSES above PDH: confirmed (and sticky)
    assert "BREAKOUT_PDH" in S.tags_for(tr, price=99.0, pdh=100.0, pdl=95.0)


def test_t1116_a_sticky_breakout_says_broke_earlier_once_price_is_back_inside():
    tr = tracker(sc(confirm_on_close=True), minutes=flat_minutes(9, 15, 15, 98.0))
    tr.on_5m(b5(9, 35, 99.5, 101.5, 99.4, 101.2))           # confirmed above PDH
    above = S.tags_for(tr, price=101.0, pdh=100.0, pdl=95.0)
    back = S.tags_for(tr, price=99.0, pdh=100.0, pdl=95.0)
    assert S.level_state(above, 101.0, 100.0, 95.0) == {"pdh": "BEYOND", "pdl": None}
    assert S.level_state(back, 99.0, 100.0, 95.0) == {"pdh": "BROKE_EARLIER", "pdl": None}   # old: only the tag
    assert S.level_state(["BREAKDOWN_PDL"], 96.0, 100.0, 95.0)["pdl"] == "BROKE_EARLIER"
    assert "level_state" in S.ROW_KEYS


def test_breakout_pdh_uses_ltp_without_confirm_on_close():
    tr = tracker(sc(confirm_on_close=False), minutes=flat_minutes(9, 15, 15, 98.0))
    assert "BREAKOUT_PDH" in S.tags_for(tr, price=100.5, pdh=100.0, pdl=95.0)
    assert "BREAKOUT_PDH" not in S.tags_for(tr, price=100.0, pdh=100.0, pdl=95.0)     # strictly above
    assert "BREAKDOWN_PDL" in S.tags_for(tr, price=94.9, pdh=100.0, pdl=95.0)


def test_breakdown_pdl_mirror_on_closed_bar():
    tr = tracker(sc(confirm_on_close=True), minutes=flat_minutes(9, 15, 15, 98.0))
    tr.on_5m(b5(9, 30, 98.0, 98.1, 94.0, 94.5))
    tags = S.tags_for(tr, price=94.6, pdh=100.0, pdl=95.0)
    assert "BREAKDOWN_PDL" in tags and "BREAKOUT_PDH" not in tags and S.primary_tag(tags, -1.0) == "BREAKDOWN_PDL"


def test_unknown_levels_never_tag():
    tr = tracker(sc(confirm_on_close=True), pdh=None, pdl=None, minutes=flat_minutes(9, 15, 15, 98.0))
    tr.on_5m(b5(9, 30, 98, 120, 90, 118))
    assert [t for t in S.tags_for(tr, price=118, pdh=None, pdl=None) if t != "ORB_UP"] == []


# --- opening range -----------------------------------------------------------------------------------------------------------------
def test_orb_not_formed_until_the_window_has_ended_on_closed_bars():
    tr = tracker(sc(orb_minutes=15), minutes=flat_minutes(9, 15, 14, 100.0))      # 09:15..09:28 closed
    assert tr.orb_formed is False and tr.orb_high is not None
    tr.on_1m(b1(9, 29, 100.0, 100.1, 99.9, 100.0))                                # 09:29 closes at 09:30: window over
    assert tr.orb_formed is True and tr.orb_high == pytest.approx(100.1) and tr.orb_low == pytest.approx(99.9)


def test_orb_up_down_need_a_5m_bar_that_opens_after_the_window():
    tr = tracker(sc(orb_minutes=15, confirm_on_close=True), pdh=None, pdl=None, minutes=flat_minutes(9, 15, 15, 100.0))
    assert tr.orb_formed
    tr.on_5m(b5(9, 25, 100.0, 101.0, 100.0, 100.9))                               # inside the window: ignored
    assert "ORB_UP" not in S.tags_for(tr, price=100.9, pdh=None, pdl=None)
    tr.on_5m(b5(9, 30, 100.0, 101.0, 100.0, 100.9))                               # first bar after the window, above 100.1
    assert "ORB_UP" in S.tags_for(tr, price=100.0, pdh=None, pdl=None)            # sticky
    tr.on_5m(b5(9, 35, 100.0, 100.1, 99.0, 99.2))                                 # below the range low 99.9
    tags = S.tags_for(tr, price=99.2, pdh=None, pdl=None)
    assert "ORB_DOWN" in tags and S.primary_tag(tags, -0.8) == "ORB_DOWN" and S.primary_tag(tags, 0.8) == "ORB_UP"


def test_orb_ltp_mode():
    tr = tracker(sc(orb_minutes=15, confirm_on_close=False), pdh=None, pdl=None, minutes=flat_minutes(9, 15, 15, 100.0))
    assert "ORB_UP" in S.tags_for(tr, price=100.2, pdh=None, pdl=None)
    assert "ORB_UP" not in S.tags_for(tr, price=100.1, pdh=None, pdl=None)


def test_orb_unknown_when_the_engine_started_after_the_window():
    tr = tracker(sc(orb_minutes=15), minutes=flat_minutes(9, 40, 10, 100.0))
    assert tr.orb_formed is False                                                  # first bar is after the window


def test_orb_minutes_config_changes_the_window():
    tr = tracker(sc(orb_minutes=30), minutes=flat_minutes(9, 15, 15, 100.0))
    assert tr.orb_formed is False
    tr = tracker(sc(orb_minutes=30), minutes=flat_minutes(9, 15, 30, 100.0))
    assert tr.orb_formed is True


# --- inside day / gap / ordering of tags -----------------------------------------------------------------------------------
def test_inside_day_until_a_level_breaks():
    tr = tracker(sc(), pdh=100.0, pdl=95.0, minutes=flat_minutes(9, 15, 20, 97.0))
    assert S.tags_for(tr, price=97.0, pdh=100.0, pdl=95.0) == ["INSIDE"]
    tr.on_1m(b1(9, 35, 97.0, 100.4, 96.9, 100.3))                                 # day high above PDH
    assert "INSIDE" not in S.tags_for(tr, price=100.3, pdh=100.0, pdl=95.0)


def test_inside_unknown_without_levels():
    tr = tracker(sc(), pdh=None, pdl=None, minutes=flat_minutes(9, 15, 20, 97.0))
    assert "INSIDE" not in S.tags_for(tr, price=97.0, pdh=None, pdl=None)


def test_gap_tag_comes_first_and_primary_order():
    tr = tracker(sc(confirm_on_close=True), pdh=100.0, pdl=95.0, minutes=flat_minutes(9, 15, 15, 101.0))
    tr.on_5m(b5(9, 30, 101.0, 102.0, 101.0, 101.9))
    tags = S.tags_for(tr, price=101.9, pdh=100.0, pdl=95.0, gap_pct=1.2)
    assert tags[0] == "GAP_UP" and "BREAKOUT_PDH" in tags and "ORB_UP" in tags
    assert S.primary_tag(tags, 1.9) == "BREAKOUT_PDH"                              # BREAKOUT_PDH before ORB_UP
    assert S.primary_tag(["GAP_UP"], 1.0) is None and S.primary_tag([], None) is None


def test_rebuild_equals_incremental():
    mins = flat_minutes(9, 15, 15, 100.0) + [b1(9, 30 + i, 100.0, 101.2 + i * 0.1, 99.9, 101.0 + i * 0.1, 150) for i in range(10)]
    inc = tracker(sc(), pdh=100.5, pdl=95.0)
    for b in mins:
        inc.on_1m(b)
        # a 5m bar closes whenever the minute offset ends a bucket
        if (b.ts_open.minute + 1 - 15) % 5 == 0:
            start = b.ts_open - timedelta(minutes=4)
            group = [x for x in mins if start <= x.ts_open <= b.ts_open]
            inc.on_5m(Bar("X", "5m", start, group[0].o, max(x.h for x in group), min(x.l for x in group), group[-1].c,
                          sum(x.v for x in group), "TICKS", 1))
    rebuilt = tracker(sc(), pdh=100.5, pdl=95.0)
    rebuilt.rebuild(mins, DAY)
    for f in ("open", "high", "low", "orb_high", "orb_low", "cum_vol", "last_offset", "up_pdh", "dn_pdl", "orb_up", "orb_dn", "n_1m"):
        assert getattr(inc, f) == getattr(rebuilt, f), f
    assert inc.orb_formed == rebuilt.orb_formed


def test_duplicate_minute_is_ignored():
    tr = tracker(sc(), minutes=flat_minutes(9, 15, 3, 100.0))
    n, vol = tr.n_1m, tr.cum_vol
    tr.on_1m(b1(9, 16, 100, 100.1, 99.9, 100))
    assert (tr.n_1m, tr.cum_vol) == (n, vol)


# --- previous-day values -------------------------------------------------------------------------------------------------------
def prev_session(day=PREV, lo=96.0, hi=101.0, close=99.0):
    bars = flat_minutes(9, 15, 375, 98.0, day)
    bars[10] = b1(9, 25, 98, hi, 97.9, 98, 100, day)
    bars[20] = b1(9, 35, 98, 98.1, lo, 98, 100, day)
    bars[-1] = b1(15, 29, close, close + 0.05, close - 0.05, close, 100, day)
    return bars


def test_prev_day_levels_from_the_latest_stored_session():
    older = prev_session(date(2026, 10, 1), lo=50, hi=150, close=77)
    lv = S.prev_day_levels([*older, *prev_session()], DAY, expected_prev=PREV)
    assert lv["date"] == PREV and lv["pdh"] == pytest.approx(101.0) and lv["pdl"] == pytest.approx(96.0)
    assert lv["close"] == pytest.approx(99.0) and lv["stale"] is False


def test_prev_day_levels_stale_history_gives_unknown_levels_but_keeps_the_close():
    lv = S.prev_day_levels(prev_session(date(2026, 10, 1)), DAY, expected_prev=PREV)
    assert lv["stale"] is True and lv["pdh"] is None and lv["pdl"] is None and lv["close"] is not None
    assert S.prev_day_levels([], DAY, PREV)["pdh"] is None
    assert S.prev_day_levels(prev_session(DAY), DAY, PREV)["date"] is None           # today's bars are not "previous"


# --- relative volume ---------------------------------------------------------------------------------------------------------------
def sessions_volume(days, per_min=100):
    out = []
    for d in days:
        out += flat_minutes(9, 15, 375, 100.0, d, per_min)
    return out


# the five NSE sessions before DAY: Fri 2 Oct 2026 is a holiday (Gandhi Jayanti), which the profile now drops (G4: each
# session's open comes from the schedule; a holiday has none), so a weekday-only list would hold 4 sessions, not 5
PREV_DAYS = [date(2026, 9, 28), date(2026, 9, 29), date(2026, 9, 30), date(2026, 10, 1), date(2026, 10, 5)]


def test_rel_volume_with_enough_history():
    hist = sessions_volume([d for d in PREV_DAYS], 100)                         # 5 sessions, 100 per minute
    prof = S.build_rvol_profile(hist, DAY, sessions=10, min_sessions=5)
    assert prof is not None and prof.sessions == 5
    tr = tracker(sc(), minutes=flat_minutes(9, 15, 30, 100.0, v=150))           # 30 minutes, 4500 so far; baseline 3000
    assert tr.last_offset == 29
    assert S.rel_volume(prof, tr) == pytest.approx(1.5)


def test_rel_volume_unknown_with_too_little_history():
    hist = sessions_volume(PREV_DAYS[:3], 100)
    assert S.build_rvol_profile(hist, DAY, sessions=10, min_sessions=5) is None
    assert S.rel_volume(None, tracker(sc())) is None


def test_rel_volume_ignores_sessions_without_volume_and_uses_only_the_last_n():
    hist = sessions_volume(PREV_DAYS, 100) + flat_minutes(9, 15, 375, 100.0, date(2026, 9, 25), 0)
    prof = S.build_rvol_profile(hist, DAY, sessions=6, min_sessions=5)
    assert prof is not None and prof.sessions == 5 and prof.avg[0] == pytest.approx(100.0)


def test_rel_volume_half_day_does_not_bias_late_minutes():
    days = list(PREV_DAYS)
    hist = sessions_volume(days[:-1], 100) + flat_minutes(9, 15, 120, 100.0, days[-1], 1000)        # a half session with huge volume
    prof = S.build_rvol_profile(hist, DAY, sessions=10, min_sessions=4)
    assert prof is not None
    assert prof.avg[60] > 6100 * 1.0 and prof.avg[200] == pytest.approx(100.0 * 201)             # 4 full sessions only beyond minute 119


def test_rel_volume_unknown_for_zero_baseline_or_no_bars():
    prof = S.RvolProfile(tuple([0.0] * 375), 5)
    assert S.rel_volume(prof, tracker(sc(), minutes=flat_minutes(9, 15, 5, 100.0))) is None
    assert S.rel_volume(S.RvolProfile(tuple([10.0] * 375), 5), tracker(sc())) is None


def test_vwap_from_bars():
    bars = [b1(9, 15, 100, 102, 98, 100, 100), b1(9, 16, 100, 104, 100, 102, 300)]
    assert S.vwap_from_bars(bars) == pytest.approx(((102 + 98 + 100) / 3 * 100 + (104 + 100 + 102) / 3 * 300) / 400)
    assert S.vwap_from_bars([b1(9, 15, 100, 101, 99, 100, 0)]) is None and S.vwap_from_bars([]) is None


# --- pre-filter -----------------------------------------------------------------------------------------------------------------------
def test_prefilter_rising_falling_and_unknown():
    pf = S.prefilter_for(sc(), price=100.6, pdc=100.0, tags=[], tags_known=True)
    assert (pf["ce"], pf["pe"], pf["change_pct"]) == (True, False, pytest.approx(0.6))
    pf = S.prefilter_for(sc(), price=99.4, pdc=100.0, tags=[], tags_known=True)
    assert (pf["ce"], pf["pe"]) == (False, True)
    pf = S.prefilter_for(sc(), price=100.4, pdc=100.0, tags=[], tags_known=True)
    assert (pf["ce"], pf["pe"]) == (False, False)                                    # flat
    for price, pdc in ((None, 100.0), (100.0, None), (100.0, 0.0)):
        pf = S.prefilter_for(sc(), price=price, pdc=pdc, tags=[], tags_known=True)
        assert (pf["ce"], pf["pe"], pf["change_pct"]) == (None, None, None)


def test_prefilter_threshold_edge_and_override():
    assert S.prefilter_for(sc(), price=100.5, pdc=100.0, tags=[], tags_known=True)["ce"] is True        # >= min_move
    assert S.prefilter_for(sc(), price=100.49, pdc=100.0, tags=[], tags_known=True)["ce"] is False
    over = sc(**{})  # default: prefilter.min_move_pct null -> scanner.min_move_pct
    assert S.prefilter_min_move(over) == 0.5
    raw = make_cfg(**{"scanner.prefilter.min_move_pct": 1.0, "scanner.min_move_pct": 0.5}).scanner
    assert S.prefilter_min_move(raw) == 1.0
    assert S.prefilter_for(raw, price=100.9, pdc=100.0, tags=[], tags_known=True)["ce"] is False


def test_prefilter_require_tag():
    cfg = make_cfg(**{"scanner.prefilter.require_tag": True}).scanner
    up = S.prefilter_for(cfg, price=101.0, pdc=100.0, tags=["BREAKOUT_PDH"], tags_known=True)
    assert up["ce"] is True and up["tag"] == "BREAKOUT_PDH"
    assert S.prefilter_for(cfg, price=101.0, pdc=100.0, tags=["ORB_UP"], tags_known=True)["ce"] is True
    assert S.prefilter_for(cfg, price=101.0, pdc=100.0, tags=["INSIDE"], tags_known=True)["ce"] is False         # known, no tag
    assert S.prefilter_for(cfg, price=101.0, pdc=100.0, tags=[], tags_known=False)["ce"] is None                  # unknown -> fail closed
    assert S.prefilter_for(cfg, price=99.0, pdc=100.0, tags=["BREAKOUT_PDH"], tags_known=True)["pe"] is False    # wrong-direction tag
    assert S.prefilter_for(cfg, price=99.0, pdc=100.0, tags=["BREAKDOWN_PDL"], tags_known=True)["pe"] is True
    assert S.prefilter_for(cfg, price=99.0, pdc=100.0, tags=["ORB_DOWN"], tags_known=True)["pe"] is True


# --- ranking and the scanner state -------------------------------------------------------------------------------------------------------
NOW = datetime(2026, 10, 6, 10, 15, 2, tzinfo=IST)


def mk_state(scfg=None, mono=None):
    scfg = scfg or SC
    st = S.ScannerState(scfg, mono=mono or (lambda: 0.0))
    return st


def feed(st, symbol, ltp, pdc, *, kind="STOCK", token=1, rv_profile=None, vol_per_min=0, tick_age=1.0, minutes=30, open_px=None):
    s = st.symbols.get(symbol) or st.add(symbol, token, kind)
    s.pdc = pdc
    s.profile = rv_profile
    base = open_px if open_px is not None else (pdc if pdc is not None else ltp)
    s.tracker.reset(DAY, None, None)
    for b in flat_minutes(9, 15, minutes, base, v=vol_per_min):
        s.on_1m(b)
    s.on_tick(ltp, NOW.timestamp() - tick_age)
    return s


def test_ranking_rising_desc_falling_asc_ties_by_rel_volume_then_symbol():
    prof = S.RvolProfile(tuple([100.0 * (i + 1) for i in range(375)]), 5)
    st = mk_state(sc(top_n=3))
    feed(st, "AAA", 103.0, 100.0)
    feed(st, "BBB", 103.0, 100.0, rv_profile=prof, vol_per_min=300)          # same change: higher rel volume wins
    feed(st, "CCC", 103.0, 100.0, rv_profile=prof, vol_per_min=100)
    feed(st, "DDD", 105.0, 100.0)
    feed(st, "EEE", 101.0, 100.0)
    feed(st, "FFF", 97.0, 100.0)
    feed(st, "GGG", 94.0, 100.0)
    feed(st, "HHH", 100.2, 100.0)
    payload = st.snapshot(now=NOW, session_open=True)
    assert [r["symbol"] for r in payload["rising"]] == ["DDD", "BBB", "CCC"]       # top_n = 3; BBB (3.0x) before CCC (1.0x) before AAA (null)
    assert [r["symbol"] for r in payload["falling"]] == ["GGG", "FFF"]
    assert payload["counts"] == {"rising": 5, "falling": 2, "flat": 1, "breakout": 0, "breakdown": 0}
    assert payload["universe"] == 8 and payload["ticking"] == 8 and payload["stale"] is False and payload["reason"] is None
    assert payload["rising"][1]["rel_volume"] == pytest.approx(3.0) and payload["rising"][0]["rel_volume"] is None
    # equal change, equal (unknown) rel volume: symbol order is the last tie-break
    st2 = mk_state()
    feed(st2, "ZZZ", 102.0, 100.0)
    feed(st2, "AAA", 102.0, 100.0)
    assert [r["symbol"] for r in st2.snapshot(now=NOW, session_open=True)["rising"]] == ["AAA", "ZZZ"]


def test_indices_are_context_not_in_the_lists():
    st = mk_state()
    feed(st, "AAA", 102.0, 100.0)
    feed(st, "NIFTY 50", 22450.1, 22380.0, kind="INDEX", token=9)
    p = st.snapshot(now=NOW, session_open=True)
    assert [r["symbol"] for r in p["rising"]] == ["AAA"] and p["universe"] == 1
    assert [c["symbol"] for c in p["context"]] == ["NIFTY 50"]
    assert set(p["context"][0]) == {"symbol", "ltp", "pdc", "pdh", "pdl", "change_pct", "gap_pct", "tag", "tags"}   # T-772
    assert p["context"][0]["change_pct"] == pytest.approx(0.31, abs=0.005)


def test_stocks_without_pdc_or_ticks_are_not_ranked_and_nulls_are_null():
    st = mk_state()
    s = feed(st, "NOPDC", 102.0, None)
    feed(st, "OLD", 103.0, 100.0, tick_age=500.0)
    feed(st, "OK", 101.0, 100.0)
    p = st.snapshot(now=NOW, session_open=True)
    assert [r["symbol"] for r in p["rising"]] == ["OK"] and p["ticking"] == 2 and p["universe"] == 3
    v = s.view(SC, NOW.timestamp())
    assert v["change_pct"] is None and v["change_abs"] is None and v["prefilter"] == {"ce": None, "pe": None}
    assert v["pdh"] is None and v["rel_volume"] is None and v["direction"] is None


def test_row_shape_matches_the_contract():
    st = mk_state()
    s = feed(st, "ABC", 101.5, 98.0, token=123, open_px=99.2)
    s.levels = {"date": PREV, "pdh": 99.5, "pdl": 96.8, "close": 98.0, "stale": False}
    s.tracker.set_levels(99.5, 96.8)
    row = st.snapshot(now=NOW, session_open=True)["rising"][0]
    assert list(row) == list(S.ROW_KEYS)
    assert row["instrument_token"] == 123 and row["change_abs"] == pytest.approx(3.5) and row["change_pct"] == pytest.approx(3.57)
    assert row["strong"] is True and row["gap_pct"] == pytest.approx(1.22) and row["pdh"] == 99.5
    assert set(row["orb"]) == {"formed", "high", "low", "first_bar"} and row["prefilter"] == {"ce": True, "pe": False}
    assert row["orb"]["first_bar"]["basis"] == "provisional (live ticks)"   # T-3593: until Kite's settled first candle
    assert row["tick_age_s"] == pytest.approx(1.0)
    assert "GAP_UP" in row["tags"]


def test_breakouts_and_breakdowns_lists_and_counts():
    st = mk_state(sc(confirm_on_close=False))
    for sym, ltp in (("UP1", 101.0), ("UP2", 103.0), ("DN1", 94.0)):
        s = feed(st, sym, ltp, 98.0, open_px=98.0)
        s.levels = {"date": PREV, "pdh": 100.0, "pdl": 95.0, "close": 98.0, "stale": False}
        s.tracker.set_levels(100.0, 95.0)
    p = st.snapshot(now=NOW, session_open=True)
    assert p["breakouts"] == ["UP2", "UP1"] and p["breakdowns"] == ["DN1"]
    assert p["counts"]["breakout"] == 2 and p["counts"]["breakdown"] == 1


def test_snapshot_is_cached_for_the_refresh_interval_and_refreshes_after():
    clock = [0.0]
    st = mk_state(mono=lambda: clock[0])
    feed(st, "AAA", 102.0, 100.0)
    first = st.snapshot(now=NOW, session_open=True)
    st.symbols["AAA"].on_tick(110.0, NOW.timestamp())
    clock[0] = 1.0                                                                    # inside refresh_min_interval_s (3 s)
    assert st.snapshot(now=NOW + timedelta(seconds=1), session_open=True)["rising"][0]["ltp"] == first["rising"][0]["ltp"]
    assert st.refreshes == 1
    clock[0] = 3.5
    assert st.snapshot(now=NOW + timedelta(seconds=4), session_open=True)["rising"][0]["ltp"] == 110.0
    assert st.refreshes == 2


def test_a_reused_snapshot_keeps_its_computed_time_and_says_when_it_was_served():
    """T-1771 (review MM-09): a cached payload is as old as its computation; only served_at is the read time."""
    clock = [0.0]
    st = mk_state(mono=lambda: clock[0])
    feed(st, "AAA", 102.0, 100.0)
    first = st.snapshot(now=NOW, session_open=True)
    stamp = S.to_ist(NOW).replace(microsecond=0).isoformat()
    assert first["as_of"] == first["computed_at"] == first["served_at"] == stamp
    clock[0] = 2.0                                                                    # inside refresh_min_interval_s
    again = st.snapshot(now=NOW + timedelta(seconds=2), session_open=True)
    assert st.refreshes == 1
    assert again["as_of"] == again["computed_at"] == stamp                            # was NOW + 2 s on old values
    assert again["served_at"] == S.to_ist(NOW + timedelta(seconds=2)).replace(microsecond=0).isoformat()
    assert again["rising"] == first["rising"]                                         # tick ages as of the computation


def test_stale_payload_shape():
    p = S.stale_payload(SC, reason="DEGRADED: WARMUP", now=NOW, universe=3)
    assert p["stale"] is True and p["reason"] == "DEGRADED: WARMUP" and p["rising"] == [] and p["falling"] == []
    assert p["counts"] == {"rising": 0, "falling": 0, "flat": 0, "breakout": 0, "breakdown": 0} and p["universe"] == 3
    assert p["mode"] == "observe" and p["thresholds"]["prefilter"] == {"enabled": True, "require_tag": False}
    assert S.stale_payload(None, reason="x", now=NOW)["thresholds"]["min_move_pct"] is None


def test_efficiency_ranking_a_large_universe_is_fast():
    import time as t
    st = mk_state()
    for i in range(300):
        feed(st, f"S{i:03d}", 100 + (i % 17) - 8, 100.0, token=i + 1, minutes=5)
    t0 = t.perf_counter()
    for _ in range(5):
        st._cache = None
        st.snapshot(now=NOW, session_open=True)
    assert (t.perf_counter() - t0) / 5 < 0.25


def test_t772_index_levels_are_context_before_the_open_without_live_fields():
    """T-772 (15 Oct): the pre-market plan runs before any index tick; the previous session's PDH/PDL must still reach
    it, with no live price, change or tag shown as current."""
    st = mk_state()
    s = feed(st, "NIFTY 50", 22450.1, 22380.0, kind="INDEX", token=9, tick_age=10_000)   # last tick long ago
    s.levels = {**s.levels, "pdh": 22721.95, "pdl": 22610.4}
    row = st.snapshot(now=NOW, session_open=False)["context"][0]
    assert (row["symbol"], row["pdh"], row["pdl"], row["pdc"]) == ("NIFTY 50", 22721.95, 22610.4, 22380.0)
    assert row["ltp"] is None and row["change_pct"] is None and row["gap_pct"] is None and row["tag"] is None and row["tags"] == []
    bare = mk_state()
    feed(bare, "BANK", 100.0, None, kind="INDEX", token=8, tick_age=10_000)
    assert bare.snapshot(now=NOW, session_open=False)["context"] == []                     # nothing known: no row


def test_rvol_at_matches_the_profile_offset_and_is_unknown_without_one():
    """Moved from the deleted candidate-filter tests (T-2122): the time-of-day relative volume the variants report uses."""
    from collector.types import Bar
    ist = timezone(timedelta(hours=5, minutes=30))
    start = datetime(2026, 10, 6, 9, 15, tzinfo=ist)
    closed = [Bar("X", "1m", start + timedelta(minutes=i), 100.0, 100.0, 100.0, 100.0, 50, "TICKS") for i in range(5)]
    avg = tuple(100.0 * (i + 1) if i == 4 else None for i in range(375))        # only minute offset 4 (09:19) is known
    prof = S.RvolProfile(avg, 5)
    assert S.rvol_at(prof, closed, datetime(2026, 10, 6, 9, 20, tzinfo=ist)) == pytest.approx(250.0 / 500.0)
    assert S.rvol_at(None, closed, datetime(2026, 10, 6, 9, 20, tzinfo=ist)) is None
    assert S.rvol_at(prof, closed, datetime(2026, 10, 6, 9, 25, tzinfo=ist)) is None     # profile has no value there
    assert S.rvol_at(prof, [], datetime(2026, 10, 6, 9, 20, tzinfo=ist)) is None
    assert S.closed_before(closed, datetime(2026, 10, 6, 9, 17, tzinfo=ist)) == closed[:2]
