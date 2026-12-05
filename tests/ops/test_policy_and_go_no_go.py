"""T-255: ops.conf policy, machine role and the morning go/no-go (no live service is touched)."""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import go_no_go  # noqa: E402
import mm_policy  # noqa: E402

REAL_ROLE = mm_policy.machine_role

# ---- ops.conf -----------------------------------------------------------------------------------------
def test_values_come_from_the_config_file(tmp_path):
    cfg = tmp_path / "ops.conf"
    cfg.write_text('FREEZE_END=10:00\nADVISORY_BATCH_JOBS="a b"\n')
    conf = mm_policy.load_conf(cfg)
    assert conf["FREEZE_END"] == "10:00" and conf["ADVISORY_BATCH_JOBS"] == "a b"
    assert conf["FREEZE_TZ"] == "Asia/Kolkata"   # a key missing from the file keeps its default


# ---- role ---------------------------------------------------------------------------------------------
def test_machine_role(tmp_path):
    (tmp_path / "local-data").mkdir()
    (tmp_path / "local-data" / "live-machines.txt").write_text("# c\nLAPTOP-LIVE\n")
    kw = dict(root=tmp_path, conf=mm_policy.load_conf(root=tmp_path), mia_conf=tmp_path / "none")
    assert REAL_ROLE(hostname="laptop-live", env={}, **kw) == "live"
    assert REAL_ROLE(hostname="other", env={}, **kw) == "dev"
    assert REAL_ROLE(hostname="other", env={"MARKETMIND_ROLE": "live"}, **kw) == "live"
    (tmp_path / "mia.conf").write_text("MARKETMIND_ROLE=dev\n")
    kw["mia_conf"] = tmp_path / "mia.conf"
    assert REAL_ROLE(hostname="laptop-live", env={}, **kw) == "dev"


# ---- go / no-go (T-1211: the Docker stack, through the published web origin only) -------------------------------
SHA = "a" * 40
WEB = go_no_go.WEB
GOOD_HEALTH = {"orchestrator": "healthy", "server": "healthy", "tracker": "healthy", "ready": True,
               "ready_detail": {"failed_workers": [], "database_writable": True},
               "zerodha": "connected", "zerodha_detail": "token valid", "insight": "healthy"}
GOOD_BATCH = {"ban_list": {"trading_day": True, "loaded": True, "session": "2026-10-06"},
              "jobs": [{"job": "scoreboard", "status": "SUCCESS", "last_success_session": "2026-10-05"}],
              "backtest_results": {"state": "CURRENT", "stale": False, "covered_through": "2026-10-05",
                                   "data_coverage": {"newest_session": "2026-10-05",
                                                     "layers": {"index_5m": {"sources": {"backtest": "2026-10-05"}}}}}}

STAGE_IDS = ("PROCESS_STARTED", "DEPENDENCIES_READY", "AUTH_READY", "DATA_READY", "WARM_COMPLETE", "MARKET_READY")


def readiness_view(**changes):
    """T-3509: the ideas service's readiness view as the web front door serves it (every stage ready unless changed)."""
    stages = [{"id": s, "title": s.replace("_", " ").title(), "ok": True, "level": "info", "words": "fine", "lines": []}
              for s in STAGE_IDS]
    for stage in stages:
        stage.update(changes.get(stage["id"], {}))
    body = {"stages": stages, "optional": changes.get("optional", [])}
    return {"view": "readiness", "parts": {"readiness": {"status": "AVAILABLE", "body": body}}}


def row(service, status="running", health="healthy"):
    return {"name": f"marketmind-prod-{service}", "service": service, "status": status, "health": health}


