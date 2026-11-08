"""T-409 (user decisions 8 Oct 2026): U1 NIFTY market-context card, U2 single live source (Kite) with integrity checks,
B3 ATR-level pricing defect, U3 pre-weekend/holiday notice, U5 no NIFTY alert path. SIMULATED values only."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import shared.session
from ideas import data_integrity as di
from ideas import nifty_context as nc
from ideas.ideas.options import Contract
from shared.contracts.option_facts import bs_price
from shared.contracts.option_facts import implied_vol
from ideas.ideas.params import load_params
from ideas.ideas.option_levels import atr_levels
from ideas.ideas.options import round_premium
from ideas.tests.test_runtime import make_settings

IST = timezone(timedelta(hours=5, minutes=30))
UTC = timezone.utc


# ── U2: integrity checks ──────────────────────────────────────────────────────────────────────────────────────────

def _session_bars(open_utc, count):
    return [SimpleNamespace(open_time=open_utc + timedelta(minutes=5 * i), close_time=open_utc + timedelta(minutes=5 * (i + 1)))
            for i in range(count)]


def _chain(at, ce=(109.5, 110.5), pe=(94.5, 95.5), strike=25100.0, expiry="2026-10-13"):
    return {"timestamp": at.isoformat(), "expiry": expiry, "strikes": [
        {"strikePrice": strike, "expiryDate": expiry, "CE": {"bidprice": ce[0], "askPrice": ce[1]},
         "PE": {"bidprice": pe[0], "askPrice": pe[1]}}]}


def _checks(now, chain=None, bars=None, spot_at=None, **kw):
    open_utc = datetime(now.year, now.month, now.day, 9, 15, tzinfo=IST).astimezone(UTC)
    n = int((now - open_utc).total_seconds() // 300)
    out = di.run_checks(now=now, spot_price=25080.0, spot_observed_at=(spot_at or now).isoformat(),
                        chain=chain if chain is not None else _chain(now), atm_strike=25100.0,
                        session_candles=bars if bars is not None else _session_bars(open_utc, n),
                        session_open=open_utc, freshness_seconds=60, rate=0.052, **kw)
    return out, {c["name"]: c for c in out["checks"]}


THU_1030 = datetime(2026, 10, 8, 10, 30, tzinfo=IST).astimezone(UTC)


def test_integrity_all_pass_on_clean_kite_data():
    out, by = _checks(THU_1030)
    assert out["status"] == "PASS" and out["evidence_usable"] is True, out
    assert by["FUT_SPOT_BASIS"]["status"] == "UNAVAILABLE"              # future not fetched yet (design B2)
    assert by["PARITY_FORWARD"]["status"] == "REPORT_ONLY"


def test_crossed_book_fails_closed():
    out, by = _checks(THU_1030, chain=_chain(THU_1030, ce=(111.0, 110.5)))
    assert by["OPTION_DEPTH_SANE"]["status"] == "FAIL" and out["status"] == "FAIL"
    assert out["evidence_usable"] is False and out["failed"] == ["OPTION_DEPTH_SANE"]


def test_stale_spot_and_candle_gap_fail():
    out, by = _checks(THU_1030, spot_at=THU_1030 - timedelta(seconds=300))
    assert by["SPOT_FRESH"]["status"] == "FAIL"
    open_utc = datetime(2026, 10, 8, 9, 15, tzinfo=IST).astimezone(UTC)
    bars = _session_bars(open_utc, 15)
    del bars[7]
    out, by = _checks(THU_1030, bars=bars)
    assert by["CANDLE_CONTINUITY"]["status"] == "FAIL" and "missing" in by["CANDLE_CONTINUITY"]["detail"]


def test_spot_checks_unavailable_in_the_index_frozen_window():
    at = datetime(2026, 10, 8, 15, 20, tzinfo=IST).astimezone(UTC)
    out, by = _checks(at)
    assert by["SPOT_FRESH"]["status"] == "UNAVAILABLE" and "frozen" in by["SPOT_FRESH"]["detail"]
    assert by["OPTION_QUOTE_FRESH"]["status"] == "PASS"                  # options trade to 15:40
    assert out["phase"] == "INDEX_FROZEN" and out["status"] == "UNVERIFIED" and not out["evidence_usable"]
    # T-1116: the times come from the session schedule, in plain words
    assert by["SPOT_FRESH"]["detail"] == "index price frozen 15:15-15:35 IST for the closing auction (session schedule)"


def test_t1116_after_the_close_the_reason_names_todays_hours_in_plain_words():
    at = datetime(2026, 10, 8, 16, 0, tzinfo=IST).astimezone(UTC)
    _, by = _checks(at)
    assert by["OPTION_QUOTE_FRESH"]["detail"] == "F&O not trading now (today 09:15-15:40 IST, session schedule)"
    assert by["SPOT_FRESH"]["detail"] == "index not trading now (today 09:15-15:15 IST, session schedule)"
    assert "continuous" not in by["OPTION_QUOTE_FRESH"]["detail"] + by["SPOT_FRESH"]["detail"]


def test_parity_forward_matches_a_hand_worked_example():
    # K 25000, C 150, P 100, r 5.2 %, T 7/365: F = 25000 + 50 * e^(0.052*7/365) = 25000 + 50 * 1.000997757 = 25050.0499
    assert di.parity_forward(25000.0, 150.0, 100.0, 0.052, 7 / 365) == pytest.approx(25050.0499, abs=1e-4)


# ── B3: ATR-level pricing defect ────────────────────────────────────────────────────────────────────────────────────

def _old_atr_levels(entry, spot, contract, at, atr, params):
    """The pre-fix formula (hard-coded 0.065 and 15:30), kept here only as the 'before' reference."""
    years = (datetime.combine(contract.expiry, datetime.min.time().replace(hour=15, minute=30), IST) - at
             ).total_seconds() / (365 * 86400)
    vol = implied_vol(entry, spot, contract.strike, years, 0.065, contract.option_type)
    sign = 1 if contract.option_type == "CE" else -1
    stop_raw = bs_price(spot - sign * params["stop_atr"] * atr, contract.strike, years, vol, 0.065, contract.option_type)
    return round_premium(min(stop_raw, entry * (1 - params["min_risk_pct"] / 100))), round(vol, 4)


def test_atr_levels_use_the_config_rate_and_the_schedule_expiry_instant():
    params = load_params()["option_levels"]
    contract = Contract("NIFTY26O1325100CE", 0, "NIFTY", date(2026, 10, 13), 25100.0, "CE", 65)
    at = datetime(2026, 10, 8, 10, 30, tzinfo=IST)
    stop, targets, vol, invalidation = atr_levels(120.0, 25050.0, contract, at, 30.0, params)
    expiry_at = shared.session.option_expiry_at(contract.expiry)
    years = (expiry_at - at).total_seconds() / (365 * 86400)
    assert vol == round(implied_vol(120.0, 25050.0, 25100.0, years, 0.0552, "CE"), 4)     # old: 0.065
    old_stop, old_vol = _old_atr_levels(120.0, 25050.0, contract, at, 30.0, params)
    assert vol != old_vol


def test_atr_levels_fail_closed_without_a_schedule_row(monkeypatch):
    def boom(expiry, schedule=None):
        raise shared.session.ScheduleError("no row")
    monkeypatch.setattr(shared.session, "option_expiry_at", boom)
    contract = Contract("X", 0, "NIFTY", date(2026, 10, 13), 25100.0, "CE", 65)
    assert atr_levels(120.0, 25050.0, contract, datetime(2026, 10, 8, 10, 30, tzinfo=IST), 30.0,
                      load_params()["option_levels"]) is None


# ── U1 labels and U3 notice ───────────────────────────────────────────────────────────────────────────────────────

def _ctx(bias="BULLISH", status="PASS", as_of=None):
    return {"kind": nc.KIND, "as_of": (as_of or datetime.now(UTC)).isoformat(), "summary": {"bias": bias},
            "integrity": {"status": status, "failed": [] if status == "PASS" else ["SPOT_FRESH"], "unavailable": []}}


def _idea(option_type="CE", status="ACTIVE", session="2026-10-09", family="STAGED_BREAKOUT"):
    return {"idea_id": f"i-{option_type}-{status}", "family": family, "symbol": "NIFTY", "status": status,
            "opened_session": session, "contract": {"option_type": option_type, "label": f"NIFTY 25100 {option_type}"}}


def test_context_labels_agree_disagree_and_fail_closed():
    assert nc.label(_ctx("BULLISH"), _idea("CE"), stale=False)["agreement"] == "AGREES"
    assert nc.label(_ctx("BULLISH"), _idea("PE"), stale=False)["agreement"] == "DISAGREES"
    assert nc.label(_ctx("BULLISH", status="FAIL"), _idea("CE"), stale=False)["agreement"] == "UNAVAILABLE"
    assert nc.label(_ctx("NEUTRAL"), _idea("CE"), stale=False)["agreement"] == "UNAVAILABLE"
    assert nc.label(_ctx("BULLISH"), _idea("CE"), stale=True)["agreement"] == "UNAVAILABLE"


def test_open_staged_nifty_selects_today_and_carried_active_only():
    today = date(2026, 10, 9)
    ideas = [_idea("CE", "ACTIVE", "2026-10-09"), _idea("PE", "CLOSED", "2026-10-09"),
             _idea("PE", "ACTIVE", "2026-10-08"), _idea("CE", "PENDING", "2026-10-07"),
             {**_idea("CE"), "symbol": "RELIANCE", "contract": {"option_type": "CE", "underlying": "RELIANCE"}},
             _idea("CE", family="FLASH")]
    picked = nc.open_staged_nifty(ideas, today)
    assert [(i["contract"]["option_type"], i["status"], i["opened_session"]) for i in picked] == [
        ("CE", "ACTIVE", "2026-10-09"), ("PE", "ACTIVE", "2026-10-08")]


def test_pre_weekend_and_pre_holiday_notice_from_1515_only():
    fri_1520 = datetime(2026, 10, 9, 15, 20, tzinfo=IST)
    notice = nc.pre_break_notice(fri_1520, 1)
    assert notice["kind"] == "PRE_WEEKEND" and "plan says exit before the weekend" in notice["text"]
    assert "Nothing is closed automatically" in notice["text"] and "reported separately" in notice["text"]
    assert nc.pre_break_notice(datetime(2026, 10, 9, 15, 0, tzinfo=IST), 1) is None       # before 15:15
    assert nc.pre_break_notice(fri_1520, 0) is None                                         # no open idea
    assert nc.pre_break_notice(datetime(2026, 10, 8, 15, 20, tzinfo=IST), 1) is None       # Thursday: Friday trades
    # 2026-10-20 is an NSE holiday (config/market_calendar.json): Monday 19 Oct is the last trading day before it
    holiday = nc.pre_break_notice(datetime(2026, 10, 19, 15, 16, tzinfo=IST), 2)
    assert holiday["kind"] == "PRE_HOLIDAY" and "before the holiday" in holiday["text"]


def test_assemble_labels_ideas_and_marks_insight_kite_derived():
    now = datetime(2026, 10, 9, 15, 20, tzinfo=IST).astimezone(UTC)
    insight = {"available": True, "source": "KITE_LIVE", "walls": {"support": {"strike": 25000},
               "resistance": {"strike": 25200}}, "pcr": {"value": 1.1}, "max_pain": {"strike": 25100}}
    out = nc.assemble(_ctx("BULLISH", as_of=now - timedelta(seconds=20)), [_idea("CE", session="2026-10-09")],
                      insight, now, stale_after_seconds=60)
    assert out["staged_nifty_ideas"][0]["context"]["agreement"] == "AGREES"
    assert out["insight"]["source_label"].startswith("Insight (computed from Kite")
    assert out["insight"]["oi_support"] == {"strike": 25000} and out["insight"]["max_pain"] == {"strike": 25100}
    assert out["pre_break_notice"]["kind"] == "PRE_WEEKEND"
    assert "never approves" in out["label_note"]


def test_router_is_read_only_and_answers(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ideas.nifty_context_router import build_router

    class Repo:
        def latest_nifty_context(self):   # T-2144: the recorded context
            return _ctx("BEARISH")

    class Store:
        def ideas(self, **kw):
            return [_idea("PE", session=datetime.now(IST).date().isoformat())]

    class Insight:
        def answered(self, symbol):
            return False

        async def get(self, symbol, wait=True):
            return {"available": False, "reason": "INSIGHT_UNREACHABLE"}

    app = FastAPI()
    app.include_router(build_router(Repo(), Store(), make_settings(tmp_path / "r.db"), Insight()))
    client = TestClient(app)
    body = client.get("/api/ideas/nifty-context").json()
    assert body["kind"] == nc.KIND and body["staged_nifty_ideas"][0]["context"]["agreement"] == "AGREES"
    assert body["insight"]["available"] is False
    assert client.post("/api/ideas/nifty-context").status_code == 405


