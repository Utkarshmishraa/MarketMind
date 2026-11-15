"""T-2509 F4 / F5: GET /api/ideas/operations/board serves header.readiness {state READY|FIX, count, worst {id, words,
fix_href}, items[]} and header.data {prices_age_seconds, budget_seconds, capture OK|GAP|RESTING|DOWN, capture_reason,
as_of}, computed once on the server (ideas/header_facts.py) from the same facts as System > Health.

Old code: the board header had neither block (the web guessed "Ready" from header.causes and the capture from the
cards). SIMULATED status bodies, a fixed clock, the real session schedule only where named; no network, no Kite."""
from __future__ import annotations

import asyncio
import re
from datetime import date, datetime, timezone

import pytest

import shared.session
from ideas import header_facts as hf, ops_board
from ideas.tests.test_t1216_ops_board import STATUS, ai_down, store, summary_with  # noqa: F401 (fixture)

NOW = datetime(2026, 10, 30, 5, 0, tzinfo=timezone.utc)          # Fri 30 Oct 2026 10:30 IST, a session day
CARDS = [{"id": "ideas", "label": "Ideas", "health": "OK"}, {"id": "collector", "label": "Collector", "health": "OK"},
         {"id": "market-data", "label": "Market data", "health": "OK"}, {"id": "broker", "label": "Broker", "health": "OK"},
         {"id": "trades", "label": "Trades", "health": "OK"}, {"id": "jobs", "label": "Jobs", "health": "OK"},
         {"id": "ai", "label": "AI", "health": "UNAVAILABLE"}, {"id": "web", "label": "Web", "health": "OK"}]
VIEW = {"computed_at": NOW.isoformat(), "ticks": {"state": "live", "last_tick_age_s": 1.4},
        "datasets": [{"id": "ticks", "label": "Ticks", "gaps": [], "tone": "ok", "word": "Collecting now"},
                     {"id": "bars_1m", "label": "1-minute bars", "gaps": [], "tone": "ok", "word": "Collecting now"},
                     {"id": "daily", "label": "Daily bars", "gaps": ["2026-10-20"], "tone": "check"}]}
BAN = {"check": "PASS", "list": {"count": 3}}
GOOD = {**STATUS, "sources": {**STATUS["sources"], "kite": {"status": "OK", "state": "connected"},
                              "data": {"status": "OK", "nifty_context_age_seconds": 20.0, "budget_seconds": 180.0,
                                       "market_trading": True}}}
CASH = {"read_at": "2026-10-30T09:00:05+05:30", "day": "2026-10-30", "trading_day": True, "preopen": "09:00"}
SESSION_TODAY = {"checked_at": "2026-10-30T10:29:00+05:30",
                 "checks": [{"name": "Session recorder", "status": "PASS", "detail": "Last poll 30 s ago (one poll a minute)"}]}
CONTRACTS = {"symbols": {"NIFTY": {"symbol": "NIFTY", "state": "FRESH", "nearest_expiry": "2026-11-03",
                                   "expiries": ["2026-11-03", "2026-11-09", "2026-11-24"]}}}
FACTS = {"minDaysToExpiry": 2, "planExit": "15:15", "misFo": "15:25", "banSlots": ["08:05", "16:30"],
         "banEveningCutoff": "16:00", "misToday": {"day": "2026-10-30", "special": False, "fo": "15:25"}}
ITEMS = ["kite", "ban", "cal", "data", "market", "cash", "services", "jobs", "rec", "machine"]   # T-3202: the machine memory row


def build(status=GOOD, cards=CARDS, rest=None, view=VIEW, ban=BAN, schedule=None, now=NOW, budget=120.0, machine="live",
          cash=CASH, recorder=SESSION_TODAY, contracts=CONTRACTS, facts=FACTS):
    return hf.build(status=status, cards=cards, rest=rest, collection=view, collection_error=None if view else "x",
                    ban=ban, ban_error=None, schedule=schedule or shared.session.load(), now=now, budget_seconds=budget,
                    machine=machine, cash=cash, cash_error=None, recorder=recorder, recorder_error=None,
                    contracts=contracts, contracts_error=None, facts=facts)