class FakeEnv(go_no_go.Env):
    def __init__(self, routes=None, deployed=SHA, origin=SHA, disk=500.0, hostname="LAPTOP-33V4IGM1", clock_offset=0.0,
                 rows=None, ai=None, ai_host=None):
        self.routes = {
            "/home": (200, None),
            "/api/ideas/health": (200, {**GOOD_HEALTH, "version": {"commit": deployed[:8]}}),
            "/api/ideas/view/system/readiness": (200, readiness_view()),
            "/api/ideas/contract-facts": (200, {"symbols": {"NIFTY": {"state": "FRESH"}}}),
            "/api/ideas/batch-health": (200, GOOD_BATCH),
            "/api/ideas/test-mode": (200, {"active": False}), "/api/ideas/status": (200, {"service": "market-orchestrator"}),
            "/api/broker/version": (200, {"commit": deployed[:8]}), "/api/trades/version": (200, {"commit": deployed[:8]}),
        }
        self.routes.update(routes or {})
        self.rows = ([row(s) for s in go_no_go.TIER1] + ([ai] if ai else [])) if rows is None else rows
        self.deployed, self.origin, self.disk, self.host, self.offset = deployed, origin, disk, hostname, clock_offset
        self.urls = []
        # T-1258: the host's ai-mode is a fixture too (the real Env reads local-data/docker/ai-mode)
        self.ai_host = ai_host or {"mode": "on-demand", "error": ""}

    def ai_host_mode(self):
        return self.ai_host

    desired_record: dict = {}   # T-3088: no desired-stack record unless a test sets one

    def desired(self, services):
        return dict(self.desired_record)

    def http(self, url, timeout=8):
        self.urls.append(url)
        assert url.startswith(WEB), f"probed outside the web origin: {url}"
        # T-1575 / T-2508 R2: through the web app's front door (/api/<service>), never another /api/* path
        path = url[len(WEB):]
        assert path.count("/api/") <= 1, f"doubled service prefix (T-2651: every read answered 404 live): {url}"
        assert not path.startswith("/api/") or path.startswith(("/api/broker/", "/api/ideas/", "/api/trades/")), \
            f"probed an /api path outside a service proxy: {url}"
        for key, value in sorted(self.routes.items(), key=lambda kv: -len(kv[0])):
            if key in url:
                return value
        return 0, None

    def http_date(self, url, timeout=8):
        return self.now() + timedelta(seconds=self.offset)

    def containers(self):
        return self.rows

    def git(self, *args):
        if args[0] == "rev-parse" and args[-1] == "HEAD":
            return self.deployed
        if args[0] == "ls-remote":
            return f"{self.origin}\trefs/heads/main"
        return None

    def disk_free_gb(self, path):
        return self.disk

    def now(self):
        return datetime(2026, 10, 6, 3, 0, tzinfo=timezone.utc)   # 08:30 IST Tuesday; previous session 2026-10-05

    def hostname(self):
        return self.host


@pytest.fixture(autouse=True)
def _dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(go_no_go, "VERIFY_DIR", tmp_path / "verify")
    monkeypatch.setattr(mm_policy, "machine_role", lambda **k: "live" if k.get("hostname") == "LAPTOP-33V4IGM1" else "dev")


def verdict(env, capsys, *extra):
    code = go_no_go.main(list(extra), env)
    return code, capsys.readouterr().out


def test_all_green_is_go_and_logged_where_the_desk_reads_it(capsys, tmp_path):
    env = FakeEnv()
    code, out = verdict(env, capsys)
    assert code == 0 and " GO " in out and "[FAIL]" not in out
    md = list((tmp_path / "verify").glob("go-no-go-*.md"))
    assert len(md) == 1 and md[0].read_text(encoding="utf-8").startswith("# Morning go/no-go - GO")
    assert json.loads((tmp_path / "verify" / "go-no-go-latest.json").read_text(encoding="utf-8"))["verdict"] == "GO"
    assert "bundled" not in out                        # P19: no line for the retired session bundle (was a WARN)
    assert all(u.startswith(WEB) for u in env.urls)    # only the published web origin


def test_no_wsl_service_port_is_probed_any_more():
    src = (SCRIPTS / "go_no_go.py").read_text(encoding="utf-8")
    for port in ("8000", "8001", "8002", "3000", "8004", "3100", "11434"):
        assert f"127.0.0.1:{port}" not in src, port
    assert "/opt/core" not in src and "disk_guard" not in src


