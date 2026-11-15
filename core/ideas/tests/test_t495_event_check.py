"""T-495: results / RBI policy / Budget annotation on an entry card (R-100: annotate, never block).

A card on an event day carries EVENT_IN_WINDOW and a checklist item; a missing, stale or non-covering source says
"event data unavailable: <reason>" and is never reported as "no event". No network: local fixture files only."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta

import pytest

from ideas.ideas import card_risk, event_check
from ideas.ideas.event_check import STATE_EVENT, STATE_NONE, STATE_UNAVAILABLE, evaluate, for_card

IST = event_check.IST
NOW = datetime(2026, 12, 4, 10, 30, tzinfo=IST)          # Friday, the RBI MPC decision day (meeting 2-4 Dec 2026)
FRESH = "2026-12-03T16:05:00+05:30"                        # Thursday's after-close batch
STALE = "2026-12-01T16:05:00+05:30"
RBI_URL = "https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=62422"


def _event(event_type, day, symbol=None, known="2026-11-20T18:00:00+05:30", title="t", url="https://x"):
    return {"event_type": event_type, "symbol": symbol, "date": day, "title": title, "source_url": url,
            "known_at": known, "fetched_at": known}


def _src(events=(), success=FRESH, universe="FO", status="OK"):
    return {"status": status, "last_success_at": success, "last_attempt_at": success, "error": None,
            "meta": {"universe": universe}, "events": list(events)}


def _rbi(*decision_days):
    return _src([_event("RBI_MPC_DECISION", d, title="RBI MPC policy decision", url=RBI_URL,
                        known="2026-03-23T00:00:00+05:30") for d in decision_days])


def _sources(results=(), rbi=("2026-12-04", "2027-02-05"), **kw):
    return {"nse_board_meetings": _src(results, **kw), "nse_event_calendar": _src((), **kw), "rbi_mpc": _rbi(*rbi)}


def _cal(events=()):
    return list(events), None


def test_option_card_on_rbi_day_has_the_flag_and_checklist_item():
    out = evaluate("NIFTY", date(2026, 12, 4), date(2026, 12, 8), now=NOW, sources=_sources(), calendar=_cal(),
                   universe={"RELIANCE"}, holidays=set())
    assert out["flag"] == "EVENT_IN_WINDOW" and out["state"] == STATE_EVENT
    assert out["events"][0]["kind"] == "RBI_POLICY" and out["events"][0]["date"] == "2026-12-04"
    item = out["checklist_item"]
    assert item["state"] == STATE_EVENT and "2026-12-04" in item["detail"] and item["blocks"] is False
    assert out["gate"] is False and out["information_only"] is True
    results = next(c for c in out["coverage"] if c["kind"] == "RESULTS")
    assert results["state"] == "NOT_APPLICABLE"           # an index has no results of its own


def test_stock_results_day_from_nse_board_meetings():
    rows = [_event("RESULTS", "2026-12-07", "RELIANCE", title="Financial Results")]
    out = evaluate("RELIANCE", date(2026, 12, 4), date(2026, 12, 8), now=NOW, sources=_sources(rows, rbi=("2027-02-05",)),
                   calendar=_cal(), universe={"RELIANCE"}, holidays=set())
    assert out["flag"] == "EVENT_IN_WINDOW"
    assert [(e["kind"], e["date"], e["symbol"]) for e in out["events"]] == [("RESULTS", "2026-12-07", "RELIANCE")]


def test_stale_results_source_is_unavailable_never_no_event():
    out = evaluate("RELIANCE", date(2026, 12, 4), date(2026, 12, 4), now=NOW,
                   sources=_sources(rbi=("2027-02-05",), success=STALE), calendar=_cal(),
                   universe={"RELIANCE"}, holidays=set())
    assert out["flag"] is None and out["state"] == STATE_UNAVAILABLE
    assert out["detail"].startswith("event data unavailable: RESULTS: nse_board_meetings is stale")
    assert out["checklist_item"]["state"] == STATE_UNAVAILABLE


def test_the_fresh_forward_event_calendar_is_enough():
    sources = _sources(rbi=("2027-02-05",))
    sources["nse_board_meetings"] = None
    out = evaluate("RELIANCE", date(2026, 12, 4), date(2026, 12, 4), now=NOW, sources=sources, calendar=_cal(),
                   universe={"RELIANCE"}, holidays=set())
    assert out["state"] == STATE_NONE
    assert next(c for c in out["coverage"] if c["kind"] == "RESULTS")["sources"] == ["nse_event_calendar"]


def test_t848_failed_event_calendar_is_never_no_event_even_with_fresh_board_meetings():
    """T-848 (was T-495 'one fresh source is enough'): the board-meetings API lists only the latest intimations (20
    rows on 17 Oct 2026), so it cannot prove the window is free of results; the forward event calendar is required."""
    sources = _sources(rbi=("2027-02-05",))
    sources["nse_event_calendar"] = {"status": "UNAVAILABLE", "last_success_at": None, "events": [],
                                     "error": "DecodingError after 4 attempt(s); no earlier good copy"}
    out = evaluate("RELIANCE", date(2026, 12, 4), date(2026, 12, 4), now=NOW, sources=sources, calendar=_cal(),
                   universe={"RELIANCE"}, holidays=set())
    assert out["state"] == STATE_UNAVAILABLE and out["flag"] is None
    assert "nse_event_calendar never downloaded successfully (last error: DecodingError" in out["detail"]
    assert "recent intimations only" in out["detail"]
    # a results day the board meetings do list is still flagged, with the calendar gap named beside it
    sources["nse_board_meetings"]["events"] = [_event("RESULTS", "2026-12-04", "RELIANCE", title="Financial Results")]
    hit = evaluate("RELIANCE", date(2026, 12, 4), date(2026, 12, 4), now=NOW, sources=sources, calendar=_cal(),
                   universe={"RELIANCE"}, holidays=set())
    assert hit["state"] == STATE_EVENT and "also event data unavailable: RESULTS: nse_event_calendar" in hit["detail"]


def test_symbol_outside_the_fo_universe_is_unavailable():
    out = evaluate("SMALLCO", date(2026, 12, 4), date(2026, 12, 4), now=NOW, sources=_sources(rbi=("2027-02-05",)),
                   calendar=_cal(), universe={"RELIANCE"}, holidays=set())
    assert out["state"] == STATE_UNAVAILABLE and "SMALLCO is not one" in out["detail"]


def test_all_sources_fresh_and_empty_is_no_event_found():
    out = evaluate("RELIANCE", date(2026, 12, 7), date(2026, 12, 8), now=NOW, sources=_sources(rbi=("2027-02-05",)),
                   calendar=_cal(), universe={"RELIANCE"}, holidays=set())
    assert out["state"] == STATE_NONE and out["flag"] is None
    assert any("Union Budget" in n for n in out["notes"])      # the Budget gap is stated, not hidden


def test_window_past_the_rbi_schedule_is_unavailable():
    out = evaluate("NIFTY", date(2027, 2, 8), date(2027, 2, 9), now=datetime(2027, 2, 8, 10, 0, tzinfo=IST),
                   sources={k: {**v, "last_success_at": "2027-02-05T16:05:00+05:30"} for k, v in _sources().items()},
                   calendar=_cal(), universe=None, holidays=set())
    assert out["state"] == STATE_UNAVAILABLE and "known only through 2027-02-05" in out["detail"]


def test_unreadable_calendar_and_missing_store_are_unavailable():
    out = evaluate("NIFTY", date(2026, 12, 7), date(2026, 12, 7), now=NOW,
                   sources={"nse_board_meetings": None, "nse_event_calendar": None, "rbi_mpc": None},
                   calendar=(None, "config/event_calendar.yaml is not valid YAML"), universe=None, holidays=set())
    assert out["state"] == STATE_UNAVAILABLE
    assert "RBI_POLICY: rbi_mpc has no stored download" in out["detail"] and "BUDGET: config/event_calendar.yaml" in out["detail"]


def test_calendar_budget_entry_and_symbol_scope():
    cal = _cal([{"date": date(2026, 12, 7), "kind": "BUDGET", "label": "Union Budget", "symbols": [], "source": "https://pib"},
                {"date": date(2026, 12, 7), "kind": "RESULTS", "label": "TCS results", "symbols": ["TCS"], "source": "https://tcs"}])
    out = evaluate("RELIANCE", date(2026, 12, 7), date(2026, 12, 7), now=NOW, sources=_sources(rbi=("2027-02-05",)),
                   calendar=cal, universe={"RELIANCE"}, holidays=set())
    assert [e["label"] for e in out["events"]] == ["Union Budget"]   # another company's results do not apply


def test_event_not_yet_known_is_not_used():
    rows = [_event("RESULTS", "2026-12-07", "RELIANCE", known="2026-12-05T09:00:00+05:30")]
    out = evaluate("RELIANCE", date(2026, 12, 4), date(2026, 12, 8), now=NOW, sources=_sources(rows, rbi=("2027-02-05",)),
                   calendar=_cal(), universe={"RELIANCE"}, holidays=set())
    assert out["flag"] is None


def test_freshness_skips_weekend_and_holidays():
    monday = datetime(2026, 11, 16, 10, 0, tzinfo=IST)
    assert event_check.fresh_since(monday, set()) == datetime(2026, 11, 13, 15, 30, tzinfo=IST)
    # T-1613: Sun 8 Nov 2026 is the Muhurat session (NSE/CMTR/76941: non-CAS cash to 15:30), so it is Monday's
    # previous session; before, the weekend skip went back to Fri 6 Nov
    after_muhurat = datetime(2026, 11, 9, 10, 0, tzinfo=IST)
    assert event_check.fresh_since(after_muhurat, set()) == datetime(2026, 11, 8, 15, 30, tzinfo=IST)
    wednesday = datetime(2026, 11, 25, 10, 0, tzinfo=IST)   # 24 Nov is a holiday in the fixture set
    assert event_check.fresh_since(wednesday, {"2026-11-24"}) == datetime(2026, 11, 23, 15, 30, tzinfo=IST)


def test_window_by_card_kind_and_horizon():
    sessions = {"FLASH": 10, "SHORT_TERM": 63}
    assert event_check.window_for(now=NOW, horizon="OPTION", kind="OPTION", expiry=date(2026, 12, 8),
                                  horizon_sessions=sessions, holidays=set())[:2] == (date(2026, 12, 4), date(2026, 12, 8))
    assert event_check.window_for(now=NOW, horizon="FLASH", kind="EQUITY", expiry=None,
                                  horizon_sessions=sessions, holidays=set())[:2] == (date(2026, 12, 4), date(2026, 12, 18))
    assert event_check.window_for(now=NOW, horizon="INTRADAY", kind="EQUITY", expiry=None,
                                  horizon_sessions=sessions, holidays=set())[:2] == (date(2026, 12, 4), date(2026, 12, 4))


def test_t1597_default_horizon_sessions_come_from_the_live_time_limit(tmp_path):
    """T-1597: without an explicit horizon_sessions the window uses ideas.yaml equity.flash / equity.short_term
    max_sessions through lifecycle.time_limit_sessions. The old top-level params.get("flash") read gave 0, so a Flash
    card's window shrank to today and a results day two sessions out was missed."""
    from ideas.ideas.lifecycle import time_limit_sessions
    from shared.contracts.ideas_params import load_params
    params = load_params()
    got = event_check.shared_inputs(events_dir=tmp_path, calendar_path=tmp_path / "none.yaml",
                                    catalogue_path=tmp_path / "none.json", holidays=set())
    expected = {h: time_limit_sessions(h, params) for h in ("FLASH", "SHORT_TERM")}
    assert got["horizon_sessions"] == expected and expected["FLASH"] > 1 and expected["SHORT_TERM"] > expected["FLASH"]
    start, end, basis = event_check.window_for(now=NOW, horizon="FLASH", kind="EQUITY", expiry=None,
                                               horizon_sessions=got["horizon_sessions"], holidays=set())
    assert end > start and "FLASH" in basis


