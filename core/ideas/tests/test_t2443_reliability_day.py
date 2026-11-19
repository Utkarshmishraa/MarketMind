"""T-2443 (reliability review 30 Oct, section 3): GET /api/ideas/operations/reliability, the trader's daily reliability
numbers on System > Health. Before this nothing reported them (the route did not exist; T-1247 withdrawn alerts and
T-1339 repeats were found by hand). Each measure from fixture data with a fixed clock (Thu 29 Oct 2026, 13:00 IST, the
real session calendar): a temporary ideas database built by the real IdeaStore migrations, a temporary operations
store, a fake market-data snapshot status. No Kite, no network, no orders.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import shared.session
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import reliability_day as rd
from ideas.clock import IST
from ideas.ideas.store import IdeaStore
from ideas.operations import Operations
from ideas.storage import Repository

SCHEDULE = shared.session.load()
DAY = date(2026, 10, 29)                                   # Thu 29 Oct 2026, a trading day
NOW = datetime(2026, 10, 29, 13, 0, tzinfo=IST)            # 225 minutes after the 09:15 F&O open
LIMIT = 60.0


def ist(h, m, s=0):
    return datetime(2026, 10, 29, h, m, s, tzinfo=IST).astimezone(timezone.utc).isoformat()


@pytest.fixture
def ideas(tmp_path):
    store = IdeaStore(tmp_path / "ideas.db", "LIVE")
    store.initialize()
    from ideas.ideas import journal
    journal.ensure_schema(store)
    with store.connect() as c:
        cards = [  # (event, recorded IST, quote age)
            ("e1", (9, 20), 5.0), ("e2", (9, 40), 75.0), ("e3", (10, 5), None), ("e4", (10, 30), 12.0)]
        for event, (h, m), age in cards:
            c.execute("INSERT INTO idea_card_verdicts (event_id, idea_id, mode, session, recorded_at, quote_age_s) "
                      "VALUES (?,?,?,?,?,?)", (event, f"i-{event}", "LIVE", DAY.isoformat(), ist(h, m), age))
        # T-2457: each card's inbox row; event_at is its trigger bar's close (e4 has none: an untimed card)
        for event, close in (("e1", ist(9, 19, 30)), ("e2", ist(9, 35)), ("e3", ist(10, 4, 50)), ("e4", None)):
            c.execute("INSERT INTO notification_inbox (event_id, received_at, event_at, source, category, test, title, "
                      "message, payload_json, status) VALUES (?,?,?,'LIVE','OPTION_IDEA',0,'t','m','{}','PENDING_APPROVAL')",
                      (event, ist(9, 0), close))
        c.execute("INSERT INTO idea_card_verdicts (event_id, idea_id, mode, session, recorded_at, quote_age_s) "
                  "VALUES ('r1','i-r1','REPLAY',?,?,999)", (DAY.isoformat(), ist(9, 50)))   # a replay: never counted

        def alert(aid, kind, symbol, source="quote", test=0):
            c.execute("INSERT INTO alerts (alert_id, kind, subject, session, severity, state, first_fired_at, fired_at, "
                      "last_seen_at, expires_at, cooldown_s, producer, symbol, data_source, test) "
                      "VALUES (?,?,?,?,'action','RESOLVED',?,?,?,?,0,'IDEAS',?,?,?)",
                      (aid, kind, f"{kind}|{symbol}", DAY.isoformat(), ist(9, 0), ist(9, 0), ist(9, 0), ist(15, 30),
                       symbol, source, test))

        def event(aid, h, m, s, action, reason=None, age=None):
            c.execute("INSERT INTO alert_events (alert_id, at, action, reason, data_age_s) VALUES (?,?,?,?,?)",
                      (aid, ist(h, m, s), action, reason, age))
        alert("a1", "ENTRY", "PRESTIGE")            # fired, withdrawn 20 s later, fired again (a repeat), expired late
        event("a1", 9, 30, 0, "FIRED", age=3.0)
        event("a1", 9, 30, 20, "RESOLVED", "cleared")
        event("a1", 9, 45, 0, "REFIRED", age=90.0)
        event("a1", 10, 15, 0, "EXPIRED", "ttl")
        alert("a2", "ENTRY", "TCS")                 # dismissed by the trader 10 s after firing: not a withdrawal
        event("a2", 11, 0, 0, "FIRED", age=2.0)
        event("a2", 11, 0, 10, "DISMISSED")
        alert("a3", "LIQUIDITY_WORSENED", "TCS", source="bar")   # superseded within 60 s: not a withdrawal; bar-based
        event("a3", 11, 5, 0, "FIRED", age=400.0)
        event("a3", 11, 5, 30, "RESOLVED", "SUPERSEDED (by EXIT)")
        alert("t1", "ENTRY", "TEST", test=1)        # a test alert: never counted
        event("t1", 12, 0, 0, "FIRED", age=500.0)
        event("t1", 12, 0, 5, "RESOLVED", "cleared")
    return store


def ops_store(tmp_path, reports, requests):
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    with ops.store.connect() as conn:
        for at, cpu in reports:
            r = {"captured_at": at, "services": [
                {"service": name, "status": "UP", "runtime": {"pid": 1, "cpu_seconds": value}}
                for name, value in zip(("ORCHESTRATOR", "INSIGHT"), cpu)]}
            conn.execute("INSERT INTO operational_reports VALUES (?,?)", (at, json.dumps(r)))
        for i, (at, service, ms, route) in enumerate(requests):
            payload = {"data": {"duration_ms": ms, "status": 200, "method": "GET", "route": route}}
            conn.execute("INSERT INTO operational_events VALUES (?,?,?,?,?)",
                         (f"r{i}", at, service, "http_request", json.dumps(payload)))
    return ops.store


def test_freshness_counts_moments_with_a_quote_older_than_its_limit_by_hour(ideas):
    with ideas.connect() as c:
        out = rd.freshness(c, DAY.isoformat(), LIMIT)
    # cards: 09 (5 s, 75 s), 10 (no quote time, 12 s); quote alerts: 09:30 3 s, 09:45 90 s, 11:00 2 s; the bar alert,
    # the test alert and the replay card are left out
    assert out["status"] == "measured" and out["level"] == "watch"
    assert (out["moments"], out["old"], out["no_time"]) == (7, 2, 1)
    hours = {h["hour"]: h for h in out["by_hour"]}
    assert hours["09"]["moments"] == 4 and hours["09"]["old"] == 2 and hours["09"]["cards"] == 2
    assert hours["10"]["no_time"] == 1 and hours["11"]["moments"] == 1
    assert out["limit_source"] == "ideas.yaml approval_quote.max_quote_age_seconds"


def test_t2457_bar_age_at_decision_from_each_cards_bar_close(ideas):
    """T-2457 part 1: card first recorded minus its trigger bar's close (inbox event_at). Old code: 'not_measured'."""
    with ideas.connect() as c:
        bars = rd.freshness(c, DAY.isoformat(), LIMIT)["bars"]
    # e1 30 s, e2 300 s, e3 10 s; e4 has no bar time; the replay card is left out
    assert bars["status"] == "measured" and (bars["cards"], bars["no_bar_time"]) == (4, 1)
    assert (bars["p50_s"], bars["p95_s"], bars["max_s"]) == (30.0, 300.0, 300.0)


