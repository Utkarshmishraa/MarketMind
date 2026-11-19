"""T-3743: the after-deploy live-check pack (scripts/live_check_pack.py + scripts/live_check_pack.yaml): one board-row evidence line
per ticket from checks defined as data, read only, time-aware through the one session reader, with a dry run.
Fake HTTP / docker / file layer and fixed clocks; the real session schedule. Fails on the old code: there was no pack runner."""
import importlib.util
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cp = _load("live_check_pack_t3743", "scripts/live_check_pack.py")
lc = cp.lc()

IN_SESSION = datetime.fromisoformat("2026-11-20T11:00:00+05:30")      # Fri 20 Nov 2026, F&O open
AFTER_CLOSE = datetime.fromisoformat("2026-11-20T16:00:00+05:30")
OFF_MARKET = datetime.fromisoformat("2026-11-19T22:41:00+05:30")      # Thu night
SATURDAY = datetime.fromisoformat("2026-11-21T11:00:00+05:30")


def phase(now):
    return lc.phase_at(now)


class FakeIO:
    """get / logs / stat from dicts; every call is recorded so a test can prove what was (not) read."""

    def __init__(self, answers=None, logs=None, files=None):
        self.answers, self.log_texts, self.files = answers or {}, logs or {}, files or {}
        self.calls = []

    def get(self, path):
        self.calls.append(("GET", path))
        if path not in self.answers:
            return None, None, "URLError", None
        status, body, *ms = self.answers[path]
        return status, body, "", (ms[0] if ms else 12.0)

    def logs(self, container, since):
        self.calls.append(("LOGS", container, since))
        if container not in self.log_texts:
            return None, "no such container"
        return self.log_texts[container], ""

    def stat(self, rel):
        self.calls.append(("STAT", rel))
        return self.files.get(rel)


def http(**kw):
    return {"id": kw.pop("id", "c1"), "ticket": kw.pop("ticket", "T-3975"), "what": kw.pop("what", "the read"), "kind": "http", **kw}


def run(check, io, now=OFF_MARKET):
    return cp.run_check(cp.validate_check(check), io, now, phase(now))


# ── the format ────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("bad", [
    {"id": "a", "ticket": "T-1", "what": "w", "kind": "http", "path": "/api/x"},                          # ticket
    {"id": "a", "ticket": "T-3975", "what": "w", "kind": "http", "path": "http://evil/api/x"},          # a host
    {"id": "a", "ticket": "T-3975", "what": "w", "kind": "http", "path": "/api/x/../y"},                # ..
    {"id": "a", "ticket": "T-3975", "what": "w", "kind": "http", "path": "/api/x", "method": "POST"},   # unknown key: no verbs
    {"id": "a", "ticket": "T-3975", "what": "w", "kind": "http", "path": "/api/x", "json": "a"},        # json needs expect
    {"id": "a", "ticket": "T-3975", "what": "w", "kind": "http", "path": "/api/x", "expect": "~ 1", "json": "a"},
    {"id": "a", "ticket": "T-3975", "what": "w", "kind": "http", "path": "/api/x", "when": "tomorrow"},
    {"id": "a", "ticket": "T-3975", "what": "w", "kind": "exec", "path": "/api/x"},                      # unknown kind
    {"id": "a", "ticket": "T-3975", "what": "w", "kind": "log", "container": "postgres", "since": "5m", "pattern": "x"},
    {"id": "a", "ticket": "T-3975", "what": "w", "kind": "log", "container": "marketmind-prod-ideas", "since": "5 minutes", "pattern": "x"},
    {"id": "a", "ticket": "T-3975", "what": "w", "kind": "log", "container": "marketmind-prod-ideas", "since": "5m", "pattern": "("},
    {"id": "a", "ticket": "T-3975", "what": "w", "kind": "file", "path": "local-data/docker/server-state/.env.local"},   # a secret file
    {"id": "a", "ticket": "T-3975", "what": "w", "kind": "file", "path": "../outside.txt"},
    {"id": "a", "ticket": "T-3975", "what": "w", "kind": "file", "path": "/etc/passwd"},
    {"id": "a", "ticket": "T-3975", "what": "w", "kind": "file", "path": "C:/Windows/win.ini"},
])
def test_a_check_that_could_write_or_leave_the_app_is_refused(bad):
    with pytest.raises(ValueError):
        cp.validate_check(bad)


