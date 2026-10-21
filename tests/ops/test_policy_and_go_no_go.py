"""T-255: change freeze policy, machine role and the morning go/no-go (no live service is touched)."""
from __future__ import annotations

import base64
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


# ---- go / no-go ---------------------------------------------------------------------------------------
SHA = "a" * 40
GOOD_HEALTH = {"orchestrator": "healthy", "server": "healthy", "tracker": "healthy", "ready": True,
               "ready_detail": {"failed_workers": [], "database_writable": True}}
GOOD_BATCH = {"ban_list": {"trading_day": True, "loaded": True, "session": "2026-10-06"},
              "jobs": [{"job": "scoreboard", "status": "SUCCESS", "last_success_session": "2026-10-05"}]}


class FakeEnv(go_no_go.Env):
    def __init__(self, routes=None, deployed=SHA, origin=SHA, disk=500.0, hostname="LAPTOP-33V4IGM1", clock_offset=0.0):
        self.routes = {
            "8001/health": (200, GOOD_HEALTH), "8000/health": (200, {}), "8002/api/tracker/status": (200, {}),
            "3000/dashboard": (200, None), "8004/health": (200, {}),
            "8000/broker/kite/status": (200, {"tokenValid": True}),
            "contract-facts": (200, {"symbols": {"NIFTY": {"state": "FRESH"}}}),
            "batch-health": (200, GOOD_BATCH),
            "aiad/admission": (200, {"loaded": [{"name": "m"}]}),
            "8000/ai/status": (200, {"available": True, "provider": "AIAD"}),
            "11434/api/ps": (200, {"models": [{"name": "qwen3.5:9b-q8_0", "size": 100, "size_vram": 100}]}),
            "test-mode": (200, {"active": False}), "orchestrator/status": (200, {"mode": "SHADOW"}),
            "/version": (200, {"commit": deployed[:8]}),
        }
        self.routes.update(routes or {})
        self.deployed, self.origin, self.disk, self.host, self.offset = deployed, origin, disk, hostname, clock_offset

    def http(self, url, timeout=8):
        for key, value in sorted(self.routes.items(), key=lambda kv: -len(kv[0])):
            if key in url:
                return value
        return 0, None

    def http_date(self, url, timeout=8):
        return self.now() + timedelta(seconds=self.offset)

    branch = "main"

    def git(self, *args):
        if args[:2] == ("rev-parse", "--abbrev-ref"):
            return self.branch
        if args[0] == "rev-parse":
            return self.deployed
        if args[0] == "ls-remote":
            return f"{self.origin}\trefs/heads/{self.branch}" if args[-1].endswith(self.branch) else ""
        return None

    bundle = None

    def bundle_status(self, day):
        return self.bundle

    def disk_free_gb(self, path):
        return self.disk

    def now(self):
        return datetime(2026, 10, 6, 3, 0, tzinfo=timezone.utc)   # 08:30 IST Tuesday; previous session 2026-10-05

    def hostname(self):
        return self.host


@pytest.fixture(autouse=True)
def _dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(go_no_go, "VERIFY_DIR", tmp_path / "verify")
    monkeypatch.setattr(mm_policy, "INCIDENT_DIR", tmp_path / "inc")
    monkeypatch.setattr(mm_policy, "machine_role", lambda **k: "live" if k.get("hostname") == "LAPTOP-33V4IGM1" else "dev")


def verdict(env, capsys, *extra):
    code = go_no_go.main(list(extra), env)
    return code, capsys.readouterr().out


def test_all_green_is_go_and_logged(capsys, tmp_path):
    code, out = verdict(FakeEnv(), capsys)
    assert code == 0 and " GO " in out and "[FAIL]" not in out
    assert list((tmp_path / "verify").glob("go-no-go-*.md"))
    assert "not available in this build" in out        # WS-B/C fields absent -> WARN, not FAIL


def test_not_ready_orchestrator_is_no_go_even_with_http_200(capsys, tmp_path):
    bad = dict(GOOD_HEALTH, ready=False, ready_detail={"failed_workers": ["ideas"]})
    code, out = verdict(FakeEnv({"8001/health": (200, bad)}), capsys)
    assert code == 1 and "NOT READY" in out and "ideas" in out
    assert list((tmp_path / "inc").glob("*go-no-go*"))


