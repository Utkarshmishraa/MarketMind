"""T-409 (user decisions 8 Oct 2026): U1 NIFTY market-context card, U2 single live source (Kite) with integrity checks,
B3 staged_levels pricing defect, U3 pre-weekend/holiday notice, U5 no NIFTY alert path. SIMULATED values only."""
from __future__ import annotations

import asyncio
import inspect
import io
import tokenize
import math
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest

import market_schedule
from orchestrator import data_integrity as di
from orchestrator import nifty_context as nc
from orchestrator import pipeline
from orchestrator.candles import Candle, CandleManager
from orchestrator.contracts import DataMode, DataStatus, Source
from orchestrator.engine import DecisionEngine, provider_source_state, providers_agree
from orchestrator.forecast import ForecastEngine
from orchestrator.ideas.options import Contract, bs_price, implied_vol
from orchestrator.ideas.params import load_params
from orchestrator.ideas.staged import nice_premium, staged_levels
from orchestrator.levels import LevelTracker
from orchestrator.risk import RiskEngine
from orchestrator.storage import Repository
from orchestrator.tests.test_risk_entry_evidence import context as risk_context
from orchestrator.tests.test_runtime import make_settings

IST = timezone(timedelta(hours=5, minutes=30))
UTC = timezone.utc


def _result(source, upstream, price, at):
    meta = SimpleNamespace(source=source, upstream_source=upstream, observed_at=at, instrument="NIFTY",
                           mode=DataMode.LIVE, status=DataStatus.VALID)
    return {"source": source.value, "status": "VALID", "latency_ms": 0, "error": None,
            "snapshot": SimpleNamespace(metadata=meta, price=price)}


def _kite_only(now):
    # Zerodha direct + Insight (Kite-built, T-143): one independence key.
    return [_result(Source.ZERODHA, "KITE_API", 25000.0, now),
            _result(Source.INSIGHT, "INSIGHT / KITE_LIVE", 25000.5, now)]


# ── U2: source state ──────────────────────────────────────────────────────────────────────────────────────────────

def test_kite_plus_kite_built_insight_is_single_source_not_disagreement(tmp_path):
    now = datetime.now(UTC)
    settings = make_settings(tmp_path / "s.db")
    state = provider_source_state(_kite_only(now), settings, now)
    assert state["state"] == "SINGLE_SOURCE" and state["keys"] == ["ZERODHA"]
    assert "Single live source: Kite" in state["label"] and "disagree" not in state["label"].lower()
    assert providers_agree(_kite_only(now), settings, now) is False     # the old bool is unchanged


def test_two_independent_sources_agree_or_disagree(tmp_path):
    now = datetime.now(UTC)
    settings = make_settings(tmp_path / "s.db")                         # tolerance 0.1 %
    near = [_result(Source.ZERODHA, "KITE_API", 25000.0, now), _result(Source.INSIGHT, "FYERS_LIVE", 25010.0, now)]
    far = [_result(Source.ZERODHA, "KITE_API", 25000.0, now), _result(Source.INSIGHT, "FYERS_LIVE", 25100.0, now)]
    assert provider_source_state(near, settings, now)["state"] == "AGREE"
    assert provider_source_state(far, settings, now)["state"] == "DISAGREE"
    assert provider_source_state([], settings, now)["state"] == "NONE"


def test_risk_engine_single_source_has_no_provider_block_but_real_disagreement_still_blocks():
    engine = RiskEngine()
    single = engine.evaluate(replace(risk_context(), provider_agreement=True, source_state="SINGLE_SOURCE"))
    assert "PROVIDER_DISAGREEMENT" not in single.blocks
    disagree = engine.evaluate(replace(risk_context(), provider_agreement=False, source_state="DISAGREE"))
    assert "PROVIDER_DISAGREEMENT" in disagree.blocks
    none = engine.evaluate(replace(risk_context(), provider_agreement=False, source_state="NONE"))
    assert "NO_FRESH_LIVE_SOURCE" in none.blocks and "PROVIDER_DISAGREEMENT" not in none.blocks


def _analysis(forecast_status="WATCH_CE", risk_decision="BLOCKED", **extra):
    return {"status": "OK", "forecast": {"status": forecast_status}, "direction": {"bias": "CE_BIAS",
            "data_confidence": "HIGH", "reasons": ["CE bias"]}, "risk": {"decision": risk_decision, "blocks": [],
            "warnings": []}, "regime": {}, "nifty_context": {"kind": nc.KIND}, **extra}