def test_everything_fine_is_ready_with_the_kite_expiry():
    out = build()
    r = out["readiness"]
    assert r["state"] == "READY" and r["count"] == 0 and r["worst"] is None
    assert [i["id"] for i in r["items"]] == ITEMS
    kite = r["items"][0]
    assert kite["words"] == "Kite OK until 06:00" and kite["valid_until"] == "2026-10-31T06:00:00+05:30"
    assert out["data"] == {"prices_age_seconds": 1.4, "budget_seconds": 120.0, "capture": "OK", "capture_reason": None,
                           "as_of": NOW.isoformat(), "market_open": True}


def test_expired_kite_and_a_missing_ban_list_are_to_fix_worst_first():
    status = {**GOOD, "sources": {**GOOD["sources"], "kite": {"status": "FAULT", "state": "expired"}}}
    r = build(status=status, ban={"check": "FAIL", "reason": "no list"})["readiness"]
    assert r["state"] == "FIX" and r["count"] == 2
    assert r["worst"] == {"id": "kite", "words": "Kite login needed: the token has expired",
                          "fix_href": "/system?view=kite"}


def test_a_watch_item_keeps_ready_and_names_the_worst():
    r = build(ban={"check": "WARN", "reason": "Previous trading day's list (29 Oct)"})["readiness"]
    assert r["state"] == "READY" and r["count"] == 0 and r["watch_count"] == 1
    assert r["worst"]["id"] == "ban" and "29 Oct" in r["worst"]["words"]


def test_an_unverified_day_fails_closed():
    class Unverified:
        def day_state(self, day):
            return "UNKNOWN"

        def coverage(self, day):
            return {"state": "BLOCK", "detail": "no verified NSE holiday calendar"}
    r = build(schedule=Unverified())["readiness"]
    assert r["state"] == "FIX" and r["worst"]["id"] == "cal"
    broken = hf.build(status=GOOD, cards=CARDS, rest=None, collection=VIEW, collection_error=None, ban=BAN,
                      ban_error=None, schedule=None, now=NOW, budget_seconds=120.0)["readiness"]
    assert broken["state"] == "FIX" and broken["worst"]["id"] == "cal"


def test_capture_down_in_session_is_to_fix_and_resting_is_information():
    down = [{**c, "health": "FAULT"} if c["id"] == "collector" else c for c in CARDS]
    out = build(cards=down)
    assert out["data"]["capture"] == "DOWN" and "Collector" in out["data"]["capture_reason"]
    assert out["readiness"]["state"] == "FIX" and {i["id"] for i in out["readiness"]["items"] if i["level"] == "act"} \
        == {"data", "services"}
    resting = [{**c, "health": "UNAVAILABLE", "resting": True} if c["id"] == "collector" else c for c in CARDS]
    closed = {**GOOD, "market_open": False, "sources": {**GOOD["sources"], "data": {**GOOD["sources"]["data"],
                                                                                    "market_trading": False}}}
    quiet = build(cards=resting, status=closed, rest={"collector": True})
    assert quiet["data"]["capture"] == "RESTING" and quiet["readiness"]["state"] == "READY"


def test_old_ticks_in_session_or_a_live_dataset_gap_is_a_gap_off_market_age_is_not_judged():
    stale = {**VIEW, "ticks": {"state": "live", "last_tick_age_s": 300.0}}
    out = build(view=stale)
    assert out["data"]["capture"] == "GAP" and "300 s old (limit 120 s)" in out["data"]["capture_reason"]
    assert out["readiness"]["state"] == "READY" and out["readiness"]["worst"]["id"] == "data"
    closed = build(view=stale, status={**GOOD, "market_open": False})
    assert closed["data"]["capture"] == "OK" and closed["data"]["prices_age_seconds"] == 300.0
    gap = {**VIEW, "datasets": [{"id": "ticks", "label": "Ticks", "gaps": ["2026-10-29"], "tone": "check",
                                 "text": "missing 29 Oct"}]}
    assert build(view=gap)["data"]["capture"] == "GAP"
    unread = build(view=None)
    assert unread["data"]["capture"] == "GAP" and "not read" in unread["data"]["capture_reason"]