def test_desk_premarket_plan_reads_the_file_this_check_writes(tmp_path):
    sys.path.insert(0, str(SCRIPTS.parent / "core"))
    from ideas import premarket_plan as pp
    results = [go_no_go.Result("Kite session", go_no_go.FAIL, "expired")]
    go_no_go.write_log("text", results, "NO-GO", datetime(2026, 10, 6, 3, 0, tzinfo=timezone.utc), tmp_path)
    got = pp.read_go_no_go(tmp_path)
    assert got["verdict"] == "NO-GO" and got["at"] == "06/10 08:30"


def test_a_container_unhealthy_or_missing_is_no_go(capsys, tmp_path):
    rows = [row(s) for s in go_no_go.TIER1 if s != "jobs"] + [row("jobs", health="unhealthy")]
    code, out = verdict(FakeEnv(rows=rows), capsys)
    assert code == 1 and "jobs unhealthy" in out
    md = next((tmp_path / "verify").glob("go-no-go-*.md")).read_text(encoding="utf-8")
    assert md.startswith("# Morning go/no-go - NO-GO")
    code, out = verdict(FakeEnv(rows=[row(s) for s in go_no_go.TIER1 if s != "market-data"]), capsys)
    assert code == 1 and "market-data missing" in out


def test_docker_unreadable_is_no_go(capsys):
    code, out = verdict(FakeEnv(rows=[]), capsys)
    assert code == 1
    env = FakeEnv()
    env.rows = None
    code, out = verdict(env, capsys)
    assert code == 1 and "Docker could not be read" in out


def test_web_origin_unreachable_is_no_go_fail_closed(capsys):
    env = FakeEnv()
    env.routes = {}
    code, out = verdict(env, capsys)
    assert code == 1
    for needle in ("/home HTTP no answer", "version unreadable", "readiness view could not be read",
                   "batch-health HTTP no answer"):
        assert needle in out, needle


def test_t3509_a_stage_not_ready_is_no_go_with_its_words_and_watch_only_warns(capsys):
    bad = readiness_view(WARM_COMPLETE={"ok": False, "level": "act", "words": "Ideas: not done: desk_ideas",
                                        "lines": ["Ideas: desk_ideas gave up after 21 tries (HTTP 500)"]})
    code, out = verdict(FakeEnv({"/api/ideas/view/system/readiness": (200, bad)}), capsys)
    assert code == 1 and "[FAIL] Warm Complete" in out and "desk_ideas gave up" in out and "NO-GO because" in out
    watch = readiness_view(PROCESS_STARTED={"ok": False, "level": "watch", "words": "Trades is starting"})
    code, out = verdict(FakeEnv({"/api/ideas/view/system/readiness": (200, watch)}), capsys)
    assert code == 0 and "[WARN] Process Started" in out


@pytest.mark.parametrize("answer", [(503, None), (200, {"parts": {"readiness": {"status": "NOT_BUILT", "body": None}}}),
                                    (200, {"parts": {}})])
def test_t3509_readiness_view_unread_is_no_go_fail_closed(capsys, answer):
    code, out = verdict(FakeEnv({"/api/ideas/view/system/readiness": answer}), capsys)
    assert code == 1 and "Session readiness" in out and "NO-GO because" in out


def test_t3509_kite_token_not_verified_is_no_go(capsys):
    view = readiness_view(AUTH_READY={"ok": False, "level": "act", "title": "Kite login verified",
                                      "words": "A Kite token is stored but no Kite call has confirmed it yet"})
    code, out = verdict(FakeEnv({"/api/ideas/view/system/readiness": (200, view)}), capsys)
    assert code == 1 and "Kite login verified" in out and "no Kite call has confirmed" in out


