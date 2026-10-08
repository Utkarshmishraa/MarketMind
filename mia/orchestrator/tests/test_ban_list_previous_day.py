"""User decision 9 Oct 2026 (~01:05 IST): "the ban list doesn't change often — we should try every day, but in case
today's is missing, use the previous day's list."

When today's F&O ban list is not loaded, the gates use the most recent PREVIOUS trading day's loaded list (market
calendar: weekends and exchange holidays skipped), labelled "previous day's ban list (DD Mon) — today's not loaded
yet" (basis PREVIOUS_DAY). Only with no list from the last 3 trading days does the gate fail closed. Today's list
replaces the fallback as soon as it is loaded (every call re-reads the store; no restart). Indices stay exempt.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from orchestrator import ban_list as ban_mod
from orchestrator import batch_health
from orchestrator.ban_list import BanListStore
from orchestrator.ideas import ban_gate, risk_gate

THU = date(2026, 10, 8)
FRI = date(2026, 10, 9)
MON = date(2026, 10, 12)
HOLIDAYS = {date(2026, 10, 2), date(2026, 10, 20)}   # config/market_calendar.json (Gandhi Jayanti, Dussehra)
LABEL_THU = "previous day's ban list (08 Oct) — today's not loaded yet"
NOW = datetime(2026, 10, 9, 2, 35, tzinfo=timezone.utc)   # 08:05 IST


def calendar(day: date) -> tuple[bool | None, str]:
    """A verified calendar: weekdays trade except the listed exchange holidays."""
    return (day.weekday() < 5 and day not in HOLIDAYS), ""


@pytest.fixture()
def store(tmp_path: Path) -> BanListStore:
    s = BanListStore(tmp_path / "orchestrator.sqlite3")
    s.initialize()
    return s


def test_previous_day_list_is_used_with_its_label(store):
    store.set_ban_list(["SAIL", "RBLBANK"], as_of=THU, source="NSE", file_trade_date=THU)
    ban = ban_gate.status(store, FRI, calendar)
    assert ban["loaded"] is True and ban["basis"] == "PREVIOUS_DAY" and ban["basis_date"] == "2026-10-08"
    assert ban["label"] == LABEL_THU and ban["symbols"] == {"SAIL", "RBLBANK"}
    indices = frozenset({"NIFTY", "NIFTY 50"})
    assert ban_gate.new_entry_block(ban, "INFY", indices) is None                 # not in the previous list: allowed
    assert ban_gate.new_entry_block(ban, "SAIL", indices) == (
        "SAIL is in the F&O ban period (no new positions) — " + LABEL_THU)           # banned, and says on which list
    assert ban_gate.new_entry_block(ban, "NIFTY", indices) is None                # indices remain exempt
    # the approval gate's fo_ban check: PASS with the label and basis (shown amber), FAIL for a banned name
    gate = {"ban_exempt_underlyings": ["NIFTY"]}
    ok = risk_gate._fo_ban({"contract": {"underlying": "INFY"}}, {"ban": ban}, {}, gate)
    assert ok["status"] == "PASS" and ok["basis"] == "PREVIOUS_DAY" and ok["reason"] == f"INFY not in the {LABEL_THU}"
    bad = risk_gate._fo_ban({"contract": {"underlying": "SAIL"}}, {"ban": ban}, {}, gate)
    assert bad["status"] == "FAIL" and LABEL_THU in bad["reason"]


def test_todays_list_wins_as_soon_as_it_loads(store):
    store.set_ban_list(["SAIL"], as_of=THU, source="NSE", file_trade_date=THU)
    assert ban_gate.status(store, FRI, calendar)["basis"] == "PREVIOUS_DAY"
    store.set_ban_list(["IDEA"], as_of=FRI, source="NSE", file_trade_date=FRI)   # the retry timer's later slot
    ban = ban_gate.status(store, FRI, calendar)                                  # same store object: no restart
    assert ban["basis"] == "TODAY" and ban["label"] is None and ban["symbols"] == {"IDEA"}
    assert ban_gate.new_entry_block(ban, "SAIL", frozenset()) is None
    assert ban_gate.new_entry_block(ban, "IDEA", frozenset()) == "IDEA is in the F&O ban period (no new positions)"


def test_nothing_within_three_trading_days_fails_closed(store):
    store.set_ban_list([], as_of=date(2026, 10, 5), source="NSE")   # Mon: 4 trading days before Fri 9 Oct
    ban = ban_gate.status(store, FRI, calendar)
    assert ban["loaded"] is False and ban["basis"] == "NONE" and ban["label"] is None
    assert ban_gate.new_entry_block(ban, "INFY", frozenset()) == ban_gate.unknown_reason("2026-10-09")
    assert ban_gate.new_entry_block(ban, "NIFTY", frozenset({"NIFTY"})) is None   # indices still exempt
    store.set_ban_list([], as_of=date(2026, 10, 6), source="NSE")   # Tue: the 3rd trading day back counts
    assert ban_gate.status(store, FRI, calendar)["basis_date"] == "2026-10-06"
    # an unreadable store stays fail closed
    class Broken:
        def loaded(self, _day):
            raise OSError("disk")
    assert ban_gate.status(Broken(), FRI, calendar)["loaded"] is False


def test_weekend_and_holiday_previous_trading_day(store):
    # Monday uses Friday's list (Sat/Sun skipped): the window is Fri 9, Thu 8, Wed 7 Oct
    assert ban_gate.previous_trading_days(MON, calendar=calendar) == [FRI, THU, date(2026, 10, 7)]
    store.set_ban_list(["SAIL"], as_of=FRI, source="NSE")
    assert ban_gate.status(store, MON, calendar)["label"] == "previous day's ban list (09 Oct) — today's not loaded yet"
    # Mon 5 Oct after the Fri 2 Oct holiday: Thu 1 Oct is the previous trading day
    assert ban_gate.previous_trading_days(date(2026, 10, 5), calendar=calendar) == [
        date(2026, 10, 1), date(2026, 9, 30), date(2026, 9, 29)]
    # Wed 21 Oct after the Tue 20 Oct holiday: Mon 19, Fri 16, Thu 15; Wed 14 is 4 trading days back -> not used
    store.set_ban_list(["IDEA"], as_of=date(2026, 10, 14), source="NSE")
    assert ban_gate.status(store, date(2026, 10, 21), calendar)["loaded"] is False
    store.set_ban_list(["IDEA"], as_of=date(2026, 10, 15), source="NSE")
    assert ban_gate.status(store, date(2026, 10, 21), calendar)["basis_date"] == "2026-10-15"
    # an unverified calendar (None) counts the day as a trading day: the window only gets shorter (fail closed)
    assert ban_gate.previous_trading_days(MON, calendar=lambda d: (None, "not verified")) == [
        date(2026, 10, 11), date(2026, 10, 10), FRI]


def test_real_market_calendar_skips_the_gandhi_jayanti_holiday():
    """The default calendar is config/market_calendar.json (2 Oct 2026 is an exchange holiday there)."""
    assert ban_gate.previous_trading_days(date(2026, 10, 5)) == [date(2026, 10, 1), date(2026, 9, 30), date(2026, 9, 29)]


def test_session_state_reads_warn_with_the_label_then_fail_closed(store):
    def state():
        return ban_mod.ban_state(store, today=FRI, trading_day=True, now=NOW, calendar=calendar)

    none = state()
    assert none["check"] == "FAIL" and none["basis"] == "NONE" and "last 3 trading days" in none["reason"]
    store.set_ban_list(["SAIL"], as_of=THU, source="NSE", file_trade_date=THU)
    warn = state()
    assert warn["check"] == "WARN" and warn["basis"] == "PREVIOUS_DAY" and warn["reason"] == LABEL_THU
    assert warn["fallback"]["as_of_date"] == "2026-10-08" and warn["fallback"]["list"]["names"] == ["SAIL"]
    store.set_ban_list([], as_of=FRI, source="NSE", file_trade_date=FRI)
    ok = state()
    assert ok["check"] == "PASS" and ok["basis"] == "TODAY" and ok["fallback"] is None


def test_batch_health_previous_day_is_a_warning_and_none_is_an_incident(tmp_path):
    from orchestrator.tests.test_batch_health import EVENTS_CONFIG, job, settings_for
    s = settings_for(tmp_path, [job("market_events", "market_events.cli")])

    def snap(fallback):
        return batch_health.build_snapshot(settings=s, state={"jobs": {}}, events_config=EVENTS_CONFIG, source_status=[],
                                           ban_loaded=lambda d: False, is_trading_day=lambda d: True, today=FRI,
                                           observed_at=NOW, ban_fallback=lambda d: fallback)

    fb = {"as_of_date": "2026-10-08", "label": LABEL_THU}
    warned = snap(fb)
    assert warned["ban_list"]["fallback"] == fb
    assert [(a["severity"], a["kind"]) for a in warned["alerts"]] == [("WARNING", "FO_BAN_LIST_PREVIOUS_DAY")]
    closed = snap(None)
    assert closed["ban_list"]["fallback"] is None
    assert ("INCIDENT", "FO_BAN_LIST_NOT_LOADED") in [(a["severity"], a["kind"]) for a in closed["alerts"]]
    store = BanListStore(tmp_path / "o.sqlite3")
    store.set_ban_list([], as_of=THU, source="NSE")
    real = batch_health.ban_fallback(store, FRI)   # default calendar: Thu 8 Oct is a trading day
    assert real == fb
