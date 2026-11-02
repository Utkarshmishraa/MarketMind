"""T-2685 (owner 2 Nov 2026): live checks run by themselves in the session, so IN REVIEW tickets close on recorded
evidence. A `check` per ticket in the task database (scripts/tasks.py --check, validated on write); the watcher
scripts/live_checks.py (GET-only reads, one evidence row per result, --record closes only a DEPLOYED PASS ticket, a FAIL
never closes or reopens); the host watchdog starts it every 10 minutes inside 09:15-16:30 IST of a verified session day,
never while the stack rests. Fixed inputs, a fake HTTP reader, fixed clocks, the real session schedule; temp boards only.
Fails on the old code: tasks.py had no --check, there was no scripts/live_checks.py and no watchdog live_checks_step."""
import importlib.util
import json
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lc = _load("live_checks_t2685", "scripts/live_checks.py")
tasks = _load("tasks_t2685", "scripts/tasks.py")
wd = _load("watchdog_t2685", "deploy/docker/watchdog.py")

NOW = datetime.fromisoformat("2026-11-03T11:00:00+05:30")      # Tue 3 Nov 2026, in session
SESSION = {"session": True, "after_close": False}
CLOSED = {"session": False, "after_close": True}


def fake_get(answers: dict):
    """path -> (status, body); a path not listed does not answer."""
    calls = []

    def get(path):
        calls.append(path)
        if path in answers:
            status, body = answers[path]
            return status, body, ""
        return None, None, "URLError"
    get.calls = calls
    return get


def no_file(_rel):
    return None


def ev(check, *, get=None, rows=None, phase=SESSION, now=NOW):
    return lc.evaluate(lc.validate_check(check), get=get or fake_get({}), read_tail=lambda rel: rows,
                       now=now, phase=phase)


# ── validation ───────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("bad", [
    '{"kind": "http"}',                                                         # no path
    '{"kind": "ftp", "path": "/api/x"}',                                        # unknown kind
    '{"kind": "http", "path": "http://evil/api/x"}',                            # a host
    '{"kind": "http", "path": "/api/x", "expect": "~= 3"}',                     # unknown predicate
    '{"kind": "http", "path": "/api/x", "expect": "> big"}',                    # < > need a number
    '{"kind": "http", "path": "/api/x", "method": "POST"}',                     # unknown key (no writes)
    '{"kind": "log", "file": "local-data/docker/server-state/.env.local", "match": {"a": 1}}',   # a secret file
    '{"kind": "log", "file": "../x.jsonl", "match": {"a": 1}}',
    '{"kind": "log", "file": "local-data/x.jsonl", "match": {}}',
    '{"kind": "event", "path": "/api/x", "match": {"event_type": "X"}, "since": "yesterday-ish"}',
    '{"kind": "http", "path": "/api/x", "when": "night"}',
    '{"kind": "http", "path": "/api/x", "service": "nonsense"}',
    'not json',
])
def test_a_bad_check_is_refused_on_write(bad):
    with pytest.raises(ValueError):
        lc.validate_check(bad)


def test_a_good_check_is_stored_in_a_fixed_key_order():
    got = lc.validate_check('{"expect": "== ready", "json": "status", "path": "/api/ideas/status", "kind": "http"}')
    assert list(got) == ["kind", "path", "json", "expect"]


# ── each kind passes, fails and waits ────────────────────────────────────────────────────────────────────────────────
def test_http_kind_pass_fail_and_wait():
    get = fake_get({"/api/ideas/status": (200, {"status": "ready", "risk": {"trades": 2}, "rows": [{"s": "A"}]})})
    assert ev({"kind": "http", "path": "/api/ideas/status", "json": "status", "expect": "== ready"}, get=get)["result"] == "PASS"
    assert ev({"kind": "http", "path": "/api/ideas/status", "json": "risk.trades", "expect": "> 1"}, get=get)["result"] == "PASS"
    assert ev({"kind": "http", "path": "/api/ideas/status", "json": "rows.0.s", "expect": "contains A"}, get=get)["result"] == "PASS"
    failed = ev({"kind": "http", "path": "/api/ideas/status", "json": "risk.trades", "expect": "< 1"}, get=get)
    assert failed["result"] == "FAIL" and failed["value"] == 2
    assert ev({"kind": "http", "path": "/api/ideas/status", "json": "nope", "expect": "== 1"}, get=get)["result"] == "FAIL"
    assert ev({"kind": "http", "path": "/api/ideas/status", "json": "nope", "expect": "exists"}, get=get)["result"] == "FAIL"
    # no answer, a not-ready service, or a session-only check outside the session: WAIT, never FAIL
    assert ev({"kind": "http", "path": "/api/other", "json": "x"}, get=get)["result"] == "WAIT"
    busy = fake_get({"/api/x": (503, None)})
    assert ev({"kind": "http", "path": "/api/x", "json": "x"}, get=busy)["result"] == "WAIT"
    assert ev({"kind": "http", "path": "/api/ideas/status", "json": "status", "when": "session"}, get=get,
              phase=CLOSED)["result"] == "WAIT"
    assert ev({"kind": "http", "path": "/api/ideas/status", "json": "status", "when": "after_close"}, get=get,
              phase=SESSION)["result"] == "WAIT"
    # a route that is gone fails; without json the HTTP status is judged
    assert ev({"kind": "http", "path": "/api/gone", "json": "x"}, get=fake_get({"/api/gone": (404, None)}))["result"] == "FAIL"
    assert ev({"kind": "http", "path": "/api/ideas/status"}, get=get)["result"] == "PASS"


