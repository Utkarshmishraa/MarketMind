"""User decision 9 Oct 2026 (~01:05 IST): "the ban list doesn't change often — we should try every day, but in case
today's is missing, use the previous day's list."

D-35 (user 9 Oct 2026 ~09:20, supersedes that choice): when today's F&O ban list is not loaded, the most recent
PREVIOUS trading day's list (market calendar: weekends and exchange holidays skipped) is shown for INFORMATION only,
labelled "previous day's ban list (DD Mon) — today's not loaded yet" (basis PREVIOUS_DAY); the non-overridable fo_ban
check FAILS for stock F&O ideas until today's list loads. Today's list applies as soon as it is loaded (every call
re-reads the store; no restart). Index ideas (ban-exempt underlyings) are unaffected.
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
D35_REASON = "today's F&O ban list not loaded yet; yesterday's list shown for information"
NOW = datetime(2026, 10, 9, 2, 35, tzinfo=timezone.utc)   # 08:05 IST


def calendar(day: date) -> tuple[bool | None, str]:
    """A verified calendar: weekdays trade except the listed exchange holidays."""
    return (day.weekday() < 5 and day not in HOLIDAYS), ""


@pytest.fixture()
def store(tmp_path: Path) -> BanListStore:
    s = BanListStore(tmp_path / "orchestrator.sqlite3")
    s.initialize()
    return s


def test_d35_previous_day_list_is_information_only_and_stock_fo_is_blocked(store):
    """D-35 (user 9 Oct 2026 ~09:20, supersedes the ~01:05 fallback choice; re-review C-02): NSE publishes the list for
    trade date T on the evening of T-1, so yesterday's list cannot contain a stock that ENTERS the ban today. It is
    shown with its label for information only; stock F&O ideas are BLOCKED until today's list loads."""
    store.set_ban_list(["SAIL", "RBLBANK"], as_of=THU, source="NSE", file_trade_date=THU)
    ban = ban_gate.status(store, FRI, calendar)
    assert ban["basis"] == "PREVIOUS_DAY" and ban["basis_date"] == "2026-10-08"
    assert ban["label"] == LABEL_THU and ban["symbols"] == {"SAIL", "RBLBANK"}       # shown, for information
    assert ban["loaded"] is False                     # not evidence for today: every gate fails closed on it
    assert ban["information_only"] is True
    indices = frozenset({"NIFTY", "NIFTY 50"})
    assert ban_gate.new_entry_block(ban, "INFY", indices) == D35_REASON          # not in the old list: still blocked
    assert ban_gate.new_entry_block(ban, "SAIL", indices).startswith(D35_REASON)  # in the old list: blocked too
    assert ban_gate.new_entry_block(ban, "NIFTY", indices) is None                # indices remain exempt
    gate = {"ban_exempt_underlyings": ["NIFTY"]}
    for sym in ("INFY", "SAIL"):
        chk = risk_gate._fo_ban({"contract": {"underlying": sym}}, {"ban": ban}, {}, gate)
        assert chk["status"] == "FAIL" and chk["reason"].startswith(D35_REASON), chk
        assert chk["basis"] == "PREVIOUS_DAY" and chk["basis_label"] == LABEL_THU
    idx = risk_gate._fo_ban({"contract": {"underlying": "NIFTY"}}, {"ban": ban}, {}, gate)
    assert idx["status"] == "PASS"


def test_d35_fo_ban_fail_is_a_hard_block_in_the_gate(store):
    """fo_ban is non-overridable: the D-35 FAIL blocks the card and no override reason releases it."""
    store.set_ban_list([], as_of=THU, source="NSE", file_trade_date=THU)
    ban = ban_gate.status(store, FRI, calendar)
    gate = {"ban_exempt_underlyings": ["NIFTY"]}
    chk = risk_gate._fo_ban({"contract": {"underlying": "INFY"}}, {"ban": ban}, {}, gate)
    assert chk["status"] == "FAIL" and chk["reason"] == D35_REASON
    assert "fo_ban" in risk_gate.DEFAULT_NON_OVERRIDABLE


def test_todays_list_wins_as_soon_as_it_loads(store):
    store.set_ban_list(["SAIL"], as_of=THU, source="NSE", file_trade_date=THU)
    assert ban_gate.status(store, FRI, calendar)["basis"] == "PREVIOUS_DAY"
    assert ban_gate.new_entry_block(ban_gate.status(store, FRI, calendar), "INFY", frozenset()) == D35_REASON
    store.set_ban_list(["IDEA"], as_of=FRI, source="NSE", file_trade_date=FRI)   # the retry timer's later slot
    ban = ban_gate.status(store, FRI, calendar)                                  # same store object: no restart
    assert ban["basis"] == "TODAY" and ban["label"] is None and ban["symbols"] == {"IDEA"} and ban["loaded"] is True
    assert ban_gate.new_entry_block(ban, "INFY", frozenset()) is None              # applies immediately
    chk = risk_gate._fo_ban({"contract": {"underlying": "INFY"}}, {"ban": ban}, {}, {"ban_exempt_underlyings": []})
    assert chk["status"] == "PASS" and "basis" not in chk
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
    msg = warned["alerts"][0]["message"]
    assert "for information" in msg and "stock F&O ideas are blocked" in msg and "the gates use" not in msg
    closed = snap(None)
    assert closed["ban_list"]["fallback"] is None
    assert ("INCIDENT", "FO_BAN_LIST_NOT_LOADED") in [(a["severity"], a["kind"]) for a in closed["alerts"]]
    store = BanListStore(tmp_path / "o.sqlite3")
    store.set_ban_list([], as_of=THU, source="NSE")
    real = batch_health.ban_fallback(store, FRI)   # default calendar: Thu 8 Oct is a trading day
    assert real == fb