def test_the_board_serves_both_blocks_in_its_header(store):  # noqa: F811
    async def status_get():
        return GOOD

    async def collection():
        return VIEW
    board = ops_board.OpsBoard(status_get=status_get, summary=summary_with({}), store=store,
                               aiad_cfg=lambda: ("http://ai:8766", "tok"), http_get=ai_down, ttl=10.0,
                               monotonic=lambda: 0.0, now=lambda: NOW, jobs=lambda now: {"health": "OK"},
                               rest=lambda now: {"collector": False}, collection=collection, ban=lambda: BAN,
                               quote_stale=lambda: 120.0)
    header = asyncio.run(board.get())["header"]
    assert set(header["readiness"]) == {"state", "count", "watch_count", "worst", "items"}     # old code: KeyError
    assert header["data"]["capture"] in ("OK", "DOWN", "GAP") and header["data"]["budget_seconds"] == 120.0
    assert [i["id"] for i in header["readiness"]["items"]] == ITEMS


def test_an_unwired_ban_list_or_view_is_said_never_fine(store):  # noqa: F811
    async def status_get():
        return GOOD
    board = ops_board.OpsBoard(status_get=status_get, summary=summary_with({}), store=store,
                               aiad_cfg=lambda: ("http://ai:8766", "tok"), http_get=ai_down, ttl=10.0,
                               monotonic=lambda: 0.0, now=lambda: NOW, jobs=lambda now: {"health": "OK"},
                               rest=lambda now: {"collector": False})
    header = asyncio.run(board.get())["header"]
    by_id = {i["id"]: i for i in header["readiness"]["items"]}
    assert by_id["ban"]["level"] == "watch" and "not wired" in by_id["ban"]["words"]
    # T-2514: an unwired cash read or recorder is said as not checked (watch), never fine
    assert by_id["cash"]["level"] == "watch" and "not wired" in by_id["cash"]["words"]
    assert by_id["rec"]["level"] == "watch" and "not wired" in by_id["rec"]["words"]
    assert header["data"]["capture"] in ("GAP", "DOWN")


@pytest.mark.parametrize("now, until", [(datetime(2026, 10, 30, 0, 0, tzinfo=timezone.utc), "2026-10-30T06:00:00+05:30"),
                                        (datetime(2026, 10, 30, 0, 30, tzinfo=timezone.utc), "2026-10-31T06:00:00+05:30")])
def test_the_kite_token_works_until_the_next_0600_ist(now, until):
    from shared.contracts.kite_session import token_day, token_valid_until
    assert token_valid_until(now).isoformat() == until
    assert token_day(datetime(2026, 10, 5, 5, 59, tzinfo=shared.session.IST)) == "2026-10-04"


# T-2509 W: the per-check rules the web computed itself until now (core/web/lib/readiness.js banCheck, calendarCheck,
# dataCheck, sessionChecks; the Health services and jobs items) are the server's alone; one test per served item rule.
@pytest.mark.parametrize("state, level", [("connected", "info"), ("expired", "act"), ("unconfigured", "act"),
                                          ("unverified", "watch"), (None, "watch")])
def test_kite_item_rule(state, level):
    item = hf.kite_item({"state": state} if state else None, NOW)
    assert item["level"] == level and item["fix_href"] == "/system?view=kite"


@pytest.mark.parametrize("ban, level, words", [
    ({"check": "PASS", "list": {"count": 3}}, "info", "Ban list loaded (3 names)"),
    ({"check": "N/A"}, "info", "Ban list not needed today"),
    ({"check": "WARN", "reason": "Previous trading day's list (29 Oct)"}, "watch", "Previous trading day's list (29 Oct)"),
    ({"check": "FAIL"}, "act", "Ban list missing: stock-option ideas are held"),
    (None, "watch", "Ban list not read (HTTP 502)"),
])
def test_ban_item_rule(ban, level, words):
    item = hf.ban_item(ban, "HTTP 502" if ban is None else None)
    assert (item["level"], item["words"]) == (level, words)


