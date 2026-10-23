"""T-255: change freeze policy, machine role and the morning go/no-go (no live service is touched)."""
from __future__ import annotations

import base64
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

IST = timezone(timedelta(hours=5, minutes=30))


def at(y, m, d, hh, mm):
    return datetime(y, m, d, hh, mm, tzinfo=IST)


# ---- freeze -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("when,state", [
    (at(2026, 10, 6, 10, 0), "FROZEN"),       # Tuesday, inside 08:30-15:45
    (at(2026, 10, 6, 8, 30), "FROZEN"),       # boundary is inside
    (at(2026, 10, 6, 15, 45), "FROZEN"),
    (at(2026, 10, 6, 15, 46), "RELEASE"),     # evening window
    (at(2026, 10, 6, 7, 0), "WARN"),          # before the open of a trading day
    (at(2026, 10, 6, 20, 30), "WARN"),        # evening before another trading day
    (at(2026, 10, 10, 11, 0), "OPEN"),        # Saturday
    (at(2026, 10, 2, 11, 0), "OPEN"),         # Friday 2 Oct 2026 is an NSE holiday
    (at(2026, 10, 20, 11, 0), "OPEN"),        # Dussehra holiday (Tuesday)
    (at(2026, 10, 9, 21, 0), "OPEN"),         # Friday evening: Saturday is no trading day
])
def test_freeze_state_with_the_outside_freeze_warning(when, state):
    """The earlier policy (OUTSIDE_FREEZE_WARN true, FREEZE_START 08:30), still supported for rollback."""
    conf = {**mm_policy.load_conf(), "FREEZE_START": "08:30", "OUTSIDE_FREEZE_WARN": "true"}
    assert mm_policy.freeze_state(when, conf)["state"] == state


@pytest.mark.parametrize("when,state", [
    (at(2026, 10, 6, 8, 15), "FROZEN"),       # user 8 Oct 2026: the freeze starts at 08:15
    (at(2026, 10, 6, 8, 14), "RELEASE"),      # early morning: allowed, no warning
    (at(2026, 10, 6, 7, 0), "RELEASE"),
    (at(2026, 10, 6, 20, 30), "RELEASE"),     # night: allowed, no warning
    (at(2026, 10, 6, 23, 59), "RELEASE"),
    (at(2026, 10, 6, 15, 45), "FROZEN"),
    (at(2026, 10, 10, 11, 0), "OPEN"),        # Saturday
    (at(2026, 10, 20, 11, 0), "OPEN"),        # holiday
])
def test_freeze_state_repo_policy_no_night_restriction(when, state):
    conf = mm_policy.load_conf()
    assert conf["FREEZE_START"] == "08:15" and conf["OUTSIDE_FREEZE_WARN"] == "false"
    assert mm_policy.freeze_state(when)["state"] == state


def test_freeze_is_computed_in_ist_whatever_the_machine_clock():
    utc = datetime(2026, 10, 6, 4, 30, tzinfo=timezone.utc)   # 10:00 IST
    assert mm_policy.freeze_state(utc)["state"] == "FROZEN"


def test_window_comes_from_the_config_file(tmp_path):
    cfg = tmp_path / "ops.conf"
    cfg.write_text("FREEZE_START=09:00\nFREEZE_END=10:00\n")
    conf = mm_policy.load_conf(cfg)
    assert mm_policy.freeze_state(at(2026, 10, 6, 10, 30), conf)["state"] != "FROZEN"
    assert mm_policy.freeze_state(at(2026, 10, 6, 9, 30), conf)["state"] == "FROZEN"


def b64(text):
    return base64.b64encode(text.encode()).decode()