def test_alert_quality_withdrawn_within_60_s_and_repeats_of_one_setup(ideas):
    with ideas.connect() as c:
        out = rd.alert_quality(c, DAY.isoformat())
    assert out["firings"] == 4                                    # a1 x2, a2, a3 (t1 is a test alert)
    assert out["withdrawn"] == 1 and out["withdrawn_examples"][0]["symbol"] == "PRESTIGE"
    assert out["withdrawn_examples"][0]["seconds"] == 20.0
    assert out["repeat_firings"] == 1 and out["repeat_examples"] == [{"kind": "ENTRY", "symbol": "PRESTIGE", "firings": 2}]


def test_t3809_a_position_closed_notice_is_not_withdrawn_and_reasons_are_counted(ideas):
    """16 Nov 2026: "alerts withdrawn 29 of 309" counted PERSONAL_CLOSED notices that end the moment they are told
    (POSITION_CLOSED, 0 s). Old code: counted as withdrawn, and no reason breakdown."""
    with ideas.connect() as c:
        c.execute("INSERT INTO alerts (alert_id, kind, subject, session, severity, state, first_fired_at, fired_at, "
                  "last_seen_at, expires_at, cooldown_s, producer, symbol, data_source, test) VALUES "
                  "('p1','PERSONAL_CLOSED','x',?,'action','RESOLVED',?,?,?,?,0,'TRACKER','NIFTY','quote',0)",
                  (DAY.isoformat(), ist(10, 0), ist(10, 0), ist(10, 0), ist(15, 30)))
        c.execute("INSERT INTO alert_events (alert_id, at, action, reason) VALUES ('p1',?,'FIRED',NULL)", (ist(10, 0),))
        c.execute("INSERT INTO alert_events (alert_id, at, action, reason) VALUES ('p1',?,'RESOLVED',"
                  "'POSITION_CLOSED (TRACKER:PERSONAL_TRADE)')", (ist(10, 0),))
        out = rd.alert_quality(c, DAY.isoformat())
    assert out["firings"] == 5 and out["withdrawn"] == 1
    assert out["withdrawn_by_reason"] == [{"kind": "ENTRY", "reason": "cleared", "count": 1}]