def test_for_card_reads_files_and_reports_bad_store(tmp_path):
    (tmp_path / "rbi_mpc.json").write_text(json.dumps(_rbi("2026-12-04", "2027-02-05")), encoding="utf-8")
    (tmp_path / "nse_board_meetings.json").write_text("{not json", encoding="utf-8")
    cal = tmp_path / "cal.yaml"
    cal.write_text("events: []\n", encoding="utf-8")
    out = for_card(underlying="RELIANCE", kind="EQUITY", expiry=None, horizon="INTRADAY", now=NOW, events_dir=tmp_path,
                   calendar_path=cal, catalogue_path=tmp_path / "none.json", horizon_sessions={}, holidays=set())
    # the RBI day is still flagged, and the unreadable results files are named beside it
    assert out["state"] == STATE_EVENT and out["events"][0]["kind"] == "RBI_POLICY"
    assert "(also event data unavailable: RESULTS: nse_board_meetings has no stored download" in out["detail"]
    assert "nse_event_calendar has no stored download" in out["detail"]
    later = for_card(underlying="RELIANCE", kind="EQUITY", expiry=None, horizon="INTRADAY",
                     now=datetime(2026, 12, 7, 10, 0, tzinfo=IST), events_dir=tmp_path, calendar_path=cal,
                     catalogue_path=tmp_path / "none.json", horizon_sessions={}, holidays=set())
    assert later["state"] == STATE_UNAVAILABLE and later["detail"].startswith("event data unavailable: RESULTS:")