def test_older_build_without_ready_is_tolerated(capsys):
    old = {k: v for k, v in GOOD_HEALTH.items() if k not in ("ready", "ready_detail")}
    code, out = verdict(FakeEnv({"8001/health": (200, old)}), capsys)
    assert code == 0 and "no `ready` field" in out


def test_ban_list_not_loaded_says_load_it(capsys):
    batch = dict(GOOD_BATCH, ban_list={"trading_day": True, "loaded": False, "session": "2026-10-06",
                                        "manual_load": {"path": "/api/orchestrator/ban-list"}})
    code, out = verdict(FakeEnv({"batch-health": (200, batch)}), capsys)
    assert code == 0 and "LOAD IT" in out and "index ideas unaffected" in out   # WARN, never NO-GO (T-216 interim)


def test_ban_list_previous_day_fallback_is_warn_and_none_in_three_days_is_no_go(capsys):
    """D-35 (user 9 Oct 2026 ~09:20): today's list missing -> the previous trading day's list is shown for information
    (WARN, with its label) and stock F&O ideas are blocked until today's loads; no list from the last 3 trading days ->
    NO-GO (the gates fail closed for stock F&O)."""
    label = "previous day's ban list (08 Oct) — today's not loaded yet"
    fb = dict(GOOD_BATCH, ban_list={"trading_day": True, "loaded": False, "session": "2026-10-09",
                                     "fallback": {"as_of_date": "2026-10-08", "label": label}})
    code, out = verdict(FakeEnv({"batch-health": (200, fb)}), capsys)
    assert code == 0 and label in out and "NO-GO" not in out
    assert "for information" in out and "stock F&O ideas blocked" in out and "the gates use it" not in out
    none = dict(GOOD_BATCH, ban_list={"trading_day": True, "loaded": False, "session": "2026-10-09", "fallback": None})
    code, out = verdict(FakeEnv({"batch-health": (200, none)}), capsys)
    assert code == 1 and "no list from the last 3 trading days" in out and "LOAD IT" in out


def test_failed_nse_dependent_job_is_a_warning_not_no_go(capsys):
    batch = dict(GOOD_BATCH, jobs=[{"job": "market_events", "status": "FAILED", "last_success_session": "2026-10-01"}])
    code, out = verdict(FakeEnv({"batch-health": (200, batch)}), capsys)
    assert code == 0 and "market_events" in out and "advisory" in out


def test_failed_batch_job_for_last_session_is_no_go(capsys):
    batch = dict(GOOD_BATCH, jobs=[{"job": "minute_history", "status": "FAILED", "last_success_session": "2026-10-01"}])
    code, out = verdict(FakeEnv({"batch-health": (200, batch)}), capsys)
    assert code == 1 and "minute_history" in out


def test_kite_invalid_facts_stale_and_origin_mismatch_are_no_go(capsys):
    env = FakeEnv({"broker/kite/status": (200, {"tokenValid": False}),
                   "contract-facts": (200, {"symbols": {"NIFTY": {"state": "CONTRACT_FACTS_STALE"}}})}, origin="b" * 40)
    code, out = verdict(env, capsys)
    assert code == 1
    for needle in ("Kite session", "Contract facts", "origin/main is bbbbbbbb"):
        assert needle in out


def test_aiad_and_optional_collector_never_block(capsys):
    env = FakeEnv({"aiad/admission": (0, None), "3100": (0, None), "8005": (0, None)})
    code, out = verdict(env, capsys)
    assert code == 0 and "Local AI model (advisory)" in out and "mia-collector" not in out.replace("optional", "")


def test_low_disk_and_test_mode_block(capsys):
    code, out = verdict(FakeEnv(disk=5.0), capsys)
    assert code == 1 and "Disk space" in out
    code, out = verdict(FakeEnv({"test-mode": (200, {"active": True})}), capsys)
    assert code == 1 and "TEST/REPLAY" in out