def test_t3509_optional_second_account_is_advisory_never_no_go(capsys):
    view = readiness_view(optional=[{"id": "ai", "title": "AI", "level": "watch", "words": "AI off"},
                                    {"id": "account_b", "title": "Second Kite account (B)", "level": "watch",
                                     "words": "B is not logged in"}])
    code, out = verdict(FakeEnv({"/api/ideas/view/system/readiness": (200, view)}), capsys)
    assert code == 0 and "[WARN] Second Kite account (B) (advisory)" in out


def test_stale_contract_facts_and_mixed_commits_are_no_go(capsys):
    env = FakeEnv({"/api/ideas/contract-facts": (200, {"symbols": {"NIFTY": {"state": "CONTRACT_FACTS_STALE"}}})})
    code, out = verdict(env, capsys)
    assert code == 1 and "Contract facts" in out
    env = FakeEnv({"/api/broker/version": (200, {"commit": "b" * 8})})
    code, out = verdict(env, capsys)
    assert code == 1 and "services run different commits" in out


def test_one_service_hotfix_on_its_recorded_commit_is_not_mixed(capsys):
    """T-3088: after a one-service hotfix each service runs the commit the desired-stack record names: GO, not
    'services run different commits'; a service off its record is still a NO-GO."""
    env = FakeEnv({"/api/trades/version": (200, {"commit": "c" * 8})})
    env.desired_record = {"broker": SHA[:8], "ideas": SHA[:8], "trades": "c" * 8}
    code, out = verdict(env, capsys)
    assert code == 0 and "services run different commits" not in out and "recorded commit" in out
    env = FakeEnv({"/api/trades/version": (200, {"commit": "c" * 8})})
    env.desired_record = {"broker": SHA[:8], "ideas": SHA[:8], "trades": SHA[:8]}
    code, out = verdict(env, capsys)
    assert code == 1 and "services run different commits" in out and "off the desired-stack record: trades" in out


def test_a_release_candidate_not_on_main_is_named_not_blocked(capsys):
    code, out = verdict(FakeEnv(origin="b" * 40), capsys)
    assert code == 0 and "origin/main is bbbbbbbb" in out


def test_ai_off_or_unhealthy_never_blocks(capsys):
    code, out = verdict(FakeEnv(), capsys)
    assert code == 0 and "AI is off" in out
    code, out = verdict(FakeEnv(ai=row("ai", status="exited", health=None)), capsys)
    assert code == 0 and "AI is off" in out
    code, out = verdict(FakeEnv(ai=row("ai", health="unhealthy")), capsys)
    assert code == 0 and "[WARN] Local AI service" in out


def test_ban_list_not_loaded_says_load_it(capsys):
    batch = dict(GOOD_BATCH, ban_list={"trading_day": True, "loaded": False, "session": "2026-10-06"})
    code, out = verdict(FakeEnv({"/api/ideas/batch-health": (200, batch)}), capsys)
    assert code == 0 and "LOAD IT" in out and "index ideas unaffected" in out


def test_ban_list_previous_day_fallback_is_warn_and_none_in_three_days_is_no_go(capsys):
    label = "previous day's ban list (08 Oct) - today's not loaded yet"
    fb = dict(GOOD_BATCH, ban_list={"trading_day": True, "loaded": False, "session": "2026-10-09",
                                     "fallback": {"as_of_date": "2026-10-08", "label": label}})
    code, out = verdict(FakeEnv({"/api/ideas/batch-health": (200, fb)}), capsys)
    assert code == 0 and label in out and "for information" in out
    none = dict(GOOD_BATCH, ban_list={"trading_day": True, "loaded": False, "session": "2026-10-09", "fallback": None})
    code, out = verdict(FakeEnv({"/api/ideas/batch-health": (200, none)}), capsys)
    assert code == 1 and "no list from the last 3 trading days" in out


def test_batch_jobs_failed_is_no_go_and_nse_dependent_is_advisory(capsys):
    batch = dict(GOOD_BATCH, jobs=[{"job": "market_events", "status": "FAILED", "last_success_session": "2026-10-01"}])
    code, out = verdict(FakeEnv({"/api/ideas/batch-health": (200, batch)}), capsys)
    assert code == 0 and "advisory" in out
    batch = dict(GOOD_BATCH, jobs=[{"job": "minute_history", "status": "FAILED", "last_success_session": "2026-10-01"}])
    code, out = verdict(FakeEnv({"/api/ideas/batch-health": (200, batch)}), capsys)
    assert code == 1 and "minute_history" in out