@pytest.mark.parametrize("day_state, coverage, level", [
    ("OPEN", {"state": "OK"}, "info"), ("WEEKEND", {"state": "OK"}, "info"), ("HOLIDAY", None, "info"),
    ("OPEN", {"state": "WARN", "detail": "Holiday calendar ends in 20 days"}, "watch"),
    ("OPEN", {"state": "BLOCK", "detail": "no verified calendar"}, "act"),
    ("UNVERIFIED", None, "act"), ("SPECIAL_PENDING", None, "act"), (None, None, "act"),
])
def test_calendar_item_rule_fails_closed(day_state, coverage, level):
    assert hf.calendar_item(day_state, coverage)["level"] == level


@pytest.mark.parametrize("data, level", [
    ({"capture": "OK", "market_open": True}, "info"),
    ({"capture": "GAP", "capture_reason": "ticks gap", "market_open": True}, "watch"),
    ({"capture": "DOWN", "capture_reason": "Collector", "market_open": True}, "act"),
    ({"capture": "DOWN", "capture_reason": "Collector", "market_open": False}, "watch"),
    ({"capture": "RESTING", "market_open": False}, "info"),
])
def test_data_item_rule(data, level):
    # T-2514: the data service's own age moved to the market item (one item per fact; there it is act now when late)
    assert hf.data_item(data)["level"] == level


def test_services_item_rule_a_resting_collector_is_never_down():
    resting = [{**c, "health": "UNAVAILABLE", "resting": True} if c["id"] == "collector" else c for c in CARDS]
    assert hf.services_item(resting)["words"] == "All services answering"
    down = [{**c, "health": "FAULT"} if c["id"] == "broker" else c for c in resting]
    assert hf.services_item(down)["level"] == "act" and hf.services_item(down)["words"] == "Down: Broker"
    warn = [{**c, "health": "WARN"} if c["id"] == "trades" else c for c in CARDS]
    assert hf.services_item(warn)["level"] == "watch"
    # the AI and the jobs card have their own items, never "services down"
    assert hf.services_item([{**c, "health": "FAULT"} if c["id"] in ("ai", "jobs") else c for c in CARDS])["level"] == "info"


@pytest.mark.parametrize("jobs, level", [({"id": "jobs", "health": "OK"}, "info"), ({"id": "jobs", "health": "WARN"}, "watch"),
                                         ({"id": "jobs", "health": "UNAVAILABLE"}, "watch"), (None, "watch")])
def test_jobs_item_rule(jobs, level):
    cards = [c for c in CARDS if c["id"] != "jobs"] + ([jobs] if jobs else [])
    assert hf.jobs_item(cards)["level"] == level


# ── T-2514: the checks that left System > Health with T-2509 W, restored as server items (one rule test each). The
# rules are the web's until a86e0eb92 (core/web/lib/readiness.js cashCheck, sessionChecks, calendarCheck, banCheck;
# components/system/health-summary.js marketItem, kiteItem): same pass rule, levels and words. Old code: none of these
# items was served (AttributeError / missing ids), and the kite item said "not set up" (act) on the dev PC.
@pytest.mark.parametrize("machine, state, level, words", [
    ("dev", "unconfigured", "info", "Dev PC: no Kite login, by design"),     # old: act "Kite not set up on this machine"
    ("dev", "connected", "info", "Dev PC: no Kite login, by design"),
    ("live", "unconfigured", "act", "Kite not set up on this machine"),
    (None, "unconfigured", "act", "Kite not set up on this machine"),         # role not set: judged as the live PC
])
def test_kite_item_knows_the_machine_role(machine, state, level, words):
    item = hf.kite_item({"state": state}, NOW, machine)
    assert (item["level"], item["words"]) == (level, words)
    assert item["state"] == ("dev" if machine == "dev" else state)           # the one Kite reading the chip words


def test_the_board_reads_the_machine_role_on_a_dev_pc():
    r = build(machine="dev", status={**GOOD, "sources": {**GOOD["sources"], "kite": {"state": "unconfigured"}}},
              cash={"read_at": None, "day": None, "trading_day": True, "preopen": "09:00"})["readiness"]
    assert r["state"] == "READY"                                            # old: "2 to fix: Kite login +1"
    by_id = {i["id"]: i for i in r["items"]}
    assert by_id["kite"]["words"] == "Dev PC: no Kite login, by design"
    assert by_id["cash"]["level"] == "info" and "by design" in by_id["cash"]["words"]