def test_log_kind_pass_fail_and_wait():
    rows = [{"event": "rest", "result": "failed", "at": "2026-11-02T22:00:00+05:30"},       # yesterday: not counted
            {"event": "rest", "result": "done", "at": "2026-11-03T09:20:00+05:30"},
            {"event": "start", "result": "done", "at": "2026-11-03T09:30:00+05:30"}]
    base = {"kind": "log", "file": "local-data/docker/watchdog/rest-log.jsonl", "match": {"event": "rest"}, "since": "today"}
    assert ev({**base, "json": "result", "expect": "== done"}, rows=rows)["result"] == "PASS"
    assert ev({**base, "json": "result", "expect": "== failed"}, rows=rows)["result"] == "FAIL"
    assert ev(base, rows=rows) == {"result": "PASS", "value": 1, "detail": ev(base, rows=rows)["detail"]}
    assert ev({**base, "match": {"event": "stop"}}, rows=rows)["result"] == "WAIT"                  # none yet
    assert ev({**base, "match": {"event": "stop"}, "json": "result"}, rows=rows)["result"] == "WAIT"
    assert ev(base, rows=None)["result"] == "WAIT"                                                  # no file yet
    assert ev({**base, "expect": ">= 2"}, rows=rows)["result"] == "WAIT"                            # not enough yet


def test_event_kind_waits_until_a_matching_event_appears():
    check = {"kind": "event", "path": "/api/ideas/alerts", "match": {"event_type": "PLAN_STOP"}, "since": "today",
             "json": "symbol", "expect": "contains NIFTY"}
    before = fake_get({"/api/ideas/alerts": (200, {"alerts": [{"event_type": "T1_HIT", "at": "2026-11-03T10:00:00"}]})})
    assert ev(check, get=before)["result"] == "WAIT"
    after = fake_get({"/api/ideas/alerts": (200, {"alerts": [
        {"event_type": "PLAN_STOP", "symbol": "NIFTY 24000 CE", "at": "2026-11-03T10:30:00+05:30"}]})})
    assert ev(check, get=after)["result"] == "PASS"
    wrong = fake_get({"/api/ideas/alerts": (200, [{"event_type": "PLAN_STOP", "symbol": "SENSEX",
                                                       "at": int(epoch("2026-11-03T10:30:00+05:30"))}])})
    assert ev(check, get=wrong)["result"] == "FAIL"
    assert ev(check, get=fake_get({"/api/ideas/alerts": (200, {"x": 1})}))["result"] == "FAIL"     # no event list


# ── the run and --record ─────────────────────────────────────────────────────────────────────────────────────────────
def item(tid: str, status: str, check: dict) -> tuple[dict, dict]:
    return {"id": tid, "status": status}, lc.validate_check(check)


UP = {"/api/ideas/status": (200, {"status": "ready", "n": 3})}
PASSING = {"kind": "http", "path": "/api/ideas/status", "json": "status", "expect": "== ready"}
FAILING = {"kind": "http", "path": "/api/ideas/status", "json": "n", "expect": "> 5"}
BUILD = {"web": "c0ef779e", "ideas": "c0ef779e", "collector": "c0ef779e"}
IN_BUILD = {"aaaaaaa1"}            # commits the fake git says the live build contains


def contains(commit, live):
    return commit in IN_BUILD and live == "c0ef779e"


def do_run(tmp_path, items, *, record=True, answers=UP):
    recorded = []

    def record_fn(ticket, note):
        recorded.append((ticket, note))
        return True, ""
    summary = lc.run(items, get=fake_get(answers), read_rows=no_file, now=NOW, phase=SESSION, build=BUILD,
                     out_dir=tmp_path, record=record, record_fn=record_fn, contains=contains,
                     state_of=lambda it: tasks.state(it.get("status", "")), clock=lambda: 0.0)
    rows = [json.loads(line) for line in (tmp_path / "2026-11-03.jsonl").read_text(encoding="utf-8").splitlines()] \
        if (tmp_path / "2026-11-03.jsonl").exists() else []
    return summary, recorded, rows


