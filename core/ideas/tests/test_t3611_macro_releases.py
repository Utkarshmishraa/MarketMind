"""T-3611 (market intelligence step 2): scheduled macro releases feed the one event calendar owner (market_events) with
the scheduled time and source, and the actual release time once the issuer's own announcement was seen by the AI news
collector. Fixtures shaped like the BLS / BEA ICS files and the EIA schedule read on 14 Nov 2026; no network."""
from __future__ import annotations

from datetime import date, datetime, timezone

import httpx
import pytest

from ideas.ideas import event_check as ec
from market_events import releases as rel
from market_events import service
from market_events import sources as src
from market_events.repository import EventStore
from market_events.service import events_between
from shared.contracts import option_facts

FETCHED = datetime(2026, 11, 14, 17, 35, tzinfo=timezone.utc)   # 23:05 IST
BLS_ICS = ("BEGIN:VCALENDAR\r\nPRODID:-//Department of Labor//Bureau of Labor Statistics//EN\r\nVERSION:2.0\r\n"
           "BEGIN:VEVENT\r\nUID:a\r\nDTSTART;TZID=US-Eastern:20261204T083000\r\nSUMMARY:Employment Situation\r\nEND:VEVENT\r\n"
           "BEGIN:VEVENT\r\nUID:b\r\nDTSTART;TZID=US-Eastern:20261210T083000\r\nSUMMARY:Consumer Price Index\r\nEND:VEVENT\r\n"
           "BEGIN:VEVENT\r\nUID:c\r\nDTSTART;TZID=US-Eastern:20261210T083000\r\nSUMMARY:Real Earnings\r\nEND:VEVENT\r\n"
           "BEGIN:VEVENT\r\nUID:d\r\nDTSTART;TZID=US-Eastern:20250110T083000\r\nSUMMARY:Consumer Price Index\r\nEND:VEVENT\r\n"
           "END:VCALENDAR\r\n")
BEA_ICS = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nSUMMARY:GDP (Second Estimate) and Corporate Profits\\, 3rd "
           "Quarter 2026\r\nDTSTART;VALUE=DATE-TIME:20261125T133000Z\r\nDTSTAMP;VALUE=DATE-TIME:20250923T143030Z\r\n"
           "END:VEVENT\r\nEND:VCALENDAR\r\n")
BLS = {"enabled": True, "url": "https://www.bls.gov/schedule/news_release/bls.ics", "agency": "BLS", "region": "US",
       "horizon_days": 120, "keep": [{"prefix": "Consumer Price Index", "release": "US_CPI", "label": "US CPI release (BLS)"},
                                     {"prefix": "Employment Situation", "release": "US_NFP", "label": "US jobs report (BLS)"}]}
BEA = {"enabled": True, "url": "https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics", "agency": "BEA",
       "region": "US", "horizon_days": 120, "keep": [{"prefix": "GDP (", "release": "US_GDP", "label": "US GDP estimate (BEA)"}]}
WPSR = {"enabled": True, "source_url": "https://www.eia.gov/petroleum/supply/weekly/schedule.php", "reviewed_on": "2026-11-14",
        "time": "10:30", "weeks_ahead": 2, "exceptions": [["2026-11-06", "2026-11-12", "12:00"],
                                                          ["2026-11-13", "2026-11-19", "12:00"]]}
SIGHTINGS = {"status": "OK", "items": [
    {"release": "US_FOMC", "source_id": "fed-press-all", "title": "Federal Reserve issues FOMC statement",
     "link": "https://www.federalreserve.gov/x.htm", "published_at": "2026-12-09T19:00:00+00:00",
     "first_seen_at": "2026-12-09T19:04:10+00:00"}]}


def test_bls_ics_keeps_cpi_and_jobs_report_with_ist_and_us_times():
    events = rel.parse_ics(BLS_ICS, BLS, source="bls_schedule", fetched_at=FETCHED)
    got = {(e["details"]["release"], e["date"], e["time"]) for e in events}
    assert got == {("US_NFP", "2026-12-04", "19:00"), ("US_CPI", "2026-12-10", "19:00")}   # 08:30 EST = 19:00 IST
    cpi = next(e for e in events if e["details"]["release"] == "US_CPI")
    assert cpi["event_type"] == "MACRO_RELEASE" and cpi["details"]["scheduled_at"] == "2026-12-10T13:30:00+00:00"
    assert cpi["details"]["scheduled_local"] == "2026-12-10 08:30 EST" and cpi["source_url"] == BLS["url"]
    assert cpi["known_at"] == FETCHED.isoformat()   # no DTSTAMP: known from the fetch, never earlier


def test_bea_ics_utc_time_and_publication_stamp():
    [gdp] = rel.parse_ics(BEA_ICS, BEA, source="bea_schedule", fetched_at=FETCHED)
    assert (gdp["date"], gdp["time"], gdp["details"]["release"]) == ("2026-11-25", "19:00", "US_GDP")
    assert gdp["title"].startswith("US GDP estimate (BEA) (GDP (Second Estimate) and Corporate Profits, 3rd")
    assert gdp["known_at"] == "2025-09-23T14:30:30+00:00"
    with pytest.raises(rel.ReleaseSourceError):
        rel.parse_ics("<html>blocked</html>", BEA, source="bea_schedule", fetched_at=FETCHED)