def test_the_pack_is_valid_has_unique_ids_and_covers_tonights_features():
    checks = cp.load_pack()
    assert 25 <= len(checks) <= 40
    assert len({c["id"] for c in checks}) == len(checks)
    assert {c["kind"] for c in checks} == {"http", "log", "file"}
    paths = {c.get("path") for c in checks}
    for needed in ("/api/ideas/day-review/table", "/api/ideas/paper-capital?capital=100000", "/api/trades/personal/watch",
                   "/api/ideas/backtest/view/notebook", "/api/ideas/view/system/strategies", "/api/ideas/desk/view"):
        assert needed in paths, needed
    assert all(c["path"].startswith("/api/") for c in checks if c["kind"] == "http")      # only the app's GET routes


def test_a_pack_with_a_repeated_id_or_wrong_schema_is_refused():
    one = {"id": "a", "ticket": "T-3975", "what": "w", "kind": "http", "path": "/api/x"}
    with pytest.raises(ValueError, match="twice"):
        cp.validate_pack({"schema": cp.SCHEMA, "checks": [one, dict(one)]})
    with pytest.raises(ValueError):
        cp.validate_pack({"schema": "other", "checks": [one]})


def test_every_route_in_the_pack_exists_in_the_code_on_this_tree():
    """The routes were read from the merged code: a renamed route fails here, not after the deploy."""
    sources = "\n".join(p.read_text(encoding="utf-8", errors="replace") for sub in ("core/ideas", "core/trades", "core/broker/src")
                        for p in (ROOT / sub).rglob("*.py") if "tests" not in p.parts)
    for c in cp.load_pack():
        if c["kind"] != "http":
            continue
        route = c["path"].split("?")[0]
        route = route.replace("/api/broker/kite", "/kite")
        parent = route.rsplit("/", 1)[0]    # a route served from a path parameter or a table of tabs: its parent is declared
        assert any(f"{q}{route}{q}" in sources or f"{q}{parent}/{{" in sources or f"{q}{parent}{q}" in sources for q in "\"'"), route


# ── json paths ────────────────────────────────────────────────────────────────────────────────────────────────────────
BODY = {"rows": [{"family": "A", "status": "Paper", "paper_standing": {"record": "r"}}, {"family": "B", "status": "Act"}],
        "indices": [{"provider_symbol": "NSE:NIFTY 50", "has_members": True}, {"provider_symbol": "BSE:SENSEX", "has_members": True}]}


def test_pick_reads_keys_indexes_lengths_and_filtered_items():
    assert cp.pick(BODY, "rows.#") == (2, None)
    assert cp.pick(BODY, "rows.0.family") == ("A", None)
    assert cp.pick(BODY, "rows[family=A&status=Paper].paper_standing.record") == ("r", None)
    assert cp.pick(BODY, "indices[provider_symbol=BSE:SENSEX].has_members") == (True, None)
    value, miss = cp.pick(BODY, "rows[family=B].paper_standing")
    assert value is None and miss.kind == "key"
    value, miss = cp.pick(BODY, "rows[family=Z].paper_standing")
    assert value is None and miss.kind == "item"


# ── http ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_passing_http_check_names_the_route_and_what_was_seen():
    io = FakeIO({"/api/x": (200, {"schema": "day_table/1", "rows": [1, 2]})})
    result, evidence = run(http(path="/api/x", asserts=[{"json": "schema", "expect": "== day_table/1"},
                                                          {"json": "rows.#", "expect": "== 2", "note": "rows"}]), io)
    assert result == cp.PASS
    assert "GET /api/x" in evidence and "schema = day_table/1" in evidence and "rows = 2" in evidence and evidence.endswith("22:41 IST")
    assert io.calls == [("GET", "/api/x")]


def test_a_wrong_value_a_missing_key_and_a_bad_status_fail():
    io = FakeIO({"/api/x": (200, {"schema": "old/1"}), "/api/gone": (404, None), "/api/html": (200, None)})
    assert run(http(path="/api/x", json="schema", expect="== day_table/1"), io)[0] == cp.FAIL
    assert run(http(path="/api/x", json="nothing", expect="exists"), io)[0] == cp.FAIL
    result, evidence = run(http(path="/api/gone"), io)
    assert result == cp.FAIL and "HTTP 404" in evidence
    assert run(http(path="/api/html", json="a", expect="exists"), io)[0] == cp.FAIL          # not JSON
    assert run(http(path="/api/down"), io)[0] == cp.FAIL                                      # no answer is a failure after a deploy


def test_a_read_over_its_time_limit_fails_even_when_the_value_is_right():
    io = FakeIO({"/api/x": (200, {"ok": True}, 2500.0)})
    result, evidence = run(http(path="/api/x", json="ok", expect="== true", max_ms=1500), io)
    assert result == cp.FAIL and "over the 1500 ms limit" in evidence
    assert run(http(path="/api/x", json="ok", expect="== true", max_ms=3000), io)[0] == cp.PASS