def test_t3868_a_repeat_is_the_same_contract_again_not_another_alert_on_the_same_underlying(ideas):
    """17-18 Nov 2026: "repeat firings 153 of 379" counted every alert of one kind on one underlying: 20 separate trades
    of the owner on NIFTY were 19 repeats, every 'not offered' contract of BANKEX a repeat. Old code: 5 repeats here."""
    def alert(c, aid, kind, subject, symbol, contract=None, position=None):
        c.execute("INSERT INTO alerts (alert_id, kind, subject, session, severity, state, first_fired_at, fired_at, "
                  "last_seen_at, expires_at, cooldown_s, producer, symbol, data_source, test, tradingsymbol, position_id) "
                  "VALUES (?,?,?,?,'action','RESOLVED',?,?,?,?,0,'IDEAS',?,'quote',0,?,?)",
                  (aid, kind, subject, DAY.isoformat(), ist(9, 0), ist(9, 0), ist(9, 0), ist(15, 30), symbol, contract,
                   position))
        c.execute("INSERT INTO alert_events (alert_id, at, action, reason) VALUES (?,?,'FIRED',NULL)", (aid, ist(10, 0)))
    with ideas.connect() as c:
        for n in range(3):   # three separate trades of the owner on NIFTY, two of them on one contract
            alert(c, f"po{n}", "PERSONAL_OPENED", f"pos:P{n}:opened", "NIFTY", "SIMNIFTY26NOV25200PE" if n else "SIMNIFTY26NOV25300CE",
                  f"P{n}")
        alert(c, "n1", "NOT_OFFERED", "sym:SIMBANKEX26NOV69700PE", "BANKEX", "SIMBANKEX26NOV69700PE")
        alert(c, "n2", "NOT_OFFERED", "sym:SIMBANKEX26NOV69800PE", "BANKEX", "SIMBANKEX26NOV69800PE")
        # the real repeat: one idea Ready again on the contract it was Ready on (a new alert per episode before T-4054)
        alert(c, "r1", "READY_TO_TAKE", "idea:i9:episode:1", "SIMADANI", "SIMADANI26NOV1420CE")
        alert(c, "r2", "READY_TO_TAKE", "idea:i9:episode:2", "SIMADANI", "SIMADANI26NOV1420CE")
        out = rd.alert_quality(c, DAY.isoformat())
    assert out["firings"] == 4 + 7
    assert (out["repeat_firings"], out["repeat_setups"]) == (2, 2)
    assert out["repeat_examples"] == [
        {"kind": "ENTRY", "symbol": "PRESTIGE", "firings": 2},
        {"kind": "READY_TO_TAKE", "symbol": "SIMADANI", "firings": 2, "contract": "SIMADANI26NOV1420CE"}]