def test_record_closes_only_deployed_pass_tickets_and_a_fail_stays_open(tmp_path):
    items = [item("T-1", "IN REVIEW; aaaaaaa1", PASSING),        # PASS, deployed -> DONE
             item("T-2", "IN REVIEW; bbbbbbb2", PASSING),        # PASS, not in the live build -> stays
             item("T-3", "IN REVIEW; aaaaaaa1", FAILING),        # FAIL -> listed, never closed
             item("T-4", "IN PROGRESS; aaaaaaa1", PASSING),      # not IN REVIEW -> stays
             item("T-5", "IN REVIEW", PASSING)]                  # no commit -> stays
    summary, recorded, rows = do_run(tmp_path, items)
    assert [t for t, _ in recorded] == ["T-1"] and summary["closed"] == ["T-1"]
    note = recorded[0][1]
    assert note.startswith("Live check 3 Nov (live_checks.py, AUTO-HTTP): GET /api/ideas/status: status = ready")
    assert "11:00 IST" in note and "aaaaaaa1 in the live build" in note
    assert summary["fail"] and summary["fail"][0].startswith("T-3:")
    assert (summary["PASS"], summary["FAIL"], summary["WAIT"]) == (4, 1, 0)
    by = {r["ticket"]: r for r in rows}
    assert set(by) == {"T-1", "T-2", "T-3", "T-4", "T-5"}
    assert by["T-1"]["record"] == "closed DONE" and by["T-1"]["time_ist"] == "11:00:00"
    assert by["T-2"]["record"].startswith("not closed: bbbbbbb2 not in the live")
    assert "record" not in by["T-3"] and by["T-3"]["result"] == "FAIL" and by["T-3"]["value"] == 3
    assert by["T-4"]["record"].startswith("not closed: the ticket is IN PROGRESS")
    assert by["T-5"]["record"] == "not closed: no commit on the ticket"
    assert json.loads((tmp_path / "latest.json").read_text(encoding="utf-8"))["closed"] == ["T-1"]


def test_without_record_nothing_closes_and_a_service_scope_is_honoured(tmp_path):
    summary, recorded, _ = do_run(tmp_path, [item("T-1", "IN REVIEW; aaaaaaa1", PASSING)], record=False)
    assert recorded == [] and summary["PASS"] == 1
    ok, why = lc.deployed({"status": "IN REVIEW; aaaaaaa1"}, {"service": "trades"}, BUILD, contains)
    assert not ok and why == "no live build recorded for trades"
    assert lc.deployed({"status": "IN REVIEW; aaaaaaa1"}, {"service": ["web", "ideas"]}, BUILD, contains)[0]


def test_the_run_skips_while_the_app_is_down(tmp_path):
    summary, recorded, rows = do_run(tmp_path, [item("T-1", "IN REVIEW; aaaaaaa1", PASSING)], answers={})
    assert summary["skipped"].startswith("the app does not answer") and recorded == [] and rows == []


def test_reads_are_get_only_and_cached_per_run():
    seen = []

    class Resp:
        status = 200

        def read(self):
            return b'{"ok": true}'

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def opener(req, timeout):
        seen.append((req.get_method(), req.full_url, timeout))
        return Resp()
    reader = lc.Reader("http://127.0.0.1:4000", opener=opener)
    assert reader("/api/ideas/status") == (200, {"ok": True}, "")
    assert reader("/api/ideas/status") == (200, {"ok": True}, "")
    assert seen == [("GET", "http://127.0.0.1:4000/api/ideas/status", lc.READ_TIMEOUT_S)]
    with pytest.raises(ValueError):
        reader("http://elsewhere/api")


def test_the_live_build_comes_from_the_desired_records(tmp_path):
    (tmp_path / "desired.json").write_text(json.dumps({"services": {"web": {"sha8": "c0ef779e"},
                                                                    "ideas": {"sha8": "9a7774f4"}}}), encoding="utf-8")
    (tmp_path / "desired-collector.json").write_text(json.dumps({"services": {"collector": {"sha8": "c0ef779e"}}}),
                                                     encoding="utf-8")
    assert lc.live_build(tmp_path) == {"web": "c0ef779e", "ideas": "9a7774f4", "collector": "c0ef779e"}
    assert lc.ticket_sha("IN REVIEW; built 2 Nov; eff97367c") == "eff97367c"
    assert lc.ticket_sha("IN REVIEW; built 2 Nov 2026") is None