def test_the_machine_role_is_one_reader_for_broker_and_decisions(monkeypatch, tmp_path):
    from shared import machine_role as mr
    monkeypatch.setattr(mr, "MIA_CONF", tmp_path / "none.conf")
    monkeypatch.setattr(mr, "LIVE_MACHINES", tmp_path / "none.txt")
    monkeypatch.setenv("MARKETMIND_ROLE", "dev")
    assert ops_board._machine() == "dev"
    monkeypatch.setenv("MARKETMIND_ROLE", "live")
    assert ops_board._machine() == "live"


IST_08_00 = datetime(2026, 10, 30, 2, 30, tzinfo=timezone.utc)              # Fri 30 Oct 2026 08:00 IST
SAT_11_30 = datetime(2026, 10, 31, 6, 0, tzinfo=timezone.utc)               # Sat 31 Oct 2026 11:30 IST


@pytest.mark.parametrize("cash, now, level, words", [
    ({"read_at": "2026-10-30T09:00:05+05:30", "day": "2026-10-30", "trading_day": True, "preopen": "09:00"}, NOW,
     "info", "First margins read 09:00"),
    ({"read_at": "2026-10-30T09:00:05+05:30", "day": "2026-10-30", "trading_day": False, "preopen": None}, SAT_11_30,
     "info", "First margins read 09:00 on Fri 30 Oct (the last session)"),
    ({"read_at": None, "day": None, "trading_day": False, "preopen": None}, SAT_11_30,
     "info", "No session today: no cash read is due (no earlier read stored)"),
    ({"read_at": None, "day": None, "trading_day": True, "preopen": "09:00"}, IST_08_00,
     "info", "Waits for the first margins read at or after 09:00"),
    ({"read_at": None, "day": None, "trading_day": True, "preopen": "09:00"}, NOW,
     "act", "Not read yet today: Kite cash and lots not available on idea cards"),
    ({"read_at": None, "day": None, "trading_day": None, "preopen": None}, NOW,     # unverified day: fails closed
     "act", "Not read yet today: Kite cash and lots not available on idea cards"),
    (None, NOW, "watch", "Cash read not checked (OperationalError)"),
])
def test_cash_item_rule_says_when_never_the_figure(cash, now, level, words):
    item = hf.cash_item(cash, now, machine="live", error="OperationalError")
    assert (item["level"], item["words"]) == (level, words) and item["fix_href"] == "/system?view=kite"
    assert "₹" not in item["words"] and not re.search(r"\d{4,}", item["words"])


def test_cash_read_state_carries_no_figure():
    from ideas import capital_snapshot
    capital_snapshot.bind(None)
    capital_snapshot.reset_memory()
    try:
        capital_snapshot.record({"opening_balance": 250000.0, "live_balance": 240000.0, "collateral": 0.0,
                                 "fetched_at": "2026-10-30T09:01:00+05:30"}, datetime(2026, 10, 30, 3, 31, tzinfo=timezone.utc))
        state = capital_snapshot.first_read(NOW)
    finally:
        capital_snapshot.reset_memory()
    assert state == {"read_at": "2026-10-30T09:01:00+05:30", "day": "2026-10-30", "trading_day": True, "preopen": "09:00"}


@pytest.mark.parametrize("check, level, words", [
    ({"status": "PASS", "detail": "Last poll 30 s ago (one poll a minute)"}, "info", "Last poll 30 s ago (one poll a minute)"),
    ({"status": "PASS", "detail": "Last write 60 s ago"}, "info", "Last write at 10:29:00"),
    ({"status": "UNKNOWN", "detail": "No recording for today yet (starts 08:50 IST)"}, "info",
     "No recording for today yet (starts 08:50 IST)"),
    ({"status": "FAIL", "detail": "Last poll 200 s ago (one poll a minute)"}, "act",
     "Stopped: Last poll 200 s ago (one poll a minute) · no timing evidence for the evening review; nothing else is affected"),
    (None, "watch", "Session recorder not checked (HTTP 502)"),
])
def test_recorder_item_rule(check, level, words):
    today = None if check is None else {"checks": [{"name": "Session recorder", **check}]}
    item = hf.recorder_item(today, NOW, "HTTP 502")
    assert (item["level"], item["words"]) == (level, words)