def test_t3809_restarts_from_deploys_apart_from_unplanned(tmp_path):
    """System page 17 Nov: "app restarts 9, service restarts 25" for 16 Nov with no way to tell a deploy from a crash.
    The watchdog's copy of the deploy record (deploys.json) splits them. Old code: deploys 'not_available'."""
    lo, hi = rd.day_bounds(DAY)
    rows = [{"at": "2026-10-29T01:12:06+05:30", "sha": "a", "target": "all", "lane": "deploy/gate", "reached": True, "rollback": False},
            {"at": "2026-10-29T09:16:51+05:30", "sha": "b", "target": "web", "lane": "hotfix", "reached": True, "rollback": False},
            {"at": "2026-10-29T11:00:00+05:30", "sha": "c", "target": "all", "lane": "deploy/gate", "reached": False, "rollback": False},
            {"at": "2026-10-29T12:00:00+05:30", "sha": "d", "target": "all", "lane": "auto-rollback", "reached": True, "rollback": True},
            {"at": "2026-10-28T23:00:00+05:30", "sha": "e", "target": "ideas", "lane": "hotfix", "reached": True, "rollback": False}]
    (tmp_path / "deploys.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")
    counts = rd.deploy_counts(tmp_path, lo, hi)
    assert {k: v for k, v in counts.items() if k != "times"} == {"stack": 2, "rollbacks": 1, "service_deploys": {"client": 1},
                                                              "lanes": {"deploy/gate": 1, "hotfix": 1, "auto-rollback": 1}}
    dep = rd.deploys(tmp_path, 3, counts)
    assert (dep["status"], dep["stack_deploys"], dep["unplanned_stack_restarts"], dep["level"]) == ("measured", 2, 1, "watch")
    assert rd.deploys(tmp_path, 2, counts)["level"] == "info"
    # restarts matched to the deploys by time (review 17 Nov: a whole-app deploy does not recreate an unchanged service,
    # so a count alone would absorb its crash): client at 01:10 (the 01:12 deploy), 09:15 (its hotfix), 10:00 (a crash);
    # ideas at 01:11 and 11:59 (the 12:00 rollback) and 14:00 (a crash)
    restart = {"status": "measured", "restarts": 6, "services": [
        {"service": "client", "restarts": 3, "restarts_at": ["2026-10-29T01:10:00+05:30", "2026-10-29T09:15:00+05:30", "2026-10-29T10:00:00+05:30"]},
        {"service": "ideas", "restarts": 3, "restarts_at": ["2026-10-29T01:11:00+05:30", "2026-10-29T11:59:00+05:30", "2026-10-29T14:00:00+05:30"]}]}
    split = rd.split_restarts(restart, counts)
    assert [(s["service"], s["deploys"], s["unplanned"]) for s in split["services"]] == [("client", 2, 1), ("ideas", 2, 1)]
    assert split["unplanned"] == 2
    # review S8: a record that is valid JSON but not the watchdog's shape is the deploys measure's error
    (tmp_path / "deploys.json").write_text("[1, 2]", encoding="utf-8")
    import pytest as _pytest
    with _pytest.raises(ValueError):
        rd.deploy_counts(tmp_path, lo, hi)
    assert rd.deploy_counts(tmp_path / "none", lo, hi) is None and rd.split_restarts(restart, None) is restart


def test_measures_say_not_measured_when_the_store_has_no_such_record(tmp_path):
    import sqlite3
    conn = sqlite3.connect(tmp_path / "empty.db")
    assert rd.freshness(conn, DAY.isoformat(), LIMIT)["status"] == "not_measured"
    assert rd.alert_quality(conn, DAY.isoformat())["status"] == "not_measured"