def test_card_facts_carries_the_event_check_on_an_event_day(tmp_path, monkeypatch):
    """The entry card fixture on the RBI decision day shows the flag (board acceptance)."""
    for name, payload in _sources().items():
        (tmp_path / f"{name}.json").write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv("MARKET_EVENTS_DIR", str(tmp_path))

    async def no_engine(symbol, timeout=3.0):
        return None
    monkeypatch.setattr(card_risk, "indicators", no_engine)
    facts = asyncio.run(card_risk.card_facts(
        None, subject={"kind": "OPTION", "contract": {"underlying": "NIFTY", "expiry": "2026-12-08"},
                       "entry": 100.0, "stop": 80.0},
        idea={"horizon": "OPTION"}, budget={"one_r": 1000}, cfg={}, og_cfg=None, day=None, positions=[],
        positions_reason=None, sizing=None, now=NOW))
    check = facts["event_check"]
    assert check["flag"] == "EVENT_IN_WINDOW" and check["window"]["to"] == "2026-12-08"
    assert check["checklist_item"]["blocks"] is False
    assert "blocked_by" not in facts
    # T-495 VIX: no service / no stored history -> UNAVAILABLE with a reason, never a number, never a block
    assert facts["vix"]["state"] == "UNAVAILABLE" and facts["vix"]["reason"] and facts["vix"].get("percentile_1y") is None