def test_the_watcher_window_is_the_session_day_from_the_one_reader():
    conf = {**wd.POLICY.load_conf(), "LIVE_CHECKS_START": "FO.open", "LIVE_CHECKS_END": "FO.close+50m"}
    at = lambda s: datetime.fromisoformat(s)   # noqa: E731
    assert lc.phase_at(at("2026-11-03T11:00:00+05:30"), conf)["in_window"] is True
    p = lc.phase_at(at("2026-11-03T16:00:00+05:30"), conf)
    assert p["in_window"] and p["after_close"] and not p["session"]
    assert lc.phase_at(at("2026-11-03T09:00:00+05:30"), conf)["in_window"] is False
    assert lc.phase_at(at("2026-11-03T16:30:00+05:30"), conf)["in_window"] is False
    assert lc.phase_at(at("2026-11-07T11:00:00+05:30"), conf)["in_window"] is False        # Saturday


# ── the watchdog schedule ────────────────────────────────────────────────────────────────────────────────────────────
def epoch(s: str) -> float:
    return datetime.fromisoformat(s).timestamp()


def step(when: str, state=None, *, blocked="", conf=None):
    started = []
    new_state: dict = {}
    note = wd.live_checks_step(conf or wd.POLICY.load_conf(), state or {}, new_state, epoch(when), blocked=blocked,
                               dry_run=False, launch=lambda: started.append(when) or "started")
    return note, new_state, started


def test_watchdog_runs_the_checks_every_10_minutes_inside_0915_1630_on_session_days():
    note, new_state, started = step("2026-11-03T09:15:00+05:30")
    assert note["action"] == "run" and started and new_state["live_checks_at"] == epoch("2026-11-03T09:15:00+05:30")
    again, _, started = step("2026-11-03T09:20:00+05:30", new_state)
    assert again["action"] == "none" and again["reason"].startswith("next in") and not started
    later, _, started = step("2026-11-03T09:25:00+05:30", new_state)
    assert later["action"] == "run" and started
    assert step("2026-11-03T16:29:00+05:30")[0]["action"] == "run"
    for hm in ("09:14", "16:30", "20:00", "03:00"):
        assert step(f"2026-11-03T{hm}:00+05:30")[0]["action"] == "none", hm
    assert step("2026-11-07T11:00:00+05:30")[0]["reason"].startswith("not a verified session day")   # Saturday
    assert step("2026-11-10T11:00:00+05:30")[0]["reason"].startswith("not a verified session day")   # NSE holiday


def test_watchdog_never_runs_the_checks_during_the_night_rest_a_deploy_or_when_switched_off():
    note, _, started = step("2026-11-03T11:00:00+05:30", blocked="the stack is resting for the night")
    assert note == {"action": "none", "reason": "the stack is resting for the night"} and not started
    off = {**wd.POLICY.load_conf(), "LIVE_CHECKS_ENABLED": "0"}
    assert step("2026-11-03T11:00:00+05:30", conf=off)[0]["reason"].startswith("off")


# ── the task database keeps the check ────────────────────────────────────────────────────────────────────────────────
BOARD = """# Board

## Tasks

| ID | Task | Owner | Status | Scope / acceptance |
|---|---|---|---|---|
| T-001 | P1 · First | Claude | IN REVIEW; aaaaaaa1 | Plain. |
"""


def test_tasks_add_and_update_store_a_validated_check_outside_board_md(tmp_path):
    root = tmp_path / "repo"
    (root / "docs" / "board-archive").mkdir(parents=True)
    (root / "docs" / "BOARD.md").write_text(BOARD, encoding="utf-8", newline="")
    tasks.Board(root).import_markdown()
    cli = lambda *a: tasks.main(["--root", str(root), *a])   # noqa: E731
    check = json.dumps(PASSING)
    assert cli("update", "T-001", "--check", check) == 0
    assert cli("add", "--title", "P2 · Second", "--check", '{"kind": "log", "file": "local-data/a.jsonl", '
                                                         '"match": {"e": "x"}}') == 0
    with pytest.raises(SystemExit, match="--check"):
        cli("update", "T-001", "--check", '{"kind": "http", "path": "/api/x", "method": "POST"}')
    items = {it["id"]: it for it in tasks._items(tasks.Board(root).read())}
    assert items["T-001"]["check"] == lc.validate_check(PASSING)
    assert items["T-002"]["check"]["kind"] == "log"
    assert '"check": {"kind": "http"' in (root / "docs" / "board.json").read_text(encoding="utf-8")
    assert "/api/ideas/status" not in (root / "docs" / "BOARD.md").read_text(encoding="utf-8")
    assert tasks.consistency_problems(root) == []
    tasks.Board(root).import_markdown(force=True)           # adopting BOARD.md keeps the checks it does not show
    assert tasks._items(tasks.Board(root).read())[0]["check"] == lc.validate_check(PASSING)
    assert cli("update", "T-001", "--check", "none") == 0
    assert "check" not in tasks._items(tasks.Board(root).read())[0]
    assert [i["id"] for i, _ in lc.open_checks(tasks.Board(root).read(), tasks)] == ["T-002"]