def test_the_board_reads_the_recorder_from_the_broker_session_checks():
    seen = []

    async def http_get(url, headers, timeout):
        seen.append(url)
        return 200, SESSION_TODAY
    body = asyncio.run(ops_board.session_checks_reader(http_get, env={"SERVER_INTERNAL_URL": "http://broker:8000"})())
    assert seen == ["http://broker:8000/session/today"] and body["checks"][0]["name"] == "Session recorder"

    async def down(url, headers, timeout):
        return 502, None
    with pytest.raises(RuntimeError):
        asyncio.run(ops_board.session_checks_reader(down, env={})())


MD = {"id": "market-data", "label": "Market data", "health": "OK"}
LIVE_SRC = {"nifty_context_age_seconds": 20.0, "budget_seconds": 180.0, "market_trading": True}


@pytest.mark.parametrize("card, source, view, level, words", [
    (MD, LIVE_SRC, None, "info", "Live: last update 20 s ago"),
    (MD, {**LIVE_SRC, "nifty_context_age_seconds": 400.0}, None, "act",
     "Late: last update 6 min ago, it should be within 3 min"),
    (MD, {**LIVE_SRC, "nifty_context_age_seconds": None}, None, "act",
     "Late: the last update time is not reported, it should be within 3 min"),
    (MD, {**LIVE_SRC, "nifty_context_age_seconds": 64800.0, "market_trading": False}, None, "info",
     "Market closed: last update 18 h ago; nothing new until the next session"),
    (MD, LIVE_SRC, {"level": "act", "headline": "Act now: Ticks"}, "watch",
     "Live: last update 20 s ago · data collection: Act now: Ticks"),
    ({**MD, "health": "FAULT"}, {**LIVE_SRC, "market_trading": False}, None, "act", "Not answering (last update 20 s ago)"),
    ({**MD, "health": "UNAVAILABLE", "resting": True}, None, None, "info", "Resting overnight: it starts with the morning start"),
    (None, None, None, "watch", "Not on the board: the market data service is not on the operations board"),
])
def test_market_item_rule(card, source, view, level, words):
    item = hf.market_item(card, source, view, market_open=True)
    assert (item["level"], item["words"]) == (level, words)


BAN_ATTEMPTS = [{"attempted_at": "2026-10-30T02:35:00+00:00", "trigger": "TIMER", "status": "FAILED",
                 "error": "ReadTimeout after 1 attempt(s)"},
                {"attempted_at": "2026-10-30T04:50:00+00:00", "trigger": "RETRY", "status": "OK",
                 "file_trade_date": "2026-10-29", "count": 2}]
NEXT_TRY = " · next automatic try 16:30 (that one is for the next trading day)"


@pytest.mark.parametrize("ban, level, words", [
    ({"check": "FAIL", "attempts": BAN_ATTEMPTS, "retry": {"wait_seconds": 40}}, "act",
     "Ban list missing: stock-option ideas are held" + NEXT_TRY),
    ({"check": "WARN", "reason": "Previous trading day's list (29 Oct)", "attempts": []}, "watch",
     "Previous trading day's list (29 Oct)" + NEXT_TRY),
])
def test_ban_item_names_the_fetch_attempts_and_the_next_automatic_try(ban, level, words):
    item = hf.ban_item(ban, now=NOW, slots=FACTS["banSlots"], cutoff=FACTS["banEveningCutoff"])
    assert (item["level"], item["words"]) == (level, words)
    if ban["attempts"]:
        assert item["lines"] == ["08:05 timer: FAILED (ReadTimeout after 1 attempt(s))",
                                 "10:20 Retry NSE fetch: OK · file trade date 29-OCT-2026 · 2 names",
                                 "Retry NSE fetch possible in 40 s (one request at a time keeps NSE from blocking this machine)"]
    else:
        assert item["lines"] == ["no fetch attempt recorded since the previous evening"]
    late = hf.ban_item(ban, now=datetime(2026, 10, 30, 12, 0, tzinfo=timezone.utc), slots=FACTS["banSlots"])
    assert "next automatic try" not in late["words"]                         # none left today


