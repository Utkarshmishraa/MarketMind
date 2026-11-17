"""T-3738 (committee N-2; SEBI's feed listed nothing all of 16 Nov 2026 and nothing said so): an official news source
with no good read in session is ONE silent alert of the one alert service. Fails on the old code: no producer, no kind.
Fixed clock, fake source states (the shape of the AI service's GET /v1/news/sources, SIMULATED); the session calendar
is the real one (shared.session). No network, no orders."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

import shared.session
from ideas.alerts import feed, news_sources, service
from ideas.alerts.kinds import spec_kind_of
from ideas.ideas.store import IdeaStore
from shared.contracts.alert_types import NEWS_SOURCE_SILENT, data_alert_types

IST = timezone(timedelta(hours=5, minutes=30))
SCHEDULE = shared.session.load()
DAY = date(2026, 11, 18)   # a Wednesday
YESTERDAY_GOOD = datetime(2026, 11, 17, 15, 2, tzinfo=IST)


def at(hh: int, mm: int, day: date = DAY) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def src(sid: str, name: str, good: datetime | None, *, tier="OFFICIAL", state="ENABLED", polling=900, ok=None) -> dict:
    return {"source_id": sid, "name": name, "tier": tier, "state": state, "polling_seconds": polling,
            "last_items_at": good.isoformat() if good else None, "last_ok_at": (ok or good).isoformat() if (ok or good) else None}


def body(*sources: dict) -> dict:
    return {"as_of": at(10, 0).isoformat(), "status": "OK", "sources": list(sources)}


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def report(store, payload, now):
    with store.connect() as conn:
        return news_sources.report_sources_in(conn, payload, now, schedule=SCHEDULE)


def open_alerts(store, now):
    with store.connect() as conn:
        return [a for a in service.read(conn, open_only=True, now=now) if a["producer"] == news_sources.PRODUCER]


def test_the_fixture_day_is_a_verified_trading_day():
    assert SCHEDULE.is_trading_day(DAY) is True


def test_a_silent_official_source_is_one_alert_naming_it_and_its_last_good_time(store):
    sebi = src("sebi-updates", "SEBI updates", YESTERDAY_GOOD, ok=at(10, 15))   # it answers, with nothing (EMPTY)
    nse = src("nse-announcements", "NSE corporate announcements", at(10, 10))
    out = report(store, body(sebi, nse), at(10, 20))
    assert out == {"fired": 1, "resolved": 0}
    [alert] = open_alerts(store, at(10, 20))
    assert alert["kind"] == NEWS_SOURCE_SILENT and spec_kind_of(alert["kind"]) == "news_source_silent"
    assert alert["title"] == "SEBI updates: no good read since Tue 17 Nov 15:02; its newer stories may be missing from News"
    assert alert["detail"]["source"] == "sebi-updates" and alert["detail"]["silent_minutes"] == 65
    # a second pass still silent: the same alert, no second one
    assert report(store, body(sebi, nse), at(10, 40))["fired"] == 0
    assert len(open_alerts(store, at(10, 40))) == 1


def test_the_clock_starts_at_the_open_so_an_overnight_read_is_not_silent_at_once(store):
    assert report(store, body(src("rbi-press-releases", "RBI press releases", YESTERDAY_GOOD)), at(9, 50)) \
        == {"fired": 0, "resolved": 0}


def test_a_slow_source_gets_three_of_its_own_polling_periods(store):
    fed = src("fed-press-all", "Federal Reserve press releases", at(9, 0), polling=3600)
    assert report(store, body(fed), at(11, 0))["fired"] == 0          # 105 min since the open < 3 h
    assert report(store, body(fed), at(12, 20))["fired"] == 1


def test_only_official_sources_the_collector_reads_count(store):
    held = src("bse-announcements", "BSE corporate announcements", None, state="VERIFIED")
    publisher = src("moneycontrol", "Moneycontrol", None, tier="PUBLISHER")
    assert report(store, body(held, publisher), at(11, 0))["fired"] == 0


@pytest.mark.parametrize("now", [at(10, 30, date(2026, 11, 21)),   # Saturday
                                 at(16, 30), at(8, 30),            # after the close, before the open
                                 at(11, 0, date(2031, 6, 4))])     # a day the calendar cannot verify: fail closed
def test_nothing_is_raised_off_market_or_on_an_unverified_day(store, now):
    assert report(store, body(src("sebi-updates", "SEBI updates", None)), now) == {"skipped": "not in session"}


def test_nothing_is_raised_on_an_exchange_holiday(store):
    holiday = next(d for d in sorted(SCHEDULE.holidays[2026]) if date.fromisoformat(d).weekday() < 5)
    when = datetime.combine(date.fromisoformat(holiday), datetime.min.time(), IST).replace(hour=11)
    assert report(store, body(src("sebi-updates", "SEBI updates", None)), when) == {"skipped": "not in session"}


def test_no_answer_from_the_ai_service_changes_nothing(store):
    report(store, body(src("sebi-updates", "SEBI updates", None)), at(10, 30))
    assert report(store, None, at(10, 45)) == {"skipped": "no answer from the AI service"}
    assert len(open_alerts(store, at(10, 45))) == 1


def test_a_good_read_resolves_it(store):
    report(store, body(src("sebi-updates", "SEBI updates", None)), at(10, 30))
    assert open_alerts(store, at(10, 30))[0]["title"].startswith("SEBI updates: no good read yet")
    assert report(store, body(src("sebi-updates", "SEBI updates", at(10, 50))), at(10, 55)) == {"fired": 0, "resolved": 1}
    assert open_alerts(store, at(10, 55)) == []


def test_it_is_listed_in_the_alerts_panel_and_is_never_a_sound_tier(store):
    report(store, body(src("sebi-updates", "SEBI updates", YESTERDAY_GOOD)), at(10, 30))
    with store.connect() as conn:
        [row] = [r for r in feed.service_only(conn, at(10, 30)) if r["kind"] == NEWS_SOURCE_SILENT]
    assert row["feed"]["name"] == "SEBI updates" and row["feed"]["last_good_at"] == YESTERDAY_GOOD.isoformat()
    assert NEWS_SOURCE_SILENT not in data_alert_types()   # not a data-loss kind; alerts-fx gives it no sound


def test_the_background_check_never_waits_and_runs_at_most_every_check_period(store, monkeypatch):
    from ideas.alerts import news_context
    monkeypatch.setattr(news_context, "configured", lambda: True)
    news_sources._last_check.clear()
    calls = []

    def fake_fetch():
        calls.append(1)
        return None
    assert news_sources.kick(store, at(10, 30), fetch=fake_fetch, mono=1000.0) is True
    assert news_sources.kick(store, at(10, 31), fetch=fake_fetch, mono=1060.0) is False   # not due yet
    news_sources._last_check.clear()