def test_low_disk_test_mode_and_clock_drift_block(capsys):
    assert verdict(FakeEnv(disk=5.0), capsys)[0] == 1
    code, out = verdict(FakeEnv({"/api/ideas/test-mode": (200, {"active": True})}), capsys)
    assert code == 1 and "TEST/REPLAY" in out
    code, out = verdict(FakeEnv({"/api/ideas/test-mode": (200, {"active": True, "market_session": "CLOSED"})}), capsys)
    assert code == 0 and "switches itself off" in out
    assert verdict(FakeEnv(clock_offset=120), capsys)[0] == 1


def test_not_armed_on_a_non_live_machine(capsys):
    code, out = verdict(FakeEnv(hostname="DEV-LAPTOP"), capsys)
    assert code == 2 and "NOT ARMED" in out
    code, out = verdict(FakeEnv(hostname="DEV-LAPTOP"), capsys, "--any-machine")
    assert code == 0 and "not the live machine" in out


def test_holiday_exits_early_without_a_result(capsys, tmp_path, monkeypatch):
    env = FakeEnv()
    monkeypatch.setattr(env, "now", lambda: datetime(2026, 10, 20, 3, 0, tzinfo=timezone.utc))   # Dussehra holiday
    code, out = verdict(env, capsys)
    assert code == 0 and "Not a trading day" in out and not env.urls
    assert not (tmp_path / "verify").exists()
    code, out = verdict(env, capsys, "--any-day")
    assert "MARKETMIND MORNING CHECK" in out


def test_tier1_matches_compose_minus_the_on_demand_services():
    services = set()
    for name in ("compose.yaml", "compose.feed.yaml"):   # T-2123: the app project and the collector's own
        compose = (SCRIPTS.parent / "deploy" / "docker" / name).read_text(encoding="utf-8")
        body = compose.split("\nservices:\n", 1)[1].split("\nnetworks:", 1)[0]
        services |= set(re.findall(r"^  ([a-z][a-z0-9-]*):\s*$", body, re.M))
    assert set(go_no_go.TIER1) == services - go_no_go._watchdog().ON_DEMAND