def test_capture_minutes_per_dataset_and_labelled_gaps_against_the_session_so_far():
    status = {"symbols": {"NIFTY": {"snapshots": 440, "minutes": 220}, "BANKNIFTY": {"snapshots": 400, "minutes": 200}},
              "index_minutes": 221,
              "gaps": [{"time": "10:12", "timestamp": "2026-10-29T10:12:00+05:30", "reason": "market-data restarted"},
                       {"time": "10:13", "timestamp": "2026-10-29T10:13:00+05:30", "reason": "market-data restarted"},
                       {"time": "11:40", "timestamp": "2026-10-29T11:40:00+05:30", "reason": "every option chain failed"}]}
    out = rd.capture(status, None, DAY, NOW, SCHEDULE)
    assert out["status"] == "measured" and out["expected_minutes"] == 225 and out["level"] == "watch"
    named = {d["name"]: d for d in out["datasets"]}
    assert named["NIFTY option chain"]["minutes"] == 220 and named["Index prices"]["share"] == round(221 / 225, 4)
    assert out["gap_minutes"] == 3
    assert out["gaps"][0] == {"from": "10:12", "to": "10:13", "minutes": 2, "reason": "market-data restarted"}
    assert out["engine"]["status"] == "not_measured"   # no collector read given


def test_t2457_engine_ticks_and_bars_per_session_minute():
    """T-2457 part 2: the collector's per-minute counts over the F&O session minutes so far (09:15-13:00 = 225). Old
    code: the engine line was always 'not_measured'."""
    minutes = {}
    t = datetime(2026, 10, 29, 9, 15, tzinfo=IST)
    while t < NOW:
        key = f"{t:%H:%M}"
        if not ("10:00" <= key <= "10:02" or key == "11:30"):           # 4 minutes without a tick
            minutes[key] = {"ticks": 40, "bars": 0 if key == "12:59" else 10}   # the last minute's bars not closed yet
        t += timedelta(minutes=1)
    minutes["09:10"] = {"ticks": 9, "bars": 0}                          # pre-open: outside the session minutes
    out = rd.capture({"symbols": {}, "index_minutes": 225, "gaps": []}, None, DAY, NOW, SCHEDULE,
                     ({"minutes": minutes}, None))["engine"]
    assert out["status"] == "measured" and out["expected_minutes"] == 225
    assert (out["tick_minutes"], out["bar_minutes"]) == (221, 220) and out["ticks"] == 221 * 40
    assert out["quiet"] == [{"from": "10:00", "to": "10:02", "minutes": 3}, {"from": "11:30", "to": "11:30", "minutes": 1}]
    down = rd.capture(None, "x", DAY, NOW, SCHEDULE, (None, "ConnectError"))["engine"]
    assert down["status"] == "error" and "ConnectError" in down["why"]
    empty = rd.capture(None, "x", DAY, NOW, SCHEDULE, ({"minutes": {}}, None))["engine"]
    assert empty["status"] == "not_kept"


def test_capture_on_a_holiday_and_when_market_data_does_not_answer():
    holiday = rd.capture(None, None, date(2026, 10, 20), datetime(2026, 10, 20, 12, 0, tzinfo=IST), SCHEDULE)
    assert holiday["status"] == "no_session" and holiday["why"] == "market holiday"   # Dussehra, 20 Oct 2026
    down = rd.capture(None, "ConnectError", DAY, NOW, SCHEDULE)
    assert down["status"] == "error" and "ConnectError" in down["why"]


def test_deploys_are_not_available_inside_the_stack_but_say_what_is_seen(tmp_path):
    (tmp_path / "last-deploy").write_text("﻿deploy d4127a6022269148ee88aeb70dfeeb5051742046\n", encoding="utf-8")
    out = rd.deploys(tmp_path, 2)
    assert out["status"] == "not_available" and out["record"].endswith("deploy-log.tsv")
    assert out["stack_restarts"] == 2 and out["last_deploy"]["sha"] == "d4127a602"
    assert rd.deploys(None, None)["last_deploy"] is None


