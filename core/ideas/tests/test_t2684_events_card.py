"""T-2684: the Dashboard Events card was empty every day: the premarket plan read only config/event_calendar.yaml.

Old code: calendar_block saw the yaml entries only, so a day with a NIFTY expiry, results or the Muhurat session read
"no entries for today in config/event_calendar.yaml". Now the plan lists the official calendar, the market event
downloads (Kite-listed expiries, NSE results) and the exchange calendar (holidays, special sessions), each with its
source, and an empty day names the next listed event. Fixed clocks; SIMULATED store rows shaped like the downloads;
the real session schedule (Muhurat Sun 8 Nov 2026, holiday Tue 10 Nov 2026 from the NSE circulars)."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import yaml

import shared.session
from ideas import premarket_plan as pp
from ideas.ideas import event_check as ec
from market_events import sources as src
from shared.contracts import option_facts

IST = shared.session.IST
FETCHED = datetime(2026, 11, 4, 3, 0, tzinfo=timezone.utc)
CALENDAR_PATH = Path(option_facts.CONFIG_DIR) / "event_calendar.yaml"


def _expiry(sym, day, t="15:30"):
    return {"event_type": "EXPIRY", "symbol": sym, "date": day, "time": t, "title": f"{sym} options expiry",
            "source": "kite_expiries", "source_url": "http://127.0.0.1:8004/api/market/instruments/NFO"}


# SIMULATED download rows (the dates are the ones the NSE F&O bhavcopy of 28 Oct 2026 lists, session.py expiry_day)
STORE = [_expiry("NIFTY", "2026-11-09"), _expiry("NIFTY", "2026-11-17"), _expiry("NIFTY", "2026-11-23"),
         _expiry("BANKNIFTY", "2026-11-23"),
         {"event_type": "EXPIRY", "symbol": None, "date": "2026-11-23", "time": None, "source": "kite_expiries",
          "title": "Stock options expiry (F&O stocks)", "source_url": "k"},
         *[{"event_type": "RESULTS", "symbol": s, "date": "2026-11-06", "title": "Financial Results",
            "source": "nse_event_calendar", "sources": ["nse_event_calendar"], "source_url": "https://www.nseindia.com/x"}
           for s in ("TCS", "INFY", "SBIN", "ITC", "LT", "HAL", "BEL")],
         {"event_type": "FO_BAN", "symbol": "SAIL", "date": "2026-11-06", "title": "ban", "source": "nse_fo_ban"},
         {"event_type": "RBI_MPC_DECISION", "symbol": None, "date": "2026-12-04", "title": "RBI MPC policy decision",
          "source": "rbi_mpc", "source_url": "https://rbi"}]


def test_kite_catalogue_gives_index_and_stock_expiries_never_inferred():
    catalogue = {"fetched_at": "2026-11-04T03:00:00+00:00", "rows": [
        {"name": "NIFTY", "expiry": "2026-11-09"}, {"name": "NIFTY", "expiry": "2026-11-09"},
        {"name": "RELIANCE", "expiry": "2026-11-23"}, {"name": "TCS", "expiry": "2026-11-23"},
        {"name": "NIFTYNXT50", "expiry": "2026-11-23"}, {"name": "TCS", "expiry": "2026-12-29"}]}
    old = src.kite_expiry_events(catalogue, ["NIFTY"], source_url="k", fetched_at=FETCHED)
    assert [(e["symbol"], e["date"]) for e in old] == [("NIFTY", "2026-11-09")]
    rows = src.kite_expiry_events(catalogue, ["NIFTY"], source_url="k", fetched_at=FETCHED, stocks=True)
    stock = [e for e in rows if e["symbol"] is None]
    assert [e["date"] for e in stock] == ["2026-11-23", "2026-12-29"]   # an index (NIFTYNXT50) never counts as a stock
    assert all(e["details"]["scope"] == "STOCKS" and e["title"].startswith("Stock options expiry") for e in stock)


def test_day_events_from_downloads_and_exchange_calendar_with_sources():
    rows = ec.day_events(date(2026, 11, 5), date(2026, 11, 25), calendar=option_facts.load_events(), store_rows=STORE)
    by_day = {}
    for r in rows:
        by_day.setdefault(r["date"], []).append(r)
    muhurat = by_day[date(2026, 11, 8)][0]
    assert muhurat["kind"] == "SPECIAL_SESSION" and "special trading session" in muhurat["label"]
    assert muhurat["source_url"].startswith("https://")
    assert [r["kind"] for r in by_day[date(2026, 11, 10)]] == ["HOLIDAY"]          # NSE holiday, Tue 10 Nov 2026
    assert by_day[date(2026, 11, 9)][0]["label"] == "NIFTY weekly options expiry (trading stops 15:30 IST)"
    assert by_day[date(2026, 11, 9)][0]["source"] == "Kite instrument list"
    labels_23 = {r["label"] for r in by_day[date(2026, 11, 23)]}
    assert {"NIFTY monthly options expiry (trading stops 15:30 IST)", "BANKNIFTY monthly options expiry (trading stops 15:30 IST)",
            "Stock options expiry (F&O stocks)"} <= labels_23
    results = [r for r in by_day[date(2026, 11, 6)]]
    assert len(results) == 1 and results[0]["label"] == "Results (F&O stocks): BEL, HAL, INFY, ITC, LT, SBIN +1 more"
    assert results[0]["source"] == "NSE event calendar" and len(results[0]["companies"]) == 7   # FO_BAN is not an event
    cpi = by_day[date(2026, 11, 12)][0]
    assert cpi["source"] == "official calendar (mospi.gov.in, read 2026-11-04)" and cpi["source_url"].startswith("https://www.mospi")


def test_rbi_decision_is_listed_once_and_unverified_entries_say_so():
    cal = [{"date": date(2026, 12, 4), "kind": "RBI_POLICY", "label": "RBI MPC policy decision (meeting 2-4 Dec 2026)",
            "symbols": [], "source": "https://www.rbi.org.in/x", "retrieved": "2026-11-04", "verified": True},
           {"date": date(2026, 12, 9), "kind": "OTHER", "label": "SIMULATED macro", "symbols": [],
            "source": "https://example.gov/x", "retrieved": "2026-11-04", "verified": False}]
    rows = ec.day_events(date(2026, 12, 1), date(2026, 12, 10), calendar=cal, store_rows=STORE, exchange=False)
    assert [r["kind"] for r in rows if r["date"] == date(2026, 12, 4)] == ["RBI_POLICY"]
    assert rows[-1]["label"].endswith("(UNVERIFIED: the official page could not be opened)")


def test_card_wording_today_empty_names_the_next_event_and_unread_sources():
    holidays = option_facts.holidays()
    today = date(2026, 11, 5)
    events = pp.plan_events(today, {"events": option_facts.load_events(), "store_events": STORE})
    cal = pp.calendar_block(today, events, [], None, holidays)
    assert cal["events_today"] == []
    assert cal["events_reason"] == ("no scheduled event today; next: Results (F&O stocks): BEL, HAL, INFY, ITC, LT, SBIN "
                                    "+1 more Fri 6 Nov (NSE event calendar)")
    on_expiry = pp.calendar_block(date(2026, 11, 9), events, [], None, holidays)
    assert on_expiry["events_reason"] is None and on_expiry["events_today"][0]["source"] == "Kite instrument list"
    # the downloads could not be read: the words say so instead of reading as an all-clear
    bare = pp.plan_events(date(2026, 11, 13), {"events": [], "store_events": None})
    cal = pp.calendar_block(date(2026, 11, 13), bare, [], None, holidays, store_reason="no market event downloads are stored")
    assert cal["events_reason"].startswith("no scheduled event today; none listed in the next 21 days")
    assert cal["events_reason"].endswith("expiries and results not read: no market event downloads are stored")


def test_next_session_block_after_the_close_has_its_own_reason():
    holidays = option_facts.holidays()
    now = datetime(2026, 11, 5, 18, 0, tzinfo=IST)
    nxt = pp.next_session_after_close(now, holidays)
    assert nxt == date(2026, 11, 6)
    events = pp.plan_events(now.date(), {"events": [], "store_events": STORE})
    cal = pp.calendar_block(now.date(), events, [], None, holidays, None, nxt)
    assert cal["events_next"]["items"][0]["label"].startswith("Results (F&O stocks)") and cal["events_next"]["reason"] is None


def test_read_day_store_reports_an_empty_store_and_reads_downloads(tmp_path):
    rows, why = ec.read_day_store(date(2026, 11, 5), datetime(2026, 11, 5, 8, 0, tzinfo=IST), events_dir=tmp_path)
    assert rows is None and "no market event downloads are stored" in why
    event = {**_expiry("NIFTY", "2026-11-09"), "known_at": "2026-11-04T08:40:00+05:30", "fetched_at": "2026-11-04T08:40:00+05:30"}
    (tmp_path / "kite_expiries.json").write_text(json.dumps({"source": "kite_expiries", "events": [event]}), encoding="utf-8")
    rows, why = ec.read_day_store(date(2026, 11, 5), datetime(2026, 11, 5, 8, 0, tzinfo=IST), events_dir=tmp_path)
    assert why is None and [r["date"] for r in rows] == ["2026-11-09"]
    early, _ = ec.read_day_store(date(2026, 11, 5), datetime(2026, 11, 3, 8, 0, tzinfo=IST), events_dir=tmp_path)
    assert early == []                                                         # never before it was known


def test_every_calendar_entry_has_an_official_url_and_retrieved_date():
    raw = yaml.safe_load(CALENDAR_PATH.read_text(encoding="utf-8"))["events"]
    assert raw
    for e in raw:
        assert str(e["source"]).startswith("https://"), e
        date.fromisoformat(str(e["retrieved"]))
        date.fromisoformat(str(e["date"]))
        assert e["kind"] in ec.CALENDAR_KINDS and e["label"], e
        assert e.get("verified", True) in (True, False), e
    loaded = option_facts.load_events(CALENDAR_PATH)
    assert len(loaded) == len(raw) and all(e["retrieved"] for e in loaded)