def test_scheduled_before_nine_on_weekdays_headless():
    src = (SCRIPTS.parent / "deploy" / "docker" / "Install-MorningCheck.ps1").read_text(encoding="utf-8")
    assert "conhost.exe" in src and "--headless" in src and "go_no_go.py" in src
    assert "-Weekly" in src and all(d in src for d in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday"))
    hh, mm = map(int, re.search(r"MorningCheckAt = '(\d\d):(\d\d)'", src).groups())
    assert (hh, mm) < (9, 0)


# ---- T-1258: the per-host AI mode ----------------------------------------------------------------------------------
ALWAYS = {"mode": "always", "error": ""}


def test_ai_always_host_requires_the_ai_container_and_an_unloaded_model_is_normal(capsys):
    code, out = verdict(FakeEnv(ai=row("ai"), ai_host=ALWAYS), capsys)
    assert code == 0 and "ai included" in out and "news writer" not in out   # T-1257: no writer row
    code, out = verdict(FakeEnv(ai_host=ALWAYS), capsys)                  # no ai container at all
    assert code == 1 and "ai missing" in out
    code, out = verdict(FakeEnv(ai=row("ai", status="exited", health=None), ai_host=ALWAYS), capsys)
    assert code == 1 and "ai exited" in out


def test_ai_on_demand_host_treats_ai_off_as_normal(capsys):
    code, out = verdict(FakeEnv(), capsys)
    assert code == 0 and "AI is off" in out


# ---- T-1742: the backtest data line (never a NO-GO) ---------------------------------------------------------------
PARTIAL = {"state": "PARTIAL", "stale": True, "covered_through": "2026-10-05",
           "message": "Backtest results are partial: Mon 05 Oct for stock 5-minute; index 5-minute only to Fri 02 Oct. "
                      "Night jobs: backtest_fetch FAILED (market-data not reachable at 02:46).",
           "data_coverage": {"newest_session": "2026-10-05",
                             "layers": {"stock_5m": {"sources": {"backtest": "2026-10-02", "minute_history": "2026-10-05"}},
                                        "index_5m": {"sources": {"backtest": "2026-10-02"}}}}}


def test_backtest_data_partial_is_a_warn_line_with_date_and_source_never_no_go(capsys):
    """Old code: no backtest line at all, so 24 Oct would have read GO with the night Kite fetch failed."""
    code, out = verdict(FakeEnv({"/api/ideas/batch-health": (200, {**GOOD_BATCH, "backtest_results": PARTIAL})}), capsys)
    assert code == 0 and " GO " in out
    line = next(l for l in out.splitlines() if "Backtest data" in l)
    assert "[WARN]" in line and "data through Mon 05 Oct" in line and "source Kite cache (minute_history)" in line
    assert "backtest_fetch FAILED" in line


def test_backtest_data_current_passes_and_missing_freshness_warns(capsys):
    code, out = verdict(FakeEnv(), capsys)
    line = next(l for l in out.splitlines() if "Backtest data" in l)
    assert "[PASS]" in line and "data through Mon 05 Oct; source Kite night fetch" in line
    bare = {k: v for k, v in GOOD_BATCH.items() if k != "backtest_results"}
    code, out = verdict(FakeEnv({"/api/ideas/batch-health": (200, bare)}), capsys)
    assert code == 0 and "[WARN]" in next(l for l in out.splitlines() if "Backtest data" in l)

def test_t4061_the_chain_row_names_each_jobs_own_session(capsys):
    """T-4061 (17 Nov 2026 19:34 IST): the row said "for 2026-11-17: mood_history (FAILED)" while that failure was of
    session 2026-11-16 and the job had not run yet for 2026-11-17 (39 jobs done, the rest waiting). Old code: every
    job's last status was printed under the last session's date, whatever session it was of."""
    done = {"job": "scoreboard", "status": "SUCCESS", "session": "2026-10-05", "last_success_session": "2026-10-05"}
    older_failure = {"job": "mood_history", "status": "FAILED", "session": "2026-10-01", "last_success_session": "2026-09-30"}
    code, out = verdict(FakeEnv({"/api/ideas/batch-health": (200, dict(GOOD_BATCH, jobs=[done, older_failure]))}), capsys)
    line = next(ln for ln in out.splitlines() if "Last night's batch chain" in ln)
    assert "for 2026-10-05: mood_history (not run yet; its last run, for 2026-10-01: FAILED)" in line
    assert "mood_history (FAILED)" not in out and code == 1 and "[FAIL]" in line   # the level is as before
    # a failure of the last session itself reads as before
    own_failure = dict(older_failure, session="2026-10-05")
    code, out = verdict(FakeEnv({"/api/ideas/batch-health": (200, dict(GOOD_BATCH, jobs=[done, own_failure]))}), capsys)
    assert "for 2026-10-05: mood_history (FAILED)" in out and code == 1
    # still waiting: its older success is named with its session, a job with no result at all says so
    waiting = {"job": "day_review", "status": "SUCCESS", "session": "2026-10-01", "last_success_session": "2026-10-01"}
    never = {"job": "chain_summary", "status": None, "session": None, "last_success_session": None}
    code, out = verdict(FakeEnv({"/api/ideas/batch-health": (200, dict(GOOD_BATCH, jobs=[done, waiting, never]))}), capsys)
    line = next(ln for ln in out.splitlines() if "Last night's batch chain" in ln)
    assert ("not yet done for 2026-10-05: day_review (not run yet; its last run, for 2026-10-01: SUCCESS), "
            "chain_summary (not run yet)") in line and "[WARN]" in line and code == 0