def test_restart_latency_first_five_minutes_after_a_restart_vs_the_rest_of_the_day(tmp_path):
    # probe reports every minute 10:00-10:10; decisions restarts alone between 10:04 and 10:05 (cpu drops)
    reports = [(ist(10, m), (100.0 + m if m < 5 else 1.0 + m, 50.0 + m)) for m in range(0, 11)]
    slow = [(ist(10, 4, 30 + i * 5), "ORCHESTRATOR", 2000.0 + i, "/api/ideas/inbox") for i in range(6)]
    calm = [(ist(11, 0, i), "ORCHESTRATOR", 100.0, "/api/ideas/inbox") for i in range(20)]
    probes = [(ist(10, 5, 1), "ORCHESTRATOR", 9000.0, "/health")]          # a /health probe: never a read
    store = ops_store(tmp_path, reports, slow + calm + probes)
    lo, hi = rd.day_bounds(DAY)
    with store.connect() as conn:
        out, stack = rd.restart_latency(conn, lo, NOW.astimezone(timezone.utc), {"ORCHESTRATOR": 500.0})
    assert stack == 0 and out["restarts"] == 1 and out["level"] == "watch"
    svc = out["services"][0]
    assert svc["service"] == "ideas" and svc["after"]["reads"] == 6 and svc["after"]["first_ms"] == 2000.0
    assert svc["steady"]["reads"] == 20 and svc["steady"]["p95_ms"] == 100.0 and svc["over_budget"] is True


def test_route_serves_the_day_cached_with_every_measure(tmp_path, ideas):
    store = ops_store(tmp_path, [], [])
    calls = []

    async def snapshot(base, day):
        calls.append(day)
        return {"symbols": {"NIFTY": {"minutes": 225}}, "index_minutes": 225, "gaps": []}, None
    clock = [0.0]
    view = rd.ReliabilityView(idea_connect=ideas.connect, ops_connect=store.connect, insight_url="http://md:8004",
                              snapshot=snapshot, now=lambda: NOW.astimezone(timezone.utc), monotonic=lambda: clock[0],
                              schedule_load=lambda: SCHEDULE, state_dir=lambda: None, quote_limit=lambda: LIMIT,
                              budgets=lambda: {})
    app = FastAPI()
    app.include_router(rd.build_router(view))
    client = TestClient(app)
    body = client.get("/api/ideas/operations/reliability").json()
    assert body["schema"] == rd.SCHEMA and body["day"] == "2026-10-29"
    assert [m["id"] for m in body["measures"]] == ["freshness", "alerts", "capture", "deploys", "restart_latency",
                                                     "memory"]
    assert body["measures"][2]["datasets"][0]["share"] == 1.0
    client.get("/api/ideas/operations/reliability")
    assert calls == ["2026-10-29"]                                   # cached: one build per TTL
    assert client.get("/api/ideas/operations/reliability?day=2026-10-28").json()["day"] == "2026-10-28"
    assert client.get("/api/ideas/operations/reliability?day=29-10-2026").status_code == 422


def test_one_unreadable_store_is_that_measures_error_never_the_answer(ideas):
    def broken():
        raise OSError("disk")
    out = rd.build(DAY, NOW.astimezone(timezone.utc), schedule=SCHEDULE, idea_connect=ideas.connect,
                   ops_connect=broken, snapshot=(None, "ConnectError"), state_dir=None, quote_limit_s=LIMIT, budgets={})
    by = {m["id"]: m for m in out["measures"]}
    assert by["restart_latency"]["status"] == "error" and by["freshness"]["status"] == "measured"
    assert by["capture"]["status"] == "error"


def test_default_day_is_the_session_now_belongs_to():
    early = datetime(2026, 10, 30, 6, 30, tzinfo=IST)      # 06:30 Fri belongs to Thursday's session
    assert rd.default_day(early, SCHEDULE) == DAY