def test_check_freeze_refuses_then_accepts_a_typed_reason_and_logs_it(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(mm_policy, "INCIDENT_DIR", tmp_path)
    monkeypatch.delenv("MARKETMIND_FORCE_REASON_B64", raising=False)
    now = "2026-10-06T10:00:00+05:30"
    assert mm_policy.main(["check-freeze", "--now", now]) == 3
    assert "REFUSED" in capsys.readouterr().out
    assert mm_policy.main(["check-freeze", "--now", now, "--force-reason-b64", b64("short")]) == 4
    assert list(tmp_path.glob("*")) == []
    assert mm_policy.main(["check-freeze", "--now", now, "--force-reason-b64", b64("Kite feed down, rolling back")]) == 0
    [incident] = list(tmp_path.glob("*freeze-force*"))
    assert "Kite feed down, rolling back" in incident.read_text()


def test_check_freeze_allows_the_release_window(capsys):
    assert mm_policy.main(["check-freeze", "--now", "2026-10-06T17:00:00+05:30"]) == 0


# ---- role ---------------------------------------------------------------------------------------------
def test_machine_role(tmp_path):
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy" / "live-machines.txt").write_text("# c\nLAPTOP-LIVE\n")
    kw = dict(root=tmp_path, conf=mm_policy.load_conf(root=tmp_path), mia_conf=tmp_path / "none")
    assert REAL_ROLE(hostname="laptop-live", env={}, **kw) == "live"
    assert REAL_ROLE(hostname="other", env={}, **kw) == "dev"
    assert REAL_ROLE(hostname="other", env={"MARKETMIND_ROLE": "live"}, **kw) == "live"
    (tmp_path / "mia.conf").write_text("MIA_ROLE=dev\n")
    kw["mia_conf"] = tmp_path / "mia.conf"
    assert REAL_ROLE(hostname="laptop-live", env={}, **kw) == "dev"


# ---- go / no-go (T-1211: the Docker stack, through the published web origin only) -------------------------------
SHA = "a" * 40
WEB = go_no_go.WEB
GOOD_HEALTH = {"orchestrator": "healthy", "server": "healthy", "tracker": "healthy", "ready": True,
               "ready_detail": {"failed_workers": [], "database_writable": True},
               "zerodha": "connected", "zerodha_detail": "token valid", "insight": "healthy"}
GOOD_BATCH = {"ban_list": {"trading_day": True, "loaded": True, "session": "2026-10-06"},
              "jobs": [{"job": "scoreboard", "status": "SUCCESS", "last_success_session": "2026-10-05"}]}


def row(service, status="running", health="healthy"):
    return {"name": f"marketmind-prod-{service}", "service": service, "status": status, "health": health}


class FakeEnv(go_no_go.Env):
    def __init__(self, routes=None, deployed=SHA, origin=SHA, disk=500.0, hostname="LAPTOP-33V4IGM1", clock_offset=0.0,
                 rows=None, ai=None, ai_host=None):
        self.routes = {
            "/dashboard": (200, None),
            "/api/orchestrator/health": (200, GOOD_HEALTH),
            "/mia-backend/tracker/api/tracker/status": (200, {}),
            "/api/orchestrator/contract-facts": (200, {"symbols": {"NIFTY": {"state": "FRESH"}}}),
            "/api/orchestrator/batch-health": (200, GOOD_BATCH),
            "/api/orchestrator/test-mode": (200, {"active": False}), "/api/orchestrator/status": (200, {"mode": "SHADOW"}),
            "/version": (200, {"commit": deployed[:8]}),
        }
        self.routes.update(routes or {})
        self.rows = ([row(s) for s in go_no_go.TIER1] + ([ai] if ai else [])) if rows is None else rows
        self.deployed, self.origin, self.disk, self.host, self.offset = deployed, origin, disk, hostname, clock_offset
        self.urls = []
        # T-1258: the host's ai-mode is a fixture too (the real Env reads local-data/docker/ai-mode)
        self.ai_host = ai_host or {"mode": "on-demand", "news_writer": "server", "error": ""}

    def ai_host_mode(self):
        return self.ai_host

    def http(self, url, timeout=8):
        self.urls.append(url)
        assert url.startswith(WEB), f"probed outside the web origin: {url}"
        # T-1575: through the web app's front door (/mia-backend/<service>), never the framed Desk's /api/* paths
        assert not url[len(WEB):].startswith("/api/"), f"probed a Desk-frame path: {url}"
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
    assert "not available in this build" in out        # bundle/label fields absent -> WARN, not FAIL
    assert all(u.startswith(WEB) for u in env.urls)    # only the published web origin


def test_no_wsl_service_port_is_probed_any_more():
    src = (SCRIPTS / "go_no_go.py").read_text(encoding="utf-8")
    for port in ("8000", "8001", "8002", "3000", "8004", "3100", "11434"):
        assert f"127.0.0.1:{port}" not in src, port
    assert "/opt/mia" not in src and "disk_guard" not in src


def test_desk_premarket_plan_reads_the_file_this_check_writes(tmp_path):
    sys.path.insert(0, str(SCRIPTS.parent / "mia"))
    from orchestrator import premarket_plan as pp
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
    for needle in ("/dashboard HTTP no answer", "version unreadable", "decisions /health HTTP no answer",
                   "Kite session", "batch-health HTTP no answer"):
        assert needle in out, needle


def test_not_ready_decisions_is_no_go_even_with_http_200(capsys):
    bad = dict(GOOD_HEALTH, ready=False, ready_detail={"failed_workers": ["ideas"]})
    code, out = verdict(FakeEnv({"/api/orchestrator/health": (200, bad)}), capsys)
    assert code == 1 and "NOT READY" in out and "ideas" in out
    old = {k: v for k, v in GOOD_HEALTH.items() if k not in ("ready", "ready_detail")}
    code, out = verdict(FakeEnv({"/api/orchestrator/health": (200, old)}), capsys)
    assert code == 1    # fail closed: no readiness evidence is not a PASS


@pytest.mark.parametrize("state", ["expired", "unverified", "unconfigured", None])
def test_kite_not_connected_is_no_go(capsys, state):
    code, out = verdict(FakeEnv({"/api/orchestrator/health": (200, dict(GOOD_HEALTH, zerodha=state))}), capsys)
    assert code == 1 and "Kite session" in out and "NO-GO because" in out


def test_stale_contract_facts_and_mixed_commits_are_no_go(capsys):
    env = FakeEnv({"/api/orchestrator/contract-facts": (200, {"symbols": {"NIFTY": {"state": "CONTRACT_FACTS_STALE"}}})})
    code, out = verdict(env, capsys)
    assert code == 1 and "Contract facts" in out
    env = FakeEnv({"/mia-backend/server/version": (200, {"commit": "b" * 8})})
    code, out = verdict(env, capsys)
    assert code == 1 and "services run different commits" in out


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
    code, out = verdict(FakeEnv({"/api/orchestrator/batch-health": (200, batch)}), capsys)
    assert code == 0 and "LOAD IT" in out and "index ideas unaffected" in out


def test_ban_list_previous_day_fallback_is_warn_and_none_in_three_days_is_no_go(capsys):
    label = "previous day's ban list (08 Oct) - today's not loaded yet"
    fb = dict(GOOD_BATCH, ban_list={"trading_day": True, "loaded": False, "session": "2026-10-09",
                                     "fallback": {"as_of_date": "2026-10-08", "label": label}})
    code, out = verdict(FakeEnv({"/api/orchestrator/batch-health": (200, fb)}), capsys)
    assert code == 0 and label in out and "for information" in out
    none = dict(GOOD_BATCH, ban_list={"trading_day": True, "loaded": False, "session": "2026-10-09", "fallback": None})
    code, out = verdict(FakeEnv({"/api/orchestrator/batch-health": (200, none)}), capsys)
    assert code == 1 and "no list from the last 3 trading days" in out


def test_batch_jobs_failed_is_no_go_and_nse_dependent_is_advisory(capsys):
    batch = dict(GOOD_BATCH, jobs=[{"job": "market_events", "status": "FAILED", "last_success_session": "2026-10-01"}])
    code, out = verdict(FakeEnv({"/api/orchestrator/batch-health": (200, batch)}), capsys)
    assert code == 0 and "advisory" in out
    batch = dict(GOOD_BATCH, jobs=[{"job": "minute_history", "status": "FAILED", "last_success_session": "2026-10-01"}])
    code, out = verdict(FakeEnv({"/api/orchestrator/batch-health": (200, batch)}), capsys)
    assert code == 1 and "minute_history" in out


def test_low_disk_test_mode_and_clock_drift_block(capsys):
    assert verdict(FakeEnv(disk=5.0), capsys)[0] == 1
    code, out = verdict(FakeEnv({"/api/orchestrator/test-mode": (200, {"active": True})}), capsys)
    assert code == 1 and "TEST/REPLAY" in out
    code, out = verdict(FakeEnv({"/api/orchestrator/test-mode": (200, {"active": True, "market_session": "CLOSED"})}), capsys)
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
    compose = (SCRIPTS.parent / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8")
    body = compose.split("\nservices:\n", 1)[1].split("\nnetworks:", 1)[0]
    services = set(re.findall(r"^  ([a-z][a-z0-9-]*):\s*$", body, re.M))
    assert set(go_no_go.TIER1) == services - go_no_go._watchdog().ON_DEMAND


def test_scheduled_before_nine_on_weekdays_headless():
    src = (SCRIPTS.parent / "deploy" / "docker" / "Install-MorningCheck.ps1").read_text(encoding="utf-8")
    assert "conhost.exe" in src and "--headless" in src and "go_no_go.py" in src
    assert "-Weekly" in src and all(d in src for d in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday"))
    hh, mm = map(int, re.search(r"MorningCheckAt = '(\d\d):(\d\d)'", src).groups())
    assert (hh, mm) < (9, 0)


# ---- T-1258: the per-host AI mode ----------------------------------------------------------------------------------
ALWAYS = {"mode": "always", "news_writer": "aiad", "error": ""}


def test_ai_always_host_requires_the_ai_container_and_an_unloaded_model_is_normal(capsys):
    code, out = verdict(FakeEnv(ai=row("ai"), ai_host=ALWAYS), capsys)
    assert code == 0 and "ai-mode always, news writer aiad" in out and "ai included" in out
    code, out = verdict(FakeEnv(ai_host=ALWAYS), capsys)                  # no ai container at all
    assert code == 1 and "ai missing" in out
    code, out = verdict(FakeEnv(ai=row("ai", status="exited", health=None), ai_host=ALWAYS), capsys)
    assert code == 1 and "ai exited" in out


def test_ai_on_demand_host_treats_ai_off_as_normal(capsys):
    code, out = verdict(FakeEnv(), capsys)
    assert code == 0 and "AI is off" in out


def test_an_inconsistent_ai_host_setting_is_no_go(capsys):
    bad = {"mode": "on-demand", "news_writer": "aiad", "error": "ai-mode on-demand with news-writer aiad: news stops"}
    code, out = verdict(FakeEnv(ai_host=bad), capsys)
    assert code == 1 and "AI mode and news writer" in out