@pytest.mark.parametrize("now, contracts, line, words_end", [
    (NOW, CONTRACTS, "NIFTY weekly Tue 3 Nov · 2 trading sessions left after today (expiry day counted) · then weekly Mon 9 Nov",
     "a trading day"),
    (datetime(2026, 11, 3, 5, 0, tzinfo=timezone.utc), CONTRACTS,
     "NIFTY expires today · no fresh entry on expiring contracts (minimum days to expiry 2) · plan exit 15:15 · "
     "Zerodha MIS 15:25 · F&O close 15:40", "NIFTY expires today"),   # the CAS era F&O close (session_schedule.yaml)
    (NOW, None, "expiries not available · contract facts unreadable (not wired)", "a trading day"),
])
def test_calendar_item_carries_the_coming_expiries(now, contracts, line, words_end):
    out = hf.build(status=GOOD, cards=CARDS, rest=None, collection=VIEW, collection_error=None, ban=BAN, ban_error=None,
                   schedule=shared.session.load(), now=now, budget_seconds=120.0, machine="live", cash=CASH,
                   recorder=SESSION_TODAY, contracts=contracts, facts=FACTS)
    cal = next(i for i in out["readiness"]["items"] if i["id"] == "cal")
    assert cal["level"] == "info" and cal["words"].endswith(words_end) and line in cal["lines"]


@pytest.mark.parametrize("mis, end", [
    ({"day": "2026-11-08", "special": True, "fo": "15:25", "cas_stocks": "15:20", "non_cas_stocks": "15:20",
      "evidence": [{"url": "https://zerodha.com/marketintel/bulletin/461711/x", "title": "Muhurat", "retrieved": "2026-10-29"}]},
     "F&O contracts 15:25 · stocks with F&O 15:20 · other stocks 15:20 (Zerodha bulletin 461711, checked 29 Oct 2026)"),
    ({"day": "2026-11-08", "special": True, "fo": None, "cas_stocks": None, "non_cas_stocks": None, "evidence": []},
     "not available · Zerodha has not published MIS square-off times for this session; do not assume the regular-day times"),
])
def test_calendar_item_on_a_special_session_cites_the_mis_time_or_says_not_known(mis, end):
    detail = hf.calendar_detail(date(2026, 11, 8), shared.session.load(), CONTRACTS, None, {**FACTS, "misToday": mis})
    assert detail["lines"][-1].startswith("Zerodha MIS square-off today (Diwali Muhurat trading): ")
    assert detail["lines"][-1].endswith(end)


def test_a_weekend_names_the_next_session_and_a_holiday_ahead_is_a_line():
    cal = next(i for i in build(now=SAT_11_30)["readiness"]["items"] if i["id"] == "cal")
    assert cal["words"] == "Calendar verified: weekend · next session Mon 2 Nov"
    lines = hf.calendar_detail(date(2026, 11, 2), shared.session.load(), CONTRACTS, None, FACTS)["lines"]
    assert "Tue 10 Nov is an exchange holiday · next session after it Wed 11 Nov" in lines


def test_t3409_fix_links_name_the_new_system_pages():
    """T-3409 (owner 12 Nov 2026): the Jobs tab joined System > Health, so the jobs, the calendar and the ban list link
    its cards (#jobs-chain, #ban); Kite and the cash read stay on Kite and accounts. No retired tab address is served."""
    assert hf.FIX_HREF["jobs"] == hf.FIX_HREF["cal"] == "/system#jobs-chain"
    assert hf.FIX_HREF["ban"] == "/system#ban"
    assert hf.FIX_HREF["kite"] == hf.FIX_HREF["cash"] == "/system?view=kite"
    assert not any(re.search(r"view=(jobs|storage|settings|strategies)|tab=ai", h) for h in hf.FIX_HREF.values())