def _decide(tmp_path, results, analysis):
    settings = replace(make_settings(tmp_path / "d.db"), config_dir=tmp_path)
    repo = Repository(settings.database_path)
    repo.initialize()
    return DecisionEngine(settings, repo).create_decision(results, analysis), repo


def test_single_source_cycle_is_context_and_never_says_disagree(tmp_path):
    now = datetime.now(UTC)
    decision, _ = _decide(tmp_path, _kite_only(now), _analysis())
    assert decision["decision"] == "CONTEXT"                           # old: NO_TRADE ("must agree")
    assert decision["source_state"]["state"] == "SINGLE_SOURCE"
    text = " ".join(decision["reasons"]).lower()
    assert "disagree" not in text and "two independent" not in text
    assert "single live source: kite" in text
    assert decision["risk"]["status"] == "INFORMATIONAL"
    assert decision["nifty_context"] == {"kind": nc.KIND}


def test_real_disagreement_records_no_context(tmp_path):
    now = datetime.now(UTC)
    far = [_result(Source.ZERODHA, "KITE_API", 25000.0, now), _result(Source.INSIGHT, "FYERS_LIVE", 25100.0, now)]
    decision, _ = _decide(tmp_path, far, _analysis())
    assert decision["decision"] == "NO_TRADE"
    assert any("disagree" in r for r in decision["reasons"])


# ── U1 + U5: no NIFTY alert path, permanently ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("state", ["ENTRY_TRIGGERED", "ARMED", "WATCH_CE", "WATCH_PE", "NO_SETUP"])
def test_nifty_engine_has_no_alert_path(tmp_path, state):
    """U5 guard: whatever the forecast state and risk verdict, and even with a full trade_setup injected, the NIFTY
    engine records CONTEXT (or NO_TRADE), never ALERT/ARMED/WATCH, never a hand-off or a notification. T-2122: the
    hand-off and outbox tables are deleted, so the database has nowhere to put one."""
    now = datetime.now(UTC)
    setup = {"trade_id": "t", "forecast_id": "f", "underlying": "NIFTY", "provider_symbol": "x", "instrument_token":
             "1", "option_type": "CE", "expiry": (now + timedelta(days=1)).isoformat(), "triggered_at":
             now.isoformat(), "entry": 100, "stop": 90, "target_1": 120, "target_2": 140,
             "underlying_invalidation": 24900, "lot_size": 65}
    agree = [_result(Source.ZERODHA, "KITE_API", 25000.0, now), _result(Source.INSIGHT, "FYERS_LIVE", 25001.0, now)]
    analysis = _analysis(state, "ALLOWED", trade_setup=setup,
                         underlying_candles={"5m": [{"open_time": now.isoformat(), "close": 25000}]})
    analysis["forecast"]["forecast_id"] = "f"
    decision, repo = _decide(tmp_path, agree, analysis)
    assert decision["decision"] == "CONTEXT"
    assert decision["trade_setup"] is None and "mode" not in decision
    with repo.connect() as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert not {"tracker_handoffs", "delivery_outbox"} & tables


def test_pipeline_flag_and_sources_carry_no_alert_token():
    assert pipeline.NIFTY_ALERT_PATH_ENABLED is False
    for module in (pipeline, nc):
        # code only (comments explain the history and may name the retired tokens)
        tokens = tokenize.generate_tokens(io.StringIO(inspect.getsource(module)).readline)
        source = " ".join(t.string for t in tokens if t.type != tokenize.COMMENT)
        assert "ALERT_CE" not in source and "ALERT_PE" not in source
        assert '"trade_setup":' not in source and "'trade_setup':" not in source


# ── U1 + U2: the pipeline publishes the context card ──────────────────────────────────────────────────────────────