def test_an_item_that_has_not_appeared_yet_is_needs_next_session_not_a_failure():
    io = FakeIO({"/api/x": (200, BODY)})
    check = http(path="/api/x", asserts=[
        {"json": "rows[family=Z&status=Paper].paper_standing.record", "expect": "exists", "missing_item": "needs_next_session"}])
    assert run(check, io)[0] == cp.NEXT
    seen = http(path="/api/x", asserts=[
        {"json": "rows[family=A&status=Paper].paper_standing.record", "expect": "exists", "missing_item": "needs_next_session"}])
    assert run(seen, io)[0] == cp.PASS
    # a present item with the wrong content still fails: the wait is only for an item that is not there
    wrong = http(path="/api/x", asserts=[
        {"json": "rows[family=B].paper_standing.record", "expect": "exists", "missing_item": "needs_next_session"}])
    assert run(wrong, io)[0] == cp.FAIL


# ── time ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("now, when, expected, reads", [
    (OFF_MARKET, "session", cp.NEXT, 0),
    (SATURDAY, "session", cp.NEXT, 0),               # an unverified or non-session day fails closed too
    (AFTER_CLOSE, "session", cp.NEXT, 0),
    (IN_SESSION, "session", cp.PASS, 1),
    (IN_SESSION, "after_close", cp.NEXT, 0),
    (AFTER_CLOSE, "after_close", cp.PASS, 1),
    (OFF_MARKET, "any", cp.PASS, 1),
])
def test_a_check_that_needs_the_market_is_not_read_and_not_guessed_off_market(now, when, expected, reads):
    io = FakeIO({"/api/x": (200, {"ok": True})})
    result, evidence = run(http(path="/api/x", json="ok", expect="== true", when=when), io, now)
    assert result == expected
    assert len(io.calls) == reads
    if expected == cp.NEXT:
        assert "not read, not guessed" in evidence


# ── logs and files ────────────────────────────────────────────────────────────────────────────────────────────────────
def log(**kw):
    return {"id": "l", "ticket": "T-3975", "what": "no failure", "kind": "log", "container": "marketmind-prod-ideas",
            "since": "15m", "pattern": "Traceback|day_review_failed", **kw}


def test_a_log_pattern_must_be_absent_or_present():
    clean = FakeIO(logs={"marketmind-prod-ideas": "INFO ok\nINFO fine\n"})
    result, evidence = run(log(), clean)
    assert result == cp.PASS and "docker logs --since 15m marketmind-prod-ideas" in evidence and "0 of 2 lines" in evidence
    dirty = FakeIO(logs={"marketmind-prod-ideas": "INFO ok\nERROR day_review_failed error=KeyError\n"})
    result, evidence = run(log(), dirty)
    assert result == cp.FAIL and "1 of 2 lines" in evidence and "day_review_failed error=KeyError" in evidence
    assert run(log(pattern="Working: answered", expect="present"), FakeIO(logs={"marketmind-prod-ideas": "Working: answered 3\n"}))[0] == cp.PASS
    assert run(log(pattern="Working: answered", expect="present"), clean)[0] == cp.FAIL
    assert run(log(), FakeIO())[0] == cp.FAIL                                              # logs that cannot be read are a failure


def test_a_log_line_that_looks_like_a_secret_is_never_printed():
    io = FakeIO(logs={"marketmind-prod-ideas": "ERROR Traceback while using token abc123\n"})
    result, evidence = run(log(), io)
    assert result == cp.FAIL and "abc123" not in evidence and "not shown" in evidence


def file_check(**kw):
    return {"id": "f", "ticket": "T-3743", "what": "the file", "kind": "file", "path": "local-data/docker/watchdog/status.json", **kw}


def test_a_stored_file_is_checked_for_existence_age_size_and_text():
    info = {"mtime": OFF_MARKET - timedelta(hours=2), "size": 500, "head": '{"state": "ok"}'}
    io = FakeIO(files={"local-data/docker/watchdog/status.json": info})
    result, evidence = run(file_check(max_age_h=3, min_bytes=100, contains="ok"), io)
    assert result == cp.PASS and "2.0 h ago" in evidence and "500 bytes" in evidence
    assert run(file_check(max_age_h=1), io)[0] == cp.FAIL
    assert run(file_check(min_bytes=1000), io)[0] == cp.FAIL
    assert run(file_check(contains="missing text"), io)[0] == cp.FAIL
    assert run(file_check(), FakeIO())[0] == cp.FAIL
    assert run(file_check(expect="absent"), FakeIO())[0] == cp.PASS