def test_card_facts_carries_the_india_vix_context(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from ideas.ideas import vix_context as vc
    from shared.session import IST
    from shared.contracts.bar import Bar
    monkeypatch.setenv("MARKET_EVENTS_DIR", str(tmp_path))

    async def no_engine(symbol, timeout=3.0):
        return None
    monkeypatch.setattr(card_risk, "indicators", no_engine)
    last = NOW.date() - timedelta(days=1)
    bars = [Bar(datetime.combine(last - timedelta(days=i), datetime.min.time(), IST), 12 + i % 7, 0, 0, 12 + i % 7, 0)
            for i in reversed(range(260))]
    store = SimpleNamespace(daily_bars=lambda key: bars if key == vc.DAILY_KEY else [])
    facts = asyncio.run(card_risk.card_facts(
        SimpleNamespace(store=store), subject={"kind": "OPTION", "contract": {"underlying": "NIFTY"}, "entry": 100.0,
                                               "stop": 80.0},
        idea={"horizon": "OPTION"}, budget={"one_r": 1000}, cfg={}, og_cfg=None, day=None, positions=[],
        positions_reason=None, sizing=None, now=NOW))
    assert facts["vix"]["state"] == "OK" and facts["vix"]["session"] == last.isoformat()
    assert facts["vix"]["n"] == vc.PERCENTILE_SESSIONS and 0 <= facts["vix"]["percentile_1y"] <= 100


@pytest.mark.parametrize("success", [None, STALE])
def test_card_facts_never_says_no_event_when_the_store_is_unusable(tmp_path, monkeypatch, success):
    for name, payload in _sources(success=success).items():
        if name != "rbi_mpc":
            (tmp_path / f"{name}.json").write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv("MARKET_EVENTS_DIR", str(tmp_path))

    async def no_engine(symbol, timeout=3.0):
        return None
    monkeypatch.setattr(card_risk, "indicators", no_engine)
    facts = asyncio.run(card_risk.card_facts(
        None, subject={"kind": "EQUITY", "contract": {"underlying": "RELIANCE"}, "entry": 100.0, "stop": 95.0},
        idea={"horizon": "INTRADAY"}, budget={"one_r": 1000}, cfg={}, og_cfg=None, day=None, positions=[],
        positions_reason=None, sizing=None, now=datetime(2026, 12, 7, 10, 0, tzinfo=IST)))
    check = facts["event_check"]
    assert check["state"] == STATE_UNAVAILABLE and check["detail"].startswith("event data unavailable:")


def test_same_inputs_a_minute_apart_give_the_same_annotation():
    """The /monitor ETag (T-602) compares bodies: the annotation carries no per-call timestamp."""
    a = evaluate("NIFTY", date(2026, 12, 4), date(2026, 12, 8), now=NOW, sources=_sources(), calendar=_cal(),
                 universe=None, holidays=set())
    b = evaluate("NIFTY", date(2026, 12, 4), date(2026, 12, 8), now=NOW.replace(minute=31), sources=_sources(),
                 calendar=_cal(), universe=None, holidays=set())
    assert a == b


# -- T-2777: the session after a results date is flagged (2.7x a normal move on our data), never blocked -------------
def _results_on(day, **kw):
    return _sources([_event("RESULTS", day, "RELIANCE", title="Financial Results")], rbi=("2027-02-05",), **kw)


def test_t2777_results_yesterday_flag_the_session_after():
    out = evaluate("RELIANCE", date(2026, 12, 4), date(2026, 12, 4), now=NOW, sources=_results_on("2026-12-03"),
                   calendar=_cal(), universe={"RELIANCE"}, holidays=set())
    assert out["flag"] == "EVENT_IN_WINDOW" and out["state"] == STATE_EVENT
    assert [(e["kind"], e["date"]) for e in out["events"]] == [("RESULTS", "2026-12-03")]
    assert "session after" in out["events"][0]["label"] and out["checklist_item"]["blocks"] is False
    assert out["gate"] is False and out["information_only"] is True


def test_t2777_older_results_are_not_flagged():
    out = evaluate("RELIANCE", date(2026, 12, 4), date(2026, 12, 4), now=NOW, sources=_results_on("2026-12-02"),
                   calendar=_cal(), universe={"RELIANCE"}, holidays=set())
    assert out["flag"] is None and out["state"] == STATE_NONE


def test_t2777_the_session_after_skips_the_weekend_and_holidays():
    fresh = "2026-12-04T16:05:00+05:30"                     # Friday's after-close batch
    monday = datetime(2026, 12, 7, 10, 0, tzinfo=IST)
    out = evaluate("RELIANCE", date(2026, 12, 7), date(2026, 12, 7), now=monday,
                   sources=_results_on("2026-12-04", success=fresh), calendar=_cal(), universe={"RELIANCE"},
                   holidays=set())
    assert out["flag"] == "EVENT_IN_WINDOW" and out["events"][0]["date"] == "2026-12-04"
    tuesday = datetime(2026, 12, 8, 10, 0, tzinfo=IST)     # Monday a holiday: Tuesday is the session after
    out = evaluate("RELIANCE", date(2026, 12, 8), date(2026, 12, 8), now=tuesday,
                   sources=_results_on("2026-12-04", success=fresh), calendar=_cal(), universe={"RELIANCE"},
                   holidays={"2026-12-07"})
    assert out["flag"] == "EVENT_IN_WINDOW"
    out = evaluate("RELIANCE", date(2026, 12, 8), date(2026, 12, 8), now=tuesday,
                   sources=_results_on("2026-12-04", success="2026-12-07T16:05:00+05:30"), calendar=_cal(),
                   universe={"RELIANCE"}, holidays=set())
    assert out["flag"] is None and out["state"] == STATE_NONE   # Monday was the session after, not Tuesday