def _run_pipeline(tmp_path, monkeypatch, *, source_state, payload_mutator=None):
    from orchestrator.tests.test_contract_facts_refresh import _fresh_nifty_store
    from orchestrator.direction import DirectionBias
    store = _fresh_nifty_store()
    now = datetime.now(IST)
    candles = [Candle(now - timedelta(minutes=5 * (100 - i)), now - timedelta(minutes=5 * (99 - i)),
                      25000 + i, 25002 + i, 24998 + i, 25001 + i, 1000, True, "5m") for i in range(90)]
    atm = int(round(candles[-1].close / 50) * 50)
    expiry = (now + timedelta(days=1)).date().isoformat()
    payload = {'symbol': 'NIFTY', 'source': 'KITE_LIVE', 'timestamp': now.isoformat(), 'expiry': expiry,
               'strike_step': 50.0, 'lot_size': 65, 'atm_strike': float(atm),
               'strikes': [{'strikePrice': float(atm + k * 50), 'expiryDate': expiry,
                            'CE': {'openInterest': 5000, 'totalTradedVolume': 900, 'lastPrice': 110.0,
                                   'bidprice': 109.5, 'askPrice': 110.5},
                            'PE': {'openInterest': 4000, 'totalTradedVolume': 800, 'lastPrice': 95.0,
                                   'bidprice': 94.5, 'askPrice': 95.5}} for k in range(-20, 21)]}
    if payload_mutator:
        payload_mutator(payload, atm)

    class Manager:
        async def fetch_insight_options(self, atm_strike=None, *, symbol='NIFTY'):
            return payload

    real = pipeline.determine_direction
    monkeypatch.setattr(pipeline, 'determine_direction', lambda **kw: replace(real(**kw), bias=DirectionBias.CE_BIAS))
    monkeypatch.setattr(pipeline, 'get_contract_facts', lambda: store)
    repo = Repository(tmp_path / 'pipe.db')
    repo.initialize()

    async def run():
        with patch("orchestrator.candles.fetch_zerodha_candles", AsyncMock(return_value=candles)), \
             patch("orchestrator.pipeline.fetch_zerodha_batch_quotes", AsyncMock(return_value=[])):
            async with httpx.AsyncClient() as client:
                return await pipeline.run_analysis(
                    http_client=client, settings=make_settings(tmp_path / 'pipe.db'), repo=repo,
                    candle_manager=CandleManager(), forecast_engine=ForecastEngine(),
                    risk_engine=RiskEngine(contract_facts=store), level_tracker=LevelTracker(),
                    provider_agreement=False, provider_manager=Manager(), source_state=source_state)
    return asyncio.run(run())


def test_pipeline_single_source_publishes_context_without_false_blocks(tmp_path, monkeypatch):
    now = datetime.now(UTC)
    state = {"state": "SINGLE_SOURCE", "keys": ["ZERODHA"], "label": "Single live source: Kite",
             "latest": {"ZERODHA": {"observed_at": now.isoformat(), "price": 25090.0}}}
    result = _run_pipeline(tmp_path, monkeypatch, source_state=state)
    assert result["status"] == "OK"
    blocks = set(result["risk"]["blocks"])
    # old: PROVIDER_DISAGREEMENT (+ LOW_DATA_CONFIDENCE via data_confidence) and the two plan codes
    assert not blocks & {"PROVIDER_DISAGREEMENT", "OPTION_STOP_UNAVAILABLE", "OPTION_TARGET_UNAVAILABLE"}
    assert result["direction"]["data_confidence"] != "LOW" or result["regime"]["confidence"] == "WEAK"
    assert result["risk"]["informational"] is True
    card = result["nifty_context"]
    assert card["kind"] == nc.KIND and card["entry_alerts"] is False and card["information_only"] is True
    assert card["source"]["label"] == "Single live source: Kite"
    assert {c["name"] for c in card["integrity"]["checks"]} == set(di.BLOCKING_CHECKS + di.REPORT_ONLY_CHECKS)
    assert card["levels"]["previous_day"] is None or card["levels"]["previous_day"]["high"] >= \
        card["levels"]["previous_day"]["low"]
    # T-2144: the bias is the live regime's direction (the engine's direction strength is not available)
    assert card["summary"]["bias"] == nc.summary(close=0.0, regime=result["regime"], support=None,
                                                 resistance=None)["bias"]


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


# ── B3: staged_levels pricing defect ──────────────────────────────────────────────────────────────────────────────