# ── one line per ticket ───────────────────────────────────────────────────────────────────────────────────────────────
def test_one_board_line_per_ticket_the_worst_result_wins():
    checks = [cp.validate_check(c) for c in (
        http(id="a", ticket="T-3975", path="/api/a", json="ok", expect="== true"),
        http(id="b", ticket="T-3975", path="/api/b", json="ok", expect="== true"),
        http(id="c", ticket="T-3746", path="/api/a", json="ok", expect="== true"),
        http(id="d", ticket="T-3774", path="/api/a", json="ok", expect="== true", when="session"),
        http(id="e", ticket="T-3774", path="/api/b", json="ok", expect="== true"))]
    io = FakeIO({"/api/a": (200, {"ok": True}), "/api/b": (200, {"ok": False})})
    rows = cp.run_pack(checks, io, OFF_MARKET, phase(OFF_MARKET))
    assert [(r["ticket"], r["result"]) for r in rows] == [("T-3975", cp.FAIL), ("T-3746", cp.PASS), ("T-3774", cp.FAIL)]
    assert rows[0]["checks"] == ["a", "b"]
    line = cp.board_line(rows[1])
    assert line.startswith("T-3746 | PASS | the read: GET /api/a: ok = true") and line.endswith("22:41 IST")
    only = cp.run_pack(checks, io, OFF_MARKET, phase(OFF_MARKET), ["T-3746"])
    assert [r["ticket"] for r in only] == ["T-3746"]


def test_needs_next_session_alone_is_not_a_failure_but_never_a_pass():
    checks = [cp.validate_check(http(path="/api/a", json="ok", expect="== true", when="session"))]
    rows = cp.run_pack(checks, FakeIO({"/api/a": (200, {"ok": True})}), OFF_MARKET, phase(OFF_MARKET))
    assert rows[0]["result"] == cp.NEXT


# ── dry run and read-only ─────────────────────────────────────────────────────────────────────────────────────────────
def test_dry_run_lists_what_would_be_read_and_reads_nothing(monkeypatch, capsys):
    def boom(*a, **k):
        raise AssertionError("a dry run must not read")
    monkeypatch.setattr(cp.LiveIO, "get", boom)
    monkeypatch.setattr(cp.LiveIO, "logs", boom)
    monkeypatch.setattr(cp.LiveIO, "stat", boom)
    monkeypatch.setattr(cp.subprocess, "run", boom)
    monkeypatch.setattr(cp.urllib.request, "urlopen", boom)
    assert cp.main(["dry-run"]) == 0
    out = capsys.readouterr().out.splitlines()
    checks = cp.load_pack()
    assert len(out) == len(checks) + 1
    assert all(" | DRY-RUN | " in line for line in out[1:])
    assert any("docker logs --since" in line for line in out) and any("GET /api/" in line for line in out)


def test_the_runner_has_no_write_verb_and_runs_docker_logs_only(monkeypatch):
    src = (ROOT / "scripts" / "live_check_pack.py").read_text(encoding="utf-8")
    assert 'method="GET"' in src
    for forbidden in ('"POST"', '"PUT"', '"DELETE"', '"PATCH"', '"exec"', '"restart"', '"stop"', "write_text", "os.remove", "unlink"):
        assert forbidden not in src, forbidden
    seen = []
    io = cp.LiveIO("http://127.0.0.1:4000")

    class Done:
        returncode, stdout, stderr = 0, b"line", b""

    def fake_run(argv, **kw):
        seen.append(argv)
        return Done()
    monkeypatch.setattr(cp.subprocess, "run", fake_run)
    assert io.logs("marketmind-prod-ideas", "15m") == ("line", "")
    assert io.logs("marketmind-prod-ideas; rm -rf /", "15m")[0] is None
    assert io.logs("marketmind-prod-ideas", "15m --follow")[0] is None
    assert seen == [["docker", "logs", "--since", "15m", "marketmind-prod-ideas"]]


def test_the_live_reader_sends_only_get_requests(monkeypatch):
    sent = []

    class Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"ok": True}).encode()

    def fake_open(req, timeout):
        sent.append((req.get_method(), req.full_url, dict(req.header_items())))
        return Resp()
    monkeypatch.setattr(cp.urllib.request, "urlopen", fake_open)
    io = cp.LiveIO("http://127.0.0.1:4000")
    status, body, err, ms = io.get("/api/ideas/status")
    assert (status, body, err) == (200, {"ok": True}, "") and ms is not None
    assert sent == [("GET", "http://127.0.0.1:4000/api/ideas/status", {"Accept": "application/json"})]   # no cookie, no token
    io.get("/api/ideas/status")
    assert len(sent) == 1                                                                              # cached: one read per route
    with pytest.raises(ValueError):
        io.get("http://evil.example/api/x")


def test_the_pack_file_is_plain_yaml_data():
    doc = yaml.safe_load((ROOT / cp.PACK_REL).read_text(encoding="utf-8"))
    assert doc["schema"] == cp.SCHEMA and len(doc["checks"]) >= 25