def test_wpsr_is_wednesday_1030_et_with_the_published_holiday_moves():
    events = rel.wpsr_events(WPSR, fetched_at=FETCHED)
    assert [(e["date"], e["time"]) for e in events] == [
        ("2026-11-12", "22:30"),   # Veterans Day week: Thursday 12:00 ET
        ("2026-11-19", "22:30"),   # moved (fixture exception)
        ("2026-11-25", "21:00")]   # standard Wednesday 10:30 EST = 21:00 IST


def test_actual_release_time_from_the_ai_sighting():
    [row] = rel.actual_events(SIGHTINGS, fetched_at=FETCHED, source_url="http://ai/v1/news/releases")
    assert (row["event_type"], row["date"], row["time"]) == ("RELEASE_PUBLISHED", "2026-12-10", "00:30")
    assert row["known_at"] == "2026-12-09T19:04:10+00:00" and row["details"]["by"] == "fed-press-all"
    with pytest.raises(rel.ReleaseSourceError):
        rel.actual_events({"status": "UNAVAILABLE", "reason": "store locked"}, fetched_at=FETCHED, source_url="x")


def test_download_stores_releases_and_one_failing_source_never_stops_the_others(tmp_path, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if "bls.gov" in request.url.host:
            return httpx.Response(200, text=BLS_ICS)
        return httpx.Response(503)
    http = src.PoliteHttp({"user_agent": "t", "min_interval_seconds": 0, "retries": 0}, None, 0,
                          transport=httpx.MockTransport(handler), now=lambda: FETCHED, sleep=lambda s: None)
    monkeypatch.setattr(rel, "fetch_actuals", lambda cfg, now: (SIGHTINGS, "http://ai/v1/news/releases"))
    cfg = {"data_dir": str(tmp_path / "ev"), "cache_dir": str(tmp_path / "c"), "fo_universe_only": False,
           "sources": {"bls_schedule": BLS, "bea_schedule": BEA, "eia_wpsr": WPSR,
                       "release_actuals": {"enabled": True, "lookback_days": 60}}}
    results = service.download(cfg, http=http, now=lambda: FETCHED, push=False, use_cache=False)
    assert {n: r["status"] for n, r in results.items()} == {"bls_schedule": "OK", "bea_schedule": "UNAVAILABLE",
                                                            "eia_wpsr": "OK", "release_actuals": "OK"}
    assert service.exit_code(results, advisory=True) == 0   # context only: an advisory failure, last good copy kept
    rows = events_between(date(2026, 12, 1), date(2026, 12, 31), directory=tmp_path / "ev")
    assert {(r["event_type"], (r.get("details") or {}).get("release")) for r in rows} >= {
        ("MACRO_RELEASE", "US_CPI"), ("MACRO_RELEASE", "US_NFP"), ("RELEASE_PUBLISHED", "US_FOMC")}
    assert EventStore(tmp_path / "ev").read("bea_schedule")["status"] == "UNAVAILABLE"


def test_events_card_shows_scheduled_and_actual_times_with_sources():
    store_rows = [*rel.parse_ics(BLS_ICS, BLS, source="bls_schedule", fetched_at=FETCHED),
                  *rel.actual_events(SIGHTINGS, fetched_at=FETCHED, source_url="x")]
    calendar = [{"date": date(2026, 12, 10), "kind": "OTHER", "release": "US_FOMC", "symbols": [], "verified": True,
                 "label": "US FOMC rate decision (meeting 8-9 Dec 2026)", "source": "https://www.federalreserve.gov/fomc",
                 "retrieved": "2026-11-04"},
                {"date": date(2026, 12, 12), "kind": "OTHER", "release": "IN_CPI", "symbols": [], "verified": True,
                 "label": "India CPI inflation release", "source": "https://www.mospi.gov.in/x", "retrieved": "2026-11-04"}]
    rows = ec.day_events(date(2026, 12, 1), date(2026, 12, 15), calendar=calendar, store_rows=store_rows, exchange=False)
    labels = {r["label"]: r["source"] for r in rows}
    assert labels["US CPI release (BLS) (Consumer Price Index): scheduled 19:00 IST, 2026-12-10 08:30 EST"] == "BLS release calendar"
    assert "US FOMC rate decision (meeting 8-9 Dec 2026), released 00:30 IST (seen on fed-press-all)" in labels
    assert "India CPI inflation release" in labels   # not seen: no actual time, never a guessed one
    assert not any(r["kind"] == "RELEASE_PUBLISHED" for r in rows)


def test_calendar_entries_carry_their_release_id():
    cal, reason = ec.read_calendar(option_facts.CONFIG_DIR / "event_calendar.yaml")
    assert reason is None
    assert {e["release"] for e in cal if e["label"].startswith("US FOMC")} == {"US_FOMC"}
    assert {e["release"] for e in cal if e["kind"] == "RBI_POLICY"} == {"IN_RBI_MPC"}