def _old_staged_levels(entry, spot, contract, at, atr, params):
    """The pre-fix formula (hard-coded 0.065 and 15:30), kept here only as the 'before' reference."""
    years = (datetime.combine(contract.expiry, datetime.min.time().replace(hour=15, minute=30), IST) - at
             ).total_seconds() / (365 * 86400)
    vol = implied_vol(entry, spot, contract.strike, years, 0.065, contract.option_type)
    sign = 1 if contract.option_type == "CE" else -1
    stop_raw = bs_price(spot - sign * params["stop_atr"] * atr, contract.strike, years, vol, 0.065, contract.option_type)
    return nice_premium(min(stop_raw, entry * (1 - params["min_risk_pct"] / 100))), round(vol, 4)


def test_staged_levels_use_the_config_rate_and_the_schedule_expiry_instant():
    params = load_params()["staged"]
    contract = Contract("NIFTY26O1325100CE", 0, "NIFTY", date(2026, 10, 13), 25100.0, "CE", 65)
    at = datetime(2026, 10, 8, 10, 30, tzinfo=IST)
    stop, targets, vol, invalidation = staged_levels(120.0, 25050.0, contract, at, 30.0, params)
    expiry_at = market_schedule.option_expiry_at(contract.expiry)
    years = (expiry_at - at).total_seconds() / (365 * 86400)
    assert vol == round(implied_vol(120.0, 25050.0, 25100.0, years, 0.0552, "CE"), 4)     # old: 0.065
    old_stop, old_vol = _old_staged_levels(120.0, 25050.0, contract, at, 30.0, params)
    assert vol != old_vol


def test_staged_levels_fail_closed_without_a_schedule_row(monkeypatch):
    def boom(expiry, schedule=None):
        raise market_schedule.ScheduleError("no row")
    monkeypatch.setattr(market_schedule, "option_expiry_at", boom)
    contract = Contract("X", 0, "NIFTY", date(2026, 10, 13), 25100.0, "CE", 65)
    assert staged_levels(120.0, 25050.0, contract, datetime(2026, 10, 8, 10, 30, tzinfo=IST), 30.0,
                         load_params()["staged"]) is None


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
    from orchestrator.nifty_context_router import build_router

    class Repo:
        def latest_nifty_context(self):   # T-2144: the recorded context
            return _ctx("BEARISH")

    class Store:
        def ideas(self, **kw):
            return [_idea("PE", session=datetime.now(IST).date().isoformat())]

    class Insight:
        async def get(self, symbol):
            return {"available": False, "reason": "INSIGHT_UNREACHABLE"}

    app = FastAPI()
    app.include_router(build_router(Repo(), Store(), make_settings(tmp_path / "r.db"), Insight()))
    client = TestClient(app)
    body = client.get("/api/orchestrator/nifty-context").json()
    assert body["kind"] == nc.KIND and body["staged_nifty_ideas"][0]["context"]["agreement"] == "AGREES"
    assert body["insight"]["available"] is False
    assert client.post("/api/orchestrator/nifty-context").status_code == 405


def test_chain_fetched_after_the_cycle_started_is_judged_at_check_time(tmp_path, monkeypatch):
    """15 Oct live: OPTION_QUOTE_FRESH failed with 'chain is -14 s old' because the pipeline judged the chain's
    timestamp against the cycle's START time; the chain is fetched later in the cycle. Freshness is judged when the
    integrity checks run, so a chain stamped during the cycle passes."""
    from orchestrator import pipeline as pl
    start = datetime(2026, 10, 14, 10, 30, tzinfo=IST)                    # a Wednesday inside the F&O session
    ticks = iter([start] + [start + timedelta(seconds=20)] * 10_000)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            moment = next(ticks)
            return moment.astimezone(tz) if tz else moment.replace(tzinfo=None)

    monkeypatch.setattr(pl, "datetime", Clock)
    state = {"state": "SINGLE_SOURCE", "keys": ["ZERODHA"], "label": "Single live source: Kite",
             "latest": {"ZERODHA": {"observed_at": (start + timedelta(seconds=15)).isoformat(), "price": 25090.0}}}

    def stamped_mid_cycle(payload, atm):
        payload["timestamp"] = (start + timedelta(seconds=14)).isoformat()
    result = _run_pipeline(tmp_path, monkeypatch, source_state=state, payload_mutator=stamped_mid_cycle)
    checks = {c["name"]: c for c in result["nifty_context"]["integrity"]["checks"]}
    assert checks["OPTION_QUOTE_FRESH"]["status"] == "PASS", checks["OPTION_QUOTE_FRESH"]