def test_clock_drift_blocks(capsys):
    code, out = verdict(FakeEnv(clock_offset=120), capsys)
    assert code == 1 and "Clock" in out


def test_not_armed_on_a_non_live_machine(capsys):
    code, out = verdict(FakeEnv(hostname="DEV-LAPTOP"), capsys)
    assert code == 2 and "NOT ARMED" in out
    code, out = verdict(FakeEnv(hostname="DEV-LAPTOP"), capsys, "--any-machine")
    assert code == 0 and "not the live machine" in out


def test_yesterdays_bundle_is_checked_when_the_build_has_it(capsys):
    env = FakeEnv()
    env.bundle = {"session": "2026-10-05", "exists": True, "complete": True, "reasons": []}
    code, out = verdict(env, capsys)
    assert code == 0 and "not available in this build" not in out
    env.bundle = {"session": "2026-10-05", "exists": True, "complete": False, "reasons": ["minute history missing"]}
    code, out = verdict(env, capsys)
    assert code == 1 and "Yesterday labelled and bundled" in out
    env.bundle = {"session": "2026-10-05", "exists": False, "complete": False, "reasons": []}
    code, out = verdict(env, capsys)
    assert code == 0 and "no session bundle" in out


def test_replay_mode_while_the_market_is_closed_is_expected_but_not_in_session(capsys):
    # 6 Oct 2026 02:33: the shipped settings keep replay on outside market hours and the Orchestrator switches it off from 09:00.
    code, out = verdict(FakeEnv({"test-mode": (200, {"active": True, "market_session": "CLOSED"})}), capsys)
    assert code == 0 and "switches itself off" in out
    code, out = verdict(FakeEnv({"test-mode": (200, {"active": True, "market_session": "ACTIVE"})}), capsys)
    assert code == 1 and "TEST/REPLAY" in out


def test_deployed_commit_is_compared_with_the_checkout_branch_not_main(capsys):
    # 6 Oct 2026: the live machine ran the review branch; comparing with main gave a false NO-GO.
    env = FakeEnv({})
    env.branch = "product-review-2026-10"
    code, out = verdict(env, capsys)
    assert code == 0 and "origin/product-review-2026-10" in out


def test_aiad_401_and_gpu_split_are_named_warnings_never_no_go(capsys):
    # T-444: the two AI faults of 8 Oct (revoked MIA client -> "AIAD HTTP 401"; model partly on the CPU) are named.
    env = FakeEnv({"8000/ai/status": (200, {"available": False, "error": "AIAD HTTP 401"}),   # the real shape
                   "11434/api/ps": (200, {"models": [{"name": "qwen3.5:9b-q8_0", "size": 100, "size_vram": 60}]})})
    code, out = verdict(env, capsys)
    assert code == 0 and "[FAIL]" not in out
    assert "AIAD HTTP 401" in out and "re-registers the MIA client" in out
    assert "partly on CPU (60% in GPU memory)" in out


def test_t1172_ai_off_is_a_normal_state_never_a_warning(capsys):
    # T-1172 (owner 21 Oct): AIAD is on demand (compose profile 'ai'); when the AI app does not answer at all it is off.
    env = FakeEnv({"aiad/admission": (0, None), "8000/ai/status": (200, {"available": False, "error": "connection refused"})})
    code, out = verdict(env, capsys)
    ai_lines = [line for line in out.splitlines() if "Local AI model" in line or "MIA -> AIAD" in line]
    assert code == 0 and len(ai_lines) == 2 and "AI is off" in out
    assert all("WARN" not in line and "FAIL" not in line for line in ai_lines), ai_lines


def test_aiad_link_and_full_gpu_pass(capsys):
    code, out = verdict(FakeEnv(), capsys)
    assert "MarketMind server reaches AIAD" in out and "loaded fully in GPU memory" in out


def test_unknown_clock_offset_says_unavailable(capsys, monkeypatch):
    env = FakeEnv()
    monkeypatch.setattr(env, "http_date", lambda url, timeout=8: None)
    code, out = verdict(env, capsys)
    assert code == 0 and "offset UNAVAILABLE" in out
